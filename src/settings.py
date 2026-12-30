"""Scan settings: the limits that decide which stocks become buy signals."""

import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional

DEFAULT_PATH = Path("scan_settings.toml")


@dataclass(frozen=True)
class Settings:
    """Limits for one scan. The defaults are the published "minervini" setup."""

    min_price: float = 5.0
    min_volume: int = 100_000
    min_criteria: int = 7
    min_rs_slope: float = 0.15
    min_buy_score: float = 60
    min_stop_pct: float = 3.0
    max_stop_pct: float = 10.0
    target_pct: float = 30.0
    min_phase2_pct: float = 15.0

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{field.name} must be a number, not {value!r}")
        checks = {
            "min_price must be 0 or more": self.min_price >= 0,
            "min_volume must be 0 or more": self.min_volume >= 0,
            "min_criteria must be a whole number from 0 to 8": self.min_criteria
            in range(9),
            "min_buy_score must be from 0 to 125": 0 <= self.min_buy_score <= 125,
            "stops need 0 < min_stop_pct <= max_stop_pct < 100": 0
            < self.min_stop_pct
            <= self.max_stop_pct
            < 100,
            "target_pct must be above 0": self.target_pct > 0,
            "min_phase2_pct must be from 0 to 100": 0 <= self.min_phase2_pct <= 100,
        }
        for message, ok in checks.items():
            if not ok:
                raise ValueError(message)

    @property
    def name(self) -> str:
        """ "minervini" when every limit is the default, otherwise "custom"."""
        return "minervini" if self == Settings() else "custom"

    def to_dict(self) -> dict:
        """Settings with their name, for stamping into a report."""
        return {"name": self.name, **asdict(self)}


DEFAULTS = Settings()


def load_settings(path: Optional[str] = None, **overrides) -> Settings:
    """Read settings from a TOML file, then apply overrides that are not None.

    Without a path, scan_settings.toml is used if it exists. A misspelled
    setting is an error, so it cannot be ignored silently.
    """
    values = {}
    if path is not None or DEFAULT_PATH.exists():
        with open(path or DEFAULT_PATH, "rb") as f:
            values = tomllib.load(f)
    values.pop("data", None)  # read by src/data/sources.py
    unknown = set(values) - {field.name for field in fields(Settings)}
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    values.update({k: v for k, v in overrides.items() if v is not None})
    return Settings(**values)
