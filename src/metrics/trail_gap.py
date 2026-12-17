"""Goal 3: Minetti (2002) Grade-Adjusted Pace (GAP), slope HR zones & trail fatigue model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from tqdm import tqdm

from src.config import AthleteConfig, Settings
from src.metrics.hr_zones import compute_hr_zone_distribution
from src.parsers.cleaning import write_parquet_atomic

MINETTI_FLAT_COST = 3.6
FOOT_ACTIVITY_TYPES = {"running", "trail_running", "track_running", "hiking", "walking"}
GRADE_BIN_ORDER: tuple[str, ...] = ("steep_down", "mod_down", "flat", "mod_up", "steep_up")


@dataclass
class TrailMetricsBuildResult:
    """Summary of Goal 3 trail & elevation GAP model build."""

    activities_processed: int
    summary_rows: int
    bin_rows: int
    summary_path: Path
    bins_path: Path


def minetti_cost_ratio(grade_pct: pd.Series) -> pd.Series:
    """Compute Minetti (2002) metabolic energy cost ratio relative to flat running."""
    grade = pd.to_numeric(grade_pct, errors="coerce").astype("float64")
    i = grade.clip(lower=-45.0, upper=45.0) / 100.0
    cost = (
        155.4 * (i**5)
        - 30.4 * (i**4)
        - 43.3 * (i**3)
        + 46.3 * (i**2)
        + 19.5 * i
        + MINETTI_FLAT_COST
    )
    ratio = cost / MINETTI_FLAT_COST
    return ratio.where(grade.notna() & np.isfinite(grade), 1.0)


def compute_gap_speed_mps(speed_mps: pd.Series, grade_pct: pd.Series) -> pd.Series:
    """Convert actual speed (m/s) to Grade-Adjusted Pace equivalent flat speed (m/s)."""
    spd = pd.to_numeric(speed_mps, errors="coerce").astype("float64")
    return spd * minetti_cost_ratio(grade_pct)


def _classify_grade_bins(grade_pct: pd.Series) -> pd.Series:
    grade = pd.to_numeric(grade_pct, errors="coerce").astype("float64")
    bins = pd.Series(pd.NA, index=grade.index, dtype="string")
    valid = grade.notna() & np.isfinite(grade)
    if not valid.any():
        return bins
    g = grade.loc[valid]
    bins.loc[valid] = np.select(
        [g < -10.0, g < -3.0, g <= 3.0, g <= 10.0],
        ["steep_down", "mod_down", "flat", "mod_up"],
        default="steep_up",
    )
    return bins


def _weighted_mean(values: pd.Series, weights: pd.Series) -> float | None:
    v = pd.to_numeric(values, errors="coerce").astype("float64")
    w = pd.to_numeric(weights, errors="coerce").astype("float64")
    mask = v.notna() & np.isfinite(v) & w.notna() & (w > 0.0)
    if not mask.any():
        return None
    w_sum = float(w.loc[mask].sum())
    if w_sum <= 0.0:
        return None
    return float((v.loc[mask] * w.loc[mask]).sum() / w_sum)


def _compute_half_ef_gap(df_sub: pd.DataFrame) -> float | None:
    if df_sub.empty:
        return None
    dt = df_sub["_dt"]
    valid = df_sub["heart_rate_bpm"].notna() & df_sub["_gap_speed"].notna()
    if float(dt.loc[valid].sum()) < 60.0:
        return None
    avg_gap = _weighted_mean(df_sub.loc[valid, "_gap_speed"], dt.loc[valid])
    avg_hr = _weighted_mean(df_sub.loc[valid, "heart_rate_bpm"], dt.loc[valid])
    if avg_gap is None or avg_hr is None or avg_hr <= 0.0:
        return None
    return float((avg_gap * 60.0) / avg_hr)


def analyze_trail_activity(
    records_df: pd.DataFrame,
    activity_row: dict[str, Any],
    athlete: AthleteConfig,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute GAP, elevation VAM, eccentric load, and per-grade-bin HR distribution."""
    activity_id = str(activity_row.get("activity_id"))
    act_date = activity_row.get("date")
    act_type = activity_row.get("activity_type")

    base_summary: dict[str, Any] = {
        "activity_id": activity_id,
        "date": act_date,
        "activity_type": act_type,
        "distance_m": activity_row.get("distance_m"),
        "elevation_gain_m": activity_row.get("elevation_gain_m"),
        "elevation_loss_m": activity_row.get("elevation_loss_m"),
        "moving_sec": 0.0,
        "moving_distance_m": 0.0,
        "equivalent_flat_distance_m": None,
        "avg_speed_mps": None,
        "avg_gap_speed_mps": None,
        "avg_pace_sec_per_km": None,
        "avg_gap_pace_sec_per_km": None,
        "gap_pace_gain_sec_per_km": None,
        "uphill_time_pct": None,
        "downhill_time_pct": None,
        "flat_time_pct": None,
        "uphill_avg_hr": None,
        "downhill_avg_hr": None,
        "flat_avg_hr": None,
        "uphill_vam_mph": None,
        "steep_up_vam_mph": None,
        "hr_cost_per_grade_pct": None,
        "downhill_eccentric_load": 0.0,
        "uphill_ef_gap_1st_half": None,
        "uphill_ef_gap_2nd_half": None,
        "uphill_fatigue_drift_pct": None,
        "downhill_ef_gap_1st_half": None,
        "downhill_ef_gap_2nd_half": None,
        "downhill_fatigue_drift_pct": None,
    }

    if records_df.empty or "is_moving" not in records_df.columns:
        return base_summary, []

    mv = records_df.loc[
        records_df["is_moving"].fillna(False)
        & records_df["speed_mps"].notna()
        & (records_df["speed_mps"] > 0.0)
    ].copy()
    if mv.empty:
        return base_summary, []

    dt = pd.to_numeric(mv["dt_sec"], errors="coerce").astype("float64").clip(lower=0.0, upper=5.0).fillna(1.0)
    speed = pd.to_numeric(mv["speed_mps"], errors="coerce").astype("float64")
    grade = pd.to_numeric(mv["grade_pct"], errors="coerce").astype("float64")
    cost_ratio = minetti_cost_ratio(grade)
    gap_speed = speed * cost_ratio

    delta_dist = pd.to_numeric(mv["delta_distance_m"], errors="coerce").astype("float64")
    delta_dist = delta_dist.where(delta_dist.notna() & (delta_dist >= 0.0), speed * dt)

    alt_diff = pd.to_numeric(mv["altitude_smooth_m"], errors="coerce").astype("float64").diff()
    alt_diff = alt_diff.where(dt <= 5.0, 0.0).fillna(0.0)
    ascent_step = alt_diff.clip(lower=0.0)
    descent_step = (-alt_diff).clip(lower=0.0)

    mv["_dt"] = dt
    mv["_speed"] = speed
    mv["_grade"] = grade
    mv["_cost_ratio"] = cost_ratio
    mv["_gap_speed"] = gap_speed
    mv["_delta_dist"] = delta_dist
    mv["_ascent"] = ascent_step
    mv["_descent"] = descent_step
    mv["_grade_bin"] = _classify_grade_bins(grade)

    moving_sec = float(dt.sum())
    moving_dist = float(delta_dist.sum())
    eq_flat_dist = float((delta_dist * cost_ratio).sum())
    avg_speed = _weighted_mean(speed, dt)
    avg_gap_speed = _weighted_mean(gap_speed, dt)
    avg_pace = (1000.0 / avg_speed) if (avg_speed is not None and avg_speed >= 0.3) else None
    avg_gap_pace = (1000.0 / avg_gap_speed) if (avg_gap_speed is not None and avg_gap_speed >= 0.3) else None
    gap_gain = (avg_pace - avg_gap_pace) if (avg_pace is not None and avg_gap_pace is not None) else None

    graded_mask = grade.notna() & np.isfinite(grade)
    graded_sec = float(dt.loc[graded_mask].sum())
    uphill_mask = graded_mask & (grade > 3.0)
    downhill_mask = graded_mask & (grade < -3.0)
    flat_mask = graded_mask & (grade >= -3.0) & (grade <= 3.0)
    steep_up_mask = graded_mask & (grade > 10.0)

    uphill_sec = float(dt.loc[uphill_mask].sum())
    downhill_sec = float(dt.loc[downhill_mask].sum())
    flat_sec = float(dt.loc[flat_mask].sum())
    steep_up_sec = float(dt.loc[steep_up_mask].sum())

    uphill_vam = (
        float(ascent_step.loc[uphill_mask].sum()) / (uphill_sec / 3600.0)
        if uphill_sec >= 60.0
        else None
    )
    steep_up_vam = (
        float(ascent_step.loc[steep_up_mask].sum()) / (steep_up_sec / 3600.0)
        if steep_up_sec >= 60.0
        else None
    )

    # Uphill HR sensitivity (bpm per +1% grade)
    hr_cost_slope: float | None = None
    slope_mask = (
        graded_mask
        & (grade >= 0.0)
        & (grade <= 30.0)
        & mv["heart_rate_bpm"].notna()
    )
    if int(slope_mask.sum()) >= 60:
        g_vals = grade.loc[slope_mask].to_numpy(dtype="float64")
        hr_vals = mv.loc[slope_mask, "heart_rate_bpm"].to_numpy(dtype="float64")
        if float(np.std(g_vals)) > 1e-6:
            hr_cost_slope = float(np.polyfit(g_vals, hr_vals, 1)[0])

    # Downhill eccentric load index
    ecc_load = 0.0
    if downhill_mask.any():
        ecc_series = (
            delta_dist.loc[downhill_mask]
            * (grade.loc[downhill_mask].abs() / 100.0)
            * (speed.loc[downhill_mask] / 3.0)
        )
        ecc_load = float(ecc_series.sum())

    # 1st half vs 2nd half uphill & downhill GAP efficiency fatigue
    cum_dt = dt.cumsum()
    half_cutoff = moving_sec / 2.0
    first_half = cum_dt <= half_cutoff
    second_half = cum_dt > half_cutoff

    up_ef_1 = _compute_half_ef_gap(mv.loc[uphill_mask & first_half])
    up_ef_2 = _compute_half_ef_gap(mv.loc[uphill_mask & second_half])
    up_drift = (
        float((up_ef_1 - up_ef_2) / up_ef_1 * 100.0)
        if (up_ef_1 is not None and up_ef_2 is not None and up_ef_1 > 0.0)
        else None
    )

    dn_ef_1 = _compute_half_ef_gap(mv.loc[downhill_mask & first_half])
    dn_ef_2 = _compute_half_ef_gap(mv.loc[downhill_mask & second_half])
    dn_drift = (
        float((dn_ef_1 - dn_ef_2) / dn_ef_1 * 100.0)
        if (dn_ef_1 is not None and dn_ef_2 is not None and dn_ef_1 > 0.0)
        else None
    )

    base_summary.update(
        {
            "moving_sec": moving_sec,
            "moving_distance_m": moving_dist,
            "equivalent_flat_distance_m": eq_flat_dist,
            "avg_speed_mps": avg_speed,
            "avg_gap_speed_mps": avg_gap_speed,
            "avg_pace_sec_per_km": avg_pace,
            "avg_gap_pace_sec_per_km": avg_gap_pace,
            "gap_pace_gain_sec_per_km": gap_gain,
            "uphill_time_pct": (uphill_sec / graded_sec * 100.0) if graded_sec > 0.0 else None,
            "downhill_time_pct": (downhill_sec / graded_sec * 100.0) if graded_sec > 0.0 else None,
            "flat_time_pct": (flat_sec / graded_sec * 100.0) if graded_sec > 0.0 else None,
            "uphill_avg_hr": _weighted_mean(mv.loc[uphill_mask, "heart_rate_bpm"], dt.loc[uphill_mask]),
            "downhill_avg_hr": _weighted_mean(mv.loc[downhill_mask, "heart_rate_bpm"], dt.loc[downhill_mask]),
            "flat_avg_hr": _weighted_mean(mv.loc[flat_mask, "heart_rate_bpm"], dt.loc[flat_mask]),
            "uphill_vam_mph": uphill_vam,
            "steep_up_vam_mph": steep_up_vam,
            "hr_cost_per_grade_pct": hr_cost_slope,
            "downhill_eccentric_load": ecc_load,
            "uphill_ef_gap_1st_half": up_ef_1,
            "uphill_ef_gap_2nd_half": up_ef_2,
            "uphill_fatigue_drift_pct": up_drift,
            "downhill_ef_gap_1st_half": dn_ef_1,
            "downhill_ef_gap_2nd_half": dn_ef_2,
            "downhill_fatigue_drift_pct": dn_drift,
        }
    )

    # Per-grade-bin breakdown
    bin_rows: list[dict[str, Any]] = []
    if graded_sec > 0.0:
        for bin_name in GRADE_BIN_ORDER:
            sub = mv.loc[mv["_grade_bin"] == bin_name]
            if sub.empty:
                continue
            b_dt = sub["_dt"]
            b_sec = float(b_dt.sum())
            if b_sec <= 0.0:
                continue
            b_gap_spd = _weighted_mean(sub["_gap_speed"], b_dt)
            b_hr = _weighted_mean(sub["heart_rate_bpm"], b_dt)
            b_ef_gap = (
                float((b_gap_spd * 60.0) / b_hr)
                if (b_gap_spd is not None and b_hr is not None and b_hr > 0.0)
                else None
            )
            b_ascent = float(sub["_ascent"].sum())
            b_descent = float(sub["_descent"].sum())
            zone_dist = compute_hr_zone_distribution(sub["heart_rate_bpm"], b_dt, athlete)

            bin_rows.append(
                {
                    "activity_id": activity_id,
                    "date": act_date,
                    "activity_type": act_type,
                    "grade_bin": bin_name,
                    "moving_sec": b_sec,
                    "time_pct": b_sec / graded_sec * 100.0,
                    "distance_m": float(sub["_delta_dist"].sum()),
                    "ascent_m": b_ascent,
                    "descent_m": b_descent,
                    "avg_grade_pct": _weighted_mean(sub["_grade"], b_dt),
                    "avg_speed_mps": _weighted_mean(sub["_speed"], b_dt),
                    "avg_gap_speed_mps": b_gap_spd,
                    "avg_hr_bpm": b_hr,
                    "ef_gap": b_ef_gap,
                    "vam_mph": (b_ascent / (b_sec / 3600.0)) if b_sec >= 30.0 else None,
                    "z0_pct": zone_dist["z0_pct"],
                    "z1_pct": zone_dist["z1_pct"],
                    "z2_pct": zone_dist["z2_pct"],
                    "z3_pct": zone_dist["z3_pct"],
                    "z4_pct": zone_dist["z4_pct"],
                    "z5_pct": zone_dist["z5_pct"],
                }
            )

    return base_summary, bin_rows


