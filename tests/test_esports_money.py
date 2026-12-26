"""The prizes of Esports are said in dollars, whatever they were written in."""

import pytest
from atalaya_server.esports_money import in_dollars, with_dollars


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("7.000 $", "7.000 $"),  # in dollars already: one way of writing it
        ("US$11.254", "11.254 $"),
        ("224.175 USD", "224.175 $"),
        ("$1,250,000", "1,25 M$"),
        ("5 M USD", "5 M$"),
        ("150 k$", "150.000 $"),
        ("1.250M$", "1,25 M$"),
        ("15.000 €", "16.000 $"),  # turned into dollars, a round figure
        ("100 k€", "110.000 $"),
        ("€1,5M", "1,6 M$"),
        ("1.200 CAD", "840 $"),
        ("$5,000 AUD", "3.300 $"),
        ("4 M CNY", "600.000 $"),
        ("1 M₩ base", "750 $"),
        ("300 mil €", "320.000 $"),
        ("2 millones de euros", "2,1 M$"),
    ],
)
def test_a_prize_is_said_in_dollars(written, said):
    assert in_dollars(written) == said
    assert in_dollars(said) == said


@pytest.mark.parametrize("written", [None, "", "Viaje a Seúl", "100.000", "¥4,000,000", "1 M$ + 500 k€", "3 plazas"])
def test_what_is_not_an_amount_of_a_known_currency_stays_as_it_came(written):
    assert in_dollars(written) == written


def test_in_english_and_all_through_what_was_kept():
    assert in_dollars("15.000 €", english=True) == "16,000 $"
    assert in_dollars("$1.25M", english=True) == "1.25 M$"
    kept = {"history": {"lol": {"x": {"prize": "15.000 €", "note": "15.000 €"}}}, "rows": [{"prize": None}]}
    assert with_dollars(kept) == {
        "history": {"lol": {"x": {"prize": "16.000 $", "note": "15.000 €"}}},
        "rows": [{"prize": None}],
    }
