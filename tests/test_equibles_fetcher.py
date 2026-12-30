"""Tests for the optional Equibles fundamentals source.

They run on recorded responses (tests/fixtures/equibles.json, recorded
2026-12-25 and cut to the last six quarters), so they need no key and no network.
"""

import copy
import json
import math
import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

import run_optimized_scan
from src.data.enhanced_fundamentals import EnhancedFundamentalsFetcher
from src.data.equibles_fetcher import EquiblesFetcher

FIXTURE = Path(__file__).parent / "fixtures" / "equibles.json"


def yfinance_data(ticker: str, latest: str = "2026-09-30") -> dict:
    """Return a small fetch_quarterly_financials result, with easy to spot values."""
    return {
        "ticker": ticker,
        "quarterly_revenue": {pd.Timestamp(latest): 1.0},
        "revenue_qoq_change": 1.11,
        "revenue_yoy_change": 2.22,
        "eps_qoq_change": 3.33,
        "eps_yoy_change": 4.44,
        "gross_margin": 55.55,
        "margin_change": 0.5,
        "operating_margin": 66.66,
        "inventory_qoq_change": 7.77,
        "inventory_to_sales_ratio": 0.88,
    }


class FakeApi:
    """Answers requests.get from the recorded responses."""

    def __init__(self, lines: dict):
        self.lines = lines
        self.status = 200
        self.urls = []

    def get(self, url, headers, timeout):
        self.urls.append(url)
        ticker, _, concept = url.split("/")[-3:]
        response = requests.Response()
        body = self.lines[ticker][concept]
        response.status_code = body.get("error", {}).get("status", self.status)
        response.url = url
        response._content = json.dumps(body).encode()
        return response

    def quarters(self, ticker: str, concept: str) -> list:
        return self.lines[ticker][concept]["quarterly"]


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi(copy.deepcopy(json.loads(FIXTURE.read_text())))
    monkeypatch.setattr("src.data.equibles_fetcher.requests.get", fake.get)
    return fake


@pytest.fixture
def fetcher():
    return EquiblesFetcher(api_key="test-key")


def test_figures_match_the_filing(api, fetcher):
    data = fetcher.enhance("AMD", yfinance_data("AMD"))

    assert data["fiscal_period"] == "FY2026 Q3"
    assert data["filed_date"] == "2026-11-04"
    assert data["revenue_yoy_change"] == pytest.approx(44.68, abs=0.01)
    assert data["revenue_qoq_change"] == pytest.approx(15.96, abs=0.01)
    assert data["net_margin"] == pytest.approx(2428 / 13377 * 100, abs=0.01)
    assert data["operating_margin"] == pytest.approx(2832 / 13377 * 100, abs=0.01)
    assert data["gross_margin"] == pytest.approx(7210 / 13377 * 100, abs=0.01)
    assert data["inventory_qoq_change"] == pytest.approx(35.37, abs=0.01)
    assert fetcher.requests_used == len(api.urls) == 6


def test_quarters_are_matched_by_fiscal_period(api, fetcher):
    # A 10-K states EPS for the year only, so the series has no FY2025 Q4.
    eps = {p["fiscalPeriod"]: p["value"] for p in api.quarters("AMD", "eps-diluted")}
    assert "FY2025 Q4" not in eps

    data = fetcher.enhance("AMD", yfinance_data("AMD"))

    year_ago = eps["FY2025 Q3"]
    expected = (eps["FY2026 Q3"] - year_ago) / year_ago * 100
    assert data["eps_yoy_change"] == pytest.approx(expected)
    trend = list(pd.Series(data["quarterly_eps"]).sort_index())
    assert [math.isnan(value) for value in trend] == [False, True, False, False, False]


def test_missing_line_keeps_yfinance_value(api, fetcher):
    # A bank reports no gross profit and no inventory.
    data = fetcher.enhance("JPM", yfinance_data("JPM"))

    assert data["gross_margin"] == 55.55
    assert data["inventory_qoq_change"] == 7.77
    assert data["net_margin_change"] is not None
    assert data["revenue_yoy_change"] != 2.22


def test_eps_keeps_yfinance_value_without_the_year_ago_quarter(api, fetcher):
    quarters = api.quarters("AMD", "eps-diluted")
    quarters[:] = [p for p in quarters if p["fiscalPeriod"] != "FY2025 Q3"]

    data = fetcher.enhance("AMD", yfinance_data("AMD"))

    assert (data["eps_qoq_change"], data["eps_yoy_change"]) == (3.33, 4.44)


def test_fourth_quarter_reads_the_annual_report(api, fetcher):
    # Apple's latest quarter is a fourth quarter: no filing states its EPS alone,
    # and its inventory is listed with the fiscal years.
    data = fetcher.enhance("AAPL", yfinance_data("AAPL"))

    assert data["fiscal_period"] == "FY2026 Q4"
    assert data["net_margin"] == pytest.approx(30711 / 114477 * 100, abs=0.01)
    assert (data["eps_qoq_change"], data["eps_yoy_change"]) == (3.33, 4.44)
    year_end = api.lines["AAPL"]["inventory"]["annual"][-1]["value"]
    assert data["inventory_to_sales_ratio"] == round(year_end / 114477e6, 3)


