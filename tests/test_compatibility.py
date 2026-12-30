"""What people and scripts already rely on. If a test here fails, the change breaks
someone: keep the old name working and add the new one beside it."""

import json
import re
import sys

import pytest

import run_optimized_scan
from scripts.score_track_record import parse_report
from src.reporting import CSV_FIELDS, SCHEMA_VERSION
from tests.test_settings_and_output import run_scan  # noqa: F401 (a fixture)

FLAGS = """--workers --delay --conservative --aggressive --resume --clear-progress
--test-mode --min-price --min-volume --settings --use-fmp --use-equibles
--git-storage""".split()

SCAN = """schema_version generated_at settings data_sources stats market buys sells
rejected""".split()
BUY = """rank ticker price score score_parts criteria_passed criteria rs_slope
stop_loss target risk_reward breakout_price entry_quality vcp reasons
fundamentals""".split()
SELL = """rank ticker price score severity phase breakdown_level rs_slope
reasons""".split()
CSV = """rank ticker price score criteria_passed rs_slope stop_loss target
risk_reward breakout_price""".split()


def test_every_flag_still_exists(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["scan", "--help"])
    with pytest.raises(SystemExit):
        run_optimized_scan.main()
    assert set(FLAGS) <= set(re.findall(r"--[a-z-]+", capsys.readouterr().out))


def test_every_file_and_field_still_exists(run_scan):  # noqa: F811
    folder = run_scan()
    names = {re.sub(r"\d{8}_\d{6}", "DATE", path.name) for path in folder.iterdir()}
    assert {
        "optimized_scan_DATE.txt",
        "latest_optimized_scan.txt",
        "scan_DATE.json",
        "latest_scan.json",
        "latest_buys.csv",
    } <= names

    scan = json.loads((folder / "latest_scan.json").read_text())
    assert scan["schema_version"] == SCHEMA_VERSION == 1
    assert set(SCAN) <= set(scan)
    assert set(BUY) <= set(scan["buys"][0])
    assert set(SELL) <= set(scan["sells"][0])
    assert CSV_FIELDS[: len(CSV)] == CSV


def test_the_text_report_can_still_be_parsed(run_scan):  # noqa: F811
    folder = run_scan()
    report = parse_report(folder / "latest_optimized_scan.txt")
    buys = json.loads((folder / "latest_scan.json").read_text())["buys"]

    assert [pick["ticker"] for pick in report.picks] == [b["ticker"] for b in buys]
    for pick, buy in zip(report.picks, buys):
        assert pick["stop"] == pytest.approx(buy["stop_loss"], abs=0.01)
        assert pick["price"] == pytest.approx(buy["price"], abs=0.02)


def test_a_scan_records_the_one_before_it(run_scan):  # noqa: F811
    first = json.loads((run_scan() / "latest_scan.json").read_text())
    second = json.loads((run_scan() / "latest_scan.json").read_text())

    assert first["previous"] is None
    assert second["previous"]["generated_at"] == first["generated_at"]
    assert second["previous"]["buys"] == [buy["ticker"] for buy in first["buys"]]
    assert sum(len(tickers) for tickers in first["phases"].values()) == 3
