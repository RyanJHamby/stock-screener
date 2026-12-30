"""Show post counts and sentiment next to the buy signals of a finished scan.

An optional add-on that is run by hand: the scan, the scores and the report do
not use it. The data comes from AssetFeed and needs ASSETFEED_API_KEY (set it
in the environment or in .env).

    python scripts/show_chatter.py                  # top 10 buys of the latest report
    python scripts/show_chatter.py --top 25
    python scripts/show_chatter.py AAPL MSFT        # only these tickers

Each ticker takes two requests (post counts and sentiment). Answers are kept in
data/cache/ until the next UTC day, so running it again sends nothing.
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORT = ROOT / "data" / "daily_scans" / "latest_optimized_scan.txt"
CACHE_FILE = ROOT / "data" / "cache" / "chatter_cache.json"
API_URL = "https://api.assetfeed.com/api/v2/get_chart_data"
BUY_LINE = re.compile(r"BUY #\d+:\s*([A-Z0-9.\-]+)\s*\|\s*Score:\s*([\d.]+)/")
TIMEOUT_SECONDS = 15


class Refused(Exception):
    """The API cannot be used right now, so no further requests are made."""


def refusal_message(response: requests.Response) -> str:
    """Explain a refused request in terms of what to do about it."""
    try:
        error = response.json()["error"]
        code = error["code"]
    except (ValueError, KeyError, TypeError):
        error, code = {}, None

    status = response.status_code
    if status == 401 or code == "too_many_invalid_keys":
        return "AssetFeed rejected the key. Check ASSETFEED_API_KEY."
    if code == "tier_restricted":
        return "This key does not allow that many days. Use a smaller --days."
    if status == 403:
        return "AssetFeed refused this account. Check it on assetfeed.com."
    if code == "rate_limited":
        wait = response.headers.get("Retry-After", "")
        later = f"in {-(-int(wait) // 60)} min" if wait.isdigit() else "later"
        return f"The hourly request limit is reached. Try again {later}."
    if status == 429:
        until = error.get("resets_at")
        return "This key has no requests left" + (f" until {until}." if until else ".")
    return f"AssetFeed did not answer (status {status}). Try again later."


class Client:
    def __init__(self, api_key: str, days: int):
        self.api_key = api_key
        self.days = days
        self.sent = 0

    def series(self, ticker: str, kind: str) -> dict[str, Optional[float]]:
        """Return {ISO date: value or None}, empty when there is no data."""
        self.sent += 1
        try:
            response = requests.get(
                API_URL,
                params={
                    "class": "stock",
                    "identifier": ticker,
                    "kind": kind,
                    "days": self.days,
                },
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=TIMEOUT_SECONDS,
            )
        except requests.RequestException as error:
            raise Refused(
                f"AssetFeed did not answer ({type(error).__name__}). Try again later."
            ) from None

        if response.status_code == 422:  # no data for this ticker
            return {}
        if response.status_code != 200:
            raise Refused(refusal_message(response))

        try:
            return {
                date.fromisoformat(row["date"]).isoformat(): (
                    None if row["value"] is None else float(row["value"])
                )
                for row in response.json()["data"]["series"]
            }
        except (ValueError, KeyError, TypeError):
            return {}

    def figures(self, ticker: str, today: str) -> Optional[dict]:
        """Latest finished day, its post count, the window total and sentiment."""
        counts = {
            day: value
            for day, value in self.series(ticker, "mentions").items()
            if day < today and value is not None  # today's count is still growing
        }
        if not counts:
            return None
        day = max(counts)
        return {
            "day": day,
            "posts": counts[day],
            "total": sum(counts.values()),
            # None means too few posts to tell; it is shown as n/a, never zero.
            "sentiment": self.series(ticker, "index").get(day),
        }


def load_cache(today: str) -> dict:
    try:
        cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return cache["items"] if cache["date"] == today else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def save_cache(today: str, items: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps({"date": today, "items": items}), encoding="utf-8")


def report_buys(path: Path, top: int) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return BUY_LINE.findall(text)[:top]


def format_row(ticker: str, score: str, figures: Optional[dict]) -> str:
    start = f"{ticker:<8}{score:>6}  "
    if figures is None:
        return start + "no data"
    day = date.fromisoformat(figures["day"])
    sentiment = figures["sentiment"]
    shown = "n/a" if sentiment is None else f"{sentiment:.0f}/100"
    return (
        f"{start}{day:%a} {day.isoformat()}  {figures['posts']:>8,.0f}"
        f"  {figures['total']:>10,.0f}  {shown:>9}"
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tickers", nargs="*", help="look up these instead")
    parser.add_argument("--top", type=int, default=10, help="buys to look up")
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        choices=[3, 7, 14, 30, 90, 180, 365],
        help="window for the total; longer windows depend on the key",
    )
    parser.add_argument("--report", type=Path, help="a saved scan report")
    args = parser.parse_args(argv)

    load_dotenv()
    api_key = os.getenv("ASSETFEED_API_KEY", "").strip()
    if not api_key:
        print("Set ASSETFEED_API_KEY first (see .env.example).", file=sys.stderr)
        return 1

    if args.tickers:
        wanted = [(ticker.upper(), "-") for ticker in args.tickers]
    else:
        path = args.report or DEFAULT_REPORT
        try:
            wanted = report_buys(path, max(0, args.top))
        except OSError:
            print(f"Cannot read the report {path}.", file=sys.stderr)
            return 1
        if not wanted:
            print(f"No buy signals to look up in the report {path}.")
            return 0

    today = datetime.now(timezone.utc).date().isoformat()
    cache = load_cache(today)
    client = Client(api_key, args.days)
    problem = None

    print(
        "Posts and sentiment from AssetFeed (0 = very bearish, 100 = very bullish), "
        "not part of the score."
    )
    print(
        f"{'Ticker':<8}{'Score':>6}  {'Latest day':<14}  {'Posts':>8}"
        f"  {f'{args.days}d window':>10}  {'Sentiment':>9}"
    )
    for ticker, score in wanted:
        key = f"{ticker}:{args.days}"
        if key not in cache:
            try:
                cache[key] = client.figures(ticker, today)
            except Refused as error:
                problem = str(error)
                break
            save_cache(today, cache)
        print(format_row(ticker, score, cache[key]))
    print(f"Requests sent: {client.sent}")

    if problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
