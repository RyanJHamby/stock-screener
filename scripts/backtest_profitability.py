#!/usr/bin/env python3
"""Backtest holding the most profitable S&P 500 companies, by market value, against SPY.

The rules are the third question in docs/RANKING_BACKTEST.md.

Usage: SEC_CONTACT=you@example.com python scripts/backtest_profitability.py
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.backtest_ranking import (  # noqa: E402
    COSTS,
    HELD_OUT,
    SURVIVORSHIP_PENALTY,
    download,
    measure,
    simulate,
)
from src.filings import fetch_facts, pick_profitable, profitability  # noqa: E402
from src.index_members import company_ids, listed, page_tables  # noqa: E402

FIRST = pd.Timestamp("2011-06-01")
PERIODS = {"since_2011": ("2011-07-01", "2100-01-01"), "2016_on": HELD_OUT}
WORKERS = 4


def fetch_prices(tickers):
    """(closes adjusted for splits only, closes adjusted for dividends too, splits)."""
    data = download(tickers, start="2011-01-01", auto_adjust=False, actions=True)
    return data["Close"], data["Adj Close"], data["Stock Splits"].fillna(0)


def june_ends(days):
    last = pd.Series(days, index=days).groupby([days.year, days.month]).last()
    return [d for d in last.iloc[:-1] if d.month == 6 and d >= FIRST]


def slow_fetch(cik):
    """One worker's request, spaced so that all of them stay under the SEC's 10 a second."""
    time.sleep(WORKERS / 8)
    return cik, fetch_facts(cik)


def run(closes, adjusted, splits, members, ids, known):
    """`known` holds {(company, date): profitability}, so the filings can be dropped once read."""
    days = closes.index
    picks, equal, coverage, top = {}, {}, {}, {}
    for end, names in sorted(members.items()):
        rows = {t: known.get((ids.get(t), end)) for t in names if t in closes}
        table = pd.DataFrame.from_dict(
            {t: r | {"cik": ids[t]} for t, r in rows.items() if r}, orient="index"
        )
        prices = closes.loc[end]
        trade = days[days.get_loc(end) + 1]
        weights = pick_profitable(table, prices, splits)
        picks[trade] = weights
        equal[trade] = [t for t in sorted(names) if t in closes and pd.notna(prices[t])]
        usable = sum(pd.notna(prices.get(t)) for t in rows if rows[t])
        coverage[str(end.date())] = round(usable / len(names), 3)
        largest = weights.nlargest(5)
        top[str(end.date())] = {t: round(float(w), 3) for t, w in largest.items()}
    spy = adjusted["SPY"].pct_change(fill_method=None)
    report = {"data_through": str(days[-1].date()), "coverage": coverage, "largest": top}
    for period, (start, stop) in PERIODS.items():
        report[period] = {"spy": measure(spy.loc[min(picks) :].iloc[1:].loc[start:stop], spy)}
    for name, chosen in {"profitable": picks, "equal": equal}.items():
        for cost in COSTS:
            returns, turnover = simulate(adjusted, chosen, cost)
            for period, (start, stop) in PERIODS.items():
                entry = report[period].setdefault(name, {"turnover": turnover})
                entry[f"cost_{cost:.4f}"] = measure(returns.loc[start:stop], spy)
            if name == "profitable" and cost == COSTS[0]:
                both = pd.DataFrame({"profitable": returns, "SPY": spy.reindex(returns.index)})
    yearly = (1 + both).groupby(both.index.year).prod() - 1
    report["yearly"] = {str(y): row.round(4).to_dict() for y, row in yearly.iterrows()}

    base, high_cost = (f"cost_{c:.4f}" for c in COSTS)
    test, market = report["2016_on"]["profitable"], report["2016_on"]["spy"]["cagr"]
    recent = [v for day, v in coverage.items() if day >= "2015-06"]
    penalised = test[base]["cagr"] - (1 - sum(recent) / len(recent)) * SURVIVORSHIP_PENALTY
    report["checks"] = {
        "beats_spy": test[base]["cagr"] > market,
        "beats_spy_high_cost": test[high_cost]["cagr"] > market,
        "sharpe": test[base]["sharpe"] >= report["2016_on"]["spy"]["sharpe"],
        "beats_equal_weight": test[base]["cagr"] > report["2016_on"]["equal"][base]["cagr"],
        "beats_spy_after_survivorship_penalty": penalised > market,
    }
    report["penalised_cagr"] = penalised
    report["passed"] = all(report["checks"].values())
    report["edge_established"] = test[base]["excess_90"][0] > 0
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="data/ranking_backtest")
    out = Path(parser.parse_args().out)

    calendar = fetch_prices(["SPY", "AAPL"])[0]["SPY"].dropna().index
    members, ids = {}, {}
    for end in june_ends(calendar):
        tables = page_tables(end)
        members[end] = listed(tables)
        ids |= company_ids(tables)
        print(
            f"{end.date()}: {len(members[end])} members, {len(members[end] - set(ids))} without an id"
        )
    everyone = set().union(*members.values())
    known = {}
    wanted = sorted({ids[t] for t in everyone if t in ids})
    with ThreadPoolExecutor(WORKERS) as pool:
        for cik, facts in pool.map(slow_fetch, wanted):
            for end in members:
                known[cik, end] = profitability(facts, end) if facts else None
    closes, adjusted, splits = fetch_prices(everyone | {"SPY"})
    sessions = adjusted["SPY"].dropna().index
    report = run(*(f.reindex(sessions) for f in (closes, adjusted, splits)), members, ids, known)
    out.mkdir(parents=True, exist_ok=True)
    (out / "profitability.json").write_text(json.dumps(report, indent=1, allow_nan=False) + "\n")
    print("RESULTS " + json.dumps(report))


if __name__ == "__main__":
    main()
