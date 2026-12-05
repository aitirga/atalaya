"""Shared expenses: balances, the fewest transfers, and Settle Up's shape both ways."""

import csv
import io
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from atalaya_server.split import Split, SplitError, demo_split

NOW = 1_800_000_000.0


def group(tmp_path=None):
    split = Split(tmp_path / "split.json" if tmp_path else None)
    ids = [split.put_member(None, {"name": name})["id"] for name in ("Ana", "Leo", "Eva")]
    return split, ids


def expense(payer, amount, for_whom, **extra):
    return {
        "type": "expense",
        "purpose": extra.pop("purpose", "Compra"),
        "whoPaid": [{"memberId": payer, "weight": "1"}],
        "items": [{"amount": amount, "forWhom": [{"memberId": m, "weight": w} for m, w in for_whom]}],
        "dateTime": int(NOW * 1000),
        **extra,
    }


def test_an_equal_split_adds_up_to_the_cent(tmp_path):
    split, (ana, leo, eva) = group(tmp_path)
    split.put_transaction(None, expense(ana, "100", [(ana, "1"), (leo, "1"), (eva, "1")]), now=NOW)
    balance = split.balances()
    assert balance[ana] == Decimal("66.66")  # paid 100, owes 33.34 (the odd cent goes to the first)
    assert balance[leo] == balance[eva] == Decimal("-33.33")
    assert sum(balance.values()) == 0
    again = Split(tmp_path / "split.json")  # kept on disk
    assert again.balances() == balance


def test_custom_amounts_are_weights_as_in_settle_up():
    split, (ana, leo, eva) = group()
    split.put_transaction(None, expense(leo, "50", [(ana, "30"), (leo, "20")]), now=NOW)
    assert split.balances() == {ana: Decimal("-30"), leo: Decimal("30"), eva: 0}


def test_a_transfer_settles_and_debts_are_the_fewest_transfers():
    split, (ana, leo, eva) = group()
    split.put_transaction(None, expense(ana, "90", [(ana, "1"), (leo, "1"), (eva, "1")]), now=NOW)
    debts = split.debts()
    assert sorted((d["from"], d["to"], d["amount"]) for d in debts) == sorted([(leo, ana, "30"), (eva, ana, "30")])
    split.put_transaction(None, {**expense(leo, "30", [(ana, "1")]), "type": "transfer"}, now=NOW)
    assert split.debts() == [{"from": eva, "to": ana, "amount": "30"}]


def test_income_is_a_negative_expense_and_other_currencies_need_a_rate():
    split, (ana, leo, _) = group()
    split.put_transaction(None, expense(ana, "-20", [(ana, "1"), (leo, "1")], purpose="Fianza devuelta"), now=NOW)
    assert split.balances()[leo] == Decimal("10")  # Ana got 20 back for both: she owes Leo 10
    with pytest.raises(SplitError, match="rate"):
        split.put_transaction(None, expense(ana, "270", [(leo, "1")], currencyCode="CZK"), now=NOW)
    # 1 EUR = 27 CZK
    split.put_transaction(
        None, expense(ana, "270", [(leo, "1")], currencyCode="CZK", exchangeRates={"EUR": "27"}), now=NOW
    )
    assert split.balances()[leo] == Decimal("0")


def test_bad_transactions_are_refused():
    split, (ana, leo, _) = group()
    with pytest.raises(SplitError, match="unknown member"):
        split.put_transaction(None, expense("nobody", "10", [(ana, "1")]), now=NOW)
    with pytest.raises(SplitError, match="nothing"):
        split.put_transaction(None, expense(ana, "10", [(leo, "0")]), now=NOW)
    with pytest.raises(SplitError, match="zero"):
        split.put_transaction(None, expense(ana, "0", [(leo, "1")]), now=NOW)
    with pytest.raises(SplitError, match="not a number"):
        split.put_transaction(None, expense(ana, "mucho", [(leo, "1")]), now=NOW)
    with pytest.raises(SplitError, match="already"):
        split.put_member(None, {"name": "ana"})


def test_a_member_in_a_transaction_is_made_inactive_not_removed():
    split, (ana, leo, eva) = group()
    split.put_transaction(None, expense(ana, "10", [(leo, "1")]), now=NOW)
    with pytest.raises(SplitError, match="inactive"):
        split.remove_member(ana)
    split.remove_member(eva)
    assert eva not in split.members


