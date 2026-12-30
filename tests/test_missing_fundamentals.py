"""Tests for stocks whose fundamentals have gaps.

yfinance often lacks a quarter. fetch_quarterly_financials then stores the
growth figure as None, and the quarter itself as NaN.
"""

import numpy as np
import pandas as pd
import pytest

from src.data.fundamentals_fetcher import (
    analyze_fundamentals_for_signal,
    create_fundamental_snapshot,
    get_metric,
)
from src.screening.optimized_batch_processor import OptimizedBatchProcessor
from src.screening.phase_indicators import classify_phase
from src.screening.signal_engine import score_buy_signal

NAN = float("nan")
QUARTERS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def fundamentals(revenue=(100, 102, 104, 106, 108), **changes):
    data = {
        "quarterly_revenue": dict(zip(QUARTERS, revenue)),
        "revenue_yoy_change": 8.0,
        "revenue_qoq_change": 1.9,
        "eps_yoy_change": 12.0,
        "eps_qoq_change": 2.0,
        "inventory_qoq_change": 1.0,
    }
    return {**data, **changes}


@pytest.mark.parametrize("missing", [None, NAN])
@pytest.mark.parametrize(
    "key",
    [
        "revenue_yoy_change",
        "revenue_qoq_change",
        "eps_yoy_change",
        "eps_qoq_change",
        "inventory_qoq_change",
    ],
)
def test_a_missing_figure_raises_nothing(key, missing):
    data = fundamentals(**{key: missing})

    assert get_metric(data, key) is None
    assert analyze_fundamentals_for_signal(data)["penalty_points"] == 0
    assert "FUNDAMENTAL SNAPSHOT - AAPL" in create_fundamental_snapshot("AAPL", data)


def test_missing_growth_is_unknown_not_flat():
    analysis = analyze_fundamentals_for_signal(
        fundamentals(revenue_yoy_change=None, eps_yoy_change=None)
    )

    assert analysis["revenue_trend"] == "unknown"
    assert analysis["eps_trend"] == "unknown"
    assert analysis["supports_breakout"] is False


def test_snapshot_gives_no_verdict_without_growth_figures():
    snapshot = create_fundamental_snapshot("AAPL", fundamentals(eps_yoy_change=None))

    assert "Not enough data for a verdict (missing: EPS YoY)" in snapshot
    assert "SUPPORT technical breakout" not in snapshot


def test_known_decline_is_still_reported_when_another_figure_is_missing():
    snapshot = create_fundamental_snapshot(
        "AAPL", fundamentals(revenue_yoy_change=-9.0, eps_yoy_change=None)
    )

    assert "revenue declining" in snapshot
    assert "CONTRADICT technical breakout" in snapshot


def test_complete_data_keeps_its_verdict():
    snapshot = create_fundamental_snapshot("AAPL", fundamentals())

    assert "✓ Fundamentals SUPPORT technical breakout" in snapshot


@pytest.fixture
def prices():
    index = pd.bdate_range(end="2026-12-24", periods=260)
    close = pd.Series(np.linspace(50, 100, 260), index=index)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000,
        }
    )


def fundamental_score(prices, data):
    signal = score_buy_signal(
        ticker="AAPL",
        price_data=prices,
        current_price=100.0,
        phase_info=classify_phase(prices, 100.0),
        rs_series=pd.Series(np.linspace(1, 1.2, 260), index=prices.index),
        fundamentals=data,
    )
    return signal["details"]["fundamental_score"]


@pytest.mark.parametrize("gap", [1, 2, 3, 4])
def test_a_revenue_gap_does_not_earn_full_points(prices, gap):
    # NaN used to slip through min(15, NaN) and score the maximum of 15.
    revenue = [100, 102, 104, 106, 108]
    revenue[gap] = NAN
    without_growth = fundamentals(revenue=revenue, revenue_yoy_change=None)
    with_growth = fundamentals(revenue=revenue, revenue_yoy_change=10.0)
    no_revenue = fundamentals(quarterly_revenue={}, revenue_yoy_change=None)

    base = fundamental_score(prices, no_revenue)
    assert fundamental_score(prices, without_growth) == pytest.approx(base)
    assert fundamental_score(prices, with_growth) == pytest.approx(base + 7.5)


def test_scan_keeps_a_stock_with_missing_eps(prices, mocker, tmp_path):
    module = "src.screening.optimized_batch_processor"
    mocker.patch(
        f"{module}.fetch_quarterly_financials",
        return_value=fundamentals(eps_yoy_change=None),
    )
    processor = OptimizedBatchProcessor(
        cache_dir=str(tmp_path / "cache"),
        results_dir=str(tmp_path / "results"),
        rate_limit_delay=0.01,
    )
    processor.spy_data = prices
    mocker.patch.object(processor.fetcher, "fetch_price_history", return_value=prices)

    analysis = processor.analyze_single_stock(
        "AAPL", min_price=5.0, max_price=1000.0, min_volume=100_000
    )

    assert processor.error_types == {}
    assert analysis["phase_info"]["phase"] in (1, 2)
    assert analysis["fundamental_analysis"]["eps_trend"] == "unknown"
