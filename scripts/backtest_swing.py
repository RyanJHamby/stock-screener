#!/usr/bin/env python3
"""Backtest swing trading a few very strong stocks, against SPY.

The rules are the fourth question in docs/RANKING_BACKTEST.md.

Usage: SEC_CONTACT=you@example.com python scripts/backtest_swing.py
"""

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.backtest_profitability import june_ends, slow_fetch  # noqa: E402
from scripts.backtest_ranking import (  # noqa: E402
    COSTS,
    DEVELOPMENT,
    HELD_OUT,
    SURVIVORSHIP_PENALTY,
    download,
    fetch_membership,
    measure,
    month_ends,
)
from src.filings import profitability  # noqa: E402
from src.index_members import company_ids, page_tables  # noqa: E402

SIZES = (1, 3, 5, 10, 20)
SELECTION_SIZES = (3, 5, 10)
WEIGHTS = ("equal", "ranked")
DEFAULT = "5/equal"
STRONGEST = 0.95
ENTRIES = ("breakout", "pullback")
EXITS = ("trail10", "trail20", "trend", "time", "gradual")
IDLE = ("spy", "cash")
RUNS = 100
DEAD_AFTER = 5  # sessions without a price before a holding counts as gone


@dataclass
class Market:
    """Sessions by stocks. `scores` holds a number only where a stock may be bought."""

    days: pd.DatetimeIndex
    names: list
    open: np.ndarray
    close: np.ndarray
    average50: np.ndarray
    alive: np.ndarray
    spy_open: np.ndarray
    spy_close: np.ndarray
    scores: dict = field(default_factory=dict)


def build_market(data, members):
    """Prices, indicators and entry signals for every session, using only data up to that day."""
    spy = data["Close"]["SPY"].dropna()
    days = spy.index
    names = sorted(set().union(*members.values()) & set(data["Close"].columns) - {"SPY"})
    part = lambda f: data[f].reindex(index=days, columns=names)
    close, high, low, volume = part("Close"), part("High"), part("Low"), part("Volume")
    mean = lambda n: close.rolling(n).mean()
    sma50, sma150, sma200 = mean(50), mean(150), mean(200)
    # A month's pool is the membership at the end of the month before.
    pool = pd.DataFrame(False, days, names)
    ends = sorted(members)
    for start, stop in zip(ends, ends[1:] + [days[-1]]):
        pool.loc[(days > start) & (days <= stop), [n for n in names if n in members[start]]] = True
    vol = close.pct_change(fill_method=None).rolling(252, min_periods=227).std()
    strength = [
        ((close.shift(21) / close.shift(n) - 1) / vol).where(pool & close.notna())
        for n in (252, 126)
    ]
    score = sum(s.rank(axis=1, pct=True) for s in strength) / 2
    up = pd.Series(spy >= spy.rolling(200).mean(), days)
    template = (
        (close > sma150)
        & (sma150 > sma200)
        & (sma200 > sma200.shift(20))
        & (sma50 > sma150)
        & (close > sma50)
        & (close >= 1.3 * low.rolling(252, min_periods=227).min())
        & (close >= 0.75 * high.rolling(252, min_periods=227).max())
    )
    strong = template & (score.rank(axis=1, pct=True) > STRONGEST)
    average10 = mean(10)
    signals = {
        "breakout": (close >= close.rolling(252, min_periods=227).max())
        & (volume >= 1.4 * volume.rolling(50).mean()),
        "pullback": (close > average10) & (close.shift() < average10.shift()),
    }
    market = Market(
        days,
        names,
        part("Open").where(close.notna()).to_numpy(float),
        close.ffill().to_numpy(float),
        sma50.to_numpy(float),
        close.notna().to_numpy(),
        data["Open"]["SPY"].reindex(days).fillna(spy).to_numpy(float),
        spy.to_numpy(float),
    )
    for name, signal in signals.items():
        ok = (strong & signal).mul(up, axis=0)
        market.scores[name] = score.where(ok).to_numpy(float)
    market.scores["any"] = score.where((pool & close.notna()).mul(up, axis=0)).to_numpy(float)
    return market


def place_weights(size, style):
    """Share of the slice for each place, largest first."""
    raw = np.ones(size) if style == "equal" else np.arange(size, 0, -1.0)
    return raw / raw.sum()


