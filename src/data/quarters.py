"""Growth and margin figures from a table of quarters, whatever its source."""

from datetime import datetime
from typing import Any, Dict, Optional

import pandas as pd


def _growth(values: pd.Series, days: int) -> Optional[float]:
    """Percent change to the latest quarter from the one `days` earlier."""
    latest = values.index[-1]
    gap = abs((latest - values.index).days - days)
    if gap.min() > 20:
        return None
    before = values.iloc[gap.argmin()]
    now = values.iloc[-1]
    if pd.isna(before) or pd.isna(now) or before == 0:
        return None
    return float((now - before) / abs(before) * 100)


def summarize_quarters(ticker: str, quarters: pd.DataFrame, source: str) -> Dict:
    """Turn quarterly figures into the dict that the scan scores.

    Args:
        ticker: Stock ticker
        quarters: One row per quarter end, with any of the columns revenue, eps,
            inventory and gross_profit. Empty cells are treated as missing.
        source: Name to show beside the figures
    """
    if quarters.empty:
        return {}
    quarters = quarters.sort_index()
    data: Dict[str, Any] = {
        "ticker": ticker,
        "data_source": source,
        "fetch_date": datetime.now().isoformat(),
    }
    for column in ("revenue", "eps", "inventory"):
        if column not in quarters or quarters[column].isna().all():
            continue
        values = quarters[column]
        data[f"quarterly_{column}"] = values.to_dict()
        data[f"{column}_qoq_change"] = _growth(values, 91)
        if column != "inventory":
            data[f"{column}_yoy_change"] = _growth(values, 365)
    if {"revenue", "gross_profit"} <= set(quarters.columns):
        margins = (quarters["gross_profit"] / quarters["revenue"] * 100).dropna()
        if len(margins) and margins.index[-1] == quarters.index[-1]:
            data["gross_margin"] = round(float(margins.iloc[-1]), 2)
            if len(margins) > 1:
                change = margins.iloc[-1] - margins.iloc[-2]
                data["margin_change"] = round(float(change), 2)
    if {"revenue", "inventory"} <= set(quarters.columns):
        ratio = quarters["inventory"].iloc[-1] / quarters["revenue"].iloc[-1]
        if pd.notna(ratio):
            data["inventory_to_sales_ratio"] = float(ratio)
    return data
