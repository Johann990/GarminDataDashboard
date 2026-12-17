"""Pure vectorized signal cleaning, unit conversion, and atomic Parquet helpers."""

from __future__ import annotations

import contextlib
import os
import secrets
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import savgol_filter

SEMICIRCLE_TO_DEG = 180.0 / (2**31)


def semicircles_to_degrees(
    series: pd.Series,
    max_abs_deg: float = 180.0,
) -> pd.Series:
    """Convert Garmin semicircle coordinates to WGS84 degrees with bound filtering."""
    numeric = pd.to_numeric(series, errors="coerce").astype("float64")
    degrees = numeric * SEMICIRCLE_TO_DEG
    valid = degrees.notna() & np.isfinite(degrees) & (degrees.abs() <= max_abs_deg)
    return degrees.where(valid, np.nan)


def clean_heart_rate(
    series: pd.Series,
    min_bpm: float = 30.0,
    max_bpm: float = 240.0,
) -> pd.Series:
    """Coerce heart rate to float64 and mask physiological outliers as NaN."""
    hr = pd.to_numeric(series, errors="coerce").astype("float64")
    valid = hr.notna() & (hr >= min_bpm) & (hr <= max_bpm)
    return hr.where(valid, np.nan)


def compute_pace_sec_per_km(
    speed_mps: pd.Series,
    min_speed_mps: float = 0.3,
) -> pd.Series:
    """Convert speed (m/s) to pace (sec/km), masking stationary/near-zero speeds as NaN."""
    spd = pd.to_numeric(speed_mps, errors="coerce").astype("float64")
    valid = spd.notna() & (spd >= min_speed_mps)
    result = pd.Series(np.nan, index=spd.index, dtype="float64")
    result.loc[valid] = 1000.0 / spd.loc[valid]
    return result


def combine_cadence(
    cadence: pd.Series,
    fractional_cadence: pd.Series | None,
    sport: str | None,
) -> pd.Series:
    """Combine integer + fractional cadence and double for running (single-leg -> spm)."""
    base = pd.to_numeric(cadence, errors="coerce").astype("float64")
    if fractional_cadence is not None:
        frac = pd.to_numeric(fractional_cadence, errors="coerce").astype("float64").fillna(0.0)
        combined = base + frac
    else:
        combined = base.copy()
    multiplier = 2.0 if (sport or "").strip().casefold() == "running" else 1.0
    return combined * multiplier


def smooth_altitude(
    altitude_m: pd.Series,
    window_length: int = 11,
    polyorder: int = 2,
) -> pd.Series:
    """Smooth barometric/GPS altitude using Savitzky-Golay filter across valid segments."""
    alt = pd.to_numeric(altitude_m, errors="coerce").astype("float64")
    if alt.isna().all():
        return alt.copy()

    filled = alt.interpolate(method="linear", limit=10, limit_area="inside")
    values = filled.to_numpy(dtype="float64", copy=True)
    valid_mask = np.isfinite(values)

    idx = 0
    n = len(values)
    while idx < n:
        if not valid_mask[idx]:
            idx += 1
            continue
        end = idx
        while end < n and valid_mask[end]:
            end += 1
        seg_len = end - idx
        eff_win = min(window_length, seg_len)
        if eff_win % 2 == 0:
            eff_win -= 1
        if eff_win >= polyorder + 2:
            values[idx:end] = savgol_filter(values[idx:end], window_length=eff_win, polyorder=polyorder)
        idx = end

    return pd.Series(values, index=alt.index, dtype="float64")


def compute_grade_pct(
    distance_m: pd.Series,
    altitude_smooth_m: pd.Series,
    half_window: int = 5,
    min_delta_dist_m: float = 5.0,
    max_abs_grade_pct: float = 45.0,
) -> pd.Series:
    """Compute centered slope grade (%) from smoothed altitude and cumulative distance."""
    dist = pd.to_numeric(distance_m, errors="coerce").astype("float64")
    alt = pd.to_numeric(altitude_smooth_m, errors="coerce").astype("float64")

    d_alt = alt.shift(-half_window) - alt.shift(half_window)
    d_dist = dist.shift(-half_window) - dist.shift(half_window)

    valid = d_alt.notna() & d_dist.notna() & (d_dist >= min_delta_dist_m)
    grade = pd.Series(np.nan, index=dist.index, dtype="float64")
    raw_grade = (100.0 * d_alt.loc[valid] / d_dist.loc[valid]).clip(
        lower=-max_abs_grade_pct,
        upper=max_abs_grade_pct,
    )
    grade.loc[valid] = raw_grade
    return grade


def compute_is_moving(
    dt_sec: pd.Series,
    speed_mps: pd.Series,
    max_dt_sec: float = 5.0,
    min_speed_mps: float = 0.5,
) -> pd.Series:
    """Identify active movement samples (excluding pauses/time gaps and stationary points)."""
    dt = pd.to_numeric(dt_sec, errors="coerce").astype("float64").fillna(1.0)
    spd = pd.to_numeric(speed_mps, errors="coerce").astype("float64")
    moving = spd.notna() & (spd >= min_speed_mps) & (dt >= 0.0) & (dt <= max_dt_sec)
    return moving.astype("bool")


def write_parquet_atomic(df: pd.DataFrame, path: Path) -> None:
    """Atomically write a DataFrame to Parquet via a sibling temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        df.to_parquet(tmp_path, index=False, engine="pyarrow")
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
