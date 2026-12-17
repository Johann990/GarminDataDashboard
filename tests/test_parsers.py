"""Offline unit tests for Phase 3 parsers and vectorized signal cleaning."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config import load_settings
from src.parsers.activity_parser import build_activities_table
from src.parsers.cleaning import (
    SEMICIRCLE_TO_DEG,
    clean_heart_rate,
    combine_cadence,
    compute_grade_pct,
    compute_is_moving,
    compute_pace_sec_per_km,
    semicircles_to_degrees,
    smooth_altitude,
)
from src.parsers.daily_parser import build_daily_wellness
from src.parsers.fit_parser import RECORD_COLUMNS, RECORD_COLUMNS_NO_GPS, build_fit_datasets, parse_fit_file


def _make_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for key in (
        "GARMIN_EMAIL",
        "GARMIN_PASSWORD",
        "GARMIN_TOKEN_DIR",
        "GARMIN_IS_CN",
        "FETCH_START_DATE",
        "REQUEST_DELAY_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)
    settings = load_settings(env_file=tmp_path / ".env", project_root=tmp_path)
    settings.raw_daily_dir.mkdir(parents=True, exist_ok=True)
    settings.raw_activities_dir.mkdir(parents=True, exist_ok=True)
    settings.raw_fit_dir.mkdir(parents=True, exist_ok=True)
    settings.processed_dir.mkdir(parents=True, exist_ok=True)
    return settings


def test_cleaning_conversions_and_filters():
    # Semicircles -> degrees & bound check
    lat_semi = round(25.033 / SEMICIRCLE_TO_DEG)
    out_of_range = round(120.0 / SEMICIRCLE_TO_DEG)
    lat_deg = semicircles_to_degrees(pd.Series([lat_semi, out_of_range, None]), max_abs_deg=90.0)
    assert lat_deg.iloc[0] == pytest.approx(25.033, abs=1e-5)
    assert np.isnan(lat_deg.iloc[1])
    assert np.isnan(lat_deg.iloc[2])

    # Heart rate outlier filtering
    hr = clean_heart_rate(pd.Series([20, 30, 145, 240, 255, None]))
    assert np.isnan(hr.iloc[0])
    assert hr.iloc[1] == 30.0
    assert hr.iloc[2] == 145.0
    assert hr.iloc[3] == 240.0
    assert np.isnan(hr.iloc[4])
    assert np.isnan(hr.iloc[5])

    # Speed -> pace sec/km
    pace = compute_pace_sec_per_km(pd.Series([0.0, 0.2, 4.0, 5.0]))
    assert np.isnan(pace.iloc[0])
    assert np.isnan(pace.iloc[1])
    assert pace.iloc[2] == pytest.approx(250.0)
    assert pace.iloc[3] == pytest.approx(200.0)

    # Double-leg running cadence vs 1x cycling cadence
    run_cad = combine_cadence(pd.Series([87, 90, np.nan]), pd.Series([0.5, 0.0, 0.5]), sport="running")
    assert run_cad.iloc[0] == pytest.approx(175.0)
    assert run_cad.iloc[1] == pytest.approx(180.0)
    assert np.isnan(run_cad.iloc[2])

    cyc_cad = combine_cadence(pd.Series([85, 92]), pd.Series([0.0, 0.0]), sport="cycling")
    assert cyc_cad.iloc[0] == pytest.approx(85.0)
    assert cyc_cad.iloc[1] == pytest.approx(92.0)

    # Moving vs stationary/pause gap
    moving = compute_is_moving(
        dt_sec=pd.Series([1.0, 1.0, 12.0, 1.0]),
        speed_mps=pd.Series([3.2, 0.2, 3.0, np.nan]),
    )
    assert list(moving) == [True, False, False, False]


def test_smooth_altitude_and_grade_pct():
    # All-NaN altitude remains all-NaN
    all_nan = smooth_altitude(pd.Series([np.nan, np.nan, np.nan]))
    assert all_nan.isna().all()

    # Short series (< window_length) does not raise
    short = smooth_altitude(pd.Series([100.0, 100.5, 101.0]), window_length=11, polyorder=2)
    assert len(short) == 3
    assert short.notna().all()

    # 10% climb grade calculation + stationary segment NaN
    n = 30
    dist = pd.Series(np.arange(n, dtype="float64") * 3.0)
    alt = pd.Series(100.0 + dist * 0.10)
    smooth = smooth_altitude(alt, window_length=11, polyorder=2)
    grade = compute_grade_pct(dist, smooth, half_window=5, min_delta_dist_m=5.0)
    assert grade.iloc[15] == pytest.approx(10.0, abs=0.1)

    stationary_dist = pd.Series([0.0] * 20)
    stationary_alt = pd.Series([100.0] * 20)
    stationary_grade = compute_grade_pct(stationary_dist, stationary_alt, half_window=5, min_delta_dist_m=5.0)
    assert stationary_grade.isna().all()


def test_daily_parser_multidevice_wakeup_and_legacy_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)

    # Legacy 2021-style day lacking HRV / readiness / training_status
    legacy_day = {
        "date": "2021-06-01",
        "stats": {"restingHeartRate": 52, "totalSteps": 8200, "activeKilocalories": 410},
        "hrv": None,
        "rhr": None,
        "sleep": None,
        "training_readiness": None,
        "training_status": None,
        "stress": None,
    }
    (settings.raw_daily_dir / "2021-06-01.json").write_text(json.dumps(legacy_day), encoding="utf-8")

    # Modern day with multiple readiness entries and multiple devices
    modern_day = {
        "date": "2026-12-16",
        "stats": {"restingHeartRate": 48, "lastSevenDaysAvgRestingHeartRate": 46, "totalSteps": 12000},
        "hrv": {
            "hrvSummary": {
                "lastNightAvg": 64,
                "lastNight5MinHigh": 82,
                "weeklyAvg": 61,
                "status": "BALANCED",
                "baseline": {"lowUpper": 50, "balancedLow": 55, "balancedUpper": 72},
            }
        },
        "rhr": {
            "allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [{"value": 47.0}]}}
        },
        "sleep": {
            "dailySleepDTO": {
                "sleepTimeSeconds": 25200,
                "deepSleepSeconds": 5400,
                "sleepScores": {"overall": {"value": 81, "qualifierKey": "GOOD"}},
            }
        },
        "training_readiness": [
            {"inputContext": "UPDATE_REALTIME_VARIABLES", "score": 45, "level": "LOW", "recoveryTime": 600},
            {"inputContext": "AFTER_WAKEUP_RESET", "score": 78, "level": "HIGH", "recoveryTime": 240},
        ],
        "training_status": {
            "mostRecentVO2Max": {"generic": {"vo2MaxPreciseValue": 54.3}},
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "111": {"primaryTrainingDevice": False, "trainingStatus": 2, "acuteTrainingLoadDTO": {"dailyAcuteChronicWorkloadRatio": 0.5}},
                    "222": {"primaryTrainingDevice": True, "trainingStatus": 4, "acuteTrainingLoadDTO": {"dailyTrainingLoadAcute": 620, "dailyTrainingLoadChronic": 540, "dailyAcuteChronicWorkloadRatio": 1.15, "acwrStatus": "OPTIMAL"}},
                }
            },
            "mostRecentTrainingLoadBalance": {
                "metricsTrainingLoadBalanceDTOMap": {
                    "111": {"primaryTrainingDevice": False, "monthlyLoadAerobicLow": 100},
                    "222": {"primaryTrainingDevice": True, "monthlyLoadAerobicLow": 950, "monthlyLoadAerobicHigh": 1400, "monthlyLoadAnaerobic": 300},
                }
            },
        },
    }
    (settings.raw_daily_dir / "2026-12-16.json").write_text(json.dumps(modern_day), encoding="utf-8")

    res = build_daily_wellness(settings)
    assert res.files_found == 2
    assert res.rows_written == 2
    assert res.errors == []

    df = pd.read_parquet(res.output_path)
    assert list(df["date"].dt.strftime("%Y-%m-%d")) == ["2021-06-01", "2026-12-16"]
    assert df.loc[0, "resting_hr"] == 52.0
    assert pd.isna(df.loc[0, "hrv_last_night_avg"])

    assert df.loc[1, "resting_hr"] == 47.0
    assert df.loc[1, "readiness_score"] == 78.0
    assert df.loc[1, "recovery_time_min"] == 240.0
    assert df.loc[1, "garmin_acwr"] == pytest.approx(1.15)
    assert df.loc[1, "garmin_acwr_status"] == "OPTIMAL"
    assert df.loc[1, "monthly_load_aerobic_low"] == pytest.approx(950.0)
    assert df.loc[1, "sleep_score"] == 81.0
    assert df.loc[1, "sleep_score_qualifier"] == "GOOD"


def test_activity_parser_unit_conversions_and_has_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)
    (settings.raw_fit_dir / "9001.fit").write_bytes(b"placeholder")

    act = {
        "activityId": 9001,
        "activityName": "Tempo Run",
        "startTimeLocal": "2026-12-15 06:30:00",
        "startTimeGMT": "2026-12-14 22:30:00",
        "activityType": {"typeKey": "running"},
        "distance": 10000.0,
        "duration": 2700.0,
        "averageHR": 156.0,
        "averageRunningCadenceInStepsPerMinute": 176.5,
        "avgVerticalOscillation": 9.4,   # cm -> 94.0 mm
        "avgStrideLength": 115.2,        # cm -> 1152.0 mm
        "avgGroundContactTime": 248.0,   # ms
        "activityTrainingLoad": 135.0,
    }
    (settings.raw_activities_dir / "9001.json").write_text(json.dumps(act), encoding="utf-8")

    res = build_activities_table(settings)
    assert res.rows_written == 1
    df = pd.read_parquet(res.output_path)
    assert df.loc[0, "activity_id"] == "9001"
    assert bool(df.loc[0, "has_fit"]) is True
    assert df.loc[0, "avg_vertical_oscillation_mm"] == pytest.approx(94.0)
    assert df.loc[0, "avg_stride_length_mm"] == pytest.approx(1152.0)
    assert df.loc[0, "avg_ground_contact_time_ms"] == pytest.approx(248.0)


def test_fit_parser_mocked_decode_and_incremental_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)
    fit_path = settings.raw_fit_dir / "5555.fit"
    fit_path.write_bytes(b"fake-fit-binary-v1")

    t0 = datetime(2026, 12, 16, 0, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(25):
        records.append(
            {
                "timestamp": t0 + timedelta(seconds=i),
                "distance": float(i * 3.0),
                "enhanced_speed": 3.0,
                "enhanced_altitude": 100.0 + i * 0.3,
                "heart_rate": 150,
                "cadence": 87,
                "fractional_cadence": 0.5,
                "vertical_oscillation": 85.0,
                "vertical_ratio": 8.2,
                "stance_time": 245.0,
                "step_length": 1030.0,
                "power": 280,
                "temperature": 22,
                "position_lat": round(25.033 / SEMICIRCLE_TO_DEG),
                "position_long": round(121.565 / SEMICIRCLE_TO_DEG),
            }
        )

    fake_messages = {
        "session_mesgs": [{"sport": "running", "sub_sport": "trail"}],
        "record_mesgs": records,
        "lap_mesgs": [
            {
                "message_index": 0,
                "start_time": t0,
                "total_elapsed_time": 25.0,
                "total_timer_time": 25.0,
                "total_distance": 75.0,
                "enhanced_avg_speed": 3.0,
                "avg_heart_rate": 150,
                "max_heart_rate": 155,
                "avg_running_cadence": 87,
                "avg_fractional_cadence": 0.5,
                "total_ascent": 7,
                "total_descent": 0,
                "lap_trigger": "session_end",
                "intensity": "active",
            }
        ],
    }

    decode_calls = 0

    class FakeStream:
        @staticmethod
        def from_file(path_str: str):
            return path_str

    class FakeDecoder:
        def __init__(self, stream):
            self.stream = stream

        def read(self):
            nonlocal decode_calls
            decode_calls += 1
            return fake_messages, []

    monkeypatch.setattr("src.parsers.fit_parser.Stream", FakeStream)
    monkeypatch.setattr("src.parsers.fit_parser.Decoder", FakeDecoder)

    # Direct parse_fit_file with GPS and drop_gps=True
    rec_df, lap_df, meta = parse_fit_file(fit_path, drop_gps=False)
    assert list(rec_df.columns) == list(RECORD_COLUMNS)
    assert rec_df["cadence_spm"].iloc[0] == pytest.approx(175.0)
    assert rec_df["lat_deg"].iloc[0] == pytest.approx(25.033, abs=1e-5)
    assert lap_df["avg_cadence_spm"].iloc[0] == pytest.approx(175.0)
    assert meta["sport"] == "running"

    rec_no_gps, _, _ = parse_fit_file(fit_path, drop_gps=True)
    assert list(rec_no_gps.columns) == list(RECORD_COLUMNS_NO_GPS)

    # First build_fit_datasets -> parses 1 file
    decode_calls = 0
    res1 = build_fit_datasets(settings, workers=1, show_progress=False)
    assert res1.parsed == 1
    assert res1.skipped == 0
    assert res1.total_records == 25
    assert res1.total_laps == 1
    assert decode_calls == 1
    assert (settings.processed_fit_records_dir / "5555.parquet").is_file()

    # Second build_fit_datasets -> skips cached file and preserves fit_laps.parquet
    res2 = build_fit_datasets(settings, workers=1, show_progress=False)
    assert res2.parsed == 0
    assert res2.skipped == 1
    assert res2.total_records == 25
    assert res2.total_laps == 1
    assert decode_calls == 1
    laps_saved = pd.read_parquet(settings.processed_dir / "fit_laps.parquet")
    assert len(laps_saved) == 1

    # Force re-parse
    res3 = build_fit_datasets(settings, force=True, workers=1, show_progress=False)
    assert res3.parsed == 1
    assert res3.skipped == 0
    assert decode_calls == 2
