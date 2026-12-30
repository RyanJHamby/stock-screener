"""Tests that buy signals follow the rules the README and docs state."""

import numpy as np
import pandas as pd
import pytest

from src.screening.phase_indicators import (
    calculate_sma,
    classify_phase,
    validate_minervini_trend_template,
)
from src.screening.signal_engine import score_buy_signal
from src.settings import DEFAULTS

INDEX = pd.bdate_range(end="2026-12-24", periods=260)
PRICE = 100.0


@pytest.fixture
def prices():
    close = pd.Series(np.linspace(50, PRICE, 260), index=INDEX)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000,
        }
    )


def rs_with_slope(pct_per_day):
    """An RS series whose slope, relative to its mean, is pct_per_day."""
    return pd.Series(100 + pct_per_day * np.arange(-250, 10) + 0.0, index=INDEX)


def template(prices, rs_slope, **phase_changes):
    phase_info = {**classify_phase(prices, PRICE), **phase_changes}
    return validate_minervini_trend_template(
        PRICE, phase_info, calculate_sma(prices["Close"], 200), rs_slope
    )


def buy_signal(prices, rs_series, fundamentals=None, **phase_changes):
    return score_buy_signal(
        ticker="TEST",
        price_data=prices,
        current_price=PRICE,
        phase_info={**classify_phase(prices, PRICE), **phase_changes},
        rs_series=rs_series,
        fundamentals=fundamentals,
    )


@pytest.mark.parametrize(
    "rs_slope, passes",
    [
        (DEFAULTS.min_rs_slope, True),
        (DEFAULTS.min_rs_slope - 0.001, False),
        (-0.4, False),
        (None, False),
        (float("nan"), False),
    ],
)
def test_criterion_8_is_relative_strength(prices, rs_slope, passes):
    result = template(prices, rs_slope)

    assert result["criteria_details"]["relative_strength"] is passes
    assert result["criteria_passed"] == (8 if passes else 7)


def test_weak_rs_plus_one_other_miss_fails_the_template(prices):
    far_below_high = {"week_52_high": PRICE * 2}

    assert template(prices, 0.3, **far_below_high)["passes_template"]
    assert not template(prices, 0.0, **far_below_high)["passes_template"]


def test_signal_uses_the_stock_rs_for_the_template(prices):
    far_below_high = {"week_52_high": PRICE * 2}

    strong = buy_signal(prices, rs_with_slope(0.3), **far_below_high)
    weak = buy_signal(prices, rs_with_slope(0.0), **far_below_high)

    assert strong["minervini_criteria_passed"] == 7
    assert weak["is_buy"] is False
    assert "6/8" in weak["reason"]


def test_too_little_rs_history_fails_criterion_8(prices):
    signal = buy_signal(prices, pd.Series(dtype=float))

    assert signal["minervini_criteria_passed"] == 7
    assert signal["details"]["rs_slope"] is None


def test_only_phase_2_is_a_buy(prices):
    assert buy_signal(prices, rs_with_slope(0.3), phase=1)["is_buy"] is False


def test_perfect_fundamentals_score_the_documented_40(prices):
    quarters = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    signal = buy_signal(
        prices,
        rs_with_slope(0.3),
        fundamentals={
            "quarterly_revenue": dict(zip(quarters, [100, 120, 144, 173])),
            "revenue_yoy_change": 73.0,
            "eps_yoy_change": 100.0,
            "inventory_qoq_change": -20.0,
        },
    )

    assert signal["details"]["fundamental_score"] == pytest.approx(40)


def test_buy_flag_matches_the_published_cutoff(prices):
    falling = {
        "quarterly_revenue": dict(zip("abcd", [100, 90, 80, 70])),
        "eps_yoy_change": -50.0,
        "inventory_qoq_change": 30.0,
    }
    signals = [
        buy_signal(prices, rs_with_slope(0.3)),
        buy_signal(prices, rs_with_slope(-0.4), fundamentals=falling),
    ]

    assert [s["is_buy"] for s in signals] == [True, False]
    assert all(s["is_buy"] == (s["score"] >= DEFAULTS.min_buy_score) for s in signals)
