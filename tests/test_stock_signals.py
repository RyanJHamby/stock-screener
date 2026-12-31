"""Tests for the daily check command and its MCP server. None use the network."""

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec

import pytest

from stock_signals.brief import PUBLISHED, ScanError, daily_brief, explain, load_scan
from stock_signals.cli import main

NOW = datetime(2026, 12, 30, 22, 0, tzinfo=timezone.utc)


def buy(rank, ticker):
    return {
        "rank": rank,
        "ticker": ticker,
        "price": 100.0,
        "score": 90.0,
        "stop_loss": 95.0,
        "reasons": [f"{ticker} is strong"],
    }


@pytest.fixture
def scan():
    method = {
        "id": "trend-template",
        "version": "2026-12-30",
        "tested": {"passed": False, "note": "It trailed SPY."},
    }
    return {
        "schema_version": 1,
        "generated_at": (NOW - timedelta(hours=2)).isoformat(),
        "method": method,
        "settings": {"name": "minervini"},
        "stats": {"universe": 3700},
        "market": {"regime": "Uncertain", "buys_enabled": True, "reasons": []},
        "buys": [buy(1, "NEW"), buy(2, "KEPT")],
        "sells": [{"rank": 1, "ticker": "BAD", "reasons": ["Broke below 50 SMA"]}],
        "rejected": [{"ticker": "ALMOST", "reason": "Score 55 is below 60"}],
        "phases": {
            "1": ["FLAT"],
            "2": ["ALMOST", "KEPT", "NEW"],
            "3": ["TIRED"],
            "4": ["BAD", "BRK-B"],
        },
        "previous": {
            "generated_at": (NOW - timedelta(days=1)).isoformat(),
            "method": method,
            "settings": "minervini",
            "universe": 3710,
            "buys": ["KEPT", "ALMOST", "GONE"],
            "sells": [],
        },
    }


@pytest.fixture
def path(scan, tmp_path):
    file = tmp_path / "scan.json"
    file.write_text(json.dumps(scan))
    return str(file)


def test_holdings_that_need_a_look_come_first(scan):
    tickers = ["kept", " bad ", "brk.b", "TIRED", "FLAT", "ALMOST", "XYZ", "KEPT", ""]
    holdings = daily_brief(scan, tickers, now=NOW)["holdings"]

    assert [(h["ticker"], h["status"], h["needs_attention"]) for h in holdings] == [
        ("BAD", "sell_signal", True),
        ("BRK-B", "downtrend", True),
        ("TIRED", "topping", True),
        ("KEPT", "buy_signal", False),
        ("FLAT", "base", False),
        ("ALMOST", "uptrend", False),
        ("XYZ", "not_covered", False),
    ]
    by_ticker = {h["ticker"]: h for h in holdings}
    assert by_ticker["BAD"]["new_signal"] is True
    assert by_ticker["KEPT"]["new_signal"] is False
    assert by_ticker["ALMOST"]["why"] == ["Score 55 is below 60"]


def test_changes_say_why_a_buy_ended(scan):
    changes = daily_brief(scan, now=NOW)["changes"]

    assert changes["new_buys"] == ["NEW"]
    assert changes["new_sells"] == ["BAD"]
    assert [(e["ticker"], e["status"]) for e in changes["ended_buys"]] == [
        ("ALMOST", "uptrend"),
        ("GONE", "not_covered"),
    ]


def test_limit_shortens_lists_but_not_totals(scan):
    brief = daily_brief(scan, limit=1, now=NOW)

    assert (len(brief["top_buys"]), brief["buys_total"]) == (1, 2)
    assert brief["changes"]["ended_buys_total"] == 2
    assert len(brief["changes"]["ended_buys"]) == 1
    with pytest.raises(ScanError):
        daily_brief(scan, limit=0)


