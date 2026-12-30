"""Rank stocks by risk-adjusted momentum and turn the ranking into suggested trades.

The backtest and the live signals both use these functions, so what was tested is what runs.
"""

from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

YEAR = 252
HALF_YEAR = 126
SKIP = 21  # the latest month tends to reverse, so momentum leaves it out
TOP_N = 50
KEEP_RANK = 100


def momentum(close: pd.DataFrame, lookback: int, skip: int = SKIP) -> pd.Series:
    """Return over `lookback` sessions ending `skip` sessions ago, one value per stock."""
    if len(close) <= lookback:
        return pd.Series(np.nan, index=close.columns)
    return close.iloc[-1 - skip] / close.iloc[-1 - lookback] - 1


def volatility(close: pd.DataFrame) -> pd.Series:
    """Yearly volatility of daily returns over the last year. Needs 90% of the days."""
    returns = close.iloc[-YEAR - 1 :].pct_change(fill_method=None)
    return returns.std().where(returns.count() >= 0.9 * YEAR) * np.sqrt(YEAR)


def rank_stocks(close: pd.DataFrame) -> pd.DataFrame:
    """Rank stocks, best first, on closes up to and including the ranking day.

    The score averages two percentile ranks: 12-month and 6-month momentum, each skipping
    the latest month and divided by volatility. Stocks without a full year of prices, or
    without a price on the ranking day, are left out.
    """
    vol = volatility(close)
    table = pd.DataFrame(
        {
            "momentum_12m": momentum(close, YEAR),
            "momentum_6m": momentum(close, HALF_YEAR),
            "volatility": vol,
            "price": close.iloc[-1],
        }
    )
    table = table[(vol > 0) & table.notna().all(axis=1)]
    ranks = [(table[c] / table["volatility"]).rank(pct=True) for c in ("momentum_12m", "momentum_6m")]
    table["score"] = sum(ranks) / 2 * 100
    # Ties go to ticker order so the result never depends on input order.
    table = table.sort_index().sort_values("score", ascending=False, kind="stable")
    table["rank"] = range(1, len(table) + 1)
    return table


def select(
    ranked: Iterable[str],
    held: Optional[Iterable[str]] = None,
    top_n: int = TOP_N,
    keep_rank: int = KEEP_RANK,
) -> List[str]:
    """Pick `top_n` stocks, keeping current holdings while they rank within `keep_rank`."""
    ranked = list(ranked)
    held = set(held or [])
    keep = [t for t in ranked[:keep_rank] if t in held][:top_n]
    new = [t for t in ranked if t not in keep][: top_n - len(keep)]
    chosen = set(keep + new)
    return [t for t in ranked if t in chosen]


def suggest_trades(ranked: Iterable[str], held: Iterable[str], **limits) -> Dict[str, List[str]]:
    """Split the change from `held` to the selected list into buy, hold and sell."""
    held = list(dict.fromkeys(held))
    target = select(ranked, held, **limits)
    return {
        "buy": [t for t in target if t not in held],
        "hold": [t for t in target if t in held],
        "sell": [t for t in held if t not in target],
    }
