"""Financial Modeling Prep (FMP) API fetcher for detailed quarterly fundamentals.

FMP provides comprehensive financial data including:
- Quarterly income statements (net margins, operating margins)
- Balance sheets (inventory details)
- Cash flow statements
- Ratios and metrics

Uses FMP's current API (/stable). The free plan has 250 requests a day, two per
stock here, and covers 87 symbols. Setup guide: docs/SETUP_FMP.md
"""

import logging
import os
import pickle
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests
from dotenv import load_dotenv

from src.data.quarters import summarize_quarters

# Load environment variables
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# The free plan returns at most 5 periods, just enough for a year-ago quarter.
QUARTERS = 5


class FMPKeyError(Exception):
    """FMP refused the key or its request limit, so more requests won't help."""


def _ratios(row: Dict) -> Dict:
    """Margins of one income statement, as shares of revenue."""
    revenue = row.get('revenue')
    if not revenue:
        return {}
    pairs = {
        'grossProfitRatio': 'grossProfit',
        'operatingIncomeRatio': 'operatingIncome',
        'netIncomeRatio': 'netIncome',
    }
    return {k: row[v] / revenue for k, v in pairs.items() if row.get(v) is not None}


def summarize_fmp(data: Dict) -> Dict:
    """Turn FMP's statements into the dict that the scan scores."""
    inventory = {row['date']: row.get('inventory') for row in data['balance_sheet']}
    rows = [
        {
            'revenue': row.get('revenue'),
            'eps': row.get('eps'),
            'gross_profit': row.get('grossProfit'),
            # FMP writes 0 when a company reports no inventory.
            'inventory': inventory.get(row['date']) or None,
        }
        for row in data['income_statement']
    ]
    dates = pd.to_datetime([row['date'] for row in data['income_statement']])
    result = summarize_quarters(data['ticker'], pd.DataFrame(rows, dates, dtype=float), 'fmp')
    for name in ('net', 'operating'):
        ratios = [row.get(f'{name}IncomeRatio') for row in data['income_statement'][:2]]
        if ratios and ratios[0] is not None:
            result[f'{name}_margin'] = round(ratios[0] * 100, 2)
            if len(ratios) > 1 and ratios[1] is not None:
                result[f'{name}_margin_change'] = round((ratios[0] - ratios[1]) * 100, 2)
    return result


