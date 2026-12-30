"""Tests for the scan's data sources. None of them use the network."""

import json
import re
import sys

import numpy as np
import pandas as pd
import pytest
import requests

import run_optimized_scan
from src.data.sources import (
    Alpaca,
    CsvFolder,
    DataSources,
    SourceError,
    load_sources,
    summarize_quarters,
)

DAYS = pd.bdate_range(end="2026-12-24", periods=300)
QUARTERS = pd.to_datetime(
    ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
)


def write_prices(folder, ticker, start, end, newest_first=False):
    close = np.linspace(start, end, len(DAYS))
    bars = pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000,
        },
        index=pd.Index(DAYS, name="Date"),
    )
    (folder / "prices").mkdir(exist_ok=True)
    if newest_first:
        bars = bars[::-1]
    bars.to_csv(folder / "prices" / f"{ticker}.csv")


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "my_data"
    path.mkdir()
    write_prices(path, "SPY", 90, 100)
    write_prices(path, "UP", 50, 150, newest_first=True)
    write_prices(path, "DOWN", 150, 60)
    (path / "fundamentals").mkdir()
    pd.DataFrame(
        {"revenue": [100, 110, 121, 133, 146], "eps": [1, 1, 1, 1, None]},
        index=pd.Index(QUARTERS, name="Quarter"),
    ).to_csv(path / "fundamentals" / "UP.csv")
    return path


def test_the_default_is_the_built_in_fetcher():
    sources = load_sources("scan_settings.toml")

    assert sources.names == {
        "stocks": "nasdaq",
        "prices": "yfinance",
        "fundamentals": "yfinance",
    }
    assert (sources.stocks, sources.prices, sources.fundamentals) == (None,) * 3
    assert sources.local is False


@pytest.mark.parametrize(
    "chosen, message",
    [
        ({"prices": "yahoo"}, "not one of"),
        ({"price": "csv"}, "unknown"),
        ({"prices": "csv"}, "folder"),
        ({"prices": "csv", "folder": "/no/such/folder"}, "does not exist"),
    ],
)
def test_a_wrong_choice_is_refused(chosen, message):
    with pytest.raises(SourceError, match=message):
        DataSources(**chosen)


def test_csv_prices_are_sorted_and_cut_to_the_years_asked(folder):
    source = CsvFolder(str(folder))

    bars = source.daily_bars("UP", years=1)
    assert bars.index.is_monotonic_increasing
    assert bars.index[0] >= pd.Timestamp("2025-12-24")
    assert len(source.daily_bars("UP", years=5)) == 300
    assert source.daily_bars("UNKNOWN", years=5).empty


@pytest.mark.parametrize(
    "text, message",
    [
        ("Date,Close\n2026-12-24,5\n", "no Open, High, Low, Volume"),
        ("Date,Open,High,Low,Close,Volume\n2026-12-24,1,1,1,,5\n", "empty cells"),
        (
            "Date,Open,High,Low,Close,Volume\n" + "2026-12-24,1,1,1,1,5\n" * 2,
            "same date twice",
        ),
        ("Date,Open,High,Low,Close,Volume\nbad,1,1,1,1,5\n", "date column"),
    ],
)
def test_unusable_csv_prices_say_why(folder, text, message):
    (folder / "prices" / "BAD.csv").write_text(text)

    with pytest.raises(ValueError, match=re.escape(message)):
        CsvFolder(str(folder)).daily_bars("BAD", years=5)


def test_stock_list_comes_from_the_file_or_the_prices(folder):
    source = CsvFolder(str(folder))
    assert source.symbols() == ["DOWN", "UP"]

    (folder / "stocks.csv").write_text("symbol\nUP\nNA\n")
    assert source.symbols() == ["UP", "NA"]


def test_growth_compares_matching_quarters():
    quarters = pd.DataFrame({"revenue": [100.0, 1, 1, 80, 120]}, index=QUARTERS)

    data = summarize_quarters("X", quarters, "csv")
    assert data["revenue_yoy_change"] == pytest.approx(20)
    assert data["revenue_qoq_change"] == pytest.approx(50)

    skipped = summarize_quarters("X", quarters.drop(QUARTERS[3]), "csv")
    assert skipped["revenue_qoq_change"] is None
    assert skipped["revenue_yoy_change"] == pytest.approx(20)


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.body


@pytest.fixture
def alpaca(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "key")
    monkeypatch.setenv("ALPACA_API_SECRET", "secret")
    return Alpaca()


def bar(day, close):
    return {"t": day, "o": close, "h": close, "l": close, "c": close, "v": 10}


def test_alpaca_reads_every_page_and_uses_new_york_dates(alpaca, monkeypatch):
    pages = [
        Response({"bars": [bar("2026-07-01T04:00:00Z", 1)], "next_page_token": "more"}),
        Response({"bars": [bar("2026-12-01T05:00:00Z", 2)], "next_page_token": None}),
    ]
    asked = []

    def get(url, params, headers, timeout):
        asked.append(dict(params))
        return pages[len(asked) - 1]

    monkeypatch.setattr("src.data.sources.requests.get", get)
    bars = alpaca.daily_bars("AAPL", years=1)

    assert list(bars.index) == [pd.Timestamp("2026-07-01"), pd.Timestamp("2026-12-01")]
    assert list(bars["Close"]) == [1, 2]
    assert asked[1]["page_token"] == "more"


def test_alpaca_failure_is_an_error_not_an_empty_stock(alpaca, monkeypatch):
    monkeypatch.setattr(
        "src.data.sources.requests.get", lambda *a, **k: Response({}, 429)
    )
    with pytest.raises(requests.HTTPError):
        alpaca.daily_bars("AAPL", years=1)

    monkeypatch.setattr(
        "src.data.sources.requests.get", lambda *a, **k: Response({"bars": None})
    )
    assert alpaca.daily_bars("NOPE", years=1).empty


def test_alpaca_needs_keys(monkeypatch):
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)

    with pytest.raises(SourceError, match="ALPACA_API_KEY"):
        DataSources(prices="alpaca")


def test_a_scan_runs_on_your_own_files_alone(folder, tmp_path, monkeypatch, mocker):
    for name in ("yfinance.Ticker", "requests.get", "pandas.read_html"):
        mocker.patch(name, side_effect=AssertionError("used the network"))
    settings = tmp_path / "mine.toml"
    settings.write_text(
        '[data]\nstocks = "csv"\nprices = "csv"\nfundamentals = "csv"\n'
        f"folder = '{folder}'\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["scan", "--settings", str(settings)])
    run_optimized_scan.main()

    text = (tmp_path / "data" / "daily_scans" / "latest_scan.json").read_text()
    scan = json.loads(text)
    assert set(scan["data_sources"].values()) == {"csv"}
    assert scan["settings"]["name"] == "minervini"
    assert [buy["ticker"] for buy in scan["buys"]] == ["UP"]
    fundamentals = scan["buys"][0]["fundamentals"]
    assert fundamentals["source"] == "csv"
    assert fundamentals["figures"]["revenue_yoy_change"] == pytest.approx(46)
    assert "eps_yoy_change" in fundamentals["missing"]
    assert [sell["ticker"] for sell in scan["sells"]] == ["DOWN"]
