"""Goal 1: EWMA Acute/Chronic Workload Ratio (ACWR), HRV baseline, RHR & sleep recovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.config import AthleteConfig, Settings
from src.parsers.cleaning import write_parquet_atomic


@dataclass
class LoadMetricsBuildResult:
    """Summary of Goal 1 daily load & recovery build."""

    days_written: int
    activities_used: int
    trimp_fallback_activities: int
    trimp_scale_factor: float
    trimp_calibration_overlaps: int
    output_path: Path


def compute_banister_trimp(
    duration_sec: pd.Series,
    avg_hr: pd.Series,
    resting_hr: float,
    max_hr: float,
) -> pd.Series:
    """Compute gender-neutral/male Banister HR-reserve TRIMP for activities lacking Garmin Load."""
    if max_hr <= resting_hr:
        raise ValueError("max_hr must be greater than resting_hr.")

    dur_min = pd.to_numeric(duration_sec, errors="coerce").astype("float64") / 60.0
    hr = pd.to_numeric(avg_hr, errors="coerce").astype("float64")
    hrr = ((hr - float(resting_hr)) / float(max_hr - resting_hr)).clip(lower=0.0, upper=1.1)

    valid = dur_min.notna() & (dur_min > 0.0) & hr.notna() & (hr > 0.0)
    trimp = pd.Series(np.nan, index=dur_min.index, dtype="float64")
    trimp.loc[valid] = dur_min.loc[valid] * hrr.loc[valid] * 0.64 * np.exp(1.92 * hrr.loc[valid])
    return trimp


def _classify_acwr_zone(acwr: pd.Series) -> pd.Series:
    zone = pd.Series(pd.NA, index=acwr.index, dtype="string")
    valid = acwr.notna() & np.isfinite(acwr)
    if not valid.any():
        return zone
    vals = acwr.loc[valid]
    zone.loc[valid] = np.select(
        [vals < 0.8, vals <= 1.3, vals <= 1.5],
        ["undertrained", "optimal", "caution"],
        default="high_risk",
    )
    return zone


def _compute_recovery_flag(df: pd.DataFrame) -> pd.Series:
    has_wellness = (
        df["hrv_last_night_avg"].notna()
        | df["resting_hr"].notna()
        | df["sleep_score"].notna()
        | df["readiness_score"].notna()
    )
    hrv_status = df["hrv_status"].astype("string").str.upper().fillna("")
    hrv_z = df["hrv_zscore"]
    rhr_delta = df["rhr_delta_bpm"]
    sleep_score = df["sleep_score"]
    acwr = df["ewma_acwr"]

    is_red = (
        (hrv_z < -1.0).fillna(False)
        | hrv_status.isin(["LOW", "POOR"])
        | (rhr_delta >= 4.0).fillna(False)
        | (acwr > 1.5).fillna(False)
    )
    is_yellow = (
        (hrv_status == "UNBALANCED")
        | ((hrv_z >= -1.0) & (hrv_z < -0.5)).fillna(False)
        | (rhr_delta >= 2.0).fillna(False)
        | (sleep_score < 65.0).fillna(False)
        | (acwr > 1.3).fillna(False)
    )

    flag = pd.Series(pd.NA, index=df.index, dtype="string")
    flag.loc[has_wellness] = "green"
    flag.loc[has_wellness & is_yellow] = "yellow"
    flag.loc[has_wellness & is_red] = "red"
    return flag


def compute_daily_load_and_recovery(
    activities_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    athlete: AthleteConfig,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build continuous-calendar EWMA ACWR, TRIMP backfill, and HRV/RHR/sleep recovery signals."""
    acts = activities_df.copy()
    daily = daily_df.copy()

    if not acts.empty:
        acts["date"] = pd.to_datetime(acts["date"], errors="coerce").dt.normalize()
        acts = acts.dropna(subset=["date"])
    if not daily.empty:
        daily["date"] = pd.to_datetime(daily["date"], errors="coerce").dt.normalize()
        daily = daily.dropna(subset=["date"]).drop_duplicates(subset=["date"], keep="last")

    date_candidates: list[pd.Timestamp] = []
    if not acts.empty:
        date_candidates.extend([acts["date"].min(), acts["date"].max()])
    if not daily.empty:
        date_candidates.extend([daily["date"].min(), daily["date"].max()])

    if not date_candidates:
        empty = pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
        return empty, {"trimp_scale_factor": 1.0, "trimp_calibration_overlaps": 0, "trimp_fallback_activities": 0}

    full_dates = pd.date_range(min(date_candidates), max(date_candidates), freq="D")
    calendar_df = pd.DataFrame({"date": full_dates})

    trimp_scale = 1.0
    overlap_count = 0
    trimp_fallback_count = 0

    if not acts.empty:
        garmin_load = pd.to_numeric(acts.get("activity_training_load"), errors="coerce").astype("float64")
        duration_sec = pd.to_numeric(acts.get("duration_sec"), errors="coerce").astype("float64")
        avg_hr = pd.to_numeric(acts.get("avg_hr"), errors="coerce").astype("float64")
        distance_m = pd.to_numeric(acts.get("distance_m"), errors="coerce").astype("float64")
        elev_gain_m = pd.to_numeric(acts.get("elevation_gain_m"), errors="coerce").astype("float64")

        trimp_raw = compute_banister_trimp(
            duration_sec=duration_sec,
            avg_hr=avg_hr,
            resting_hr=athlete.resting_hr_bpm,
            max_hr=athlete.max_hr_bpm,
        )

        overlap_mask = garmin_load.notna() & (garmin_load > 0.0) & trimp_raw.notna() & (trimp_raw > 0.0)
        overlap_count = int(overlap_mask.sum())
        if overlap_count >= 5:
            trimp_scale = float((garmin_load.loc[overlap_mask] / trimp_raw.loc[overlap_mask]).median())

        has_garmin = garmin_load.notna() & (garmin_load > 0.0)
        has_trimp = trimp_raw.notna() & (trimp_raw > 0.0)
        trimp_scaled = trimp_raw * trimp_scale

        acts["garmin_load_part"] = garmin_load.where(has_garmin, 0.0)
        acts["trimp_load_part"] = trimp_scaled.where((~has_garmin) & has_trimp, 0.0)
        acts["effective_load"] = acts["garmin_load_part"] + acts["trimp_load_part"]
        acts["duration_part"] = duration_sec.fillna(0.0)
        acts["distance_part"] = distance_m.fillna(0.0)
        acts["elev_gain_part"] = elev_gain_m.fillna(0.0)
        trimp_fallback_count = int(((~has_garmin) & has_trimp).sum())

        daily_agg = (
            acts.groupby("date", as_index=False)
            .agg(
                activity_count=("activity_id", "count"),
                daily_load=("effective_load", "sum"),
                daily_garmin_load=("garmin_load_part", "sum"),
                daily_trimp_load=("trimp_load_part", "sum"),
                daily_duration_sec=("duration_part", "sum"),
                daily_distance_m=("distance_part", "sum"),
                daily_elevation_gain_m=("elev_gain_part", "sum"),
            )
        )
        df = calendar_df.merge(daily_agg, on="date", how="left")
    else:
        df = calendar_df.copy()
        for col in (
            "activity_count",
            "daily_load",
            "daily_garmin_load",
            "daily_trimp_load",
            "daily_duration_sec",
            "daily_distance_m",
            "daily_elevation_gain_m",
        ):
            df[col] = 0.0

    df["activity_count"] = pd.to_numeric(df["activity_count"], errors="coerce").fillna(0).astype("int64")
    for col in (
        "daily_load",
        "daily_garmin_load",
        "daily_trimp_load",
        "daily_duration_sec",
        "daily_distance_m",
        "daily_elevation_gain_m",
    ):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype("float64")

    # EWMA acute (7d) & chronic (28d) training loads
    df["ewma_acute_load"] = df["daily_load"].ewm(span=7, adjust=False).mean().astype("float64")
    df["ewma_chronic_load"] = df["daily_load"].ewm(span=28, adjust=False).mean().astype("float64")
    df["rolling_7d_load_sum"] = df["daily_load"].rolling(window=7, min_periods=1).sum().astype("float64")
    df["rolling_28d_load_sum"] = df["daily_load"].rolling(window=28, min_periods=1).sum().astype("float64")

    valid_acwr = (df.index >= 27) & (df["ewma_chronic_load"] >= 1.0)
    ewma_acwr = pd.Series(np.nan, index=df.index, dtype="float64")
    ewma_acwr.loc[valid_acwr] = df.loc[valid_acwr, "ewma_acute_load"] / df.loc[valid_acwr, "ewma_chronic_load"]
    df["ewma_acwr"] = ewma_acwr
    df["acwr_zone"] = _classify_acwr_zone(df["ewma_acwr"])

    # Merge daily wellness metrics
    wellness_cols = [
        "date",
        "resting_hr",
        "rhr_7d_avg",
        "steps",
        "avg_stress",
        "body_battery_wake",
        "hrv_last_night_avg",
        "hrv_weekly_avg",
        "hrv_baseline_balanced_low",
        "hrv_baseline_balanced_upper",
        "hrv_status",
        "sleep_total_sec",
        "sleep_deep_sec",
        "sleep_rem_sec",
        "sleep_score",
        "readiness_score",
        "recovery_time_min",
        "garmin_acute_load",
        "garmin_chronic_load",
        "garmin_acwr",
        "garmin_acwr_status",
        "vo2max_running",
    ]
    if not daily.empty:
        available = [c for c in wellness_cols if c in daily.columns]
        df = df.merge(daily[available], on="date", how="left")
    for col in wellness_cols:
        if col != "date" and col not in df.columns:
            df[col] = np.nan

    for col in (
        "resting_hr",
        "rhr_7d_avg",
        "steps",
        "avg_stress",
        "body_battery_wake",
        "hrv_last_night_avg",
        "hrv_weekly_avg",
        "hrv_baseline_balanced_low",
        "hrv_baseline_balanced_upper",
        "sleep_total_sec",
        "sleep_deep_sec",
        "sleep_rem_sec",
        "sleep_score",
        "readiness_score",
        "recovery_time_min",
        "garmin_acute_load",
        "garmin_chronic_load",
        "garmin_acwr",
        "vo2max_running",
    ):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    for col in ("hrv_status", "garmin_acwr_status"):
        df[col] = df[col].astype("string")

    # HRV baseline deviation (shifted so today does not leak into baseline)
    df["hrv_7d_avg"] = df["hrv_last_night_avg"].rolling(window=7, min_periods=3).mean().astype("float64")
    hrv_shifted = df["hrv_last_night_avg"].shift(1)
    df["hrv_baseline_60d_mean"] = hrv_shifted.rolling(window=60, min_periods=7).mean().astype("float64")
    df["hrv_baseline_60d_std"] = hrv_shifted.rolling(window=60, min_periods=7).std(ddof=1).astype("float64")
    df["hrv_swc_low"] = (df["hrv_baseline_60d_mean"] - 0.5 * df["hrv_baseline_60d_std"]).astype("float64")
    df["hrv_swc_high"] = (df["hrv_baseline_60d_mean"] + 0.5 * df["hrv_baseline_60d_std"]).astype("float64")

    valid_z = (
        df["hrv_last_night_avg"].notna()
        & df["hrv_baseline_60d_mean"].notna()
        & df["hrv_baseline_60d_std"].notna()
        & (df["hrv_baseline_60d_std"] > 0.0)
    )
    hrv_z = pd.Series(np.nan, index=df.index, dtype="float64")
    hrv_z.loc[valid_z] = (
        df.loc[valid_z, "hrv_last_night_avg"] - df.loc[valid_z, "hrv_baseline_60d_mean"]
    ) / df.loc[valid_z, "hrv_baseline_60d_std"]
    df["hrv_zscore"] = hrv_z

    garmin_mid = (df["hrv_baseline_balanced_low"] + df["hrv_baseline_balanced_upper"]) / 2.0
    valid_g_dev = df["hrv_last_night_avg"].notna() & garmin_mid.notna() & (garmin_mid > 0.0)
    garmin_dev = pd.Series(np.nan, index=df.index, dtype="float64")
    garmin_dev.loc[valid_g_dev] = (
        (df.loc[valid_g_dev, "hrv_last_night_avg"] - garmin_mid.loc[valid_g_dev])
        / garmin_mid.loc[valid_g_dev]
        * 100.0
    )
    df["hrv_garmin_dev_pct"] = garmin_dev

    # RHR baseline deviation
    rhr_shifted = df["resting_hr"].shift(1)
    df["rhr_7d_baseline"] = rhr_shifted.rolling(window=7, min_periods=3).mean().astype("float64")
    df["rhr_delta_bpm"] = (df["resting_hr"] - df["rhr_7d_baseline"]).astype("float64")

    # Sleep convenience metrics
    df["sleep_hours"] = (df["sleep_total_sec"] / 3600.0).astype("float64")
    valid_sleep = df["sleep_total_sec"].notna() & (df["sleep_total_sec"] > 0.0)
    sleep_deep_pct = pd.Series(np.nan, index=df.index, dtype="float64")
    sleep_rem_pct = pd.Series(np.nan, index=df.index, dtype="float64")
    sleep_deep_pct.loc[valid_sleep] = (
        df.loc[valid_sleep, "sleep_deep_sec"] / df.loc[valid_sleep, "sleep_total_sec"] * 100.0
    )
    sleep_rem_pct.loc[valid_sleep] = (
        df.loc[valid_sleep, "sleep_rem_sec"] / df.loc[valid_sleep, "sleep_total_sec"] * 100.0
    )
    df["sleep_deep_pct"] = sleep_deep_pct
    df["sleep_rem_pct"] = sleep_rem_pct

    df["recovery_flag"] = _compute_recovery_flag(df)

    meta = {
        "trimp_scale_factor": trimp_scale,
        "trimp_calibration_overlaps": overlap_count,
        "trimp_fallback_activities": trimp_fallback_count,
    }
    return df, meta


def build_training_load_metrics(settings: Settings) -> LoadMetricsBuildResult:
    """Load processed tables, compute Goal 1 metrics, and write Parquet."""
    activities_path = settings.processed_dir / "activities.parquet"
    daily_path = settings.processed_dir / "daily_wellness.parquet"
    output_path = settings.processed_dir / "metrics_daily_load_recovery.parquet"

    activities_df = pd.read_parquet(activities_path, engine="pyarrow") if activities_path.is_file() else pd.DataFrame()
    daily_df = pd.read_parquet(daily_path, engine="pyarrow") if daily_path.is_file() else pd.DataFrame()

    df, meta = compute_daily_load_and_recovery(activities_df, daily_df, settings.athlete)
    write_parquet_atomic(df, output_path)

    return LoadMetricsBuildResult(
        days_written=int(len(df)),
        activities_used=int(len(activities_df)),
        trimp_fallback_activities=int(meta["trimp_fallback_activities"]),
        trimp_scale_factor=float(meta["trimp_scale_factor"]),
        trimp_calibration_overlaps=int(meta["trimp_calibration_overlaps"]),
        output_path=output_path,
    )
