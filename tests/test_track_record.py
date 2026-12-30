"""Tests for scripts/score_track_record.py, on made-up prices."""

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from scripts import score_track_record as tr

SESSIONS = pd.bdate_range("2026-10-05", periods=30)  # Monday; treats every weekday as open


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def bars(closes, sessions=SESSIONS, **changes):
    """Flat bars at each close; changes maps a column to {position: value}."""
    closes = [float(c) for c in closes]
    frame = pd.DataFrame(
        {c: closes for c in ("Open", "High", "Low", "Close", "Adj Close")},
        index=sessions[: len(closes)],
    )
    frame["Stock Splits"] = 0.0
    for column, values in changes.items():
        for position, value in values.items():
            frame.iloc[position, frame.columns.get_loc(column.replace("_", " "))] = float(value)
    return frame


def pick(ticker="AAA", stop=90.0, price=100.0):
    kind = dict.fromkeys(("stop_distance_pct", "above_50sma_pct", "rs"), 1.0)
    kind |= {"vcp": False, "missing_revenue": False, "spy_phase": 1}
    return {"rank": 1, "ticker": ticker, "score": 80.0, "stop": stop, "price": price, **kind}


def report(generated="2026-10-05 17:00", picks=None):
    when = utc(generated)
    return tr.Report("r.txt", when, when, picks or [pick()])


def score(stock, the_pick=None, spy=None):
    """Score one pick reported on Monday, entered at Tuesday's open."""
    prices = {"SPY": bars([100] * 30) if spy is None else spy}
    if stock is not None:
        prices["AAA"] = stock
    rows = tr.score_pick(the_pick or pick(), report(), SESSIONS[1], SESSIONS, prices)
    return {row["days"]: row for row in rows}


# Reading reports


def test_reads_a_real_report():
    path = Path(tr.ROOT, "data/daily_scans/optimized_scan_20260901_173052.txt")
    parsed = tr.parse_report(path)
    assert parsed.generated == utc("2026-09-01 17:30:52")
    assert parsed.started < parsed.generated
    assert len(parsed.picks) == 50
    first = parsed.picks[0]
    assert (first["rank"], first["ticker"], first["score"]) == (1, "ET", 120.1)
    assert first["stop"] == 20.86
    assert first["price"] == pytest.approx(21.60)
    assert (first["above_50sma_pct"], first["rs"], first["vcp"]) == (7.7, 0.418, True)
    assert first["spy_phase"] == 2 and not first["missing_revenue"]


def test_every_saved_report_parses():
    reports = tr.load_reports(tr.ROOT / "data/daily_scans")
    assert len(reports) >= 83
    for r in reports:
        assert [p["rank"] for p in r.picks] == list(range(1, len(r.picks) + 1))
        assert all(p["stop"] and p["price"] > p["stop"] for p in r.picks), r.name


def test_report_without_buys(tmp_path):
    path = tmp_path / "optimized_scan_20261005_170000.txt"
    path.write_text("Generated: 2026-10-05 17:00:00\nNo buys\n")
    assert tr.parse_report(path).picks == []


# When a pick could first be bought


@pytest.mark.parametrize(
    "generated, session",
    [
        ("2026-10-05 17:30", 1),  # during Monday's session: Tuesday's open
        ("2026-10-06 02:45", 1),  # Monday evening in New York: Tuesday's open
        ("2026-10-06 11:00", 1),  # 7:00 on Tuesday: that day's open
        ("2026-10-06 13:20", 2),  # 9:20 is too close to the open
        ("2026-10-09 20:00", 5),  # Friday: Monday's open
    ],
)
def test_entry_is_the_first_open_after_the_report(generated, session):
    assert tr.entry_session(utc(generated), SESSIONS) == SESSIONS[session]


def test_newest_report_wins_and_gaps_are_listed():
    friday, sunday = report("2026-10-09 17:00"), report("2026-10-11 17:00")
    late, future = report("2026-10-13 17:00"), report("2026-12-01 17:00")
    chosen, waiting = tr.reports_by_entry([friday, sunday, late, future], SESSIONS[:9])
    assert chosen == {SESSIONS[5]: sunday, SESSIONS[7]: late}
    assert waiting == [future]
    assert tr.missing_sessions(chosen, SESSIONS[:9]) == [SESSIONS[6], SESSIONS[8]]


# Scoring


