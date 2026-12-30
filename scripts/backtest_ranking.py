#!/usr/bin/env python3
"""Backtest the ranking against SPY. The protocol is in docs/RANKING_BACKTEST.md.

Usage: python scripts/backtest_ranking.py [--out data/ranking_backtest]
Needs network access to Wikipedia, Yahoo Finance and Kenneth French's data library.
"""

import argparse
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.ranking import KEEP_RANK, TOP_N, YEAR, rank_stocks, select, volatility  # noqa: E402

WIKIPEDIA = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
FRENCH = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{}_CSV.zip"
)
DEVELOPMENT = ("2005-01-01", "2015-12-31")
HELD_OUT = ("2016-01-01", "2100-01-01")
COSTS = (0.0010, 0.0025)
SURVIVORSHIP_PENALTY = 0.10
CANDIDATES = ("mom", "mom_adj", "mom_adj_buffer", "mom_adj_trend", "lowvol", "mom_lowvol")
REFERENCES = ("equal", "template")


def get(url):
    response = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0 (backtest)"})
    response.raise_for_status()
    return response


def fetch_membership():
    """(current members, [(date, added, removed)] newest first)."""
    tables = pd.read_html(io.StringIO(get(WIKIPEDIA).text))
    clean = lambda s: str(s).strip().replace(".", "-") if pd.notna(s) else None
    current = {clean(s) for s in next(t for t in tables if "Symbol" in t.columns)["Symbol"]}
    raw = next(t for t in tables if any("Removed" in str(c) for c in t.columns))
    raw.columns = [" ".join(dict.fromkeys(map(str, np.atleast_1d(c)))) for c in raw.columns]
    column = lambda *words: next(c for c in raw.columns if all(w in c for w in words))
    dates = pd.to_datetime(raw[column("Date")], errors="coerce")
    changes = [
        (d, clean(a), clean(r))
        for d, a, r in zip(dates, raw[column("Added", "Ticker")], raw[column("Removed", "Ticker")])
        if pd.notna(d)
    ]
    return current, sorted(changes, key=lambda c: c[0], reverse=True)


def members_on(day, current, changes):
    """Undo every change made after `day`."""
    members = set(current)
    for when, added, removed in changes:
        if when <= day:
            break
        members.discard(added)
        if removed:
            members.add(removed)
    return members


def fetch_prices(tickers):
    import yfinance as yf

    data = yf.download(
        sorted(tickers), start="2003-06-01", auto_adjust=True, progress=False, threads=8
    )
    return data["Close"], data["High"], data["Low"]


def template_passes(close, high, low, spy):
    """Stocks that pass all 8 Trend Template price rules, strongest relative strength first."""
    c = close.iloc[-1]
    sma = {n: close.iloc[-n:].mean() for n in (50, 150, 200)}
    month_ago = close.iloc[-219:-19].mean()
    x = np.arange(20) - 9.5
    ratio = close.iloc[-20:].div(spy.iloc[-20:], axis=0)
    slope = ratio.mul(x, axis=0).sum(min_count=20) / (x**2).sum() / ratio.mean() * 100
    ok = (
        (c > sma[150]) & (sma[150] > sma[200]) & (sma[200] > month_ago) & (sma[50] > sma[150])
        & (c > sma[50]) & (c >= 1.3 * low.iloc[-YEAR:].min())
        & (c >= 0.75 * high.iloc[-YEAR:].max()) & (slope >= 0.15)
    )
    return list(slope[ok].sort_values(ascending=False).index[:TOP_N])


def choose(day, close, high, low, spy, members, held):
    """The stocks each strategy holds after ranking on `day`."""
    names = [t for t in sorted(members) if t in close.columns and pd.notna(close.at[day, t])]
    window = close.loc[:day, names].iloc[-YEAR - 1 :]
    table = rank_stocks(window)
    by_rank = list(table.index)
    raw = list(table["momentum_12m"].sort_values(ascending=False).index)
    calm = list(table["volatility"].sort_values().index)
    blend = table["volatility"].rank(pct=True, ascending=False) + table["score"].rank(pct=True)
    buffered = select(by_rank, held.get("mom_adj_buffer"), TOP_N, KEEP_RANK)
    trending = spy[:day].iloc[-1] >= spy[:day].iloc[-200:].mean()
    return {
        "mom": raw[:TOP_N],
        "mom_adj": by_rank[:TOP_N],
        "mom_adj_buffer": buffered,
        "mom_adj_trend": buffered if trending else [],
        "lowvol": calm[:TOP_N],
        "mom_lowvol": list(blend.sort_values(ascending=False).index[:TOP_N]),
        "equal": names,
        "template": template_passes(
            window, high.loc[:day, names].iloc[-YEAR:], low.loc[:day, names].iloc[-YEAR:], spy[:day]
        ),
    }, len(names) / len(members)


