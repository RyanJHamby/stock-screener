"""Tests for checking a trade and for reading holdings. None use the network."""

import json
from datetime import timedelta
from importlib.util import find_spec

import pytest

from stock_signals.brief import ScanError
from stock_signals.check import check_trade
from stock_signals.cli import main
from stock_signals.holdings import normalize, read_holdings
from tests.test_stock_signals import NOW, path, scan  # noqa: F401 (fixtures)

HOLDINGS = normalize(
    [
        {"ticker": "KEPT", "value": 3000, "bought_on": "2026-12-20"},
        {"ticker": "BAD", "shares": "10", "price": "$600.00"},
        {"ticker": "SPAXX**", "value": "$1,000.00"},
    ]
)


def check(scan, action="buy", ticker="NEW", amount=1000, **more):  # noqa: F811
    more.setdefault("holdings", HOLDINGS)
    return check_trade(scan, action, ticker, amount, now=NOW, **more)


def test_a_failed_test_never_supports_a_trade(scan):  # noqa: F811
    result = check(scan)

    assert result["evidence"]["status"] == "buy_signal"
    assert result["verdict"] == "not_supported"
    assert "has not beaten SPY" in result["reasons"][0]
    assert check(scan, "sell", "BAD")["verdict"] == "not_supported"


def test_supported_needs_the_test_the_signal_and_the_limit(scan):  # noqa: F811
    scan["method"]["tested"] = {"passed": True}

    assert check(scan)["verdict"] == "supported"
    assert check(scan, "sell", "BAD")["verdict"] == "supported"
    assert check(scan, ticker="FLAT")["verdict"] == "not_supported"
    assert check(scan, max_weight=10)["verdict"] == "supported"
    assert check(scan, max_weight=9)["verdict"] == "not_supported"


def test_unknown_when_the_scan_cannot_tell(scan):  # noqa: F811
    scan["method"]["tested"] = {"passed": True}
    assert check(scan, ticker="XYZ")["verdict"] == "unknown"
    assert check(scan, holdings=[], max_weight=9)["verdict"] == "unknown"

    late = check_trade(scan, "buy", "NEW", 1, [], now=NOW + timedelta(days=9))
    assert late["verdict"] == "unknown"

    scan["method"]["tested"] = None
    assert check(scan)["verdict"] == "unknown"


def test_effect_on_the_account(scan):  # noqa: F811
    assert check(scan, ticker="KEPT", amount=1000)["effect"] == {
        "account_value": 10000,
        "new_money_needed": 0,
        "weight_before_pct": 30,
        "weight_after_pct": 40,
        "account_loss_if_it_halves_pct": 20,
        "largest_holding_after": {"ticker": "BAD", "weight_pct": 60},
    }
    # 1,000 comes from cash and 10,000 is added to the account.
    added = check(scan, ticker="KEPT", amount=11000)["effect"]
    assert (added["new_money_needed"], added["weight_after_pct"]) == (10000, 70)

    sold = check(scan, "sell", "BAD", 6000)["effect"]
    assert (sold["weight_after_pct"], sold["account_value"]) == (0, 10000)


def test_a_missing_value_is_not_guessed(scan):  # noqa: F811
    result = check(scan, holdings=normalize([{"ticker": "KEPT"}]))

    assert result["effect"] is None
    assert "Give every holding's value" in result["notes"][0]


def test_recent_purchases_are_mentioned(scan):  # noqa: F811
    assert any("last 30 days: KEPT" in note for note in check(scan)["notes"])


@pytest.mark.parametrize(
    "action, ticker, amount",
    [
        ("hold", "NEW", 1),
        ("buy", "", 1),
        ("buy", "NEW", 0),
        ("buy", "NEW", float("nan")),
        ("sell", "NEW", 1),
        ("sell", "BAD", 6001),
    ],
)
def test_impossible_trades_are_refused(scan, action, ticker, amount):  # noqa: F811
    with pytest.raises(ScanError):
        check(scan, action, ticker, amount)


def test_reads_a_broker_style_export(tmp_path):
    file = tmp_path / "positions.csv"
    file.write_text(
        '"Positions for account ...123 as of 12/30/2026"\n\n'
        "Symbol,Description,Qty (Quantity),Price,Mkt Val (Market Value)\n"
        'BRK.B,BERKSHIRE,2,$500.00,"$1,000.00"\n'
        "AAPL,APPLE,1,$270.00,$270.00\n"
        "AAPL,APPLE,1,$270.00,$270.00\n"
        "Cash & Cash Investments,--,--,--,$50.00\n"
        "Account Total,--,--,--,$1590.00\n"
        "The data here is for information only.\n"
    )

    assert [(h["ticker"], h["value"]) for h in read_holdings(str(file))] == [
        ("BRK-B", 1000),
        ("AAPL", 540),
        ("CASH", 50),
    ]


def test_command_shows_the_verdict_first(path, tmp_path, capsys):  # noqa: F811
    file = tmp_path / "mine.csv"
    file.write_text("ticker,value\nKEPT,3000\nCASH,1000\n")
    trade = ["check", "buy", "NEW", "--amount", "500", "--scan", path]

    assert main([*trade, "--holdings", str(file)]) == 0
    text = capsys.readouterr().out
    assert text.startswith("Buy $500.00 of NEW: Not supported by the evidence")
    assert "NEW: 0.0% now, 12.5% after" in text
    assert "Doing nothing is a normal answer" in text

    assert main([*trade, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "not_supported"


def test_today_says_when_there_is_nothing_to_do(path, capsys):  # noqa: F811
    main(["today", "--scan", path, "--holdings", "KEPT,FLAT"])
    text = capsys.readouterr().out
    assert "Nothing to do today" in text
    assert "not a reason to buy on their own" in text

    main(["today", "--scan", path, "--holdings", "KEPT,XYZ"])
    assert "Nothing to do today" not in capsys.readouterr().out


@pytest.mark.skipif(not find_spec("mcp"), reason="needs the mcp package")
@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_agents_can_check_a_trade(path, anyio_backend):  # noqa: F811
    from mcp import Client

    from stock_signals.mcp_server import build_server

    async with Client(build_server(path)) as client:
        result = await client.call_tool(
            "check_trade",
            {
                "action": "buy",
                "ticker": "NEW",
                "amount": 100,
                "holdings": [{"ticker": "CASH", "value": 1000}],
            },
        )
        assert result.structured_content["verdict"] == "not_supported"
        assert result.structured_content["effect"]["weight_after_pct"] == 10
