"""The daily check as an MCP server, so agents can call it as a tool."""

from typing import Any, Dict, List, Optional

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from stock_signals import brief

INSTRUCTIONS = """Daily US stock signals from a published end-of-day scan.
Call daily_brief once a day with the user's holdings, then explain_stock for detail.
Always pass on the warnings, including whether the method beat the market in tests.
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

    return server
