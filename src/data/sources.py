"""Where the scan gets its data: the stock list, daily prices and fundamentals.

To add a source, write a class with the one method its job needs and add it to
SOURCES. docs/DATA_SOURCES.md explains the rules.

    stocks        symbols() -> list of tickers
    prices        daily_bars(ticker, years) -> DataFrame, empty if unknown
    fundamentals  quarterly(ticker) -> dict, empty if unknown
"""

import os
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import requests
from dotenv import load_dotenv

from src.settings import DEFAULT_PATH

load_dotenv()

COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class SourceError(ValueError):
    """A data source is set up wrongly, so the scan should not start."""


def check_bars(bars: pd.DataFrame, where: str) -> pd.DataFrame:
    """Return daily bars sorted by date, or raise if they are unusable."""
    missing = [column for column in COLUMNS if column not in bars.columns]
    if missing:
        raise ValueError(f"{where} has no {', '.join(missing)} column")
    if bars.index.duplicated().any():
        raise ValueError(f"{where} has the same date twice")
    bars = bars[COLUMNS].apply(pd.to_numeric).sort_index()
    if bars.isna().any().any():
        raise ValueError(f"{where} has empty cells")
    return bars


def _growth(values: pd.Series, days: int) -> Optional[float]:
    """Percent change to the latest quarter from the one `days` earlier."""
    latest = values.index[-1]
    gap = abs((latest - values.index).days - days)
    if gap.min() > 20:
        return None
    before = values.iloc[gap.argmin()]
    now = values.iloc[-1]
    if pd.isna(before) or pd.isna(now) or before == 0:
        return None
    return float((now - before) / abs(before) * 100)


def summarize_quarters(ticker: str, quarters: pd.DataFrame, source: str) -> Dict:
    """Turn quarterly figures into the dict that the scan scores.

    Args:
        ticker: Stock ticker
        quarters: One row per quarter end, with any of the columns revenue, eps,
            inventory and gross_profit. Empty cells are treated as missing.
        source: Name to show beside the figures
    """
    if quarters.empty:
        return {}
    quarters = quarters.sort_index()
    data: Dict[str, Any] = {
        "ticker": ticker,
        "data_source": source,
        "fetch_date": datetime.now().isoformat(),
    }
    for column in ("revenue", "eps", "inventory"):
        if column not in quarters or quarters[column].isna().all():
            continue
        values = quarters[column]
        data[f"quarterly_{column}"] = values.to_dict()
        data[f"{column}_qoq_change"] = _growth(values, 91)
        if column != "inventory":
            data[f"{column}_yoy_change"] = _growth(values, 365)
    if {"revenue", "gross_profit"} <= set(quarters.columns):
        margins = (quarters["gross_profit"] / quarters["revenue"] * 100).dropna()
        if len(margins) and margins.index[-1] == quarters.index[-1]:
            data["gross_margin"] = round(float(margins.iloc[-1]), 2)
            if len(margins) > 1:
                change = margins.iloc[-1] - margins.iloc[-2]
                data["margin_change"] = round(float(change), 2)
    if {"revenue", "inventory"} <= set(quarters.columns):
        ratio = quarters["inventory"].iloc[-1] / quarters["revenue"].iloc[-1]
        if pd.notna(ratio):
            data["inventory_to_sales_ratio"] = float(ratio)
    return data


class CsvFolder:
    """Your own files: stocks.csv, prices/TICKER.csv, fundamentals/TICKER.csv."""

    local = True

    def __init__(self, folder: Optional[str]):
        if not folder:
            raise SourceError('a "csv" source needs folder = "path/to/files"')
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise SourceError(f"data folder {folder} does not exist")

    def _read(self, kind: str, ticker: str) -> Optional[pd.DataFrame]:
        path = self.folder / kind / f"{ticker}.csv"
        if not path.exists():
            return None
        return pd.read_csv(path, index_col=0, parse_dates=True)

    def symbols(self) -> List[str]:
        """Tickers from stocks.csv, or every price file if there is none."""
        path = self.folder / "stocks.csv"
        if path.exists():
            # keep_default_na: the ticker NA is a stock, not a missing value
            column = pd.read_csv(path, dtype=str, keep_default_na=False).iloc[:, 0]
            return [ticker.strip() for ticker in column if ticker.strip()]
        files = (self.folder / "prices").glob("*.csv")
        return sorted(path.stem for path in files if path.stem != "SPY")

    def daily_bars(self, ticker: str, years: int) -> pd.DataFrame:
        """Bars from prices/TICKER.csv."""
        bars = self._read("prices", ticker)
        if bars is None:
            return pd.DataFrame()
        if not isinstance(bars.index, pd.DatetimeIndex):
            raise ValueError(f"prices/{ticker}.csv must start with a date column")
        bars = check_bars(bars, f"prices/{ticker}.csv")
        return bars[bars.index >= bars.index[-1] - pd.DateOffset(years=years)]

    def quarterly(self, ticker: str) -> Dict:
        """Figures from fundamentals/TICKER.csv."""
        quarters = self._read("fundamentals", ticker)
        if quarters is None:
            return {}
        return summarize_quarters(ticker, quarters, "csv")


