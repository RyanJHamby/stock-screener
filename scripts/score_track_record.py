#!/usr/bin/env python3
"""Score the published buy picks against what the market did next.

Reads the dated reports in data/daily_scans/, takes the ranked buys in each one
(the top 50, which carry a stop loss), and measures them after 5, 20 and 60
trading days, and up to the latest close, against SPY.

Rules, the same for every pick:
- Entry is the open of the first session that starts at least 30 minutes after the
  report was generated, so nobody needs to have acted before it existed.
- "After N trading days" is the close of the Nth session, counting the entry session.
- Returns include dividends, for the pick and for SPY. No fees or slippage.
- A stop is hit when a session's low touches it. The exit is the stop, or the open
  if the stock gapped below it.
- If several reports lead to the same entry session, only the newest one counts.
- Picks that can't be scored are counted in the output, never dropped silently.

Usage: python scripts/score_track_record.py [--out data/track_record]
"""

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, time as clock, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
LATEST = "latest"
HORIZONS = (5, 20, 60, LATEST)
BENCHMARK = "SPY"
NEW_YORK = ZoneInfo("America/New_York")
MARKET_OPEN = clock(9, 30)
PUBLISH_DELAY = timedelta(minutes=30)
# A commit that changes one of these starts a new scoring version.
SCORING_FILES = (
    "src/screening/signal_engine.py",
    "src/screening/phase_indicators.py",
)
# Splits that Yahoo's prices leave out: ticker, first session Yahoo shows at the new price, ratio.
# Add one only with a source. Big moves without one are listed in the summary to check.
MISSING_SPLITS = (
    # https://www.prnewswire.com/news-releases/embraer-announces-change-in-ads-ratio-302924846.html
    # (planned for 2026-11-16; Yahoo's prices change a session later)
    ("EMBJ", "2026-11-17", 4),
)
BIG_MOVE = 0.5

GENERATED = re.compile(r"^Generated: (\S+ \S+)", re.M)
MINUTES = re.compile(r"^Processing Time: ([\d.]+) minutes", re.M)
BUY = re.compile(r"BUY #(\d+): (\S+) \| Score: ([\d.]+)/")
STOP = re.compile(r"^Stop Loss: \$([\d.]+)", re.M)
RISK = re.compile(r"\(Risk \$([\d.]+)")
ABOVE_50 = re.compile(r"([\d.]+)% above 50 SMA")
RS = re.compile(r"^\S+ RS: (-?[\d.]+)", re.M)
MARKET = re.compile(r"SPY Trend Classification:\s+Phase: (\d)")
SECTION_END = re.compile(r"^(ADDITIONAL BUYS|.*TOP SELL SIGNALS)", re.M)


@dataclass
class Report:
    name: str
    generated: datetime  # GitHub's runners write UTC
    started: datetime
    picks: list  # one dict per ranked buy, see parse_report


