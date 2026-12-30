"""The daily check as an MCP server, so agents can call it as a tool."""

from typing import Any, Dict, List, Literal, Optional

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from stock_signals import brief
from stock_signals.check import check_trade as check
from stock_signals.experiment import experiments
from stock_signals.holdings import normalize

INSTRUCTIONS = """Daily US stock signals from a published end-of-day scan.
Call daily_brief once a day with the user's holdings, then explain_stock for detail.
Call check_trade before suggesting any buy or sell, and give its verdict first. If it isn't
"supported", say so plainly, and that doing nothing is a normal answer. Don't suggest trades
just because the user asked for the daily check. Always pass on the warnings, including whether the method beat the market in tests.
These are signals to review, not advice, and nothing here places orders."""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)


def build_server(source: Optional[str] = None) -> MCPServer:
    """An MCP server that reads one scan source."""
    server = MCPServer("stock-signals", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    def daily_brief(
        holdings: Optional[List[str]] = None, limit: int = 10
    ) -> Dict[str, Any]:
        """Today's top buy signals, what changed since the last scan, and which of the
        given holdings (tickers) need attention and why. Holdings are checked locally.
        """
        try:
            return brief.daily_brief(brief.load_scan(source), holdings or [], limit)
        except brief.ScanError as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations=READ_ONLY)
    def explain_stock(ticker: str) -> Dict[str, Any]:
        """Every rule, score part and reason behind one stock's status in the scan."""
        try:
            return brief.explain(brief.load_scan(source), ticker)
        except brief.ScanError as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations=READ_ONLY)
    def check_trade(
        action: Literal["buy", "sell"],
        ticker: str,
        amount: float,
        holdings: Optional[List[Dict[str, Any]]] = None,
        max_weight: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Before any buy or sell: does tested evidence support it, and what would it do
        to the account? amount is in dollars. Each holding has ticker and value in dollars
        (or shares and price), and bought_on (YYYY-MM-DD) if known. Use ticker CASH for
        cash. max_weight is the user's own limit for one stock, in percent."""
        try:
            scan = brief.load_scan(source)
            entries = normalize(holdings or [])
            return check(scan, action, ticker, amount, entries, max_weight)
        except brief.ScanError as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations=READ_ONLY)
    def live_experiments() -> Dict[str, Any]:
        """Baskets being followed live against SPY. Experiments, not recommendations: never
        suggest buying one or its stocks because it is listed here. Give the notice first.
        """
        try:
            return experiments(brief.load_scan(source))
        except brief.ScanError as e:
            raise ToolError(str(e)) from e

    return server
