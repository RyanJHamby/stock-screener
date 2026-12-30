"""The scan must not treat a day that is still trading as a full day."""

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from src.data.finished_days import finished_only, last_finished_day
from src.screening.optimized_batch_processor import OptimizedBatchProcessor


@pytest.mark.parametrize(
    "utc, expected",
    [
        ("2026-12-29 19:49", date(2026, 12, 28)),  # 2:49pm, market open
        ("2026-12-29 21:30", date(2026, 12, 28)),  # 4:30pm, volume not final
        ("2026-12-29 22:17", date(2026, 12, 29)),  # the schedule in winter
        ("2026-07-01 22:17", date(2026, 7, 1)),  # the schedule in summer
        ("2026-12-30 04:00", date(2026, 12, 29)),  # started late, still the 29th
    ],
)
def test_last_finished_day(utc, expected):
    now = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)

    assert last_finished_day(now) == expected


@pytest.mark.parametrize("tz", [None, "America/New_York"])
def test_the_unfinished_day_is_dropped(tz):
    days = pd.date_range("2026-12-24", "2026-12-29", tz=tz)
    bars = pd.DataFrame({"Close": range(len(days))}, days)

    kept = finished_only(bars, date(2026, 12, 28))

    assert kept.index[-1].date() == date(2026, 12, 28)
    assert len(kept) == len(bars) - 1


def test_no_bars_is_not_an_error():
    assert finished_only(pd.DataFrame(), date(2026, 12, 28)).empty


def test_the_scan_leaves_out_the_unfinished_day(tmp_path, monkeypatch):
    processor = OptimizedBatchProcessor(
        cache_dir=str(tmp_path / "cache"), results_dir=str(tmp_path / "results")
    )
    processor.last_day = date(2026, 12, 28)
    days = pd.date_range("2025-12-29", "2026-12-29", tz="America/New_York")
    bars = pd.DataFrame({"Close": [100.0] * (len(days) - 1) + [999.0]}, days)
    monkeypatch.setattr(processor, "_fetch_bars", lambda ticker, years: bars)

    assert processor.fetch_spy_data()
    assert processor.spy_price == 100.0