class Alpaca:
    """Daily prices from Alpaca, adjusted for splits and dividends."""

    url = "https://data.alpaca.markets/v2/stocks/{}/bars"

    def __init__(self, folder: Optional[str] = None):
        key = os.getenv("ALPACA_API_KEY")
        secret = os.getenv("ALPACA_API_SECRET")
        if not key or not secret:
            raise SourceError(
                "the alpaca source needs ALPACA_API_KEY and ALPACA_API_SECRET"
            )
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def daily_bars(self, ticker: str, years: int) -> pd.DataFrame:
        """Bars from every US exchange, up to 16 minutes ago."""
        # The free plan refuses the latest 15 minutes of all-exchange data.
        end = datetime.now(timezone.utc) - timedelta(minutes=16)
        params = {
            "timeframe": "1Day",
            "start": (end - timedelta(days=round(365.25 * years))).date().isoformat(),
            "end": end.isoformat(timespec="seconds"),
            "adjustment": "all",
            "feed": "sip",
            "limit": 10000,
        }
        rows: List[Dict] = []
        while True:
            response = requests.get(
                self.url.format(ticker),
                params=params,
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            page = response.json()
            rows += page.get("bars") or []
            if not page.get("next_page_token"):
                break
            params["page_token"] = page["next_page_token"]
        if not rows:
            return pd.DataFrame()
        # Bars are stamped midnight New York time.
        times = pd.to_datetime([row["t"] for row in rows], utc=True)
        dates = times.tz_convert("America/New_York").tz_localize(None).normalize()
        values = [[row[key] for key in "ohlcv"] for row in rows]
        return check_bars(pd.DataFrame(values, dates, COLUMNS), f"Alpaca {ticker}")


class NoFundamentals:
    """Scan on price alone. Every stock gets the neutral fundamentals score."""

    local = True

    def __init__(self, folder: Optional[str] = None):
        pass

    def quarterly(self, ticker: str) -> Dict:
        """Always empty."""
        return {}


# None means the scan's built-in fetcher.
SOURCES: Dict[str, Dict[str, Any]] = {
    "stocks": {"nasdaq": None, "csv": CsvFolder},
    "prices": {"yfinance": None, "csv": CsvFolder, "alpaca": Alpaca},
    "fundamentals": {"yfinance": None, "csv": CsvFolder, "none": NoFundamentals},
}


class DataSources:
    """The chosen source for each job. The default is the first in SOURCES."""

    def __init__(self, folder: Optional[str] = None, **names: str):
        unknown = set(names) - set(SOURCES)
        if unknown:
            raise SourceError(f"unknown [data] entries: {', '.join(sorted(unknown))}")
        self.names = {job: names.get(job, next(iter(SOURCES[job]))) for job in SOURCES}
        self._chosen = {}
        for job, name in self.names.items():
            if name not in SOURCES[job]:
                choices = ", ".join(SOURCES[job])
                raise SourceError(f"{job} = {name!r} is not one of: {choices}")
            source = SOURCES[job][name]
            self._chosen[job] = source(folder) if source else None

    @property
    def local(self) -> bool:
        """True when a scan asks no server, so it needs no pause between stocks."""
        jobs = (self.prices, self.fundamentals)
        return all(getattr(source, "local", False) for source in jobs)

    @property
    def stocks(self):
        """Source with symbols(), or None for the built-in one."""
        return self._chosen["stocks"]

    @property
    def prices(self):
        """Source with daily_bars(), or None for the built-in one."""
        return self._chosen["prices"]

    @property
    def fundamentals(self):
        """Source with quarterly(), or None for the built-in one."""
        return self._chosen["fundamentals"]


def load_sources(path: Optional[str] = None) -> DataSources:
    """Read the [data] table of the settings file."""
    if path is None and not DEFAULT_PATH.exists():
        return DataSources()
    with open(path or DEFAULT_PATH, "rb") as f:
        return DataSources(**tomllib.load(f).get("data", {}))
