#!/usr/bin/env python3
"""Keep a live record of the most profitable S&P 500 companies against SPY.

The method is the third question in docs/RANKING_BACKTEST.md. Each basket is written to
docs/live_basket/ and committed before the first day it counts from, so it can't be changed in
hindsight. This is a record, not a recommendation.

Usage:
    SEC_CONTACT=you@example.com python scripts/track_basket.py --pick   # fix a new basket
    python scripts/track_basket.py                                      # score them so far
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.backtest_profitability import slow_fetch  # noqa: E402
from scripts.backtest_ranking import COSTS, YEAR, download, simulate  # noqa: E402
from src.filings import pick_profitable, profitability  # noqa: E402
from src.index_members import company_ids, listed, page_tables  # noqa: E402

FOLDER = ROOT / "docs" / "live_basket"
MIN_COVERAGE = 0.8


def basket_due(baskets, today):
    """Whether July has begun without a basket fixed since the end of June."""
    fixed = [b["created"] for b in baskets]
    return not fixed or (today.month >= 7 and max(fixed) < f"{today.year}-07-01")


def pick(now):
    """A new basket from the filings and prices known at `now`."""
    tables = page_tables()
    members, ids = listed(tables), company_ids(tables)
    today = now.tz_localize(None).normalize()
    with ThreadPoolExecutor(4) as pool:
        facts = dict(pool.map(slow_fetch, sorted({ids[t] for t in members if t in ids})))
    known = {t: profitability(facts[ids[t]], today) for t in members if facts.get(ids.get(t))}
    options = {"start": today - pd.DateOffset(years=3), "auto_adjust": False, "actions": True}
    data = download(members | {"SPY"}, **options)
    closes = data["Close"][data["Close"]["SPY"].notna()]
    table = pd.DataFrame.from_dict(
        {t: r | {"cik": ids[t]} for t, r in known.items() if r and t in closes}, orient="index"
    )
    prices = closes.iloc[-1]
    coverage = prices.reindex(table.index).notna().sum() / len(members)
    if coverage < MIN_COVERAGE:
        raise RuntimeError(f"only {coverage:.0%} of members have prices and filings")
    weights = pick_profitable(table, prices, data["Stock Splits"].fillna(0))
    return {
        "schema_version": 1,
        "id": "profitable-basket",
        "status": "experiment",
        "created": str(today.date()),
        "prices_through": str(closes.index[-1].date()),
        "coverage": round(float(coverage), 3),
        "weights": {t: round(float(w), 6) for t, w in weights.sort_values(ascending=False).items()},
    }


def score(baskets, prices):
    """The record so far. Each basket is bought at the close of the first session after it was made.

    Returns None until there is a day of returns. Raises an error if a stock has no prices,
    because leaving it out would change the return.
    """
    needed = {t for b in baskets for t in b["weights"]} | {"SPY"}
    missing = sorted(t for t in needed if t not in prices or prices[t].isna().all())
    if missing:
        raise ValueError(f"no prices for {', '.join(missing)}")
    days = prices["SPY"].dropna().index
    prices = prices.reindex(days)
    picks = {}
    for basket in baskets:
        later = days[days > pd.Timestamp(basket["created"])]
        if len(later):
            weights = pd.Series(basket["weights"], dtype=float)
            picks[later[0]] = weights / weights.sum()
    if not picks or min(picks) == days[-1]:
        return None
    returns, _ = simulate(prices, picks, COSTS[0])
    spy = prices["SPY"].pct_change(fill_method=None).reindex(returns.index)
    table = pd.DataFrame({"Basket": (1 + returns).cumprod(), "SPY": (1 + spy).cumprod()})
    return {
        "from": str(min(picks).date()),
        "through": str(days[-1].date()),
        "sessions": len(returns),
        "total_return": {k: float(v) for k, v in (table.iloc[-1] - 1).items()},
        "worst_drop": {
            k: float((v / v.cummax().clip(lower=1) - 1).min()) for k, v in table.items()
        },
    }


def summary(record, baskets):
    """Markdown for the workflow's summary page."""
    lines = ["# Live record: the most profitable S&P 500 companies", ""]
    newest = baskets[-1]
    if record is None:
        lines.append(
            f"No returns yet. The basket made on {newest['created']} is bought at the next close."
        )
    else:
        lines += [
            f"{record['from']} to {record['through']}, {record['sessions']} trading days, after 0.10% costs.",
            "",
            "| | Basket | SPY |",
            "|---|---|---|",
        ]
        for name, key in (("Total return", "total_return"), ("Worst drop", "worst_drop")):
            lines.append(f"| {name} | {record[key]['Basket']:.1%} | {record[key]['SPY']:.1%} |")
        if record["sessions"] < YEAR:
            lines += [
                "",
                "Less than a year of data, so this doesn't show whether the method works.",
            ]
    top = ", ".join(f"{t} {w:.0%}" for t, w in list(newest["weights"].items())[:5])
    lines += ["", f"{len(newest['weights'])} stocks. Largest at the start: {top}.", ""]
    lines.append("A record, not a recommendation. See docs/RANKING_BACKTEST.md.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--pick", action="store_true", help="fix a new basket if one is due")
    args = parser.parse_args()
    baskets = [json.loads(p.read_text()) for p in sorted(FOLDER.glob("*.json"))]
    now = pd.Timestamp.now(tz="America/New_York")
    if args.pick:
        if not basket_due(baskets, now):
            print("No new basket is due.")
            return
        basket = pick(now)
        FOLDER.mkdir(parents=True, exist_ok=True)
        text = json.dumps(basket, indent=1)
        (FOLDER / f"{basket['created']}.json").write_text(text + "\n")
        print("BASKET " + json.dumps(basket))
        return
    if not baskets:
        parser.error("there is no basket to score yet")
    tickers = {t for b in baskets for t in b["weights"]} | {"SPY"}
    start = pd.Timestamp(baskets[0]["created"]) - pd.Timedelta(days=7)
    print(summary(score(baskets, download(tickers, start=start)["Close"]), baskets))


if __name__ == "__main__":
    main()