class FMPFetcher:
    """Fetch detailed quarterly fundamentals from Financial Modeling Prep."""

    def __init__(self, api_key: Optional[str] = None, cache_dir: str = "./data/cache"):
        """Initialize FMP fetcher.

        Args:
            api_key: FMP API key (or set FMP_API_KEY env variable)
            cache_dir: Directory for caching responses
        """
        self.api_key = api_key or os.getenv('FMP_API_KEY')

        if not self.api_key:
            logger.warning(
                "No FMP API key found! Set FMP_API_KEY environment variable or pass api_key parameter.\n"
                "Get free key at: https://site.financialmodelingprep.com/developer/docs"
            )

        self.base_url = "https://financialmodelingprep.com/stable"
        self.cache_dir = Path(cache_dir) / "fmp"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        self.requests_used = 0
        self.stopped = False  # set once FMP refuses the key or its limit

        # Bandwidth tracking (30-day limit: 20 GB)
        self.bandwidth_used = 0
        self.bandwidth_limit = 20 * 1024 * 1024 * 1024  # 20 GB in bytes

        logger.info("FMPFetcher initialized")

    def _get_cache_path(self, ticker: str, endpoint: str) -> Path:
        """Get cache file path."""
        return self.cache_dir / f"{ticker}_{endpoint}.pkl"

    def _is_cache_valid(self, cache_path: Path, hours: int = 24) -> bool:
        """Check if cache is valid.

        Uses longer cache (7 days) for non-earnings periods,
        shorter cache (6 hours) during earnings season.
        """
        if not cache_path.exists():
            return False

        file_time = datetime.fromtimestamp(cache_path.stat().st_mtime)

        # Adjust cache duration based on earnings season proximity
        if self._is_earnings_season():
            # During earnings season (Jan 15-Feb 15, Apr 15-May 15, Jul 15-Aug 15, Oct 15-Nov 15)
            # Use shorter cache to catch new earnings
            cache_hours = 6
        else:
            # Outside earnings season, use longer cache to save bandwidth
            cache_hours = 168  # 7 days

        return datetime.now() - file_time < timedelta(hours=cache_hours)

    def _is_earnings_season(self) -> bool:
        """Check if currently in earnings season.

        Earnings seasons (roughly):
        - Q4: Jan 15 - Feb 15
        - Q1: Apr 15 - May 15
        - Q2: Jul 15 - Aug 15
        - Q3: Oct 15 - Nov 15
        """
        now = datetime.now()
        month = now.month
        day = now.day

        earnings_windows = [
            (1, 15, 2, 15),  # Q4 earnings: Jan 15 - Feb 15
            (4, 15, 5, 15),  # Q1 earnings: Apr 15 - May 15
            (7, 15, 8, 15),  # Q2 earnings: Jul 15 - Aug 15
            (10, 15, 11, 15) # Q3 earnings: Oct 15 - Nov 15
        ]

        for start_month, start_day, end_month, end_day in earnings_windows:
            if start_month == end_month:
                if month == start_month and start_day <= day <= end_day:
                    return True
            else:
                if (month == start_month and day >= start_day) or \
                   (month == end_month and day <= end_day):
                    return True

        return False

    def _request(self, endpoint: str, params: Dict) -> List[Dict]:
        """Ask FMP for one statement, newest period first. Raises if refused.

        A stock that FMP doesn't know, or that the plan leaves out, is empty.
        """
        if not self.api_key:
            raise FMPKeyError("no FMP_API_KEY")
        if self.stopped:
            raise FMPKeyError("FMP refused an earlier request")

        time.sleep(0.1)  # 10 requests/second max
        self.requests_used += 1
        # The key goes in a header, so that errors and logs never show it.
        response = requests.get(
            f"{self.base_url}/{endpoint}",
            params=params,
            headers={"apikey": self.api_key},
            timeout=10,
        )
        self.bandwidth_used += len(response.content)
        if response.status_code in (401, 403, 429):
            self.stopped = True
            raise FMPKeyError(f"FMP refused the key or its limit (HTTP {response.status_code})")
        if response.status_code == 402:
            logger.info(f"FMP plan does not include {endpoint} for {params['symbol']}")
            return []
        response.raise_for_status()
        rows = response.json()
        if isinstance(rows, dict):
            raise ValueError(rows.get("Error Message") or "unexpected FMP response")
        return rows

    def _statement(
        self, name: str, endpoint: str, ticker: str, quarterly: bool, limit: int
    ) -> List[Dict]:
        """One statement from the cache or from FMP. Raises if FMP refuses."""
        cache_path = self._get_cache_path(ticker, f"{name}_{'q' if quarterly else 'a'}")
        if self._is_cache_valid(cache_path):
            with open(cache_path, 'rb') as f:
                return pickle.load(f)

        period = "quarter" if quarterly else "annual"
        rows = self._request(endpoint, {'symbol': ticker, 'period': period, 'limit': limit})
        if rows:
            with open(cache_path, 'wb') as f:
                pickle.dump(rows, f)
        return rows

    def fetch_income_statement(self, ticker: str, quarterly: bool = True, limit: int = QUARTERS) -> List[Dict]:
        """Income statements, newest first, with margins added as ratios of revenue."""
        rows = self._statement("income", "income-statement", ticker, quarterly, limit)
        # The current API no longer sends the ratios.
        return [{**row, **_ratios(row)} for row in rows]

    def fetch_balance_sheet(self, ticker: str, quarterly: bool = True, limit: int = QUARTERS) -> List[Dict]:
        """Balance sheets, newest first."""
        return self._statement("balance", "balance-sheet-statement", ticker, quarterly, limit)

    def fetch_cash_flow(self, ticker: str, quarterly: bool = True, limit: int = QUARTERS) -> List[Dict]:
        """Cash flow statements, newest first."""
        return self._statement("cashflow", "cash-flow-statement", ticker, quarterly, limit)

    def fetch_key_metrics(self, ticker: str, quarterly: bool = True, limit: int = QUARTERS) -> List[Dict]:
        """Key metrics, newest first. Quarterly ones need a paid plan."""
        return self._statement("metrics", "key-metrics", ticker, quarterly, limit)

    def fetch_comprehensive_fundamentals(self, ticker: str) -> Dict:
        """Fetch comprehensive quarterly fundamentals.

        Returns:
            Dict with income statements and balance sheets, two requests per stock
        """
        logger.info(f"Fetching comprehensive fundamentals for {ticker}")

        income = self.fetch_income_statement(ticker)
        return {
            'ticker': ticker,
            'income_statement': income,
            'balance_sheet': self.fetch_balance_sheet(ticker) if income else [],
            'fetch_date': datetime.now().isoformat()
        }

    def create_enhanced_snapshot(self, ticker: str, data: Dict = None) -> str:
        """Create enhanced fundamental snapshot with net margins, inventory, etc.

        Args:
            ticker: Stock ticker
            data: Pre-fetched data, or will fetch if None

        Returns:
            Formatted snapshot string
        """
        if data is None:
            data = self.fetch_comprehensive_fundamentals(ticker)

        if not data or not data.get('income_statement'):
            return f"ENHANCED FUNDAMENTAL SNAPSHOT - {ticker}\nNo data available"

        snapshot = [
            "",
            "="*60,
            f"ENHANCED FUNDAMENTAL SNAPSHOT - {ticker}",
            "="*60,
            ""
        ]

        # Latest quarter data
        income = data['income_statement'][0] if data.get('income_statement') else {}
        balance = data['balance_sheet'][0] if data.get('balance_sheet') else {}
        prev_income = data['income_statement'][1] if len(data.get('income_statement', [])) > 1 else {}
        prev_balance = data['balance_sheet'][1] if len(data.get('balance_sheet', [])) > 1 else {}

        snapshot.append(f"Quarter ended {income.get('date')} [FMP]")
        currency = income.get('reportedCurrency') or 'USD'
        money = '$' if currency == 'USD' else f'{currency} '

        # Revenue analysis
        revenue = income.get('revenue', 0)
        prev_revenue = prev_income.get('revenue', 0)

        if revenue and prev_revenue:
            rev_change = ((revenue - prev_revenue) / prev_revenue * 100)
            if rev_change > 20:
                snapshot.append(f"✓ Revenue: ACCELERATING ({money}{revenue/1e9:.2f}B, +{rev_change:.1f}% QoQ)")
            elif rev_change > 5:
                snapshot.append(f"✓ Revenue: Growing ({money}{revenue/1e9:.2f}B, +{rev_change:.1f}% QoQ)")
            elif rev_change > 0:
                snapshot.append(f"• Revenue: Modest growth ({money}{revenue/1e9:.2f}B, +{rev_change:.1f}% QoQ)")
            else:
                snapshot.append(f"✗ Revenue: DECLINING ({money}{revenue/1e9:.2f}B, {rev_change:.1f}% QoQ)")

        # EPS analysis
        eps = income.get('eps', 0)
        prev_eps = prev_income.get('eps', 0)

        if eps and prev_eps:
            eps_change = ((eps - prev_eps) / abs(prev_eps) * 100) if prev_eps != 0 else 0
            if eps_change > 25:
                snapshot.append(f"✓ EPS: STRONG growth ({money}{eps:.2f}, +{eps_change:.1f}% QoQ)")
            elif eps_change > 10:
                snapshot.append(f"✓ EPS: Growing ({money}{eps:.2f}, +{eps_change:.1f}% QoQ)")
            elif eps_change > 0:
                snapshot.append(f"• EPS: Slight growth ({money}{eps:.2f}, +{eps_change:.1f}% QoQ)")
            else:
                snapshot.append(f"✗ EPS: DECLINING ({money}{eps:.2f}, {eps_change:.1f}% QoQ)")

        # Margin analysis. A missing figure is N/A, never 0%.
        def percent(row: Dict, key: str) -> Optional[float]:
            return None if row.get(key) is None else row[key] * 100

        def shown(value: Optional[float]) -> str:
            return "N/A" if value is None else f"{value:.1f}%"

        net_margin = percent(income, 'netIncomeRatio')
        prev_net_margin = percent(prev_income, 'netIncomeRatio')
        margin_change = None
        if net_margin is not None and prev_net_margin is not None:
            margin_change = net_margin - prev_net_margin

        snapshot.append("")
        snapshot.append("Margins:")
        snapshot.append(f"  Gross Margin:     {shown(percent(income, 'grossProfitRatio'))}")
        snapshot.append(f"  Operating Margin: {shown(percent(income, 'operatingIncomeRatio'))}")

        if margin_change is None:
            snapshot.append(f"  Net Margin:       {shown(net_margin)}")
        elif margin_change > 1:
            snapshot.append(f"  Net Margin:       {net_margin:.1f}% ✓ EXPANDING (+{margin_change:.1f}pp)")
        elif margin_change > 0:
            snapshot.append(f"  Net Margin:       {net_margin:.1f}% • Stable (+{margin_change:.1f}pp)")
        elif margin_change > -1:
            snapshot.append(f"  Net Margin:       {net_margin:.1f}% • Flat ({margin_change:.1f}pp)")
        else:
            snapshot.append(f"  Net Margin:       {net_margin:.1f}% ✗ CONTRACTING ({margin_change:.1f}pp)")

        # Inventory analysis
        inventory = balance.get('inventory', 0)
        prev_inventory = prev_balance.get('inventory', 0)

        if inventory and prev_inventory:
            inv_change = ((inventory - prev_inventory) / prev_inventory * 100)
            inv_to_revenue = (inventory / revenue * 100) if revenue else 0

            snapshot.append("")
            snapshot.append("Inventory:")
            snapshot.append(f"  Total: {money}{inventory/1e9:.2f}B ({inv_to_revenue:.1f}% of revenue)")

            if inv_change > 15:
                snapshot.append(f"  ⚠ BUILDING rapidly (+{inv_change:.1f}% QoQ)")
                snapshot.append("  → Potential demand weakness")
            elif inv_change > 5:
                snapshot.append(f"  • Moderate build (+{inv_change:.1f}% QoQ)")
            elif inv_change > 0:
                snapshot.append(f"  • Slight increase (+{inv_change:.1f}% QoQ)")
            else:
                snapshot.append(f"  ✓ Drawing down ({inv_change:.1f}% QoQ)")
                snapshot.append("  → Strong demand signal")

        # Overall assessment
        snapshot.append("")
        snapshot.append("Overall Assessment:")

        concerns = []
        if revenue and prev_revenue and ((revenue - prev_revenue) / prev_revenue) < 0:
            concerns.append('revenue declining')
        if eps and prev_eps and ((eps - prev_eps) / abs(prev_eps)) < 0:
            concerns.append('EPS declining')
        if margin_change is not None and margin_change < -2:
            concerns.append('margins contracting')
        if inventory and prev_inventory and ((inventory - prev_inventory) / prev_inventory) > 15:
            concerns.append('inventory building')

        if len(concerns) == 0:
            snapshot.append("✓ Fundamentals SUPPORT technical breakout")
        else:
            snapshot.append(f"⚠ Concerns: {', '.join(concerns)}")
            if len(concerns) >= 2:
                snapshot.append("✗ Fundamentals CONTRADICT technical breakout")

        snapshot.append("="*60)

        return "\n".join(snapshot)

    def get_bandwidth_stats(self) -> Dict[str, any]:
        """Get bandwidth usage statistics.

        Returns:
            Dict with bandwidth usage info
        """
        used_mb = self.bandwidth_used / 1024 / 1024
        limit_gb = self.bandwidth_limit / 1024 / 1024 / 1024
        pct_used = (self.bandwidth_used / self.bandwidth_limit * 100) if self.bandwidth_limit > 0 else 0

        return {
            'bandwidth_used_mb': round(used_mb, 2),
            'bandwidth_limit_gb': round(limit_gb, 2),
            'bandwidth_pct_used': round(pct_used, 2),
            'is_earnings_season': self._is_earnings_season(),
            'cache_hours': 6 if self._is_earnings_season() else 168
        }