def test_the_test_result_is_always_passed_on(scan):
    assert "has not beaten the market" in daily_brief(scan, now=NOW)["warnings"][0]
    scan["method"]["tested"] = None
    assert "not been backtested" in daily_brief(scan, now=NOW)["warnings"][0]
    scan["method"]["tested"] = {"passed": True}
    assert daily_brief(scan, now=NOW)["warnings"] == []


def test_warns_when_old_closed_or_not_comparable(scan):
    scan["market"].update(buys_enabled=False, reasons=["SPY in Phase 4"])
    scan["previous"]["universe"] = 100
    brief = daily_brief(scan, now=NOW + timedelta(days=5))

    assert brief["stale"] is True
    text = " ".join(brief["warnings"])
    assert "5 days old" in text
    assert "SPY in Phase 4" in text
    assert "other rules or another stock list" in text


def test_a_scan_from_before_these_fields_still_works(scan):
    for field in ("method", "phases", "previous"):
        del scan[field]
    brief = daily_brief(scan, ["BAD", "FLAT"], now=NOW)

    assert brief["changes"] is None
    assert [h["status"] for h in brief["holdings"]] == ["sell_signal", "not_covered"]
    assert brief["holdings"][0]["new_signal"] is None


def test_explain_returns_the_whole_signal(scan):
    assert explain(scan, "new")["signal"] == scan["buys"][0]
    assert explain(scan, "FLAT")["signal"] is None


def test_the_default_is_the_published_scan(scan, path, monkeypatch):
    asked = []

    def fake(request, timeout):
        asked.append(request.full_url)
        return open(path, "rb")

    monkeypatch.delenv("STOCK_SIGNALS_SCAN", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert load_scan() == scan
    assert asked == [PUBLISHED]


def test_unreadable_scans_are_explained(tmp_path):
    newer = tmp_path / "newer.json"
    newer.write_text('{"schema_version": 2}')
    with pytest.raises(ScanError, match="Update stock-signals"):
        load_scan(str(newer))
    with pytest.raises(ScanError, match="can't read"):
        load_scan(str(tmp_path / "missing.json"))


def test_no_saved_scan_yet_is_explained(monkeypatch, capsys):
    def missing(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", missing)
    assert main(["today"]) == 1
    message = capsys.readouterr().err
    assert "no scan has been saved yet" in message
    assert "404" not in message


def test_command_reads_a_holdings_file(path, tmp_path, capsys):
    csv = tmp_path / "mine.csv"
    csv.write_text("Shares,Symbol\n10,BAD\n5,KEPT\n")

    assert main(["today", "--scan", path, "--holdings", str(csv), "--json"]) == 0
    brief = json.loads(capsys.readouterr().out)
    assert brief["output_version"] == 1
    assert [h["ticker"] for h in brief["holdings"]] == ["BAD", "KEPT"]

    assert main(["today", "--scan", path, "--holdings", "BAD,KEPT"]) == 0
    text = capsys.readouterr().out
    assert "! BAD    sell signal (new): Broke below 50 SMA" in text
    assert "1. NEW $100.00, stop $95.00, score 90" in text


def test_command_errors_are_one_line(path, tmp_path, capsys):
    csv = tmp_path / "mine.csv"
    csv.write_text("Shares\n10\n")

    assert main(["today", "--scan", path, "--holdings", str(csv)]) == 1
    assert "needs a ticker or symbol column" in capsys.readouterr().err


@pytest.mark.skipif(not find_spec("mcp"), reason="needs the mcp package")
@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_agents_can_call_the_tools(path, anyio_backend):
    from mcp import Client

    from stock_signals.mcp_server import build_server

    async with Client(build_server(path)) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == {
            "check_trade",
            "daily_brief",
            "explain_stock",
            "live_experiments",
        }
        assert all(tool.annotations.read_only_hint for tool in tools)

        result = await client.call_tool("daily_brief", {"holdings": ["BAD"]})
        assert result.structured_content["holdings"][0]["status"] == "sell_signal"

        failed = await client.call_tool("daily_brief", {"limit": 0})
        assert failed.is_error
