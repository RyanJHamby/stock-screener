"""Tests for the ranking and the backtest arithmetic. No network."""

import numpy as np
import pandas as pd
import pytest

from scripts import backtest_ranking as backtest
from src.ranking import rank_stocks, select


@pytest.fixture(scope="module")
def close():
    """120 stocks where a higher number means a stronger, steady rise, plus SPY."""
    days = pd.bdate_range(end="2026-12-30", periods=400)
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.01, (400, 120))
    noise -= noise.mean(axis=0)
    returns = noise + np.arange(120) * 2e-5
    frame = pd.DataFrame(
        100 * np.exp(returns.cumsum(axis=0)), index=days, columns=[f"S{i:03}" for i in range(120)]
    )
    return frame.assign(SPY=np.linspace(400, 500, 400))


@pytest.fixture
def members(close):
    return set(close.columns) - {"SPY"}


def test_ranking_ignores_the_latest_month(close, members):
    names = sorted(members)
    changed = close[names].copy()
    changed.iloc[-21:, 0] *= 3
    before, after = rank_stocks(close[names]), rank_stocks(changed)
    assert before.at["S000", "momentum_12m"] == after.at["S000", "momentum_12m"]


def test_ranking_prefers_the_calmer_of_two_equal_gains():
    days = pd.bdate_range("2025-01-01", periods=300)
    trend = np.arange(300) * 0.001
    wobble = np.where(np.arange(300) % 2, 0.03, 0)
    frame = pd.DataFrame(
        {"WILD": np.exp(trend + wobble), "CALM": np.exp(trend + wobble / 10)}, index=days
    )
    assert rank_stocks(frame).index[0] == "CALM"


def test_ranking_drops_stocks_without_a_full_year(close, members):
    names = sorted(members)
    changed = close[names].copy()
    changed.iloc[:-100, 0] = np.nan
    assert "S000" not in rank_stocks(changed).index


def test_select_keeps_holdings_until_they_leave_the_keep_rank():
    ranked = list("ABCDEFGH")
    assert select(ranked, top_n=2, keep_rank=4) == ["A", "B"]
    assert select(ranked, ["D"], top_n=2, keep_rank=4) == ["A", "D"]
    assert select(ranked, ["E"], top_n=2, keep_rank=4) == ["A", "B"]


def test_backtest_undoes_index_changes_after_the_day():
    changes = [
        (pd.Timestamp("2020-06-01"), "NEW", "OLD"),
        (pd.Timestamp("2019-01-01"), "MID", None),
    ]
    on = lambda day: backtest.members_on(pd.Timestamp(day), {"NEW", "MID"}, changes)
    assert on("2020-06-01") == {"NEW", "MID"}
    assert on("2020-05-31") == {"OLD", "MID"}
    assert on("2018-12-31") == {"OLD"}


def test_backtest_returns_and_costs_match_hand_figures():
    days = pd.bdate_range("2020-01-01", periods=4)
    prices = pd.DataFrame({"A": [10, 11, 11, 22], "B": [10, 10, np.nan, np.nan]}, index=days)
    returns, _ = backtest.simulate(prices, {days[0]: ["A", "B"], days[2]: ["A"]}, cost=0.01)
    # Half in each: A gains 10%, so +5%, less 1% for buying everything.
    assert returns.iloc[0] == pytest.approx(1.05 * 0.99 - 1)
    # B stops trading and stays at its last price until the next trade day.
    assert returns.iloc[1] == pytest.approx(0)
    # Moving the half in B (10 of 21) into A costs 1% of the sale and of the purchase.
    assert returns.iloc[2] == pytest.approx(2 * (1 - 2 * 10 / 21 * 0.01) - 1)
