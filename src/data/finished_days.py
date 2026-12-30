"""Leave out a trading day that is still going on.

During market hours, price sources return a bar for today with the latest price as its
close and only part of the day's volume. Signals must not treat it as a full day.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd

NEW_YORK = ZoneInfo("America/New_York")
SETTLED = time(17, 0)  # an hour after the close, when volumes are in


def last_finished_day(now: Optional[datetime] = None) -> date:
    """The latest calendar day whose trading is over, in New York."""
    now = (now or datetime.now(timezone.utc)).astimezone(NEW_YORK)
    return now.date() if now.time() >= SETTLED else now.date() - timedelta(days=1)


def finished_only(bars: pd.DataFrame, last_day: date) -> pd.DataFrame:
    """The daily bars up to and including last_day."""
    if bars.empty or not isinstance(bars.index, pd.DatetimeIndex):
        return bars
    return bars[bars.index.date <= last_day]
