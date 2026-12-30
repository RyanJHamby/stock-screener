"""The stock-signals command."""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

from stock_signals.brief import ScanError, daily_brief, explain, load_scan


def read_holdings(value: Optional[str]) -> List[str]:
    """Tickers from a list such as AAPL,NKE or from a CSV file's ticker column."""
    if not value:
        return []
    if not value.lower().endswith(".csv"):
        return value.split(",")
    try:
        with open(Path(value), newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except OSError as e:
        raise ScanError(f"can't read {value}: {e}") from e
    for row in rows:
        for name, cell in row.items():
            if (name or "").strip().lower() in ("ticker", "symbol"):
                break
        else:
            raise ScanError(f"{value} needs a ticker or symbol column")
        column = name
        return [row[column] or "" for row in rows]
    return []


def _status(entry: Dict) -> str:
    return entry["status"].replace("_", " ")


def as_text(brief: Dict) -> str:
    """The brief for reading. Scripts should use --json."""
    lines = [f"Scan from {brief['as_of']}. Market: {brief['market']['regime']}"]
    lines += [f"Note: {warning}" for warning in brief["warnings"]]
    if brief["holdings"]:
        lines += ["", "Your holdings"]
        for holding in brief["holdings"]:
            mark = "!" if holding["needs_attention"] else " "
            new = " (new)" if holding["new_signal"] else ""
            why = "; ".join(holding["why"][:3])
            lines.append(f"{mark} {holding['ticker']:6} {_status(holding)}{new}: {why}")
    changes = brief["changes"]
    if changes:
        lines += ["", f"Since {changes['since']}"]
        for key, label in (("new_buys", "New buys"), ("new_sells", "New sells")):
            names = ", ".join(changes[key]) or "none"
            lines.append(f"  {label} ({changes[key + '_total']}): {names}")
        lines.append(f"  No longer buys ({changes['ended_buys_total']}):")
        for entry in changes["ended_buys"]:
            lines.append(f"    {entry['ticker']}: {_status(entry)}, {entry['why'][0]}")
    shown = len(brief["top_buys"])
    lines += ["", f"Top buy signals ({shown} of {brief['buys_total']})"]
    for buy in brief["top_buys"]:
        price = "?" if buy["price"] is None else f"${buy['price']:.2f}"
        stop = "" if buy["stop_loss"] is None else f", stop ${buy['stop_loss']:.2f}"
        lines.append(
            f"  {buy['rank']}. {buy['ticker']} {price}{stop}, score {buy['score']:g}"
        )
        lines += [f"     {reason}" for reason in buy["reasons"][:3]]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Command line options."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--scan", help="path or URL of a scan JSON (default: the newest published one)"
    )
    parser = argparse.ArgumentParser(
        prog="stock-signals", description="Reads a finished scan. Never places orders."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    today = commands.add_parser(
        "today", parents=[common], help="signals, changes and holdings"
    )
    today.add_argument("--holdings", help="AAPL,NKE or a CSV with a ticker column")
    today.add_argument("--limit", type=int, default=10, help="stocks per list")
    today.add_argument("--json", action="store_true", help="JSON for scripts")
    stock = commands.add_parser(
        "stock", parents=[common], help="everything about one stock, as JSON"
    )
    stock.add_argument("ticker")
    commands.add_parser("mcp", parents=[common], help="run the MCP server for agents")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Run the command. Returns the exit code."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "mcp":
            try:
                from stock_signals.mcp_server import build_server
            except ImportError:
                raise ScanError('the MCP server needs: pip install "mcp>=2,<3"')
            build_server(args.scan).run()
        elif args.command == "stock":
            print(json.dumps(explain(load_scan(args.scan), args.ticker), indent=1))
        else:
            holdings = read_holdings(args.holdings)
            brief = daily_brief(load_scan(args.scan), holdings, args.limit)
            print(json.dumps(brief, indent=1) if args.json else as_text(brief))
    except ScanError as e:
        print(f"stock-signals: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
