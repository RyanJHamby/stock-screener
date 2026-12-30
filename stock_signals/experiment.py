"""Live experiments in a scan. They are records to follow, not recommendations."""

from typing import Any, Dict, List

from stock_signals.brief import OUTPUT_VERSION

NOTICE = "Experiment, not a recommendation. It has not passed its test against SPY."
YEAR = 252  # trading days


def _progress(experiment: Dict) -> str:
    record = experiment["record"]
    if experiment.get("error"):
        return experiment["error"]
    if record is None:
        return "No returns yet. It counts from the first close after it was fixed."
    if record["sessions"] < YEAR:
        return "Less than a year of data, so this doesn't show whether it works."
    return "One record can still be luck."


def experiments(scan: Dict) -> Dict[str, Any]:
    """Every live experiment, with its record against SPY so far."""
    return {
        "output_version": OUTPUT_VERSION,
        "as_of": scan["generated_at"],
        "notice": NOTICE,
        "experiments": [
            {**experiment, "progress": _progress(experiment)}
            for experiment in scan.get("experiments") or []
        ],
    }


def experiments_as_text(result: Dict) -> str:
    """The experiments for reading. Scripts should use --json."""
    lines: List[str] = [result["notice"]]
    if not result["experiments"]:
        return "\n".join(lines + ["", "This scan has no live experiments."])
    for experiment in result["experiments"]:
        lines += ["", f"{experiment['name']} (fixed {experiment['basket_from']})"]
        record = experiment["record"]
        if record:
            lines += [
                f"  {record['from']} to {record['through']}, "
                f"{record['sessions']} trading days",
                f"  Return: {record['return']:+.1%}, SPY {record['spy_return']:+.1%}",
                f"  Worst drop: {record['worst_drop']:.1%}, "
                f"SPY {record['spy_worst_drop']:.1%}",
            ]
        lines.append(f"  {experiment['progress']}")
        weights = sorted(experiment["weights"].items(), key=lambda item: -item[1])
        largest = ", ".join(f"{ticker} {weight:.0%}" for ticker, weight in weights[:5])
        lines.append(f"  {len(weights)} stocks. Largest at the start: {largest}")
        tested = experiment["tested"]
        if tested:
            lines.append(
                f"  In its test: {tested['annual_return']:.1%} a year, SPY "
                f"{tested['spy_annual_return']:.1%}. {tested['note']}"
            )
            lines.append(f"  Details: {tested['results']}")
    return "\n".join(lines)