def simulate(prices, picks, cost):
    """Daily returns of equal-weight portfolios bought at the close of each trade day."""
    filled = prices.ffill()
    days = sorted(picks)
    pieces, weights, traded = [], pd.Series(dtype=float), []
    for start, end in zip(days, days[1:] + [prices.index[-1]]):
        names = picks[start]
        target = pd.Series(1 / len(names), index=names) if names else pd.Series(dtype=float)
        turnover = target.sub(weights, fill_value=0).abs().sum()
        traded.append(turnover / 2)
        path = filled.loc[start:end, names]
        growth = path / path.iloc[0] * target
        value = growth.sum(axis=1) + (1 - target.sum())
        # The cost is taken on the trade day, whose own return belongs to the old holdings.
        daily = value.pct_change(fill_method=None).iloc[1:]
        if len(daily):
            daily.iloc[0] = (1 + daily.iloc[0]) * (1 - turnover * cost) - 1
        pieces.append(daily)
        weights = growth.iloc[-1] / value.iloc[-1]
    return pd.concat(pieces), 12 * float(np.mean(traded[1:]))


def bootstrap(excess, block=21, rounds=2000):
    """90% interval for the yearly mean of daily excess returns."""
    rng = np.random.default_rng(0)
    x = excess.to_numpy()
    starts = rng.integers(0, len(x) - block, (rounds, len(x) // block))
    sums = np.concatenate([[0], np.cumsum(x)])
    means = (sums[starts + block] - sums[starts]).sum(axis=1) / (starts.shape[1] * block)
    return [float(v) * YEAR for v in np.percentile(means, [5, 95])]


def measure(returns, spy):
    spy = spy.reindex(returns.index)
    years = len(returns) / YEAR
    growth = (1 + returns).cumprod()
    excess = returns - spy
    yearly = lambda r: (1 + r).groupby(r.index.year).prod() - 1
    return {
        "cagr": float(growth.iloc[-1] ** (1 / years) - 1),
        "volatility": float(returns.std() * np.sqrt(YEAR)),
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(YEAR)),
        "max_drawdown": float((growth / growth.cummax().clip(lower=1) - 1).min()),
        "information_ratio": float(excess.mean() / excess.std() * np.sqrt(YEAR)) if excess.std() else 0.0,
        "years_ahead_of_spy": f"{int((yearly(returns) > yearly(spy)).sum())}/{returns.index.year.nunique()}",
        "excess_90": bootstrap(excess),
    }


def french_check():
    """Large-company winners against the market, monthly, value weighted."""

    def monthly(name):
        archive = zipfile.ZipFile(io.BytesIO(get(FRENCH.format(name)).content))
        text = archive.read(archive.namelist()[0]).decode("latin-1").splitlines()
        first = next(i for i, line in enumerate(text) if re.match(r"\s*\d{6}\s*,", line))
        header = [h.strip() for h in text[first - 1].split(",")][1:]
        rows = {}
        for line in text[first:]:
            if not re.match(r"\s*\d{6}\s*,", line):
                break  # the first table is value-weighted monthly returns
            cells = [c.strip() for c in line.split(",")]
            rows[pd.Period(cells[0], "M")] = [float(c) for c in cells[1:]]
        return pd.DataFrame(rows, index=header).T.replace([-99.99, -999], np.nan) / 100

    factors = monthly("F-F_Research_Data_Factors")
    winners = monthly("6_Portfolios_ME_Prior_12_2")
    name = [c for c in winners.columns if c.upper().startswith("BIG") and "HI" in c.upper()]
    both = pd.DataFrame({"winners": winners[name[0]], "market": factors["Mkt-RF"] + factors["RF"]}).dropna()
    out = {"columns": list(winners.columns)}
    for label, (start, end) in {
        "since_1927": ("1927-01", "2100-01"), "development": ("2005-01", "2015-12"), "held_out": ("2016-01", "2100-01"),
    }.items():
        part = both.loc[start:end]
        out[label] = {c: float((1 + part[c]).prod() ** (12 / len(part)) - 1) for c in part} | {
            "through": str(part.index[-1])
        }
    return out


def run(close, high, low, spy, current, changes):
    days = close.index
    ends = pd.Series(days, index=days).groupby([days.year, days.month]).last()
    ends = [d for d in ends if d >= pd.Timestamp("2004-12-01") and d < days[-1]]
    if ends[-1].month == days[-1].month and ends[-1].year == days[-1].year:
        ends = ends[:-1]
    picks = {name: {} for name in CANDIDATES + REFERENCES}
    held, coverage = {}, {}
    for end in ends:
        chosen, share = choose(end, close, high, low, spy, members_on(end, current, changes), held)
        trade = days[days.get_loc(end) + 1]
        coverage[end] = share
        for name, names in chosen.items():
            picks[name][trade] = names
        held = chosen
    coverage = pd.Series(coverage)
    spy_returns = spy.pct_change(fill_method=None)

    report = {"data_through": str(days[-1].date()), "coverage": {
        str(y): round(float(v), 3) for y, v in coverage.groupby(coverage.index.year).mean().items()}}
    for period, (start, stop) in {"development": DEVELOPMENT, "held_out": HELD_OUT}.items():
        report[period] = {"spy": measure(spy_returns.loc[start:stop], spy_returns)}
    series = {}
    for name, chosen in picks.items():
        for cost in COSTS:
            returns, turnover = simulate(close, chosen, cost)
            series[name, cost] = returns
            for period, (start, stop) in {"development": DEVELOPMENT, "held_out": HELD_OUT}.items():
                entry = report[period].setdefault(name, {"turnover": turnover})
                entry[f"cost_{cost:.4f}"] = measure(returns.loc[start:stop], spy_returns)

    base, high_cost = (f"cost_{c:.4f}" for c in COSTS)
    winner = max(CANDIDATES, key=lambda n: report["development"][n][base]["information_ratio"])
    test, market = report["held_out"][winner], report["held_out"]["spy"]
    missing = 1 - float(coverage[HELD_OUT[0]:].mean())
    penalised = test[base]["cagr"] - missing * SURVIVORSHIP_PENALTY
    report["selected"] = winner
    report["checks"] = {
        "beats_spy": test[base]["cagr"] > market["cagr"],
        "beats_spy_high_cost": test[high_cost]["cagr"] > market["cagr"],
        "sharpe": test[base]["sharpe"] >= market["sharpe"],
        "beats_equal_weight": test[base]["cagr"] > report["held_out"]["equal"][base]["cagr"],
        "beats_spy_after_survivorship_penalty": penalised > market["cagr"],
    }
    report["penalised_cagr"] = penalised
    report["passed"] = all(report["checks"].values())
    report["edge_established"] = test[base]["excess_90"][0] > 0
    returns = series[winner, COSTS[0]]
    yearly = pd.DataFrame({winner: returns, "SPY": spy_returns.reindex(returns.index)})
    report["yearly"] = {
        str(y): {k: round(float(v), 4) for k, v in row.items()}
        for y, row in ((1 + yearly).groupby(yearly.index.year).prod() - 1).iterrows()
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="data/ranking_backtest")
    out = Path(parser.parse_args().out)

    current, changes = fetch_membership()
    everyone = set(current) | {t for change in changes for t in change[1:] if t}
    print(f"{len(current)} members, {len(changes)} changes back to {changes[-1][0].date()}")
    close, high, low = fetch_prices(everyone | {"SPY"})
    spy = close["SPY"].dropna()
    close, high, low = (f.reindex(spy.index) for f in (close, high, low))
    report = run(close, high, low, spy, current, changes)
    try:
        report["french"] = french_check()
    except Exception as error:  # an extra check, so report the failure and carry on
        report["french"] = {"error": repr(error)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(report, indent=1, allow_nan=False) + "\n")
    print("RESULTS " + json.dumps(report))


if __name__ == "__main__":
    main()