def part_to_sell(rule, close, highest, bought_at, average50, held_days, halved=False):
    """Fraction of what is held to sell at the next open, judged on today's close."""
    if rule == "gradual":
        if close <= 0.8 * highest:
            return 1.0
        return 0.5 if close <= 0.9 * highest and not halved else 0.0
    if rule == "trail10":
        return float(close <= 0.9 * highest)
    if rule == "trail20":
        return float(close <= 0.8 * highest)
    if close <= 0.9 * bought_at:
        return 1.0
    return float(held_days >= 60 if rule == "time" else close < average50)


def trade(market, entry, rule, idle, cost, start, stop, weights, seed=None, best_of=None):
    """Run the slice day by day. Returns (daily returns, trades, share of days fully idle).

    `weights` is the share of the slice for each place, largest first. With a `seed`, each buy is a
    random pick from the `best_of` highest scores, or from all of them.
    """
    rng = np.random.default_rng(seed) if seed is not None else None
    m, scores = market, market.scores[entry]
    first, last = m.days.searchsorted([pd.Timestamp(start), pd.Timestamp(stop)])
    in_spy = idle == "spy"
    money, held, sells, buys = 1.0, {}, {}, []
    values, trades, idle_days = [1.0], [], 0
    for t in range(first, last):
        if in_spy:
            money *= m.spy_open[t] / m.spy_close[t - 1]
        for i, part in sells.items():
            price = m.open[t, i] if np.isfinite(m.open[t, i]) else m.close[t - 1, i]
            p = held[i]
            sold = p["shares"] * part
            p["shares"] -= sold
            p["received"] += sold * price
            money += sold * price * (1 - cost)
            p["halved"] = True
            if part == 1:
                del held[i]
                gain = p["received"] / p["bought"] / p["price"] - 1
                trades.append((i, p["day"], t, gain, p["high"] / p["price"] - 1))
        slice_value = money + sum(p["shares"] * m.close[t - 1, i] for i, p in held.items())
        taken = {p["place"] for p in held.values()}
        places = [n for n in range(len(weights)) if n not in taken]
        for i in buys:
            price = m.open[t, i]
            spend = min(money, slice_value * weights[places[0]]) if places else 0
            if spend > 1e-9 and np.isfinite(price):
                money -= spend
                shares = spend * (1 - cost) / price
                held[i] = {
                    "shares": shares, "bought": shares, "received": 0.0, "price": price,
                    "high": price, "day": t, "place": places.pop(0), "halved": False,
                }  # fmt: skip
        if in_spy:
            money *= m.spy_close[t] / m.spy_open[t]
        values.append(money + sum(p["shares"] * m.close[t, i] for i, p in held.items()))
        idle_days += not held
        sells = {}
        for i, p in held.items():
            close = m.close[t, i]
            p["high"] = max(p["high"], close)
            days = t - p["day"] + 1
            part = part_to_sell(
                rule, close, p["high"], p["price"], m.average50[t, i], days, p["halved"]
            )
            if not m.alive[t, i] and not m.alive[max(0, t - DEAD_AFTER + 1) : t, i].any():
                part = 1.0
            if part:
                sells[i] = part
        free = len(weights) - len(held) + sum(part == 1 for part in sells.values())
        buys = []
        if free > 0:
            row = scores[t]
            choices = np.flatnonzero(np.isfinite(row))
            choices = [
                i for i in choices[np.argsort(-row[choices], kind="stable")] if i not in held
            ]
            if rng is None:
                buys = choices[:free]
            elif choices:
                choices = choices[:best_of]
                buys = list(rng.choice(choices, min(free, len(choices)), replace=False))
    returns = pd.Series(values).pct_change().iloc[1:].set_axis(m.days[first:last])
    return returns, trades, idle_days / (last - first)


def account(slice_returns, spy_returns):
    """80% SPY and 20% slice, reset at the start of each year."""
    spy = spy_returns.reindex(slice_returns.index)
    pieces = []
    for _, part in slice_returns.groupby(slice_returns.index.year):
        value = 0.8 * (1 + spy[part.index]).cumprod() + 0.2 * (1 + part).cumprod()
        pieces.append(value / value.shift(fill_value=1.0) - 1)
    return pd.concat(pieces)