def build_trail_gap_metrics(
    settings: Settings,
    show_progress: bool = True,
) -> TrailMetricsBuildResult:
    """Compute Goal 3 GAP & slope models across all foot-powered activities with `.fit`."""
    activities_path = settings.processed_dir / "activities.parquet"
    summary_out = settings.processed_dir / "metrics_trail_summary.parquet"
    bins_out = settings.processed_dir / "metrics_trail_grade_bins.parquet"

    if not activities_path.is_file():
        write_parquet_atomic(pd.DataFrame(), summary_out)
        write_parquet_atomic(pd.DataFrame(), bins_out)
        return TrailMetricsBuildResult(0, 0, 0, summary_out, bins_out)

    acts_df = pd.read_parquet(activities_path, engine="pyarrow")
    target = acts_df.loc[
        acts_df["activity_type"].isin(FOOT_ACTIVITY_TYPES) & acts_df["has_fit"].fillna(False)
    ].copy()

    summary_rows: list[dict[str, Any]] = []
    all_bin_rows: list[dict[str, Any]] = []

    iterator = tqdm(
        target.to_dict(orient="records"),
        desc="Trail GAP model",
        unit="act",
        disable=not show_progress,
    )
    for row in iterator:
        rec_path = settings.processed_fit_records_dir / f"{row['activity_id']}.parquet"
        if not rec_path.is_file():
            continue
        rec_df = pd.read_parquet(rec_path, engine="pyarrow")
        s_row, b_rows = analyze_trail_activity(rec_df, row, settings.athlete)
        summary_rows.append(s_row)
        all_bin_rows.extend(b_rows)

    summary_df = pd.DataFrame(summary_rows)
    bins_df = pd.DataFrame(all_bin_rows)

    if not summary_df.empty:
        summary_df["date"] = pd.to_datetime(summary_df["date"], errors="coerce")
        for col in ("activity_id", "activity_type"):
            summary_df[col] = summary_df[col].astype("string")
        summary_df = summary_df.sort_values(["date", "activity_id"]).reset_index(drop=True)

    if not bins_df.empty:
        bins_df["date"] = pd.to_datetime(bins_df["date"], errors="coerce")
        for col in ("activity_id", "activity_type", "grade_bin"):
            bins_df[col] = bins_df[col].astype("string")
        bins_df = bins_df.sort_values(["date", "activity_id", "grade_bin"]).reset_index(drop=True)

    write_parquet_atomic(summary_df, summary_out)
    write_parquet_atomic(bins_df, bins_out)

    return TrailMetricsBuildResult(
        activities_processed=len(summary_rows),
        summary_rows=len(summary_df),
        bin_rows=len(bins_df),
        summary_path=summary_out,
        bins_path=bins_out,
    )
