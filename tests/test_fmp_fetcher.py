"""Tests for FMP fundamentals. They use made-up answers in the documented format of
FMP's current API, so they need no key. Nobody has run this against the live API yet."""

import json

import pandas as pd
import pytest
import requests

import run_optimized_scan
from src.data.enhanced_fundamentals import EnhancedFundamentalsFetcher
from src.data.fmp_fetcher import FMPFetcher, FMPKeyError, summarize_fmp
from src.data.sources import DataSources, SourceError

# Newest first, as FMP sends them.
DATES = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
KEY = "secret-key"


def income(ticker, currency="USD"):
    return [
        {
            "date": date,
            "symbol": ticker,
            "reportedCurrency": currency,
            "revenue": revenue * 10**9,
            "grossProfit": revenue * 5 * 10**8,
            "operatingIncome": revenue * 2 * 10**8,
            "netIncome": net * 10**9,
            "eps": eps,
        }
        for date, revenue, net, eps in zip(
            DATES, (120, 100, 95, 90, 80), (24, 10, 9, 9, 8), (2.4, 1.0, 0.9, 0.9, 0.8)
        )
    ]


def balance(ticker):
    return [{"date": d, "symbol": ticker, "inventory": 6 * 10**9} for d in DATES]


class FakeApi:
    def __init__(self):
        self.calls = []
        self.status = {}
        self.currency = "USD"

    def get(self, url, params, headers, timeout):
        self.calls.append((url, params, headers))
        ticker = params["symbol"]
        response = requests.Response()
        response.status_code = self.status.get(ticker, 200)
        response.url = url
        rows = income(ticker, self.currency) if "income" in url else balance(ticker)
        response._content = json.dumps(rows).encode()
        return response


@pytest.fixture
def api(monkeypatch, tmp_path):
    fake = FakeApi()
    monkeypatch.chdir(tmp_path)  # the cache goes under the current folder
    monkeypatch.setenv("FMP_API_KEY", KEY)
    monkeypatch.setattr("src.data.fmp_fetcher.requests.get", fake.get)
    monkeypatch.setattr("src.data.fmp_fetcher.time.sleep", lambda seconds: None)
    return fake


def test_asks_the_current_api_and_keeps_the_key_out_of_the_url(api):
    FMPFetcher().fetch_comprehensive_fundamentals("AAPL")

    url, params, headers = api.calls[0]
    assert url == "https://financialmodelingprep.com/stable/income-statement"
    assert params == {"symbol": "AAPL", "period": "quarter", "limit": 5}
    assert headers == {"apikey": KEY}
    assert len(api.calls) == 2


def test_answers_are_cached(api):
    FMPFetcher().fetch_comprehensive_fundamentals("AAPL")
    again = FMPFetcher()
    again.fetch_comprehensive_fundamentals("AAPL")

    assert len(api.calls) == 2
    assert again.requests_used == 0


def test_figures_for_scoring(api):
    data = summarize_fmp(FMPFetcher().fetch_comprehensive_fundamentals("AAPL"))

    assert data["data_source"] == "fmp"
    assert data["revenue_qoq_change"] == pytest.approx(20)
    assert data["revenue_yoy_change"] == pytest.approx(50)
    assert data["eps_yoy_change"] == pytest.approx(200)
    assert data["gross_margin"] == 50
    assert data["net_margin"] == 20
    assert data["net_margin_change"] == pytest.approx(10)
    assert data["inventory_to_sales_ratio"] == pytest.approx(0.05)


def test_a_missing_figure_is_not_shown_as_zero(api):
    fetcher = FMPFetcher()
    data = fetcher.fetch_comprehensive_fundamentals("AAPL")
    for row in data["income_statement"]:
        row.pop("netIncomeRatio")

    assert "Net Margin:       N/A" in fetcher.create_enhanced_snapshot("AAPL", data)
    assert "net_margin" not in summarize_fmp(data)


def test_other_currencies_are_not_called_dollars(api):
    api.currency = "TWD"
    snapshot = FMPFetcher().create_enhanced_snapshot("TSM")

    assert "TWD 120.00B" in snapshot
    assert "$" not in snapshot


def test_use_fmp_changes_snapshots_in_score_order_but_no_scores(api):
    yahoo = {"revenue_yoy_change": 1.0, "data_source": "yfinance"}
    analyses = [{"ticker": t, "quarterly_data": yahoo} for t in ("LOW", "TOP")]
    signals = [
        {"ticker": "TOP", "score": 90, "fundamental_snapshot": "old"},
        {"ticker": "LOW", "score": 80, "fundamental_snapshot": "old"},
    ]
    run_optimized_scan.add_fmp_snapshots(
        signals, analyses, EnhancedFundamentalsFetcher()
    )

    assert [call[1]["symbol"] for call in api.calls] == ["TOP", "TOP", "LOW", "LOW"]
    assert all(
        "Quarter ended 2026-09-30 [FMP]" in s["fundamental_snapshot"] for s in signals
    )
    assert [s["score"] for s in signals] == [90, 80]


@pytest.mark.parametrize(
    "status, calls", [(401, 1), (403, 1), (429, 1), (402, 2), (500, 2)]
)
def test_refusals_fall_back_to_yahoo(api, caplog, status, calls):
    api.status = {"A": status, "B": status}
    fetcher = EnhancedFundamentalsFetcher()
    yahoo = {"revenue_yoy_change": 1.0}

    for ticker in ("A", "B"):
        snapshot = fetcher.create_snapshot(ticker, quarterly_data=yahoo, use_fmp=True)
        assert "[FMP]" not in snapshot
    # A refused key or limit stops the run's requests. Other failures are per stock.
    assert len(api.calls) == calls
    assert KEY not in caplog.text


def test_the_daily_limit_is_respected(api):
    fetcher = EnhancedFundamentalsFetcher()
    fetcher.fmp_daily_limit = 2
    for ticker in ("A", "B"):
        fetcher.create_snapshot(ticker, quarterly_data={}, use_fmp=True)
    assert len(api.calls) == 2


def test_fmp_can_be_the_scan_source(api, monkeypatch):
    source = DataSources(fundamentals="fmp").fundamentals
    assert source.quarterly("AAPL")["data_source"] == "fmp"

    api.status = {"NOPE": 402, "LATE": 429}
    assert source.quarterly("NOPE") == {}
    with pytest.raises(FMPKeyError):
        source.quarterly("LATE")

    monkeypatch.delenv("FMP_API_KEY")
    with pytest.raises(SourceError):
        DataSources(fundamentals="fmp")


def test_dates_are_real_dates(api):
    data = summarize_fmp(FMPFetcher().fetch_comprehensive_fundamentals("AAPL"))
    assert max(data["quarterly_revenue"]) == pd.Timestamp("2026-09-30")
