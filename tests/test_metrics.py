"""Offline unit tests for Phase 4 quantitative sports analytics models."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from src.config import AthleteConfig
from src.metrics.hr_zones import classify_hr_zones, compute_hr_zone_distribution
from src.metrics.running_economy import analyze_running_activity, compute_normalized_power
from src.metrics.trail_gap import analyze_trail_activity, minetti_cost_ratio
from src.metrics.training_load import compute_banister_trimp, compute_daily_load_and_recovery


def test_jack_daniels_pct_lthr_zones():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0, ftp_watts=304.0)
    assert athlete.hr_zone_thresholds_bpm() == (117, 142, 158, 163, 168)

    hrs = pd.Series([116, 117, 141, 142, 157, 158, 162, 163, 168, 169, np.nan])
    zones = classify_hr_zones(hrs, athlete)
    assert list(zones.iloc[:-1]) == ["Z0", "Z1", "Z1", "Z2", "Z2", "Z3", "Z3", "Z4", "Z4", "Z5"]
    assert pd.isna(zones.iloc[-1])

    dist = compute_hr_zone_distribution(
        pd.Series([115.0, 130.0, 150.0, 165.0]),
        pd.Series([1.0, 2.0, 5.0, 2.0]),
        athlete,
    )
    assert dist["z0_pct"] == pytest.approx(10.0)
    assert dist["z1_pct"] == pytest.approx(20.0)
    assert dist["z2_pct"] == pytest.approx(50.0)
    assert dist["z4_pct"] == pytest.approx(20.0)


def test_training_load_ewma_acwr_trimp_calibration_and_hrv_baseline():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)

    # Compute expected raw TRIMP for a 60-min run at 150 bpm
    raw_trimp = float(
        compute_banister_trimp(
            pd.Series([3600.0]),
            pd.Series([150.0]),
            resting_hr=44.0,
            max_hr=177.0,
        ).iloc[0]
    )
    assert raw_trimp > 0.0

    # 35 days of activities: days 0-9 lack Garmin Load (TRIMP backfill), days 10-34 have exact 1.5x raw_trimp
    base_date = pd.Timestamp("2026-01-01")
    act_rows = []
    for i in range(35):
        d = base_date + pd.Timedelta(days=i)
        if i % 2 == 0:  # every other day -> rest days exist between them
            act_rows.append(
                {
                    "activity_id": str(i + 1),
                    "date": d,
                    "duration_sec": 3600.0,
                    "avg_hr": 150.0,
                    "distance_m": 10000.0,
                    "elevation_gain_m": 50.0,
                    "activity_training_load": np.nan if i < 10 else raw_trimp * 1.5,
                }
            )
    acts_df = pd.DataFrame(act_rows)

    # 15 days of daily wellness at end of window
    daily_rows = []
    for i in range(20, 35):
        d = base_date + pd.Timedelta(days=i)
        # First 14 days steady HRV=60 (with small variation), last day drops to 40
        hrv_val = 60.0 + (i % 3) - 1.0 if i < 34 else 40.0
        daily_rows.append(
            {
                "date": d,
                "resting_hr": 44.0 if i < 34 else 49.0,
                "hrv_last_night_avg": hrv_val,
                "hrv_baseline_balanced_low": 55.0,
                "hrv_baseline_balanced_upper": 65.0,
                "hrv_status": "BALANCED" if i < 34 else "LOW",
                "sleep_total_sec": 25200.0,
                "sleep_deep_sec": 5040.0,
                "sleep_rem_sec": 5040.0,
                "sleep_score": 80.0 if i < 34 else 55.0,
                "readiness_score": 75.0,
            }
        )
    daily_df = pd.DataFrame(daily_rows)

    out_df, meta = compute_daily_load_and_recovery(acts_df, daily_df, athlete)
    assert meta["trimp_calibration_overlaps"] == 13
    assert meta["trimp_scale_factor"] == pytest.approx(1.5, abs=1e-6)
    assert meta["trimp_fallback_activities"] == 5
    assert len(out_df) == 35  # continuous calendar with rest days filled 0

    # Rest day check (day 1)
    assert out_df.loc[1, "daily_load"] == 0.0
    # First 27 days masked NaN for ACWR; day 28+ valid
    assert out_df.loc[:26, "ewma_acwr"].isna().all()
    assert pd.notna(out_df.loc[27, "ewma_acwr"])
    assert out_df.loc[34, "acwr_zone"] in {"undertrained", "optimal", "caution", "high_risk"}

    # Shifted HRV baseline must NOT include today's drop (40.0)
    last = out_df.iloc[-1]
    assert last["hrv_baseline_60d_mean"] == pytest.approx(60.0, abs=0.5)
    assert last["hrv_zscore"] < -1.0
    assert last["hrv_garmin_dev_pct"] == pytest.approx((40.0 - 60.0) / 60.0 * 100.0)
    assert last["rhr_delta_bpm"] == pytest.approx(5.0, abs=0.2)
    assert last["recovery_flag"] == "red"


def test_minetti_cost_ratio_values():
    ratios = minetti_cost_ratio(pd.Series([0.0, 10.0, -10.0, -20.0, np.nan]))
    assert ratios.iloc[0] == pytest.approx(1.0, abs=1e-6)
    assert ratios.iloc[1] == pytest.approx(1.66, abs=0.02)
    assert ratios.iloc[2] == pytest.approx(0.61, abs=0.02)
    assert ratios.iloc[3] == pytest.approx(0.50, abs=0.02)
    assert ratios.iloc[4] == pytest.approx(1.0, abs=1e-6)


def test_running_economy_cardiac_drift_and_mechanics_drift():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    # 40-minute flat steady run at 3.0 m/s:
    # 0-600s warmup (excluded), 600-1500s 1st half HR=140 GCT=240ms, 1500-2400s 2nd half HR=154 GCT=250ms
    n = 2400
    t0 = datetime(2026, 12, 10, 6, 0, 0, tzinfo=timezone.utc)
    hrs = np.full(n, 135.0)
    hrs[600:1500] = 140.0
    hrs[1500:2400] = 154.0
    gcts = np.full(n, 240.0)
    gcts[1500:2400] = 250.0

    rec_df = pd.DataFrame(
        {
            "timestamp": [t0 + timedelta(seconds=i) for i in range(n)],
            "elapsed_sec": np.arange(n, dtype="float64"),
            "dt_sec": np.ones(n, dtype="float64"),
            "distance_m": np.arange(n, dtype="float64") * 3.0,
            "delta_distance_m": np.full(n, 3.0),
            "speed_mps": np.full(n, 3.0),
            "pace_sec_per_km": np.full(n, 1000.0 / 3.0),
            "altitude_m": np.full(n, 50.0),
            "altitude_smooth_m": np.full(n, 50.0),
            "grade_pct": np.zeros(n, dtype="float64"),
            "heart_rate_bpm": hrs,
            "cadence_spm": np.full(n, 176.0),
            "vertical_oscillation_mm": np.full(n, 85.0),
            "vertical_ratio_pct": np.full(n, 8.0),
            "stance_time_ms": gcts,
            "step_length_mm": np.full(n, 1020.0),
            "power_w": np.full(n, 260.0),
            "temperature_c": np.full(n, 20.0),
            "is_moving": np.ones(n, dtype="bool"),
        }
    )

    act_row = {
        "activity_id": "test_run_1",
        "date": pd.Timestamp("2026-12-10"),
        "activity_type": "running",
        "distance_m": 7200.0,
        "elevation_gain_m": 0.0,
    }
    res = analyze_running_activity(rec_df, act_row, athlete)
    assert res["drift_eligible"] is True
    assert res["is_steady_aerobic"] is True
    assert res["ef1_speed"] == pytest.approx(180.0 / 140.0, abs=0.01)
    assert res["ef2_speed"] == pytest.approx(180.0 / 154.0, abs=0.01)
    assert res["cardiac_drift_pct"] == pytest.approx(9.09, abs=0.2)
    assert res["gct_drift_ms"] == pytest.approx(10.0, abs=0.1)
    assert compute_normalized_power(rec_df["power_w"]) == pytest.approx(260.0, abs=0.1)


def test_trail_gap_climb_and_descent_analysis():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    # 200s +10% climb at 2.5 m/s followed by 200s -12% descent at 3.5 m/s
    n = 400
    grades = np.concatenate([np.full(200, 10.0), np.full(200, -12.0)])
    speeds = np.concatenate([np.full(200, 2.5), np.full(200, 3.5)])
    hrs = np.concatenate([np.full(200, 160.0), np.full(200, 138.0)])
    delta_d = speeds * 1.0
    dist = np.cumsum(delta_d)
    alt = 100.0 + np.cumsum(delta_d * (grades / 100.0))

    rec_df = pd.DataFrame(
        {
            "dt_sec": np.ones(n, dtype="float64"),
            "delta_distance_m": delta_d,
            "distance_m": dist,
            "speed_mps": speeds,
            "altitude_smooth_m": alt,
            "grade_pct": grades,
            "heart_rate_bpm": hrs,
            "is_moving": np.ones(n, dtype="bool"),
        }
    )

    act_row = {
        "activity_id": "test_trail_1",
        "date": pd.Timestamp("2026-12-12"),
        "activity_type": "trail_running",
        "distance_m": float(dist[-1]),
        "elevation_gain_m": 50.0,
        "elevation_loss_m": 84.0,
    }
    summary, bins = analyze_trail_activity(rec_df, act_row, athlete)
    assert summary["gap_pace_gain_sec_per_km"] > 0.0
    assert summary["uphill_vam_mph"] > 800.0
    assert summary["downhill_eccentric_load"] > 0.0
    assert summary["uphill_avg_hr"] == pytest.approx(160.0, abs=0.1)
    assert summary["downhill_avg_hr"] == pytest.approx(138.0, abs=0.1)
    assert sum(b["time_pct"] for b in bins) == pytest.approx(100.0, abs=1e-6)
