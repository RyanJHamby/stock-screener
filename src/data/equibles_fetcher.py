"""Equibles API fetcher for filing-based quarterly fundamentals.

Optional source for the buy-signal snapshots (--use-equibles). It reads revenue,
diluted EPS, net income, operating income, gross profit and inventory from the
company's 10-Q and 10-K figures, and lays them over the yfinance data.

Free tier: 100 requests/day, six requests per stock.
Setup guide: docs/SETUP_EQUIBLES.md
"""

import logging
import os
import re
from datetime import timedelta
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.equibles.com/v1"

# Quarters written to the snapshot: the latest, the four before it and the
# year-ago quarter are all it reads.
QUARTERS_SHOWN = 5

# yfinance dates a quarter at the month end (2026-09-30) and a filing at the
# company's own quarter end (2026-09-26). Less than this apart is one quarter.
SAME_QUARTER_TOLERANCE = timedelta(days=45)

_FISCAL_QUARTER = re.compile(r"FY(\d{4}) Q([1-4])")


class EquiblesDailyLimitError(Exception):
    """The API key has used its requests for the day."""


def _previous_quarter(fiscal_period: str, quarters: int = 1) -> str:
    """Return the fiscal period a number of quarters earlier."""
    year, quarter = map(int, _FISCAL_QUARTER.fullmatch(fiscal_period).groups())
    index = year * 4 + (quarter - 1) - quarters
    return f"FY{index // 4} Q{index % 4 + 1}"


def _change(current: float, previous: float) -> Optional[float]:
    """Percentage change, or None from a zero base."""
    return (current - previous) / abs(previous) * 100 if previous else None


def _latest_reported_quarter(quarterly_data: Dict[str, Any]) -> Optional[pd.Timestamp]:
    """Return the newest quarter yfinance has revenue for."""
    # Keys are Timestamps on a live fetch and strings from the Git storage cache.
    dates = [
        pd.Timestamp(date)
        for date, value in quarterly_data.get("quarterly_revenue", {}).items()
        if pd.notna(value)
    ]
    return max(dates, default=None)


