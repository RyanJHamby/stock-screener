"""The live baskets in the scan, and how stock-signals shows them. No network."""

import json
from datetime import date

import pandas as pd
import pytest

import run_optimized_scan
from src.experiments import live_experiments
from stock_signals.check import check_trade
from stock_signals.cli import main
from stock_signals.experiment import experiments
from tests.test_settings_and_output import run_scan  # noqa: F401 (a fixture)
from tests.test_stock_signals import NOW, scan  # noqa: F401 (a fixture)

DAYS = pd.bdate_range("2026-12-29", periods=4)
CLOSES = {"A": [9.0, 10, 11, 99], "B": [9.0, 10, 10, 99], "SPY": [99.0, 100, 101, 999]}


def download(tickers, start):
    assert tickers == {"A", "B", "SPY"}
    return pd.concat({"Close": pd.DataFrame(CLOSES, DAYS)}, axis=1)


@pytest.fixture
def folder(tmp_path):
    basket = {
        "id": "profitable-basket",
        "status": "experiment",
        "created": "2026-12-29",
        "weights": {"A": 0.5, "B": 0.5},
    }
    (tmp_path / "2026-12-29.json").write_text(json.dumps(basket))
    return tmp_path


def test_the_record_uses_finished_days_only(folder):
    (found,) = live_experiments(date(2026, 12, 31), folder, download)

    record = found["record"]
    assert (record["from"], record["through"]) == ("2026-12-30", "2026-12-31")
    assert record["return"] == pytest.approx(1.05 * 0.999 - 1)
    assert record["spy_return"] == pytest.approx(0.01)
    assert found["tested"]["passed"] is False


def test_nothing_is_downloaded_before_the_first_return(folder):
    (found,) = live_experiments(date(2026, 12, 29), folder, pytest.fail)

    assert found["record"] is None and found["error"] is None


def test_a_failed_download_does_not_stop_the_scan(folder):
    def broken(tickers, start):
        raise OSError("no network")

    (found,) = live_experiments(date(2026, 12, 31), folder, broken)

    assert found["record"] is None
    assert "could not be worked out" in found["error"]


def test_the_scan_adds_experiments_only_when_asked(run_scan, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        run_optimized_scan, "live_experiments", lambda last_day: [{"id": "x"}]
    )

    def saved(*args):
        return json.loads((run_scan(*args) / "latest_scan.json").read_text())

    assert saved()["experiments"] == []
    assert saved("--experiments")["experiments"] == [{"id": "x"}]


def test_the_view_says_it_is_not_a_recommendation(
    scan, folder, tmp_path, capsys
):  # noqa: F811
    scan["experiments"] = live_experiments(date(2026, 12, 31), folder, download)
    path = tmp_path / "scan.json"
    path.write_text(json.dumps(scan))

    assert main(["experiment", "--scan", str(path)]) == 0

    text = capsys.readouterr().out
    assert text.startswith("Experiment, not a recommendation")
    assert "Return: +4.9%, SPY +1.0%" in text
    assert "Less than a year" in text


def test_scans_without_experiments_still_read(scan):  # noqa: F811
    assert experiments(scan)["experiments"] == []


def test_being_in_the_basket_does_not_support_a_trade(scan, folder):  # noqa: F811
    scan["method"]["tested"] = {"passed": True}
    scan["experiments"] = live_experiments(date(2026, 12, 31), folder, download)

    result = check_trade(scan, "buy", "A", 100, [], now=NOW)

    assert result["verdict"] == "unknown"
