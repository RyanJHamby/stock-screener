"""S&P 500 members today or on a past date, read from the Wikipedia page and its old versions."""

import io
import time
from typing import List, Optional, Set

import pandas as pd
import requests

PAGE = "List of S&P 500 companies"
SITE = "https://en.wikipedia.org/w/"
HEADERS = {"User-Agent": "Mozilla/5.0 (python-requests)"}


def page_tables(day: Optional[pd.Timestamp] = None) -> List[pd.DataFrame]:
    """The page's tables now, or as they stood at the end of `day`."""

    def get(path, params):
        for attempt in range(6):
            time.sleep(0.5)
            response = requests.get(SITE + path, params=params, headers=HEADERS, timeout=60)
            if response.status_code != 429:
                break
            wait = response.headers.get("Retry-After", "")
            time.sleep(min(int(wait), 120) if wait.isdigit() else 5 * 2**attempt)
        response.raise_for_status()
        return response

    query = {"title": PAGE}
    if day is not None:
        found = get(
            "api.php",
            {
                "action": "query",
                "prop": "revisions",
                "titles": PAGE,
                "rvlimit": 1,
                "rvdir": "older",
                "rvstart": f"{day:%Y-%m-%d}T23:59:59Z",
                "rvprop": "ids",
                "format": "json",
                "formatversion": 2,
            },
        ).json()
        query["oldid"] = found["query"]["pages"][0]["revisions"][0]["revid"]
    return pd.read_html(io.StringIO(get("index.php", query).text))


def tidy(ticker) -> Optional[str]:
    """Yahoo's spelling of a ticker, such as BRK-B, or None if it is blank."""
    return str(ticker).strip().replace(".", "-") if pd.notna(ticker) else None


def listed(tables: List[pd.DataFrame]) -> Set[str]:
    """Tickers in the page's table of members."""
    for table in tables:
        column = next((c for c in table if str(c) in ("Symbol", "Ticker symbol", "Ticker")), None)
        if column is not None and len(table) > 400:
            return {tidy(t) for t in table[column]}
    raise ValueError("no table of S&P 500 members on the page")


def company_ids(tables: List[pd.DataFrame]) -> dict:
    """{ticker: SEC company number} from the page's table of members."""
    for table in tables:
        names = {str(c): c for c in table.columns}
        symbol = next((names[n] for n in ("Symbol", "Ticker symbol", "Ticker") if n in names), None)
        if symbol is not None and "CIK" in names and len(table) > 400:
            numbers = pd.to_numeric(table[names["CIK"]], errors="coerce")
            return {tidy(t): int(n) for t, n in zip(table[symbol], numbers) if pd.notna(n)}
    return {}
