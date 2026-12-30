"""Tests for reading profitability from filings and backtesting it. No network."""

import numpy as np
import pandas as pd
import pytest

from scripts import backtest_profitability as backtest
from src.filings import PRETAX, fetch_facts, pick_profitable, profitability


def row(year, value, filed, form="10-K", start=True):
    entry = {"end": f"{year}-12-31", "val": value, "filed": filed, "form": form}
    return entry | ({"start": f"{year}-01-01"} if start else {})


def company(pretax, equity, shares):
    gaap = {
        PRETAX[0]: {"units": {"USD": pretax}},
        "StockholdersEquity": {"units": {"USD": equity}},
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": shares}},
    }
    return {"facts": {"us-gaap": gaap}}


@pytest.fixture
def facts():
    return company(
        [
            row(2019, 10, "2020-02-01"),
            row(2020, 30, "2021-02-01"),
            row(2020, 99, "2021-08-01", "10-K/A"),
        ],
        [row(2019, 100, "2020-02-01", start=False), row(2020, 100, "2021-02-01", start=False)],
        [row(2019, 5, "2020-02-01"), row(2020, 6, "2021-02-01")],
    )


def test_only_filings_public_by_the_day_count(facts):
    on = lambda day: profitability(facts, pd.Timestamp(day))
    assert on("2020-01-31") is None
    assert on("2021-02-01")["profitability"] == pytest.approx(0.10)
    assert on("2021-06-30")["profitability"] == pytest.approx(0.30)
    assert on("2021-09-01")["profitability"] == pytest.approx(0.99)


def test_old_reports_and_negative_equity_are_left_out(facts):
    assert profitability(facts, pd.Timestamp("2023-06-30")) is None
    facts["facts"]["us-gaap"]["StockholdersEquity"]["units"]["USD"][1]["val"] = -5
    assert profitability(facts, pd.Timestamp("2021-06-30")) is None


def test_quarterly_figures_are_not_taken_for_annual_ones(facts):
    quarter = {
        "start": "2020-10-01",
        "end": "2020-12-31",
        "val": 7,
        "filed": "2021-02-02",
        "form": "10-K",
    }
    facts["facts"]["us-gaap"][PRETAX[0]]["units"]["USD"].append(quarter)
    assert profitability(facts, pd.Timestamp("2021-06-30"))["profitability"] == pytest.approx(0.30)


def test_weights_use_split_adjusted_value_and_count_a_company_once():
    companies = pd.DataFrame(
        {
            "cik": [1, 2, 2, 3],
            "profitability": [0.5, 0.4, 0.4, 0.1],
            "shares": [100.0, 100.0, 100.0, 100.0],
            "shares_filed": ["2020-02-01"] * 4,
            "year_end": ["2019-12-31"] * 4,
        },
        index=["ONE", "TWOA", "TWOB", "LOW"],
    )
    days = pd.to_datetime(["2020-01-02", "2020-06-01"])
    # Only the split after the filing changes the share count.
    splits = pd.DataFrame({"ONE": [3.0, 2.0]}, index=days)
    weights = pick_profitable(companies, pd.Series(10.0, companies.index), splits, share=0.67)
    assert weights.to_dict() == pytest.approx({"ONE": 2 / 3, "TWOA": 1 / 6, "TWOB": 1 / 6})


def test_sec_needs_a_contact(monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    with pytest.raises(RuntimeError, match="SEC_CONTACT"):
        fetch_facts(320193)


def test_backtest_runs_end_to_end():
    days = pd.bdate_range("2011-01-03", "2017-12-29")
    rng = np.random.default_rng(0)
    names = [f"S{i}" for i in range(20)] + ["SPY"]
    drift = np.append(np.arange(20) * 5e-5, 1e-4)
    closes = pd.DataFrame(
        50 * np.exp((rng.normal(0, 0.01, (len(days), 21)) + drift).cumsum(0)), days, names
    )
    ends = backtest.june_ends(days)
    ids = {name: i for i, name in enumerate(names[:20])}
    figure = lambda i: {
        "year_end": "",
        "shares_filed": "2010-01-01",
        "shares": 1.0,
        "profitability": i / 20,
    }
    known = {(i, end): figure(i) for i in range(20) for end in ends}
    members = {end: set(names[:20]) for end in ends}
    report = backtest.run(closes, closes, closes * 0, members, ids, known)
    assert set(report["coverage"].values()) == {1.0}
    assert len(ends) == 7 and report["2016_on"]["profitable"]["cost_0.0010"]["cagr"] > 0
    assert report["passed"] == all(report["checks"].values())
