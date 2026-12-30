"""Tests for the swing backtest. No network."""

import numpy as np
import pandas as pd
import pytest

from scripts import backtest_swing as swing


def market(close, signals, opens=None, spy=None):
    """A market from {ticker: closes} and {ticker: sessions with a buy signal}."""
    close = pd.DataFrame(close, dtype=float)
    days = pd.bdate_range("2020-01-01", periods=len(close))
    scores = np.full(close.shape, np.nan)
    for rank, (name, sessions) in enumerate(signals.items()):
        scores[sessions, close.columns.get_loc(name)] = 1 - rank / 100
    opens = close if opens is None else pd.DataFrame(opens, dtype=float)
    spy = np.full(len(close), 100.0) if spy is None else np.array(spy, float)
    return swing.Market(
        days, list(close.columns), opens.to_numpy(), close.ffill().to_numpy(),
        np.zeros(close.shape), close.notna().to_numpy(), spy, spy, {"any": scores},
    )  # fmt: skip


def run(m, rule="trail10", idle="cash", cost=0.0, weights=(1 / 3,) * 3, **options):
    return swing.trade(m, "any", rule, idle, cost, m.days[1], "2100-01-01", weights, **options)


def test_buys_and_sells_at_the_next_open():
    close = {"A": [10, 10, 12, 20, 17, 15, 15]}
    opens = {"A": [10, 10, 11, 20, 17, 16, 15]}
    returns, trades, _ = run(market(close, {"A": [1]}, opens))
    # Signal on session 1, bought at 11. The high close is 20, so 17 triggers a sale at 16.
    ((_, bought, sold, gain, best),) = trades
    assert (bought, sold) == (2, 5)
    assert gain == pytest.approx(16 / 11 - 1) and best == pytest.approx(20 / 11 - 1)
    assert (1 + returns).prod() == pytest.approx(1 + (16 / 11 - 1) / 3)


def test_never_holds_more_than_three_and_takes_the_strongest():
    close = {name: [10] * 5 for name in "ABCD"}
    close["A"] = [10, 10, 10, 10, 20]  # A has the weakest signal, so its jump must not count
    m = market(close, {name: [1] for name in "DCBA"})
    returns, _, _ = run(m)
    assert (1 + returns).prod() == pytest.approx(1)


def test_unused_money_follows_spy_or_stays_in_cash():
    m = market({"A": [10] * 4}, {}, spy=[100, 100, 110, 121])
    assert (1 + run(m, idle="spy")[0]).prod() == pytest.approx(1.21)
    returns, trades, empty = run(m, idle="cash")
    assert (1 + returns).prod() == pytest.approx(1) and not trades and empty == 1


def test_a_stock_that_stops_trading_is_sold_at_its_last_price():
    m = market({"A": [10, 10, 10, 8.5 * 10 / 9] + [np.nan] * 8}, {"A": [1]})
    _, trades, _ = run(m, rule="trail20")
    assert len(trades) == 1 and trades[0][3] == pytest.approx(8.5 / 9 - 1)


def test_costs_apply_to_both_sides():
    m = market({"A": [10, 10, 10, 8, 8]}, {"A": [1]})
    free, dear = (1 + run(m)[0]).prod(), (1 + run(m, cost=0.01)[0]).prod()
    assert free - dear == pytest.approx((8 / 10 - 0.99 * 0.99 * 8 / 10) / 3)


def test_sell_rules():
    sell = lambda rule, close, highest=100, bought=80, average=70, days=5, halved=False: (
        swing.part_to_sell(rule, close, highest, bought, average, days, halved)
    )
    assert sell("trail10", 90) and not sell("trail10", 91)
    assert sell("trail20", 80) and not sell("trail20", 81)
    assert sell("trend", 69, bought=60) and not sell("trend", 73) and sell("trend", 72)
    assert sell("time", 99, days=60) and not sell("time", 99, days=59)
    assert [sell("gradual", c) for c in (91, 90, 80)] == [0, 0.5, 1]
    assert sell("gradual", 85, halved=True) == 0


def test_gradual_sells_half_once_then_the_rest():
    m = market({"A": [10, 10, 10, 20, 18, 17, 16, 16, 16]}, {"A": [1]})
    returns, trades, _ = run(m, rule="gradual")
    # Half sold at 17, the day after 18. The rest at 16, the day after 16.
    assert len(trades) == 1 and trades[0][3] == pytest.approx((17 + 16) / 2 / 10 - 1)
    assert (1 + returns).prod() == pytest.approx(1 + 0.65 / 3)


def test_the_strongest_pick_gets_the_largest_place():
    m = market({"A": [10, 10, 10, 20], "B": [10] * 4}, {"A": [1], "B": [1]})
    assert swing.place_weights(2, "ranked") == pytest.approx([2 / 3, 1 / 3])
    returns, _, _ = run(m, rule="trail20", weights=swing.place_weights(2, "ranked"))
    assert (1 + returns).prod() == pytest.approx(1 + 2 / 3)


def test_signals_do_not_see_the_future():
    rng = np.random.default_rng(0)
    days = pd.bdate_range("2018-01-01", periods=700)
    names = [f"S{i:02}" for i in range(60)] + ["SPY"]
    close = pd.DataFrame(
        50 * np.exp((rng.normal(0, 0.015, (700, 61)) + 0.0008).cumsum(0)), days, names
    )
    volume = pd.DataFrame(rng.lognormal(10, 0.6, (700, 61)), days, names)
    whole = pd.concat(
        {"Open": close, "High": close, "Low": close, "Close": close, "Volume": volume}, axis=1
    )
    members = {d: set(names[:-1]) for d in days[::21]}
    cut = 600
    full = swing.build_market(whole, members)
    part = swing.build_market(whole.iloc[:cut], {d: m for d, m in members.items() if d < days[cut]})
    for name in ("breakout", "pullback", "any"):
        assert np.isfinite(full.scores[name]).any()
        np.testing.assert_allclose(full.scores[name][:cut], part.scores[name])


def test_account_is_mostly_spy():
    days = pd.bdate_range("2020-12-30", periods=4)
    whole = swing.account(pd.Series(0.10, days), pd.Series(0.0, days))
    assert whole.iloc[0] == pytest.approx(0.02)
    assert whole.iloc[2] == pytest.approx(0.02)  # the split resets with the new year
