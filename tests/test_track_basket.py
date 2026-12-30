"""Tests for the live basket record. No network."""

import pandas as pd
import pytest

from scripts import track_basket as live

DAYS = pd.bdate_range("2026-12-28", periods=5)
BASKET = {"created": "2026-12-29", "weights": {"A": 0.75, "B": 0.25}}


def prices(rows=5):
    return pd.DataFrame(
        {"A": [1, 5, 10, 11, 12], "B": [1, 1, 20, 20, 20], "SPY": [90, 90, 100, 101, 102]},
        index=DAYS,
        dtype=float,
    ).iloc[:rows]


def test_a_basket_counts_only_from_the_day_after_it_was_made():
    record = live.score([BASKET], prices())
    assert (record["from"], record["sessions"]) == ("2026-12-30", 2)
    assert record["total_return"]["Basket"] == pytest.approx(
        (0.75 * 1.2 + 0.25) * 0.999 - 1, abs=1e-4
    )
    assert record["total_return"]["SPY"] == pytest.approx(0.02)


def test_there_is_no_record_before_the_first_return():
    assert live.score([BASKET], prices(2)) is None
    assert live.score([BASKET], prices(3)) is None
    assert "No returns yet" in live.summary(None, [BASKET])


def test_a_short_record_says_it_proves_nothing():
    text = live.summary(live.score([BASKET], prices()), [BASKET])
    assert (
        "2 trading days" in text and "Less than a year" in text and "not a recommendation" in text
    )


def test_a_new_basket_is_due_once_each_july():
    due = lambda created, today: live.basket_due(
        [{"created": c} for c in created], pd.Timestamp(today)
    )
    assert due([], "2026-12-30")
    assert not due(["2026-12-30"], "2027-06-30")
    assert due(["2026-12-30"], "2027-07-03")
    assert not due(["2026-12-30", "2027-07-03"], "2027-07-10")


@pytest.mark.parametrize("ticker", ["B", "SPY"])
@pytest.mark.parametrize("lost", ["column", "values"])
def test_a_stock_without_prices_is_an_error_not_a_wrong_return(ticker, lost):
    table = prices()
    table = table.drop(columns=ticker) if lost == "column" else table.assign(**{ticker: None})
    with pytest.raises(ValueError, match=ticker):
        live.score([BASKET], table)