class EquiblesFetcher:
    """Fetch quarterly fundamentals from the Equibles API."""

    def __init__(self, api_key: Optional[str] = None, timeout: float = 15.0):
        """Initialize the fetcher.

        Args:
            api_key: Equibles API key (or set the EQUIBLES_API_KEY env variable)
            timeout: Seconds to wait for each response
        """
        self.api_key = api_key or os.getenv("EQUIBLES_API_KEY")
        self.timeout = timeout
        self.requests_used = 0
        self.daily_limit_reached = False

    @property
    def available(self) -> bool:
        """Whether an API key is set."""
        return bool(self.api_key)

    def enhance(
        self, ticker: str, quarterly_data: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Lay filing figures over yfinance quarterly data.

        A line Equibles does not have keeps its yfinance value. The data comes
        back unchanged on an error, after the daily limit, or when yfinance
        already has a newer quarter than the latest filing.

        Args:
            ticker: Stock ticker
            quarterly_data: Data from fetch_quarterly_financials

        Returns:
            A new dict in the same format, or quarterly_data itself
        """
        if not self.available or self.daily_limit_reached:
            return quarterly_data

        try:
            figures = self._fetch_figures(ticker, quarterly_data or {})
        except EquiblesDailyLimitError:
            self.daily_limit_reached = True
            logger.warning(
                "Equibles daily limit reached. Using yfinance for the remaining stocks."
            )
            return quarterly_data
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            logger.warning(f"Equibles fetch failed for {ticker}: {e}. Using yfinance.")
            return quarterly_data

        if not figures:
            return quarterly_data
        return {**(quarterly_data or {}), **figures}

    def _fetch_figures(
        self, ticker: str, quarterly_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Return the snapshot fields Equibles has for the latest filed quarter."""
        revenue = self._fetch_quarters(ticker, "revenue")
        if not revenue:
            return {}

        latest_point = max(revenue.values(), key=lambda point: point["periodEnd"])
        latest = latest_point["fiscalPeriod"]
        period_end = pd.Timestamp(latest_point["periodEnd"])

        reported = _latest_reported_quarter(quarterly_data)
        if reported is not None and reported - period_end > SAME_QUARTER_TOLERANCE:
            logger.info(f"yfinance has a newer quarter for {ticker}. Using yfinance.")
            return {}

        previous = _previous_quarter(latest)
        latest_revenue = latest_point["value"]
        equibles_fields: List[str] = []
        figures: Dict[str, Any] = {
            "ticker": ticker,
            "data_source": "equibles",
            "filed_date": latest_point["filedDate"],
            "fiscal_period": latest,
        }

        for name, quarters in (
            ("revenue", revenue),
            ("eps", self._fetch_quarters(ticker, "eps-diluted")),
        ):
            growth = self._growth_fields(name, quarters, latest)
            if growth:
                figures.update(growth)
                equibles_fields.append(name)

        for concept, field, change_field in (
            ("net-income", "net_margin", "net_margin_change"),
            ("operating-income", "operating_margin", "operating_margin_change"),
            ("gross-profit", "gross_margin", "margin_change"),
        ):
            quarters = self._fetch_quarters(ticker, concept)
            margins = {
                period: quarters[period]["value"] / revenue[period]["value"] * 100
                for period in (latest, previous)
                if period in quarters and revenue.get(period, {}).get("value")
            }
            # Both or neither, so a margin is never paired with yfinance's change.
            if len(margins) == 2:
                figures[field] = margins[latest]
                figures[change_field] = margins[latest] - margins[previous]
                equibles_fields.append(field)

        # A balance has one entry per date, so match it on the quarter-end date.
        # The one at the fiscal year end is in the annual list.
        balances = self._fetch_line(ticker, "inventory")
        inventory = {
            point["periodEnd"]: point["value"]
            for point in balances["quarterly"] + balances["annual"]
        }
        latest_inventory = inventory.get(latest_point["periodEnd"])
        previous_inventory = inventory.get(revenue.get(previous, {}).get("periodEnd"))
        if latest_inventory is not None and previous_inventory:
            figures["inventory_qoq_change"] = round(
                _change(latest_inventory, previous_inventory), 2
            )
            figures["inventory_to_sales_ratio"] = (
                round(latest_inventory / latest_revenue, 3) if latest_revenue else 0
            )
            equibles_fields.append("inventory")

        if not equibles_fields:
            return {}
        figures["equibles_fields"] = equibles_fields
        return figures

    @staticmethod
    def _growth_fields(
        name: str, quarters: Dict[str, Dict[str, Any]], latest: str
    ) -> Dict[str, Any]:
        """Return the growth fields of a line, or nothing if a base is missing.

        Quarters are found by fiscal period. Counting back entries would compare
        the wrong ones, because a 10-K usually states EPS for the year only and
        leaves the fourth quarter out of the series.
        """
        periods = [_previous_quarter(latest, back) for back in range(QUARTERS_SHOWN)]
        previous, year_ago = periods[1], periods[4]
        if any(period not in quarters for period in (latest, previous, year_ago)):
            return {}

        value = quarters[latest]["value"]
        qoq = _change(value, quarters[previous]["value"])
        yoy = _change(value, quarters[year_ago]["value"])
        if qoq is None or yoy is None:
            return {}

        # Keep an empty slot for a missing quarter, so the trend shows N/A there.
        # The snapshot reads only the order of the dates.
        slots = {
            pd.Timestamp(quarters[latest]["periodEnd"])
            - pd.DateOffset(months=3 * back): quarters.get(period, {}).get(
                "value", float("nan")
            )
            for back, period in enumerate(periods)
        }
        return {
            f"quarterly_{name}": slots,
            f"{name}_qoq_change": qoq,
            f"{name}_yoy_change": yoy,
        }

    def _fetch_quarters(self, ticker: str, concept: str) -> Dict[str, Dict[str, Any]]:
        """Return the quarters of a line by fiscal period."""
        return {
            point["fiscalPeriod"]: point
            for point in self._fetch_line(ticker, concept)["quarterly"]
            if _FISCAL_QUARTER.fullmatch(point["fiscalPeriod"])
            # Not restated for a later split, so not comparable with the rest.
            and point.get("splitBasis") != "as-filed"
        }

    def _fetch_line(self, ticker: str, concept: str) -> Dict[str, List[Dict[str, Any]]]:
        """Request one line of the statements, empty if the company has none."""
        self.requests_used += 1
        response = requests.get(
            f"{BASE_URL}/stocks/{ticker}/financial-facts/{concept}",
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
        )
        if response.status_code == 429:
            raise EquiblesDailyLimitError
        if response.status_code == 404:
            return {"quarterly": [], "annual": []}
        response.raise_for_status()
        return response.json()