def describe_trades(trades, names):
    """Win rate, typical gain, and how much of each winner's best gain was kept."""
    if not trades:
        return {"trades": 0}
    table = pd.DataFrame(trades, columns=["stock", "bought", "sold", "gain", "best"])
    winners = table[table["best"] >= 0.10]
    top = table.nlargest(3, "gain")
    return {
        "trades": len(table),
        "won": float((table["gain"] > 0).mean()),
        "median_gain": float(table["gain"].median()),
        "mean_gain": float(table["gain"].mean()),
        "days_held_10_50_90": np.percentile(table["sold"] - table["bought"], [10, 50, 90]).tolist(),
        "reached_10pct": len(winners),
        "kept_of_best_gain": (
            float((winners["gain"] / winners["best"]).median()) if len(winners) else None
        ),
        "top_trades": [[names[int(r.stock)], round(float(r.gain), 3)] for r in top.itertuples()],
    }


_market = None


def _set_market(market):
    global _market
    _market = market


def _yearly(job):
    returns, _, _ = trade(_market, **job)
    growth = (1 + returns).cumprod()
    drop = (growth / growth.cummax().clip(lower=1) - 1).min()
    return float(growth.iloc[-1] ** (252 / len(returns)) - 1), float(drop)


def spread(results):
    points = lambda values: [round(float(v), 4) for v in np.percentile(values, [5, 50, 95])]
    return {
        "annual_return_5_50_95": points([r[0] for r in results]),
        "worst_drop_5_50_95": points([r[1] for r in results]),
    }


def judge(market, chosen, spy_returns, missing, pool_map):
    """Every held-out figure and check for one rule, at each size and weighting."""
    entry, rule, idle = chosen
    period = dict(zip(("start", "stop"), HELD_OUT))
    cells = {}
    for style, size in product(WEIGHTS, SIZES):
        weights = place_weights(size, style)
        setup = dict(entry=entry, rule=rule, idle=idle, weights=weights, **period)
        returns, trades, empty = trade(market, cost=COSTS[0], **setup)
        dear, _, _ = trade(market, cost=COSTS[1], **setup)
        spy = measure(spy_returns.reindex(returns.index), spy_returns)
        result, high_cost = measure(returns, spy_returns), measure(dear, spy_returns)
        best_of = max(10, 2 * size)
        lucky = [dict(setup, cost=COSTS[0], seed=s, best_of=best_of) for s in range(RUNS)]
        blind = [dict(setup, entry="any", cost=COSTS[0], seed=s) for s in range(RUNS)]
        outcomes = list(pool_map(_yearly, lucky + blind))
        lucky, blind = outcomes[:RUNS], outcomes[RUNS:]
        penalised = result["cagr"] - missing * SURVIVORSHIP_PENALTY
        ahead = float(np.mean([r[0] > spy["cagr"] for r in lucky]))
        yearly = pd.DataFrame({"slice": returns, "SPY": spy_returns.reindex(returns.index)})
        yearly = (1 + yearly).groupby(yearly.index.year).prod() - 1
        cells[f"{size}/{style}"] = {
            "slice": result,
            "slice_high_cost": high_cost,
            "spy": spy,
            "account_80_20": measure(account(returns, spy_returns), spy_returns),
            "penalised_cagr": penalised,
            "days_without_a_pick": empty,
            "trades": describe_trades(trades, market.names),
            "random_among_strongest": spread(lucky) | {"share_ahead_of_spy": ahead},
            "random_members": spread(blind),
            "yearly": {str(y): row.round(4).to_dict() for y, row in yearly.iterrows()},
            "checks": {
                "beats_spy": result["cagr"] > spy["cagr"],
                "beats_spy_high_cost": high_cost["cagr"] > spy["cagr"],
                "sharpe": result["sharpe"] >= spy["sharpe"],
                "beats_spy_after_survivorship_penalty": penalised > spy["cagr"],
                "not_a_few_lucky_picks": ahead >= 0.75,
                "beats_random_members": result["cagr"] > float(np.median([r[0] for r in blind])),
            },
            "edge_established": result["excess_90"][0] > 0,
        }
    for style in WEIGHTS:
        ahead = [cells[f"{size}/{style}"]["checks"]["beats_spy"] for size in SIZES]
        for i, size in enumerate(SIZES):
            cell = cells[f"{size}/{style}"]
            cell["checks"]["neighbors_beat_spy"] = all(ahead[max(0, i - 1) : i + 2])
            cell["passed"] = all(cell["checks"].values())
    return cells


