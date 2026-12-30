"""Turn one scan file into a short daily check. Reads only, and places no orders."""

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

PUBLISHED = (
    "https://raw.githubusercontent.com/RyanJHamby/stock-screener/main/"
    "data/daily_scans/latest_scan.json"
)
SCAN_SCHEMA = 1
# Raise this when a field is renamed, removed or changes meaning. Adding is fine.
OUTPUT_VERSION = 1
# A Friday scan is still the newest one on a Tuesday after a Monday holiday.
STALE_AFTER_DAYS = 4

PHASES = {
    "1": ("base", "Moving sideways, with no signal"),
    "2": ("uptrend", "In an uptrend, but not a buy signal"),
    "3": ("topping", "The uptrend is weakening"),
    "4": ("downtrend", "In a downtrend"),
}
NEEDS_ATTENTION = {"sell_signal", "topping", "downtrend"}


class ScanError(ValueError):
    """The scan file can't be read. The message says what to do."""


def load_scan(source: Optional[str] = None) -> Dict:
    """Read a scan from a path or URL. The default is the newest published one."""
    source = source or os.getenv("STOCK_SIGNALS_SCAN") or PUBLISHED
    try:
        if source.startswith(("https://", "http://")):
            request = urllib.request.Request(
                source, headers={"User-Agent": "stock-signals"}
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                scan = json.load(response)
        else:
            scan = json.loads(Path(source).read_text(encoding="utf-8"))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise ScanError(f"can't read the scan at {source}: {e}") from e
        raise ScanError(
            f"no scan has been saved yet at {source}. Scans run on weekdays and "
            "are usually saved overnight, New York time. Try again then, or "
            "check the address if you set your own."
        ) from e
    except (OSError, ValueError) as e:
        raise ScanError(f"can't read the scan at {source}: {e}") from e
    version = scan.get("schema_version") if isinstance(scan, dict) else None
    if version != SCAN_SCHEMA:
        raise ScanError(
            f"{source} has schema version {version}, but this tool reads "
            f"{SCAN_SCHEMA}. Update stock-signals."
        )
    return scan


def clean_tickers(tickers: Iterable[str]) -> List[str]:
    """Upper case, without repeats, and with BRK.B written as BRK-B."""
    cleaned = (ticker.strip().upper().replace(".", "-") for ticker in tickers)
    return list(dict.fromkeys(ticker for ticker in cleaned if ticker))


def describe(ticker: str, scan: Dict) -> Dict:
    """Where one stock stands in a scan, and why."""
    for status, key in (("buy_signal", "buys"), ("sell_signal", "sells")):
        for signal in scan[key]:
            if signal["ticker"] == ticker:
                return {"ticker": ticker, "status": status, "why": signal["reasons"]}
    for phase, tickers in scan.get("phases", {}).items():
        if ticker in tickers:
            status, why = PHASES.get(phase, ("no_signal", "No signal"))
            if phase == "2":
                rejected = {r["ticker"]: r["reason"] for r in scan["rejected"]}
                why = rejected.get(ticker, why)
            return {"ticker": ticker, "status": status, "why": [why]}
    why = "Not in this scan: too cheap, too thinly traded, not listed or a failed download"
    return {"ticker": ticker, "status": "not_covered", "why": [why]}


def _check_holding(ticker: str, scan: Dict) -> Dict:
    holding = describe(ticker, scan)
    previous = scan.get("previous")
    is_new = None
    if previous:
        lists = {"buy_signal": "buys", "sell_signal": "sells"}
        now = lists.get(holding["status"])
        is_new = bool(now) and ticker not in previous[now]
    return {
        **holding,
        "needs_attention": holding["status"] in NEEDS_ATTENTION,
        "new_signal": is_new,
    }


def _changes(scan: Dict, limit: int) -> Optional[Dict]:
    """Signals that came and went since the previous scan."""
    previous = scan.get("previous")
    if not previous:
        return None
    buys = [buy["ticker"] for buy in scan["buys"]]
    sells = [sell["ticker"] for sell in scan["sells"]]
    new_buys = [t for t in buys if t not in set(previous["buys"])]
    new_sells = [t for t in sells if t not in set(previous["sells"])]
    ended = [t for t in previous["buys"] if t not in set(buys)]
    return {
        "since": previous["generated_at"],
        "new_buys_total": len(new_buys),
        "new_buys": new_buys[:limit],
        "new_sells_total": len(new_sells),
        "new_sells": new_sells[:limit],
        "ended_buys_total": len(ended),
        "ended_buys": [describe(ticker, scan) for ticker in ended[:limit]],
    }


def _warnings(scan: Dict, age_days: float) -> List[str]:
    warnings = []
    tested = scan.get("method", {}).get("tested")
    if not tested:
        warnings.append("This method has not been backtested.")
    elif not tested["passed"]:
        note = tested.get("note") or "It trailed SPY."
        warnings.append(f"This method has not beaten the market in tests. {note}")
    if age_days > STALE_AFTER_DAYS:
        warnings.append(f"This scan is {age_days:.0f} days old.")
    if not scan["market"]["buys_enabled"]:
        reasons = "; ".join(scan["market"]["reasons"])
        warnings.append(f"No buys are listed in this market: {reasons}")
    previous = scan.get("previous")
    if previous:
        same = (
            (previous.get("method") or {}).get("version")
            == scan.get("method", {}).get("version")
            and previous["settings"] == scan["settings"]["name"]
            and previous["universe"] > 0
            and 0.9 < scan["stats"]["universe"] / previous["universe"] < 1.1
        )
        if not same:
            warnings.append(
                "The previous scan used other rules or another stock list, so some "
                "changes come from that and not from the market."
            )
    return warnings


def daily_brief(
    scan: Dict,
    holdings: Iterable[str] = (),
    limit: int = 10,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Top signals, changes since the previous scan and a check of the holdings."""
    if limit < 1:
        raise ScanError("limit must be 1 or more")
    generated = datetime.fromisoformat(scan["generated_at"])
    age = (now or datetime.now(timezone.utc)) - generated
    age_days = age.total_seconds() / 86400
    fields = ("rank", "ticker", "price", "score", "stop_loss", "reasons")
    checked = [_check_holding(ticker, scan) for ticker in clean_tickers(holdings)]
    return {
        "output_version": OUTPUT_VERSION,
        "as_of": scan["generated_at"],
        "prices_through": scan.get("prices_through"),
        "stale": age_days > STALE_AFTER_DAYS,
        "method": scan.get("method"),
        "warnings": _warnings(scan, age_days),
        "market": {
            "regime": scan["market"]["regime"],
            "buys_enabled": scan["market"]["buys_enabled"],
        },
        "holdings": sorted(checked, key=lambda h: not h["needs_attention"]),
        "changes": _changes(scan, limit),
        "buys_total": len(scan["buys"]),
        "sells_total": len(scan["sells"]),
        "top_buys": [
            {field: buy.get(field) for field in fields} for buy in scan["buys"][:limit]
        ],
    }


def explain(scan: Dict, ticker: str) -> Dict[str, Any]:
    """Everything the scan knows about one stock."""
    cleaned = clean_tickers([ticker])
    if not cleaned:
        raise ScanError("give a ticker, such as AAPL")
    ticker = cleaned[0]
    entries = [s for s in scan["buys"] + scan["sells"] if s["ticker"] == ticker]
    return {
        "output_version": OUTPUT_VERSION,
        "as_of": scan["generated_at"],
        "prices_through": scan.get("prices_through"),
        **_check_holding(ticker, scan),
        "signal": entries[0] if entries else None,
    }
