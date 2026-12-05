"""Shared expenses: balances, the fewest transfers, and Settle Up's shape both ways."""

import csv
import io
import json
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
