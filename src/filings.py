"""Profitability from annual reports, as it was known on a past date (SEC company facts)."""

import math
import os
import time
from typing import Dict, List, Optional

import pandas as pd
import requests

FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
CONTINUING = "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
PRETAX = (
    CONTINUING + "ExtraordinaryItemsNoncontrollingInterest",
    CONTINUING + "MinorityInterestAndIncomeLossFromEquityMethodInvestments",
)
EQUITY = (
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
)
SHARES = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
)
MAX_AGE = pd.Timedelta(days=550)  # a year, plus time to file


def fetch_facts(cik: int) -> Optional[Dict]:
    """Everything one company has reported, or None if the SEC has nothing for it."""
    contact = os.environ.get("SEC_CONTACT")
    if not contact:
        raise RuntimeError("The SEC needs a contact email. Set SEC_CONTACT to yours.")
    for wait in (1, 5, 20):
        response = requests.get(FACTS.format(cik), headers={"User-Agent": contact}, timeout=60)
        if response.status_code == 404:
            return None
        if response.status_code not in (429, 500, 502, 503):
            break
        time.sleep(wait)
    response.raise_for_status()
    return response.json()


def _annual(facts: Dict, tags, unit: str, known: pd.Timestamp) -> Dict[str, Dict]:
    """{year end: latest value filed before `known`}, using the first tag that has each year."""
    found = {}
    for tag in tags:
        rows = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get(unit, [])
        years = {}
        for row in sorted(rows, key=lambda r: r["filed"]):
            if not row["form"].startswith("10-K") or pd.Timestamp(row["filed"]) >= known:
                continue
            if "start" in row:
                days = (pd.Timestamp(row["end"]) - pd.Timestamp(row["start"])).days
                if not 340 <= days <= 380:
                    continue
            years[row["end"]] = row
        for end, row in years.items():
            found.setdefault(end, row)
    return found


def profitability(facts: Dict, known: pd.Timestamp) -> Optional[Dict]:
    """Pretax income over equity, and share count, from the latest annual report before `known`.

    None if a figure is missing or too old, or if equity isn't positive.
    """
    pretax = _annual(facts, PRETAX, "USD", known)
    equity = _annual(facts, EQUITY, "USD", known)
    shares = _annual(facts, SHARES, "shares", known)
    ends = sorted(set(pretax) & set(equity) & set(shares))
    if not ends or known - pd.Timestamp(ends[-1]) > MAX_AGE or equity[ends[-1]]["val"] <= 0:
        return None
    end = ends[-1]
    return {
        "year_end": end,
        "shares_filed": shares[end]["filed"],
        "shares": float(shares[end]["val"]),
        "profitability": pretax[end]["val"] / equity[end]["val"],
    }


def pick_profitable(
    companies: pd.DataFrame, prices: pd.Series, splits: pd.DataFrame, share: float = 0.3
) -> pd.Series:
    """Market-value weights for the most profitable `share` of companies.

    `companies` is indexed by ticker, with `cik` and the fields from `profitability`. `prices` must
    be adjusted for every split in `splits`, so share counts are too. Tickers of one company split
    its value between them.
    """
    table = companies.assign(price=prices.reindex(companies.index)).dropna()
    later: List[float] = []
    for ticker, filed in table["shares_filed"].items():
        moves = splits.loc[splits.index > pd.Timestamp(filed), ticker] if ticker in splits else []
        later.append(math.prod(m for m in moves if m > 0))
    count = table.groupby("cik")["cik"].transform("size")
    table["value"] = table["shares"] * later * table["price"] / count
    by_company = table.drop_duplicates("cik").set_index("cik")["profitability"]
    best = by_company.nlargest(round(share * len(by_company))).index
    chosen = table.loc[table["cik"].isin(best), "value"]
    return chosen / chosen.sum()