def test_the_settle_up_export_goes_back_in_unchanged():
    split, (ana, leo, eva) = group()
    split.put_transaction(
        None,
        expense(ana, "63.2", [(ana, "1"), (leo, "1"), (eva, "1")], origin={"kind": "electricity", "month": "2026-11"}),
        now=NOW,
    )
    exported = json.loads(json.dumps(split.export_settleup()))
    tx = next(iter(exported["transactions"].values()))
    # Settle Up's own field names, amounts and weights as strings, time in milliseconds
    assert set(tx) >= {"type", "purpose", "category", "currencyCode", "dateTime", "whoPaid", "items", "exchangeRates"}
    assert tx["items"][0]["amount"] == "63.2" and tx["whoPaid"][0]["weight"] == "1"
    assert "origin" not in tx
    assert exported["debts"]

    other = Split(None)
    counts = other.import_settleup(exported, now=NOW)
    assert counts == {"members": 3, "transactions": 1, "new": 1}
    assert other.balances() == split.balances()
    assert other.import_settleup(exported, now=NOW)["new"] == 0  # the same file twice changes nothing


def test_a_bad_import_keeps_nothing():
    split, (ana, leo, _) = group()
    before = split.describe()
    bad = {
        "members": {"x1": {"name": "Zoe"}},
        "transactions": {"t1": expense("x1", "10", [("x1", "1")]), "t2": expense("ghost", "5", [("x1", "1")])},
    }
    with pytest.raises(SplitError, match="t2"):
        split.import_settleup(bad, now=NOW)
    assert split.describe() == before
    with pytest.raises(SplitError, match="Settle Up"):
        split.import_settleup({"rows": []}, now=NOW)


def test_the_csv_has_a_column_per_member_that_sums_to_the_balance():
    split = demo_split(NOW)
    rows = list(csv.reader(io.StringIO(split.export_csv())))
    names = [m["name"] for m in split.members.values()]
    assert rows[0][-len(names) :] == names
    for column, member in enumerate(split.members, start=len(rows[0]) - len(names)):
        assert sum(Decimal(row[column]) for row in rows[1:]) == split.balances()[member]


def test_the_spreadsheet_export_imports_back_without_duplicates():
    split = demo_split(NOW)
    other = Split(None)
    counts = other.import_csv(split.export_csv(), 60, now=NOW)
    assert counts["new"] == len(split.transactions)
    by_name = lambda s: {s.members[m]["name"]: v for m, v in s.balances().items()}  # noqa: E731
    assert by_name(other) == by_name(split)
    assert other.import_csv(split.export_csv(), 60, now=NOW)["new"] == 0


def test_a_spanish_spreadsheet_with_semicolons_and_its_own_columns():
    split, (ana, leo, eva) = group()
    text = (
        "Fecha;Concepto;Categoría;Importe;Moneda;Pagado por;Para quién;Reparto;Tipo\n"
        "30/11/2026;Luz;💡;61,30 €;EUR;Ana;Ana,Leo,Eva;;gasto\n"
        "01/12/2026 20:15;Cena;🍽️;50;EUR;leo;Ana|Leo;30|20;\n"
        "02/12/2026;;;20;EUR;Eva;Ana;;Transferencia\n"
    )
    counts = split.import_csv(text, 60, now=NOW)
    assert counts["new"] == 3 and len(split.members) == 3  # "leo" is Leo
    txs = sorted(split.transactions.values(), key=lambda tx: tx["dateTime"])
    assert txs[0]["items"][0]["amount"] == "61.3" and txs[0]["category"] == "💡"
    assert [p["weight"] for p in txs[1]["items"][0]["forWhom"]] == ["30", "20"]
    assert txs[2]["type"] == "transfer"
    # 30/11 at midnight in UTC+1 is 23:00 the day before in UTC
    assert txs[0]["dateTime"] == datetime(2026, 11, 29, 23, 0, tzinfo=UTC).timestamp() * 1000
    assert txs[0]["timezone"] == "+01:00"
    assert split.balances()[eva] == Decimal("-20.43") + Decimal("20")


def test_a_spreadsheet_without_the_columns_it_needs_says_what_it_found():
    split, _ = group()
    with pytest.raises(SplitError, match="found: Fecha, Algo"):
        split.import_csv("Fecha,Algo\n2026-11-30,1\n", now=NOW)
    with pytest.raises(SplitError, match="row 2"):
        split.import_csv("Amount,Who paid,For whom,Date\n10,Ana,Leo,mañana\n", now=NOW)
    assert not split.transactions


