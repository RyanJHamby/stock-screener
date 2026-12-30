"""Read holdings from a list of tickers or from a CSV, such as a broker's export."""

import csv
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from stock_signals.brief import ScanError, clean_tickers

COLUMNS = {
    "ticker": ("ticker", "symbol"),
    "value": ("value", "current value", "market value", "mkt val"),
    "shares": ("shares", "quantity", "qty"),
    "price": ("price", "last price", "current price"),
    "bought_on": ("bought_on", "bought on", "purchase date"),
}
CASH = "CASH"


def _name(header: str) -> str:
    """A column name without case or a bracketed explanation."""
    return (header or "").split("(")[0].strip().lower()


def _number(cell: Any) -> Optional[float]:
    text = str(cell or "").replace("$", "").replace(",", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def _date(cell: str) -> Optional[date]:
    for style in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cell.strip(), style).date()
        except ValueError:
            continue
    return None


def is_cash(symbol: str) -> bool:
    """Brokers write cash as "Cash & Cash Investments" or a fund such as SPAXX**."""
    return symbol.endswith("**") or symbol.strip().lower().startswith("cash")


def normalize(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One entry per ticker with its value in dollars, if known, and purchase date."""
    merged: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        symbol = str(entry.get("ticker") or "").strip()
        if not symbol:
            continue
        ticker = CASH if is_cash(symbol) else clean_tickers([symbol])[0]
        value = _number(entry.get("value"))
        if value is None:
            shares, price = _number(entry.get("shares")), _number(entry.get("price"))
            value = shares * price if None not in (shares, price) else None
        bought_on = _date(str(entry.get("bought_on") or ""))
        known = merged.setdefault(
            ticker, {"ticker": ticker, "value": 0.0, "bought_on": None}
        )
        # Lots of one stock add up. One lot without a value makes the total unknown.
        known["value"] = (
            None if None in (known["value"], value) else known["value"] + value
        )
        dates = [d for d in (known["bought_on"], bought_on) if d]
        known["bought_on"] = max(dates, default=None)
    return list(merged.values())


def read_holdings(value: Optional[str]) -> List[Dict[str, Any]]:
    """Holdings from a list such as AAPL,NKE or from a CSV file."""
    if not value:
        return []
    if not value.lower().endswith(".csv"):
        return normalize({"ticker": ticker} for ticker in value.split(","))
    try:
        with open(value, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
    except (OSError, UnicodeDecodeError) as e:
        raise ScanError(f"can't read {value}: {e}") from e
    # Some brokers put a title above the column names.
    for start, row in enumerate(rows):
        names = [_name(cell) for cell in row]
        if any(name in COLUMNS["ticker"] for name in names):
            break
    else:
        raise ScanError(f"{value} needs a ticker or symbol column")
    where = {
        field: next((names.index(a) for a in aliases if a in names), None)
        for field, aliases in COLUMNS.items()
    }
    entries = []
    for row in rows[start + 1 :]:
        entry = {
            field: row[column] if column is not None and column < len(row) else None
            for field, column in where.items()
        }
        symbol = (entry["ticker"] or "").strip()
        # Exports end with totals and disclaimers.
        if symbol.lower() == "total":
            continue
        if is_cash(symbol) or (len(symbol) <= 10 and " " not in symbol):
            entries.append(entry)
    return normalize(entries)
