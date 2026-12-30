"""Enhanced fundamentals wrapper that intelligently uses FMP + yfinance.

This module provides a unified interface for fetching quarterly fundamentals:
- Tries FMP first (if API key available) for net margins, operating margins, detailed inventory
- Falls back to yfinance if FMP unavailable or rate limited
- Caches results to minimize API calls

Strategy:
- Use FMP for top buy candidates (detailed analysis)
- Use yfinance for initial screening (fast, no rate limits)
"""

import logging
import os
from typing import Dict, Optional

import requests

from .fmp_fetcher import FMPFetcher, FMPKeyError, summarize_fmp
from .fundamentals_fetcher import (
    fetch_quarterly_financials,
    create_fundamental_snapshot,
    analyze_fundamentals_for_signal
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class EnhancedFundamentalsFetcher:
    """Unified fundamentals fetcher using FMP + yfinance."""

    def __init__(self):
        """Initialize fetcher with FMP if API key available."""
        self.fmp_available = False
        self.fmp_fetcher = None

        # Check if FMP API key is available
        fmp_api_key = os.getenv('FMP_API_KEY')
        if fmp_api_key:
            try:
                self.fmp_fetcher = FMPFetcher(api_key=fmp_api_key)
                self.fmp_available = True
                logger.info("FMP available - will use for enhanced fundamentals")
            except Exception as e:
                logger.warning(f"FMP initialization failed: {e}. Using yfinance only.")
        else:
            logger.info("FMP_API_KEY not set - using yfinance only")

        self.fmp_daily_limit = 250

    @property
    def fmp_call_count(self) -> int:
        """Requests sent to FMP. Cached answers don't count."""
        return self.fmp_fetcher.requests_used if self.fmp_fetcher else 0

    def fetch_fmp(self, ticker: str) -> Optional[Dict]:
        """FMP's statements for a stock, or None if FMP can't supply them."""
        if not self.fmp_available or self.fmp_fetcher.stopped:
            return None
        if self.fmp_call_count >= self.fmp_daily_limit:
            logger.warning(f"FMP daily limit reached ({self.fmp_daily_limit}). Using yfinance.")
            self.fmp_fetcher.stopped = True
            return None
        try:
            data = self.fmp_fetcher.fetch_comprehensive_fundamentals(ticker)
        except FMPKeyError as e:
            logger.warning(f"{e}. Using yfinance for the remaining stocks.")
            return None
        except (requests.RequestException, ValueError) as e:
            logger.warning(f"FMP fetch failed for {ticker}: {e}. Using yfinance.")
            return None
        if not data['income_statement']:
            logger.info(f"FMP has no data for {ticker}. Using yfinance.")
            return None
        return data

    def fetch_quarterly_data(
        self,
        ticker: str,
        use_fmp: bool = False
    ) -> Dict[str, any]:
        """Fetch quarterly financial data.

        Args:
            ticker: Stock ticker
            use_fmp: If True and FMP available, use FMP for detailed data

        Returns:
            Dict with quarterly financial metrics
        """
        fmp_data = self.fetch_fmp(ticker) if use_fmp else None
        return summarize_fmp(fmp_data) if fmp_data else fetch_quarterly_financials(ticker)

    def create_snapshot(
        self,
        ticker: str,
        quarterly_data: Optional[Dict] = None,
        use_fmp: bool = False
    ) -> str:
        """Create fundamental snapshot.

        Args:
            ticker: Stock ticker
            quarterly_data: yfinance data, or will fetch if None
            use_fmp: Use FMP's figures instead, if it has them

        Returns:
            Formatted snapshot string
        """
        if use_fmp:
            fmp_data = self.fetch_fmp(ticker)
            if fmp_data:
                return self.fmp_fetcher.create_enhanced_snapshot(ticker, fmp_data)

        if quarterly_data is None:
            quarterly_data = fetch_quarterly_financials(ticker)

        # Fall back to standard snapshot
        return create_fundamental_snapshot(ticker, quarterly_data)

    def analyze_for_signal(
        self,
        ticker: str,
        quarterly_data: Optional[Dict] = None,
        use_fmp: bool = False
    ) -> Dict[str, any]:
        """Analyze fundamentals for signal engine.

        Args:
            ticker: Stock ticker
            quarterly_data: Pre-fetched data, or will fetch if None
            use_fmp: Use FMP for enhanced analysis if available

        Returns:
            Dict with trend analysis and penalty
        """
        if quarterly_data is None:
            quarterly_data = self.fetch_quarterly_data(ticker, use_fmp=use_fmp)

        return analyze_fundamentals_for_signal(quarterly_data)

    def get_api_usage(self) -> Dict[str, int]:
        """Get API usage statistics.

        Returns:
            Dict with FMP call count, limit, and bandwidth
        """
        usage = {
            'fmp_available': self.fmp_available,
            'fmp_calls_used': self.fmp_call_count,
            'fmp_daily_limit': self.fmp_daily_limit,
            'fmp_calls_remaining': max(0, self.fmp_daily_limit - self.fmp_call_count)
        }

        # Add bandwidth stats if FMP is available
        if self.fmp_available and self.fmp_fetcher:
            bandwidth_stats = self.fmp_fetcher.get_bandwidth_stats()
            usage.update(bandwidth_stats)

        return usage

    def reset_usage_counter(self):
        """Reset FMP usage counter (call at start of new day)."""
        if self.fmp_fetcher:
            self.fmp_fetcher.requests_used = 0
            self.fmp_fetcher.stopped = False
        logger.info("FMP usage counter reset")
