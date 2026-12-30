"""Tests for the settings file and the JSON and CSV output."""

import csv
import json
import sys

import numpy as np
import pandas as pd
import pytest

import run_optimized_scan
from src.reporting import describe_fundamentals
from src.settings import DEFAULTS, load_settings
from tests.test_missing_fundamentals import fundamentals

INDEX = pd.bdate_range(end="2026-12-24", periods=260)


def write(path, text):
    path.write_text(text)
    return str(path)


def test_shipped_file_holds_the_defaults():
    assert load_settings("scan_settings.toml") == DEFAULTS
    assert DEFAULTS.name == "minervini"


def test_a_changed_limit_is_labelled_custom(tmp_path):
    settings = load_settings(write(tmp_path / "s.toml", "min_buy_score = 80"))

    assert settings.min_buy_score == 80
    assert settings.to_dict()["name"] == "custom"


def test_command_line_beats_the_file(tmp_path):
    path = write(tmp_path / "s.toml", "min_price = 20.0")

    assert load_settings(path, min_price=None).min_price == 20
    assert load_settings(path, min_price=9.0).min_price == 9


@pytest.mark.parametrize(
    "text",
    [
        "min_scroe = 80",
        "min_criteria = 9",
        "min_criteria = 7.5",
        'min_price = "5"',
        "min_stop_pct = 12.0",
        "not toml",
    ],
)
def test_bad_settings_are_refused(tmp_path, text):
    with pytest.raises(ValueError):
        load_settings(write(tmp_path / "s.toml", text))


def test_missing_figures_are_named():
    described = describe_fundamentals(fundamentals(eps_yoy_change=float("nan")))

    assert described["missing"] == ["eps_yoy_change"]
    assert describe_fundamentals({})["source"] is None


def price_frame(start, end):
    close = pd.Series(np.linspace(start, end, 260), index=INDEX)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000,
        }
    )


@pytest.fixture
def run_scan(tmp_path, monkeypatch, mocker):
    """Run the whole scan on three made-up stocks, without a network."""
    prices = {
        "SPY": price_frame(90, 100),
        "UP": price_frame(50, 150),
        "SLOW": price_frame(75, 100),
        "DOWN": price_frame(150, 60),
    }
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(
        run_optimized_scan.USStockUniverseFetcher,
        "fetch_universe",
        return_value=["UP", "SLOW", "DOWN"],
    )
    mocker.patch(
        "src.data.fetcher.YahooFinanceFetcher.fetch_price_history",
        side_effect=lambda ticker, **_: prices[ticker],
    )
    mocker.patch(
        "src.screening.optimized_batch_processor.fetch_quarterly_financials",
        return_value=fundamentals(eps_yoy_change=None),
    )

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["scan", "--delay", "0.01", *args])
        run_optimized_scan.main()
        return tmp_path / "data" / "daily_scans"

    return run


def test_scan_writes_json_csv_and_text(run_scan):
    folder = run_scan()
    text = (folder / "latest_scan.json").read_text()
    scan = json.loads(text, parse_constant=pytest.fail)

    assert scan["schema_version"] == 1
    assert scan["settings"]["name"] == "minervini"
    assert scan["stats"]["analyzed"] == 3
    assert "UP" in [buy["ticker"] for buy in scan["buys"]]
    assert [sell["ticker"] for sell in scan["sells"]] == ["DOWN"]

    buy = next(b for b in scan["buys"] if b["ticker"] == "UP")
    assert buy["price"] == 150
    assert buy["stop_loss"] < buy["price"] < buy["target"]
    assert len(buy["criteria"]) == 8
    assert sum(c["passed"] for c in buy["criteria"]) == buy["criteria_passed"]
    assert buy["fundamentals"]["missing"] == ["eps_yoy_change"]
    assert sum(buy["score_parts"].values()) == pytest.approx(buy["score"], abs=0.1)

    dated = list(folder.glob("scan_*.json"))
    assert [path.read_text() for path in dated] == [text]
    with open(folder / "latest_buys.csv") as f:
        rows = list(csv.DictReader(f))
    assert [row["ticker"] for row in rows] == [b["ticker"] for b in scan["buys"]]
    assert "Settings: minervini" in (folder / "latest_optimized_scan.txt").read_text()


def test_settings_file_changes_the_scan(run_scan, tmp_path):
    path = write(tmp_path / "s.toml", "min_buy_score = 125\ntarget_pct = 10.0")
    scan = json.loads((run_scan("--settings", path) / "latest_scan.json").read_text())

    assert scan["settings"]["name"] == "custom"
    assert scan["buys"] == []
    rejected = {r["ticker"]: r["reason"] for r in scan["rejected"]}
    assert "is below 125" in rejected["UP"]
