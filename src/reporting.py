"""Machine-readable scan output: one JSON file per scan and a CSV of the buys."""

import csv
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from src.data.fundamentals_fetcher import get_metric
from src.experiments import RESULTS
from src.settings import Settings

# Raise this when a field is renamed, removed or changes meaning. Adding is fine.
SCHEMA_VERSION = 1

# What made the picks, and how it did when tested. See docs/OUTPUT_FORMAT.md.
METHOD = {
    "id": "trend-template",
    # The date the scoring last changed. Scores are only comparable within one.
    "version": "2026-12-30",
    "tested": {
        "passed": False,
        "period": "2016-01-01 to 2026-12-30",
        "annual_return": 0.0929,
        "spy_annual_return": 0.1417,
        "results": RESULTS,
        "note": "The price rules alone returned 9.3% a year against 14.2% for SPY, from 2016 "
        "to 2026. That test had no fundamentals score and no stops, and traded monthly.",
    },
}

GROWTH_FIGURES = [
    "revenue_yoy_change",
    "revenue_qoq_change",
    "eps_yoy_change",
    "eps_qoq_change",
    "inventory_qoq_change",
]
SCORE_PARTS = {
    "trend": "trend_score",
    "fundamentals": "fundamental_score",
    "risk_reward": "rr_score",
    "relative_strength": "rs_score",
    "volume": "volume_score",
    "entry": "entry_score",
    "vcp": "vcp_bonus",
}
CSV_FIELDS = [
    "rank",
    "ticker",
    "price",
    "score",
    "criteria_passed",
    "rs_slope",
    "stop_loss",
    "target",
    "risk_reward",
    "breakout_price",
]


def _plain(value: Any) -> Any:
    """Convert numpy values to Python ones, and NaN or infinity to None."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def describe_fundamentals(data: Dict) -> Dict:
    """Growth figures with their source, date and what is missing."""
    data = data or {}
    figures = {key: get_metric(data, key) for key in GROWTH_FIGURES}
    return {
        "source": data.get("data_source", "yfinance") if data else None,
        "fetched_at": data.get("fetch_date"),
        "figures": figures,
        "missing": [key for key, value in figures.items() if value is None],
    }


def _buy(rank: int, signal: Dict) -> Dict:
    details = signal["details"]
    return {
        "rank": rank,
        "ticker": signal["ticker"],
        "price": signal["price"],
        "score": signal["score"],
        "score_parts": {k: details.get(v) for k, v in SCORE_PARTS.items()},
        "criteria_passed": signal["minervini_criteria_passed"],
        "criteria": details["minervini_template"]["checks"],
        "rs_slope": details.get("rs_slope"),
        "stop_loss": signal["stop_loss"],
        "target": details.get("reward_target"),
        "risk_reward": signal["risk_reward_ratio"],
        "breakout_price": signal["breakout_price"],
        "entry_quality": signal["entry_quality"],
        "vcp": details.get("vcp_data"),
        "reasons": signal["reasons"],
        "fundamentals": signal.get("fundamentals"),
    }


def _sell(rank: int, signal: Dict) -> Dict:
    return {
        "rank": rank,
        "ticker": signal["ticker"],
        "price": signal["price"],
        "score": signal["score"],
        "severity": signal["severity"],
        "phase": signal["phase"],
        "breakdown_level": signal["breakdown_level"],
        "rs_slope": signal["details"].get("rs_slope"),
        "reasons": signal["reasons"],
    }


def _phases(phase_results: List[Dict]) -> Dict[str, List[str]]:
    """Tickers in each trend phase, so any scanned stock can be looked up."""
    phases: Dict[str, List[str]] = {str(phase): [] for phase in range(1, 5)}
    for result in phase_results:
        phases.setdefault(str(result["phase"]), []).append(result["ticker"])
    return {phase: sorted(tickers) for phase, tickers in phases.items()}


def _summary(path: Path) -> Optional[Dict]:
    """The lists of an earlier scan, or None if there is no readable one."""
    try:
        scan = json.loads(path.read_text(encoding="utf-8"))
        return {
            "generated_at": scan["generated_at"],
            "method": scan.get("method"),
            "settings": scan["settings"]["name"],
            "universe": scan["stats"]["universe"],
            "buys": [buy["ticker"] for buy in scan["buys"]],
            "sells": [sell["ticker"] for sell in scan["sells"]],
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def build_scan(
    results: Dict,
    buy_signals: List[Dict],
    sell_signals: List[Dict],
    rejected: List[Dict],
    spy_analysis: Dict,
    breadth: Dict,
    signal_rec: Dict,
    settings: Settings,
    data_sources: Dict[str, str],
    generated_at: str,
    experiments: Sequence[Dict] = (),
) -> Dict:
    """Everything one scan found, as plain JSON types. See docs/OUTPUT_FORMAT.md."""
    return _plain(
        {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "prices_through": results["prices_through"],
            "method": METHOD,
            "settings": settings.to_dict(),
            "data_sources": data_sources,
            "stats": {
                "universe": results["total_processed"],
                "analyzed": results["total_analyzed"],
                "error_rate": results["error_rate"],
                "seconds": results["processing_time_seconds"],
            },
            "market": {
                "regime": signal_rec["regime"],
                "buys_enabled": signal_rec["should_generate_buys"],
                "reasons": signal_rec["reasons"],
                "spy": spy_analysis,
                "breadth": breadth,
            },
            "buys": [_buy(i, s) for i, s in enumerate(buy_signals, 1)],
            "sells": [_sell(i, s) for i, s in enumerate(sell_signals, 1)],
            "rejected": rejected,
            "phases": _phases(results["phase_results"]),
            "experiments": list(experiments),
        }
    )


def write_scan(scan: Dict, output_dir: str, timestamp: str) -> Path:
    """Write the dated JSON, plus latest_scan.json and latest_buys.csv."""
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    # The last scan's lists, so one file is enough to see what changed.
    scan = {**scan, "previous": _summary(folder / "latest_scan.json")}
    text = json.dumps(scan, indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    path = folder / f"scan_{timestamp}.json"
    path.write_text(text, encoding="utf-8")
    (folder / "latest_scan.json").write_text(text, encoding="utf-8")
    with open(folder / "latest_buys.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(scan["buys"])
    return path