def parse_report(path):
    text = Path(path).read_text(encoding="utf-8")
    stamp = GENERATED.search(text)
    if not stamp:
        raise ValueError(f"{path}: no 'Generated:' line")
    generated = datetime.strptime(stamp[1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    minutes = MINUTES.search(text)
    started = generated - timedelta(minutes=float(minutes[1]) if minutes else 0)

    market = MARKET.search(text)
    end = SECTION_END.search(text)
    text = text[: end.start()] if end else text
    buys = list(BUY.finditer(text))
    picks = []
    for buy, following in zip(buys, buys[1:] + [None]):
        block = text[buy.end() : following.start() if following else None]
        stop, risk, above, rs = (x.search(block) for x in (STOP, RISK, ABOVE_50, RS))
        price = float(stop[1]) + float(risk[1]) if stop and risk else None
        picks.append(
            {
                "rank": int(buy[1]),
                "ticker": buy[2],
                "score": float(buy[3]),
                "stop": float(stop[1]) if stop else None,
                # The report prints no price, but risk is price minus stop.
                "price": price,
                "stop_distance_pct": float(risk[1]) / price * 100 if price else None,
                "above_50sma_pct": float(above[1]) if above else None,
                "rs": float(rs[1]) if rs else None,
                "vcp": "VCP: " in block,
                "missing_revenue": "avg nan%" in block,
                "spy_phase": int(market[1]) if market else None,
            }
        )
    return Report(Path(path).name, generated, started, picks)


def load_reports(folder):
    paths = sorted(Path(folder).glob("optimized_scan_*.txt"))
    return sorted((parse_report(p) for p in paths), key=lambda r: r.generated)


def scoring_versions(root=ROOT):
    """(time, commit) of each change to the scoring files on this branch, oldest first."""

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    if git("rev-parse", "--is-shallow-repository") == "true":
        raise RuntimeError("Scoring versions come from git history: run git fetch --unshallow")
    log = git("log", "--first-parent", "-m", "--format=%cI %h", "--abbrev=7", "--", *SCORING_FILES)
    rows = [line.split() for line in log.splitlines() if line]
    return sorted((datetime.fromisoformat(when), commit) for when, commit in rows)


def version_at(moment, versions):
    label = "unknown"
    for when, commit in versions:
        if when <= moment:
            label = f"{commit} ({when.astimezone(timezone.utc):%Y-%m-%d})"
    return label


def entry_session(generated, sessions):
    """First session opening at least PUBLISH_DELAY after the report, or None."""
    ready = (generated + PUBLISH_DELAY).astimezone(NEW_YORK)
    side = "left" if ready.time() <= MARKET_OPEN else "right"
    i = sessions.searchsorted(pd.Timestamp(ready.date()), side=side)
    return sessions[i] if i < len(sessions) else None


def reports_by_entry(reports, sessions):
    """Map each entry session to its newest report. Also return reports not yet tradable."""
    chosen, waiting = {}, []
    for report in reports:  # oldest first, so newer ones replace older ones
        session = entry_session(report.generated, sessions)
        if session is None:
            waiting.append(report)
        else:
            chosen[session] = report
    return chosen, waiting


def price_session(generated, sessions):
    """Session whose price the report saw: the latest one open by then."""
    local = generated.astimezone(NEW_YORK)
    side = "right" if local.time() >= MARKET_OPEN else "left"
    return sessions[max(sessions.searchsorted(pd.Timestamp(local.date()), side=side) - 1, 0)]


def total_return(bars, entry, exit_day, exit_price):
    """Return from the entry session's open to exit_price, dividends included."""
    dividends = bars["Adj Close"] / bars["Close"]
    paid = bars.at[entry, "Open"] * dividends[entry]
    return exit_price * dividends[exit_day] / paid - 1


def score_pick(pick, report, entry, sessions, prices):
    """One row per horizon, each with a status: scored, pending, no_prices or price_mismatch."""
    start = sessions.get_loc(entry)
    seen = price_session(report.generated, sessions)
    bars = prices.get(pick["ticker"])
    problem = None
    if bars is None or entry not in bars.index:
        problem = "no_prices"
    else:
        # Prices are adjusted for every later split; the printed stop is not.
        splits = bars["Stock Splits"]
        later = splits[(splits.index > seen) & (splits > 0)]
        ratio = later.prod() if len(later) else 1.0
        stop = pick["stop"] / ratio if pick["stop"] else None
        around = bars.loc[:seen].tail(2)
        if pick["price"] and len(around):
            price = pick["price"] / ratio
            if not around["Low"].min() * 0.7 <= price <= around["High"].max() * 1.3:
                problem = "price_mismatch"  # wrong company or bad data

    rows = []
    for days in HORIZONS:
        row = {"entry": entry, "days": days, "report": report.name, **pick}
        rows.append(row)
        last = len(sessions) - 1 if days == LATEST else start + days - 1
        if last >= len(sessions):
            row["status"] = "pending"
            continue
        if problem:
            row["status"] = problem
            continue
        due = sessions[last]
        held = bars.loc[entry:due]
        end = held.index[-1]
        spy = prices[BENCHMARK]
        hold = total_return(bars, entry, end, held.at[end, "Close"])
        hits = held.index[held["Low"] <= stop] if stop else []
        stopped = hold
        if len(hits):
            day = hits[0]
            stopped = total_return(bars, entry, day, min(held.at[day, "Open"], stop))
        row.update(
            status="scored",
            exit=end,
            ended_early=end < due,
            return_pct=hold * 100,
            spy_pct=total_return(spy, entry, due, spy.at[due, "Close"]) * 100,
            stop_hit=len(hits) > 0,
            return_with_stop_pct=stopped * 100,
        )
    return rows


def score_all(chosen, sessions, prices, versions):
    rows = []
    for entry, report in sorted(chosen.items()):
        version = version_at(report.started, versions)
        for pick in report.picks:
            for row in score_pick(pick, report, entry, sessions, prices):
                rows.append({"version": version, **row})
    frame = pd.DataFrame(rows)
    frame["repeat"] = mark_repeats(frame, sessions)
    return frame


def mark_repeats(frame, sessions):
    """True where the same ticker was already picked and its window is still open."""
    position = {day: i for i, day in enumerate(sessions)}
    open_until, repeats = {}, []
    for ticker, days, entry in zip(frame["ticker"], frame["days"], frame["entry"]):
        i = position[entry]
        repeat = i < open_until.get((ticker, days), -1)
        if not repeat:
            open_until[ticker, days] = float("inf") if days == LATEST else i + days
        repeats.append(repeat)
    return repeats


def summarize(frame):
    """Statistics for one group of rows that share a horizon."""
    scored = frame[frame["status"] == "scored"]
    counts = frame["status"].value_counts()
    out = {
        "scored": len(scored),
        "pending": int(counts.get("pending", 0)),
        "unscorable": int(counts.get("no_prices", 0) + counts.get("price_mismatch", 0)),
    }
    if len(scored):
        returns, spy = scored["return_pct"], scored["spy_pct"]
        out.update(
            average=returns.mean(),
            median=returns.median(),
            spy=spy.mean(),
            versus_spy=(returns - spy).mean(),
            beat_spy=(returns > spy).mean() * 100,
            losers=(returns < 0).mean() * 100,
            stops_hit=scored["stop_hit"].mean() * 100,
            with_stop=scored["return_with_stop_pct"].mean(),
            worst=returns.min(),
        )
    return out


def missing_sessions(chosen, sessions):
    return [day for day in sessions if day >= min(chosen) and day not in chosen]


KINDS = {
    "Score": "score",
    "Rank in report": "rank",
    "Price ($)": "price",
    "% above 50-day average": "above_50sma_pct",
    "Stop distance (%)": "stop_distance_pct",
    "Relative strength slope": "rs",
    "VCP pattern": "vcp",
    "Revenue quarter missing": "missing_revenue",
    "SPY phase": "spy_phase",
}
HEADER = (
    "| Scoring version | Days | Picks | Average | Median | SPY | vs SPY | Beat SPY | Losers "
    "| Stop hit | Average with stop | Worst | Too recent | No usable price |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
)


def table(frame):
    lines = [HEADER]
    for version, group in frame.groupby("version", sort=False):
        for days, rows in group.groupby("days", sort=False):
            s = summarize(rows)
            if s["scored"]:
                cells = [f"{s[k]:+.1f}%" for k in ("average", "median", "spy", "versus_spy")]
                cells += [f"{s[k]:.0f}%" for k in ("beat_spy", "losers", "stops_hit")]
                cells += [f"{s[k]:+.1f}%" for k in ("with_stop", "worst")]
            else:
                cells = ["-"] * 9
            cells = [version, days, s["scored"], *cells, s["pending"], s["unscorable"]]
            lines.append("| " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines)


def kinds(frame, days=20):
    """How each kind of pick did after `days` sessions. Numbers are split into quarters."""
    scored = frame[(frame["status"] == "scored") & (frame["days"] == days)]
    lines = [
        "| Kind | Range | Picks | Average | vs SPY | Beat SPY | Losers | Stop hit |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, column in KINDS.items():
        values = scored[column]
        if values.nunique() > 4:
            values = pd.qcut(values, 4, duplicates="drop", precision=1)
        for value, rows in scored.groupby(values, observed=True):
            if isinstance(value, pd.Interval):
                value = f"{value.left:g} to {value.right:g}"
            s = summarize(rows)
            cells = [name, value, s["scored"], *(f"{s[k]:+.1f}%" for k in ("average", "versus_spy"))]
            cells += [f"{s[k]:.0f}%" for k in ("beat_spy", "losers", "stops_hit")]
            lines.append("| " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines)


def render(frame, chosen, waiting, reports, sessions, moves=()):
    missing = missing_sessions(chosen, sessions)
    expected = len(chosen) + len(missing)
    ended = frame[frame["ended_early"] == True]["ticker"].nunique()  # noqa: E712 (has NaN)
    return f"""# Track record of published buy picks

Prices through {sessions[-1]:%Y-%m-%d}. The ranked buys (up to 50) of {len(chosen)} reports, bought at the
next open after each report. Unranked "additional buys" and sell signals are not scored.

## Every pick

{table(frame)}

## Repeats removed

The same stock is often picked day after day. Here it counts once until its window closes.

{table(frame[~frame["repeat"]])}

"latest" holds every pick to the last close, so its windows have different lengths.
"Average", "SPY" and "vs SPY" hold to the end of the window. "Average with stop" sells at the
stop when it is hit and stays in cash for the rest of the window.

## Kinds of picks, after 20 days

Every scoring version together, repeats included.

{kinds(frame)}

## Coverage

- {len(chosen)} of {expected} trading sessions had a new report. {len(missing)} had none: {", ".join(f"{d:%Y-%m-%d}" for d in missing) or "-"}.
- {len(reports) - len(chosen) - len(waiting)} reports were replaced by a newer one before the next open. {len(waiting)} are too new to trade.
- {ended} stocks stopped trading during a window and are scored at their last close.
- One-day moves over 50%, to check for splits missing from the price data: {", ".join(moves) or "none"}.

## Read this with care

- Windows overlap, so these are far fewer independent results than the pick counts suggest.
- Each scoring version is the commit that last changed the scoring. Older ones had bugs that
  were fixed later (see CHANGELOG.md), so versions are not comparable.
- No fees, slippage or taxes. Past results do not predict future ones.
"""


def add_missing_splits(prices, splits=MISSING_SPLITS):
    """Apply splits Yahoo lacks. Skips one that Yahoo has recorded since."""
    for ticker, day, ratio in splits:
        bars, day = prices.get(ticker), pd.Timestamp(day)
        if bars is None or day not in bars.index or bars.at[day, "Stock Splits"] > 0:
            continue
        bars = bars.copy()
        bars.loc[bars.index < day, ["Open", "High", "Low", "Close", "Adj Close"]] /= ratio
        bars.loc[day, "Stock Splits"] = float(ratio)
        prices[ticker] = bars


def big_moves(frame, prices):
    """One-session moves over 50% inside a scored window: real, or a missing split."""
    scored = frame[frame["status"] == "scored"]
    found = []
    for ticker, rows in scored.groupby("ticker"):
        change = prices[ticker]["Close"].pct_change().loc[rows["entry"].min() : rows["exit"].max()]
        found += [f"{ticker} {day:%Y-%m-%d} {move:+.0%}" for day, move in change.items() if abs(move) > BIG_MOVE]
    return found


def last_complete_day(now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(NEW_YORK)
    done = now.time() >= clock(17, 0)
    return pd.Timestamp(now.date() if done else now.date() - timedelta(days=1))


def fetch_prices(tickers, start, end):
    """Daily bars per ticker from Yahoo. Tickers without data are left out."""
    import yfinance as yf

    prices, todo = {}, sorted(set(tickers))
    for attempt, size in enumerate((100, 25, 5)):
        for i in range(0, len(todo), size):
            data = yf.download(
                todo[i : i + size],
                start=f"{start:%Y-%m-%d}",
                end=f"{end + timedelta(days=1):%Y-%m-%d}",
                auto_adjust=False,  # keeps real lows for stop checks, plus Adj Close
                actions=True,
                group_by="ticker",
                threads=4,
                progress=False,
            )
            if data is None or data.empty:
                continue
            for ticker in data.columns.get_level_values(0).unique():
                bars = data[ticker].dropna(subset=["Open", "Low", "Close", "Adj Close"])
                if len(bars):
                    bars.index = pd.DatetimeIndex(bars.index).tz_localize(None).normalize()
                    prices[ticker] = bars.loc[:end]
            time.sleep(1)
        todo = [t for t in todo if t not in prices]
        if not todo:
            break
        print(f"Attempt {attempt + 1}: no prices for {len(todo)} tickers", file=sys.stderr)
        time.sleep(10)
    return prices


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--scans", type=Path, default=ROOT / "data/daily_scans")
    parser.add_argument("--out", type=Path, default=ROOT / "data/track_record")
    args = parser.parse_args()

    reports = load_reports(args.scans)
    if not reports:
        sys.exit(f"No dated reports in {args.scans}")
    versions = scoring_versions()
    start = reports[0].generated.date() - timedelta(days=10)
    tickers = {p["ticker"] for r in reports for p in r.picks} | {BENCHMARK}
    prices = fetch_prices(tickers, start, last_complete_day())
    if BENCHMARK not in prices:
        sys.exit("No SPY prices, so nothing can be compared")
    # Yahoo refusing most requests must not look like a result.
    if len(prices) < 0.9 * len(tickers):
        sys.exit(f"Prices for only {len(prices)} of {len(tickers)} tickers; try again later")

    add_missing_splits(prices)
    sessions = prices[BENCHMARK].index
    chosen, waiting = reports_by_entry(reports, sessions)
    if not chosen:
        sys.exit("No report is old enough to score")
    frame = score_all(chosen, sessions, prices, versions)
    args.out.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.out / "picks.csv", index=False, float_format="%.4f")
    text = render(frame, chosen, waiting, reports, sessions, big_moves(frame, prices))
    (args.out / "summary.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