def test_return_runs_from_entry_open_to_close_of_nth_session():
    stock = bars([100] * 5 + [110] + [120] * 24)  # entry is position 1, day 5 is position 5
    rows = score(stock, spy=bars([100] * 5 + [102] * 25))
    assert rows[5]["return_pct"] == pytest.approx(10)
    assert rows[5]["spy_pct"] == pytest.approx(2)
    assert rows[5]["exit"] == SESSIONS[5]
    assert rows[20]["return_pct"] == pytest.approx(20)
    assert rows[60]["status"] == "pending"
    assert rows["latest"]["exit"] == SESSIONS[-1]


def test_stop_hit_is_counted_even_if_the_stock_recovers():
    row = score(bars([100] * 30, Low={3: 89}))[5]
    assert row["stop_hit"]
    assert row["return_pct"] == pytest.approx(0)
    assert row["return_with_stop_pct"] == pytest.approx(-10)


def test_gap_below_the_stop_exits_at_the_open():
    row = score(bars([100, 100, 100, 70, 70, 70] + [70] * 24))[5]
    assert row["return_with_stop_pct"] == pytest.approx(-30)


def test_stop_hit_after_the_window_does_not_count():
    rows = score(bars([100] * 30, Low={6: 80}))
    assert not rows[5]["stop_hit"]
    assert rows[20]["stop_hit"]


def test_stop_follows_a_later_split():
    # 2-for-1 on position 3: history is already halved, the printed $90 stop is not.
    stock = bars([50] * 30, Stock_Splits={3: 2})
    row = score(stock)[5]
    assert row["status"] == "scored"
    assert not row["stop_hit"]
    assert row["return_pct"] == pytest.approx(0)


def test_split_missing_from_yahoo_is_applied_once():
    prices = {"AAA": bars([100] * 3 + [25] * 27)}
    fix = [("AAA", f"{SESSIONS[3]:%Y-%m-%d}", 4)]
    tr.add_missing_splits(prices, fix)
    tr.add_missing_splits(prices, fix)
    row = score(prices["AAA"])[5]
    assert row["return_pct"] == pytest.approx(0) and not row["stop_hit"]


def test_big_moves_are_listed():
    prices = {"SPY": bars([100] * 30), "AAA": bars([100] * 3 + [25] * 27)}
    frame = tr.score_all({SESSIONS[1]: report()}, SESSIONS, prices, [])
    assert tr.big_moves(frame, prices) == [f"AAA {SESSIONS[3]:%Y-%m-%d} -75%"]


def test_split_the_report_already_saw_is_ignored():
    row = score(bars([100] * 30, Stock_Splits={0: 2}))[5]
    assert row["status"] == "scored" and not row["stop_hit"]


def test_dividends_count():
    # $5 paid on position 3 lowers the adjusted price of the days before it.
    stock = bars([100, 100, 100] + [95] * 27, Adj_Close={0: 95, 1: 95, 2: 95})
    assert score(stock)[5]["return_pct"] == pytest.approx(0)


def test_unusable_prices_are_reported_not_dropped():
    assert score(None)[5]["status"] == "no_prices"
    assert score(bars([9] * 30))[5]["status"] == "price_mismatch"


def test_stock_that_stops_trading_is_scored_at_its_last_close():
    row = score(bars([100, 100, 100, 60]))[5]
    assert row["status"] == "scored" and row["ended_early"]
    assert row["return_pct"] == pytest.approx(-40)


# Totals


def test_repeats_versions_and_summary():
    prices = {"SPY": bars([100] * 30), "AAA": bars([100] * 6 + [90] * 24)}
    chosen = {SESSIONS[i]: report(f"{SESSIONS[i - 1]:%Y-%m-%d} 17:00") for i in (1, 2, 6)}
    versions = [(utc("2026-01-01"), "old1234"), (utc("2026-10-08"), "new5678")]
    frame = tr.score_all(chosen, SESSIONS, prices, versions)
    five = frame[frame["days"] == 5]
    assert list(five["repeat"]) == [False, True, False]  # window 1-5 is closed at 6
    assert list(five["version"].str[:7]) == ["old1234", "old1234", "new5678"]
    assert list(frame[frame["days"] == "latest"]["repeat"]) == [False, True, True]
    stats = tr.summarize(five)
    assert stats["scored"] == 3
    assert stats["losers"] == pytest.approx(100 / 3)  # only the pick from session 2 fell
    text = tr.render(frame, chosen, [], list(chosen.values()), SESSIONS)
    assert "old1234 (2026-01-01)" in text
    assert "3 of 29 trading sessions" in text


def test_a_running_session_is_not_used():
    assert tr.last_complete_day(utc("2026-10-06 16:00")) == SESSIONS[0]
    assert tr.last_complete_day(utc("2026-10-06 21:30")) == SESSIONS[1]
