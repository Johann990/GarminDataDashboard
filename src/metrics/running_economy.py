"""Goal 2: Aerobic Efficiency (EF), Cardiac Drift (Decoupling), and Running Mechanics Economy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from tqdm import tqdm

from src.config import AthleteConfig, Settings
from src.metrics.hr_zones import compute_hr_zone_distribution
from src.metrics.trail_gap import compute_gap_speed_mps
from src.parsers.cleaning import write_parquet_atomic

RUNNING_ACTIVITY_TYPES = {"running", "track_running", "trail_running"}


@dataclass
class EconomyMetricsBuildResult:
    """Summary of Goal 2 running economy & aerobic efficiency build."""

    activities_processed: int
    rows_written: int
    steady_aerobic_runs: int
    output_path: Path


def compute_normalized_power(power_w: pd.Series) -> float | None:
    """Compute 30s-rolling 4th-power Normalized Power (NP) in watts."""
    pwr = pd.to_numeric(power_w, errors="coerce").astype("float64").dropna()
    if len(pwr) < 15:
        return None
    rolling_30 = pwr.rolling(window=30, min_periods=15).mean().dropna()
    if rolling_30.empty:
        return None
    mean_p4 = float(np.mean(np.power(rolling_30.to_numpy(dtype="float64"), 4.0)))
    return float(np.power(mean_p4, 0.25)) if mean_p4 > 0.0 else None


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


def analyze_running_activity(
    records_df: pd.DataFrame,
    activity_row: dict[str, Any],
    athlete: AthleteConfig,
) -> dict[str, Any]:
    """Compute EF, Cardiac Drift (with warmup exclusion), mechanics drift, and %LTHR zones."""
    activity_id = str(activity_row.get("activity_id"))
    base: dict[str, Any] = {
        "activity_id": activity_id,
        "date": activity_row.get("date"),
        "activity_type": activity_row.get("activity_type"),
        "distance_m": activity_row.get("distance_m"),
        "elevation_gain_m": activity_row.get("elevation_gain_m"),
        "moving_sec": 0.0,
        "moving_distance_m": 0.0,
        "avg_hr_bpm": None,
        "avg_speed_mps": None,
        "avg_gap_speed_mps": None,
        "avg_pace_sec_per_km": None,
        "avg_gap_pace_sec_per_km": None,
        "ef_speed": None,
        "ef_gap": None,
        "ef_power": None,
        "drift_eligible": False,
        "is_steady_aerobic": False,
        "speed_cv": None,
        "hr_first_half": None,
        "hr_second_half": None,
        "speed_first_half": None,
        "speed_second_half": None,
        "ef1_speed": None,
        "ef2_speed": None,
        "ef1_gap": None,
        "ef2_gap": None,
        "cardiac_drift_pct": None,
        "cardiac_drift_gap_pct": None,
        "avg_cadence_spm": None,
        "avg_vo_mm": None,
        "avg_vr_pct": None,
        "avg_gct_ms": None,
        "avg_step_length_mm": None,
        "avg_power_w": None,
        "norm_power_w": None,
        "power_per_speed_w_per_mps": None,
        "gct_drift_ms": None,
        "vo_drift_mm": None,
        "cadence_drift_spm": None,
        "z0_pct": 0.0,
        "z1_pct": 0.0,
        "z2_pct": 0.0,
        "z3_pct": 0.0,
        "z4_pct": 0.0,
        "z5_pct": 0.0,
    }

    if records_df.empty or "is_moving" not in records_df.columns:
        return base

    mv = records_df.loc[
        records_df["is_moving"].fillna(False)
        & records_df["heart_rate_bpm"].notna()
        & records_df["speed_mps"].notna()
        & (records_df["speed_mps"] > 0.0)
    ].copy()
    if mv.empty:
        return base

    dt = pd.to_numeric(mv["dt_sec"], errors="coerce").astype("float64").clip(lower=0.0, upper=5.0).fillna(1.0)
    speed = pd.to_numeric(mv["speed_mps"], errors="coerce").astype("float64")
    hr = pd.to_numeric(mv["heart_rate_bpm"], errors="coerce").astype("float64")
    gap_speed = compute_gap_speed_mps(speed, mv["grade_pct"])

    delta_dist = pd.to_numeric(mv["delta_distance_m"], errors="coerce").astype("float64")
    delta_dist = delta_dist.where(delta_dist.notna() & (delta_dist >= 0.0), speed * dt)

    mv["_dt"] = dt
    mv["_speed"] = speed
    mv["_hr"] = hr
    mv["_gap_speed"] = gap_speed

    moving_sec = float(dt.sum())
    moving_dist = float(delta_dist.sum())

    avg_hr = _weighted_mean(hr, dt)
    avg_speed = _weighted_mean(speed, dt)
    avg_gap_speed = _weighted_mean(gap_speed, dt)
    avg_pace = (1000.0 / avg_speed) if (avg_speed is not None and avg_speed >= 0.3) else None
    avg_gap_pace = (1000.0 / avg_gap_speed) if (avg_gap_speed is not None and avg_gap_speed >= 0.3) else None

    ef_speed = float((avg_speed * 60.0) / avg_hr) if (avg_speed is not None and avg_hr is not None and avg_hr > 0.0) else None
    ef_gap = float((avg_gap_speed * 60.0) / avg_hr) if (avg_gap_speed is not None and avg_hr is not None and avg_hr > 0.0) else None

    norm_power_w = compute_normalized_power(mv["power_w"]) if "power_w" in mv.columns else None
    avg_power_w = _weighted_mean(mv["power_w"], dt) if "power_w" in mv.columns else None
    ef_power = float(norm_power_w / avg_hr) if (norm_power_w is not None and avg_hr is not None and avg_hr > 0.0) else None
    power_per_speed = (
        float(avg_power_w / avg_speed)
        if (avg_power_w is not None and avg_speed is not None and avg_speed > 0.0)
        else None
    )

    cad_series = pd.to_numeric(mv["cadence_spm"], errors="coerce").astype("float64")
    cad_pos = cad_series.where(cad_series > 0.0, np.nan)
    avg_cadence = _weighted_mean(cad_pos, dt)
    avg_vo = _weighted_mean(mv["vertical_oscillation_mm"], dt)
    avg_vr = _weighted_mean(mv["vertical_ratio_pct"], dt)
    avg_gct = _weighted_mean(mv["stance_time_ms"], dt)
    avg_stride = _weighted_mean(mv["step_length_mm"], dt)

    zone_dist = compute_hr_zone_distribution(hr, dt, athlete)

    # Cardiac drift & steady-run mechanics fatigue analysis
    drift_eligible = (moving_sec >= 1200.0) and (moving_dist >= 3000.0)
    is_steady_aerobic = False
    speed_cv: float | None = None
    hr_h1 = hr_h2 = spd_h1 = spd_h2 = None
    ef1_spd = ef2_spd = ef1_gap = ef2_gap = None
    drift_pct = drift_gap_pct = None
    gct_drift = vo_drift = cad_drift = None

    if drift_eligible:
        warmup_sec = 600.0 if moving_sec >= 1800.0 else (0.15 * moving_sec)
        cum_dt = dt.cumsum()
        steady = mv.loc[cum_dt > warmup_sec].copy()
        if not steady.empty:
            steady_dt = steady["_dt"]
            steady_total = float(steady_dt.sum())
            if steady_total >= 300.0:
                steady_cum = steady_dt.cumsum()
                h1 = steady.loc[steady_cum <= (steady_total / 2.0)]
                h2 = steady.loc[steady_cum > (steady_total / 2.0)]
                if not h1.empty and not h2.empty:
                    hr_h1 = _weighted_mean(h1["_hr"], h1["_dt"])
                    hr_h2 = _weighted_mean(h2["_hr"], h2["_dt"])
                    spd_h1 = _weighted_mean(h1["_speed"], h1["_dt"])
                    spd_h2 = _weighted_mean(h2["_speed"], h2["_dt"])
                    gap_h1 = _weighted_mean(h1["_gap_speed"], h1["_dt"])
                    gap_h2 = _weighted_mean(h2["_gap_speed"], h2["_dt"])

                    if spd_h1 is not None and hr_h1 is not None and hr_h1 > 0.0:
                        ef1_spd = float((spd_h1 * 60.0) / hr_h1)
                    if spd_h2 is not None and hr_h2 is not None and hr_h2 > 0.0:
                        ef2_spd = float((spd_h2 * 60.0) / hr_h2)
                    if ef1_spd is not None and ef2_spd is not None and ef1_spd > 0.0:
                        drift_pct = float((ef1_spd - ef2_spd) / ef1_spd * 100.0)

                    if gap_h1 is not None and hr_h1 is not None and hr_h1 > 0.0:
                        ef1_gap = float((gap_h1 * 60.0) / hr_h1)
                    if gap_h2 is not None and hr_h2 is not None and hr_h2 > 0.0:
                        ef2_gap = float((gap_h2 * 60.0) / hr_h2)
                    if ef1_gap is not None and ef2_gap is not None and ef1_gap > 0.0:
                        drift_gap_pct = float((ef1_gap - ef2_gap) / ef1_gap * 100.0)

                    # Mechanics fatigue drift (2nd half minus 1st half)
                    gct1 = _weighted_mean(h1["stance_time_ms"], h1["_dt"])
                    gct2 = _weighted_mean(h2["stance_time_ms"], h2["_dt"])
                    if gct1 is not None and gct2 is not None:
                        gct_drift = float(gct2 - gct1)

                    vo1 = _weighted_mean(h1["vertical_oscillation_mm"], h1["_dt"])
                    vo2 = _weighted_mean(h2["vertical_oscillation_mm"], h2["_dt"])
                    if vo1 is not None and vo2 is not None:
                        vo_drift = float(vo2 - vo1)

                    c1 = _weighted_mean(h1["cadence_spm"].where(h1["cadence_spm"] > 0.0), h1["_dt"])
                    c2 = _weighted_mean(h2["cadence_spm"].where(h2["cadence_spm"] > 0.0), h2["_dt"])
                    if c1 is not None and c2 is not None:
                        cad_drift = float(c2 - c1)

                # Speed CV on 30s-smoothed steady speed to distinguish steady aerobic vs intervals
                rolled_spd = steady["_speed"].rolling(window=30, min_periods=10).mean().dropna()
                if len(rolled_spd) >= 10:
                    mean_r = float(rolled_spd.mean())
                    if mean_r > 0.0:
                        speed_cv = float(rolled_spd.std(ddof=1) / mean_r)
                        is_steady_aerobic = bool(
                            (moving_sec >= 1800.0)
                            and (speed_cv <= 0.12)
                            and (avg_hr is not None and avg_hr <= athlete.lthr_bpm * 0.99)
                        )

    base.update(
        {
            "moving_sec": moving_sec,
            "moving_distance_m": moving_dist,
            "avg_hr_bpm": avg_hr,
            "avg_speed_mps": avg_speed,
            "avg_gap_speed_mps": avg_gap_speed,
            "avg_pace_sec_per_km": avg_pace,
            "avg_gap_pace_sec_per_km": avg_gap_pace,
            "ef_speed": ef_speed,
            "ef_gap": ef_gap,
            "ef_power": ef_power,
            "drift_eligible": drift_eligible,
            "is_steady_aerobic": is_steady_aerobic,
            "speed_cv": speed_cv,
            "hr_first_half": hr_h1,
            "hr_second_half": hr_h2,
            "speed_first_half": spd_h1,
            "speed_second_half": spd_h2,
            "ef1_speed": ef1_spd,
            "ef2_speed": ef2_spd,
            "ef1_gap": ef1_gap,
            "ef2_gap": ef2_gap,
            "cardiac_drift_pct": drift_pct,
            "cardiac_drift_gap_pct": drift_gap_pct,
            "avg_cadence_spm": avg_cadence,
            "avg_vo_mm": avg_vo,
            "avg_vr_pct": avg_vr,
            "avg_gct_ms": avg_gct,
            "avg_step_length_mm": avg_stride,
            "avg_power_w": avg_power_w,
            "norm_power_w": norm_power_w,
            "power_per_speed_w_per_mps": power_per_speed,
            "gct_drift_ms": gct_drift,
            "vo_drift_mm": vo_drift,
            "cadence_drift_spm": cad_drift,
            "z0_pct": zone_dist["z0_pct"],
            "z1_pct": zone_dist["z1_pct"],
            "z2_pct": zone_dist["z2_pct"],
            "z3_pct": zone_dist["z3_pct"],
            "z4_pct": zone_dist["z4_pct"],
            "z5_pct": zone_dist["z5_pct"],
        }
    )
    return base


def build_running_economy_metrics(
    settings: Settings,
    show_progress: bool = True,
) -> EconomyMetricsBuildResult:
    """Compute Goal 2 running economy & cardiac drift across all running activities with `.fit`."""
    activities_path = settings.processed_dir / "activities.parquet"
    output_path = settings.processed_dir / "metrics_running_economy.parquet"

    if not activities_path.is_file():
        write_parquet_atomic(pd.DataFrame(), output_path)
        return EconomyMetricsBuildResult(0, 0, 0, output_path)

    acts_df = pd.read_parquet(activities_path, engine="pyarrow")
    runs = acts_df.loc[
        acts_df["activity_type"].isin(RUNNING_ACTIVITY_TYPES) & acts_df["has_fit"].fillna(False)
    ].copy()

    rows: list[dict[str, Any]] = []
    iterator = tqdm(
        runs.to_dict(orient="records"),
        desc="Running economy model",
        unit="run",
        disable=not show_progress,
    )
    for row in iterator:
        rec_path = settings.processed_fit_records_dir / f"{row['activity_id']}.parquet"
        if not rec_path.is_file():
            continue
        rec_df = pd.read_parquet(rec_path, engine="pyarrow")
        rows.append(analyze_running_activity(rec_df, row, settings.athlete))

    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        for col in ("activity_id", "activity_type"):
            df[col] = df[col].astype("string")
        for col in ("drift_eligible", "is_steady_aerobic"):
            df[col] = df[col].fillna(False).astype("bool")
        df = df.sort_values(["date", "activity_id"]).reset_index(drop=True)

    write_parquet_atomic(df, output_path)
    steady_count = int(df["is_steady_aerobic"].sum()) if not df.empty else 0

    return EconomyMetricsBuildResult(
        activities_processed=len(rows),
        rows_written=len(df),
        steady_aerobic_runs=steady_count,
        output_path=output_path,
    )
