"""The stock-signals command."""

import argparse
import json
import sys
from typing import Dict, List, Optional

from stock_signals.brief import ScanError, daily_brief, explain, load_scan
from stock_signals.check import check_trade
from stock_signals.experiment import experiments, experiments_as_text
from stock_signals.holdings import CASH, read_holdings


def _status(entry: Dict) -> str:
    return entry["status"].replace("_", " ")


def as_text(brief: Dict) -> str:
    """The brief for reading. Scripts should use --json."""
    lines = [f"Scan from {brief['as_of']}. Market: {brief['market']['regime']}"]
    lines += [f"Note: {warning}" for warning in brief["warnings"]]
    if brief["holdings"]:
        lines += ["", "Your holdings"]
        if not any(holding["needs_attention"] for holding in brief["holdings"]):
            unseen = any(h["status"] == "not_covered" for h in brief["holdings"])
            lines.append(
                "  No sell signals or downtrends in the ones the scan covers."
                if unseen
                else "  No sell signals or downtrends. Nothing to do today."
            )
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
    tested = (brief["method"] or {}).get("tested") or {}
    caution = "" if tested.get("passed") else ", not a reason to buy on their own"
    lines += ["", f"Top buy signals ({shown} of {brief['buys_total']}){caution}"]
    for buy in brief["top_buys"]:
        price = "?" if buy["price"] is None else f"${buy['price']:.2f}"
        stop = "" if buy["stop_loss"] is None else f", stop ${buy['stop_loss']:.2f}"
        lines.append(
            f"  {buy['rank']}. {buy['ticker']} {price}{stop}, score {buy['score']:g}"
        )
        lines += [f"     {reason}" for reason in buy["reasons"][:3]]
    return "\n".join(lines)


VERDICTS = {
    "supported": "Supported by a tested method",
    "not_supported": "Not supported by the evidence",
    "unknown": "Can't say",
}


def check_as_text(check: Dict) -> str:
    """The trade check for reading. Scripts should use --json."""
    trade = f"{check['action'].title()} ${check['amount']:,.2f} of {check['ticker']}"
    lines = [f"{trade}: {VERDICTS[check['verdict']]}"]
    lines += [f"  {reason}" for reason in check["reasons"]]
    if check["verdict"] != "supported":
        lines.append(f"  {check['alternative']}")
    effect = check["effect"]
    if effect:
        largest = effect["largest_holding_after"]
        lines += [
            "",
            "Your account",
            f"  {check['ticker']}: {effect['weight_before_pct']}% now, "
            f"{effect['weight_after_pct']}% after",
            f"  If it halved after that, the account would lose "
            f"{effect['account_loss_if_it_halves_pct']}%",
            f"  Largest holding after: {largest['ticker']}, {largest['weight_pct']}%",
        ]
        if effect["new_money_needed"]:
            lines.append(f"  New money needed: ${effect['new_money_needed']:,.2f}")
    method = check["evidence"]["method"] or {}
    if (method.get("tested") or {}).get("results"):
        lines += ["", f"Test results: {method['tested']['results']}"]
    if check["scan_stop_loss"]:
        lines += ["", f"The scan's stop: ${check['scan_stop_loss']:.2f}"]
    if check["notes"]:
        lines += [""] + check["notes"]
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
    check = commands.add_parser(
        "check", parents=[common], help="check a trade before you make it"
    )
    check.add_argument("action", choices=["buy", "sell"])
    check.add_argument("ticker")
    check.add_argument("--amount", type=float, required=True, help="dollars")
    check.add_argument("--holdings", help="a CSV, such as your broker's export")
    check.add_argument(
        "--max-weight", type=float, help="most of the account in one stock, percent"
    )
    check.add_argument("--json", action="store_true", help="JSON for scripts")
    stock = commands.add_parser(
        "stock", parents=[common], help="everything about one stock, as JSON"
    )
    stock.add_argument("ticker")
    experiment = commands.add_parser(
        "experiment", parents=[common], help="live experiments and their record"
    )
    experiment.add_argument("--json", action="store_true", help="JSON for scripts")
    commands.add_parser("mcp", parents=[common], help="run the MCP server for agents")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Run the command. Returns the exit code."""
    args = build_parser().parse_args(argv)
    # Some Windows consoles can't show the symbols in a scan's reasons.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        if args.command == "mcp":
            try:
                from stock_signals.mcp_server import build_server
            except ImportError:
                raise ScanError('the MCP server needs: pip install "mcp>=2,<3"')
            build_server(args.scan).run()
        elif args.command == "stock":
            print(json.dumps(explain(load_scan(args.scan), args.ticker), indent=1))
        elif args.command == "experiment":
            result = experiments(load_scan(args.scan))
            print(
                json.dumps(result, indent=1)
                if args.json
                else experiments_as_text(result)
            )
        elif args.command == "check":
            holdings = read_holdings(args.holdings)
            result = check_trade(
                load_scan(args.scan),
                args.action,
                args.ticker,
                args.amount,
                holdings,
                args.max_weight,
            )
            print(json.dumps(result, indent=1) if args.json else check_as_text(result))
        else:
            holdings = [h["ticker"] for h in read_holdings(args.holdings)]
            tickers = [ticker for ticker in holdings if ticker != CASH]
            brief = daily_brief(load_scan(args.scan), tickers, args.limit)
            print(json.dumps(brief, indent=1) if args.json else as_text(brief))
    except ScanError as e:
        print(f"stock-signals: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
