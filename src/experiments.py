"""The live baskets in docs/live_basket/, for the daily scan's `experiments` field."""

import json
import logging
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pandas as pd

from src.data.finished_days import finished_only

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "docs" / "live_basket"
RESULTS = (
    "https://github.com/RyanJHamby/stock-screener/blob/main/docs/RANKING_BACKTEST.md"
)
ABOUT = {
    "profitable-basket": {
        "name": "The most profitable 30% of the S&P 500, by company size",
        "tested": {
            "passed": False,
            "period": "2016-01-01 to 2026-12-30",
            "annual_return": 0.1657,
            "spy_annual_return": 0.1418,
            "results": RESULTS,
            "note": "It missed one of five checks: allowing for companies with missing data.",
        },
    }
}


def _record(
    baskets: List[Dict], last_day: date, download: Optional[Callable]
) -> Optional[Dict]:
    """Returns so far, or None before the first day of returns."""
    if date.fromisoformat(baskets[0]["created"]) >= last_day:
        return None
    from scripts import track_basket

    tickers = {ticker for basket in baskets for ticker in basket["weights"]} | {"SPY"}
    start = pd.Timestamp(baskets[0]["created"]) - pd.Timedelta(days=7)
    closes = (download or track_basket.download)(tickers, start=start)["Close"]
    score = track_basket.score(baskets, finished_only(closes, last_day))
    if score is None:
        return None
    return {
        "from": score["from"],
        "through": score["through"],
        "sessions": score["sessions"],
        "return": score["total_return"]["Basket"],
        "spy_return": score["total_return"]["SPY"],
        "worst_drop": score["worst_drop"]["Basket"],
        "spy_worst_drop": score["worst_drop"]["SPY"],
    }


def live_experiments(
    last_day: date, folder: Path = FOLDER, download: Optional[Callable] = None
) -> List[Dict]:
    """Each live experiment with its record. A failure here never stops the scan."""
    baskets = [json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))]
    found = []
    for name in dict.fromkeys(basket["id"] for basket in baskets):
        own = [basket for basket in baskets if basket["id"] == name]
        error = record = None
        try:
            record = _record(own, last_day, download)
        except Exception as e:  # the scan matters more than this record
            logger.warning(f"No record for {name}: {e}")
            error = "The returns could not be worked out in this scan."
        found.append(
            {
                "id": name,
                "status": own[-1]["status"],
                **ABOUT.get(name, {"name": name, "tested": None}),
                "started": own[0]["created"],
                "basket_from": own[-1]["created"],
                "weights": own[-1]["weights"],
                "record": record,
                "error": error,
            }
        )
    return found