def test_importing_the_same_spreadsheet_again_keeps_the_names_given_here():
    split = Split(None)
    text = "Amount,Who paid,For whom\n10,Aitor Iraola,Aitor Iraola;Gerard Castellà\n"
    split.import_csv(text, now=NOW)
    for member_id, member in list(split.members.items()):
        split.put_member(member_id, {"name": member["name"].split()[0]})
    before = split.describe()
    counts = split.import_csv(text + "6,Gerard Castellà,Aitor Iraola\n", now=NOW)
    assert counts["new"] == 1
    assert sorted(m["name"] for m in split.members.values()) == ["Aitor", "Gerard"]
    assert len(split.members) == len(before["members"])


def test_expenses_without_a_category_get_one_afterwards(tmp_path):
    import asyncio

    split, (ana, leo, _) = group(tmp_path)
    asked = []

    async def model(instructions, text, schema):
        asked.append(text.splitlines())
        return {"items": [{"n": 0, "emoji": "🛒"}, {"n": 1, "emoji": "not an emoji"}]}

    split.ai = model
    split.put_transaction(
        None, expense(ana, "40", [(ana, "1")], purpose="Mercadona", category="🛒"), now=NOW
    )  # a person's
    mine = split.put_transaction(None, expense(ana, "12", [(leo, "1")], purpose="mercadona"), now=NOW)["id"]
    lidl = split.put_transaction(None, expense(ana, "30", [(leo, "1")], purpose="Lidl"), now=NOW)["id"]
    lidl2 = split.put_transaction(None, expense(leo, "8", [(ana, "1")], purpose="LIDL"), now=NOW)["id"]
    odd = split.put_transaction(None, expense(ana, "5", [(leo, "1")], purpose="Cosas raras"), now=NOW)["id"]
    blank = split.put_transaction(None, expense(ana, "5", [(leo, "1")], purpose=""), now=NOW)["id"]
    transfer = split.put_transaction(None, {**expense(leo, "5", [(ana, "1")]), "type": "transfer"}, now=NOW)["id"]

    assert asyncio.run(split.categorize()) == 5
    assert asked == [["0\tLidl", "1\tCosas raras"]]  # one line per description; "mercadona" was known
    tx = split.transactions
    assert tx[mine]["category"] == "🛒" and tx[mine]["categoryAuto"]
    assert tx[lidl]["category"] == tx[lidl2]["category"] == "🛒"
    assert tx[odd]["category"] == "📦" and tx[blank]["category"] == "📦"
    assert tx[transfer]["category"] == ""
    assert asyncio.run(split.categorize()) == 0  # nothing left, no more calls
    assert len(asked) == 1
    assert "categoryAuto" not in split.export_settleup()["transactions"][mine]
    assert Split(tmp_path / "split.json").transactions[lidl]["category"] == "🛒"  # kept


def test_a_category_chosen_while_the_model_thinks_is_kept():
    import asyncio

    split, (ana, leo, _) = group()
    tx_id = split.put_transaction(None, expense(ana, "9", [(leo, "1")], purpose="Pizza"), now=NOW)["id"]

    async def model(instructions, text, schema):
        split.put_transaction(tx_id, {**split.transactions[tx_id], "category": "🎉"}, now=NOW)
        return {"items": [{"n": 0, "emoji": "🍽️"}]}

    split.ai = model
    asyncio.run(split.categorize())
    assert split.transactions[tx_id]["category"] == "🎉" and "categoryAuto" not in split.transactions[tx_id]


def test_editing_an_expense_keeps_the_ais_icon_unless_what_it_was_for_changes():
    import asyncio

    split, (ana, leo, _) = group()
    tx_id = split.put_transaction(None, expense(ana, "9", [(leo, "1")], purpose="Pizza"), now=NOW)["id"]

    async def model(instructions, text, schema):
        return {"items": [{"n": 0, "emoji": "🍽️"}]}

    split.ai = model
    asyncio.run(split.categorize())
    # The page sends the icon back as it got it: a new amount or date keeps it, and its mark.
    split.put_transaction(
        tx_id,
        {**split.transactions[tx_id], "items": [{"amount": "11", "forWhom": [{"memberId": leo, "weight": "1"}]}]},
        now=NOW,
    )
    assert split.transactions[tx_id]["category"] == "🍽️" and split.transactions[tx_id]["categoryAuto"]
    # A new description is the AI's to read again.
    split.put_transaction(tx_id, {**split.transactions[tx_id], "purpose": "Ferretería"}, now=NOW)
    assert split.transactions[tx_id]["category"] == ""
    assert split.uncategorized() == {"ferreteria": [tx_id]}