def profitable_pools(calendar, tickers):
    """{June close: tickers of the most profitable 30% of companies with filings}."""
    ends, ids = june_ends(calendar), {}
    for end in ends:
        ids |= company_ids(page_tables(end))
    wanted = sorted({ids[t] for t in tickers if t in ids})
    known = {end: {} for end in ends}
    with ThreadPoolExecutor(4) as pool:
        for cik, facts in pool.map(slow_fetch, wanted):
            for end in ends:
                figures = profitability(facts, end) if facts else None
                if figures:
                    known[end][cik] = figures["profitability"]
    pools = {}
    for end, values in known.items():
        ranked = pd.Series(values, dtype=float)
        best = set(ranked.nlargest(round(0.3 * len(ranked))).index)
        pools[end] = {t for t in tickers if ids.get(t) in best}
    return pools


def restrict(market, pools):
    """The same market, buying only members among the most profitable 30% that year.

    The top 5% cutoff still compares a stock with every member, as in the full pool.
    """
    allowed = np.zeros((len(market.days), len(market.names)), bool)
    ends = sorted(pools)
    for start, stop in zip(ends, ends[1:] + [market.days[-1]]):
        rows = (market.days > start) & (market.days <= stop)
        allowed[np.ix_(rows, [n in pools[start] for n in market.names])] = True
    scores = {k: np.where(allowed, v, np.nan) for k, v in market.scores.items()}
    return Market(**{**market.__dict__, "scores": scores})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="docs/backtest")
    out = Path(parser.parse_args().out)

    calendar = download(["SPY", "AAPL"], start="2003-06-01")["Close"]["SPY"].dropna().index
    members = fetch_membership(month_ends(calendar))
    data = download(set().union(*members.values()) | {"SPY"}, start="2003-06-01")
    market = build_market(data, members)
    spy_returns = pd.Series(market.spy_close, market.days).pct_change()
    alive = pd.DataFrame(market.alive, market.days, market.names)
    priced = set(alive.columns[alive.any()])
    recent = [
        1 - alive.loc[d, sorted(m & priced)].sum() / len(m)
        for d, m in members.items()
        if d >= pd.Timestamp(HELD_OUT[0])
    ]
    missing = float(np.mean(recent))

    variants = {}
    for variant in product(ENTRIES, EXITS, IDLE):
        entry, rule, idle = variant
        by_size = {}
        for size in SELECTION_SIZES:
            weights = place_weights(size, "equal")
            returns, trades, empty = trade(
                market, entry, rule, idle, COSTS[0], *DEVELOPMENT, weights=weights
            )
            by_size[str(size)] = measure(returns, spy_returns) | {
                "trades": len(trades),
                "days_without_a_pick": empty,
            }
        average = float(np.mean([v["information_ratio"] for v in by_size.values()]))
        variants["/".join(variant)] = {"average_information_ratio": average, "sizes": by_size}
    chosen = max(variants, key=lambda v: variants[v]["average_information_ratio"])
    report = {
        "data_through": str(market.days[-1].date()),
        "missing_prices": missing,
        "development": {"spy": measure(spy_returns.loc[slice(*DEVELOPMENT)], spy_returns)}
        | variants,
        "selected": chosen,
        "default": DEFAULT,
    }
    pools = profitable_pools(calendar, priced)
    for label, m in {"held_out": market, "held_out_profitable": restrict(market, pools)}.items():
        with ProcessPoolExecutor(initializer=_set_market, initargs=(m,)) as workers:
            pool_map = lambda f, jobs: workers.map(f, jobs, chunksize=5)
            report[label] = judge(m, tuple(chosen.split("/")), spy_returns, missing, pool_map)
    report["recommended"] = report["held_out"][DEFAULT]["passed"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "swing.json").write_text(json.dumps(report, indent=1, allow_nan=False) + "\n")
    print("RESULTS " + json.dumps(report))


if __name__ == "__main__":
    main()
