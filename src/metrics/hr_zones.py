"""Jack Daniels %LTHR heart-rate zone classification and distribution."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import AthleteConfig

HR_ZONE_NAMES: tuple[str, ...] = ("Z0", "Z1", "Z2", "Z3", "Z4", "Z5")


def classify_hr_zones(hr_bpm: pd.Series, athlete: AthleteConfig) -> pd.Series:
    """Classify heart-rate samples into Jack Daniels %LTHR zones (Z0-Z5)."""
    hr = pd.to_numeric(hr_bpm, errors="coerce").astype("float64")
    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()

    result = pd.Series(pd.NA, index=hr.index, dtype="string")
    valid = hr.notna() & np.isfinite(hr)
    if not valid.any():
        return result

    vals = hr.loc[valid]
    labels = np.select(
        [
            vals < b1,
            vals < b2,
            vals < b3,
            vals < b4,
            vals <= b5,
        ],
        ["Z0", "Z1", "Z2", "Z3", "Z4"],
        default="Z5",
    )
    result.loc[valid] = labels
    return result


def compute_hr_zone_distribution(
    hr_bpm: pd.Series,
    dt_sec: pd.Series,
    athlete: AthleteConfig,
) -> dict[str, float]:
    """Compute time (seconds) and percentage (0-100) spent in each %LTHR zone."""
    zones = classify_hr_zones(hr_bpm, athlete)
    dt = pd.to_numeric(dt_sec, errors="coerce").astype("float64").clip(lower=0.0, upper=5.0).fillna(1.0)

    valid = zones.notna() & dt.notna() & (dt > 0.0)
    total_sec = float(dt.loc[valid].sum()) if valid.any() else 0.0

    dist: dict[str, float] = {}
    for zone in HR_ZONE_NAMES:
        key = zone.lower()
        sec = float(dt.loc[valid & (zones == zone)].sum()) if valid.any() else 0.0
        dist[f"{key}_sec"] = sec
        dist[f"{key}_pct"] = (sec / total_sec * 100.0) if total_sec > 0.0 else 0.0
    return dist