@pytest.mark.parametrize("key_type", [pd.Timestamp, str])
def test_newer_yfinance_quarter_keeps_the_whole_snapshot(api, fetcher, key_type):
    original = yfinance_data("AMD")
    original["quarterly_revenue"] = {key_type("2026-12-31"): 1.0}

    assert fetcher.enhance("AMD", original) is original
    assert len(api.urls) == 1


def test_error_falls_back_and_the_next_stock_is_still_tried(api, fetcher):
    original = yfinance_data("AMD")
    api.status = 500
    assert fetcher.enhance("AMD", original) is original

    api.status = 200
    assert fetcher.enhance("JPM", yfinance_data("JPM"))["data_source"] == "equibles"


def test_daily_limit_stops_requests_for_the_run(api, fetcher):
    api.status = 429
    amd, jpm = yfinance_data("AMD"), yfinance_data("JPM")

    assert fetcher.enhance("AMD", amd) is amd
    assert fetcher.enhance("JPM", jpm) is jpm
    assert len(api.urls) == 1


def test_no_key_makes_no_request(api, monkeypatch):
    monkeypatch.delenv("EQUIBLES_API_KEY", raising=False)
    original = yfinance_data("AMD")

    assert EquiblesFetcher().enhance("AMD", original) is original
    assert api.urls == []


def test_snapshots_change_without_touching_scores(api, fetcher):
    analyses = [
        {"ticker": t, "quarterly_data": yfinance_data(t)} for t in ("JPM", "AMD")
    ]
    signals = [
        {"ticker": "AMD", "score": 90, "fundamental_snapshot": "old"},
        {"ticker": "JPM", "score": 80, "fundamental_snapshot": "old"},
    ]

    run_optimized_scan.add_equibles_snapshots(
        signals, analyses, fetcher, EnhancedFundamentalsFetcher()
    )

    assert [(s["ticker"], s["score"]) for s in signals] == [("AMD", 90), ("JPM", 80)]
    amd_snap = signals[0]["fundamental_snapshot"]
    assert (
        "✓ Revenue: ACCELERATING strongly (YoY: +44.7%, QoQ: +16.0%) [Equibles]"
        in amd_snap
    )
    assert "✓ EPS: STRONG growth (YoY: +94.7%, QoQ: +5.8%) [Equibles]" in amd_snap
    assert "• Margins: Stable/slightly up (53.9%, +0.1pp QoQ) [Equibles]" in amd_snap
    assert "• Operating margin: 21.2% (+3.9pp QoQ) [Equibles]" in amd_snap
    assert "• Net margin: 18.2% (-1.8pp QoQ) [Equibles]" in amd_snap
    assert "⚠ Inventory: BUILDING (+35.4% QoQ, ratio: 0.86) [Equibles]" in amd_snap
    assert "  Equibles filing: FY2026 Q3, filed 2026-11-04" in amd_snap
    assert amd_snap.index("Inventory:") < amd_snap.index("Equibles filing:")

    jpm_snap = signals[1]["fundamental_snapshot"]
    assert "• Margins: Stable/slightly up (55.5%, +0.5pp QoQ) [yfinance]" in jpm_snap
    assert "• Inventory: Moderate build (+7.8% QoQ, ratio: 0.88) [yfinance]" in jpm_snap
    assert "• Net margin:" in jpm_snap and "[Equibles]" in jpm_snap
    assert analyses[1]["quarterly_data"] == yfinance_data("AMD")


def test_fourth_quarter_snapshot_labels_yfinance_eps(api, fetcher):
    enhanced = fetcher.enhance("AAPL", yfinance_data("AAPL"))
    snapshot = EnhancedFundamentalsFetcher().create_snapshot(
        "AAPL", quarterly_data=enhanced
    )

    assert "EPS: Slight growth (YoY: +4.4%, QoQ: +3.3%) [yfinance]" in snapshot
    assert "• Net margin:" in snapshot
    assert "Equibles filing: FY2026 Q4, filed " in snapshot


def test_yfinance_snapshot_is_unchanged():
    snapshot = EnhancedFundamentalsFetcher().create_snapshot(
        "AMD", quarterly_data=yfinance_data("AMD")
    )

    assert "Net margin" not in snapshot
    assert "Operating margin" not in snapshot
    assert "Equibles" not in snapshot
    assert "[yfinance]" not in snapshot


def test_flag_cannot_be_combined_with_fmp(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["scan", "--use-equibles", "--use-fmp"])

    with pytest.raises(SystemExit):
        run_optimized_scan.main()
    assert "not allowed with argument" in capsys.readouterr().err
