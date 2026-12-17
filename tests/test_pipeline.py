"""Offline unit tests for unified incremental pipeline orchestration."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError

from src.config import load_settings
from src.pipeline import resolve_sync_window, run_full_pipeline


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
    return load_settings(env_file=tmp_path / ".env", project_root=tmp_path)


def test_resolve_sync_window_auto_catchup_and_overrides(tmp_path: Path):
    daily_dir = tmp_path / "daily"
    daily_dir.mkdir(parents=True)
    today = date(2026, 12, 20)

    # Empty dir -> defaults to last 7 days
    s, e = resolve_sync_window(daily_dir, today=today)
    assert (s, e) == (date(2026, 12, 14), date(2026, 12, 20))

    # Existing 2026-12-16 with refresh_recent_days=2 -> resumes from 2026-12-15
    (daily_dir / "2026-12-16.json").write_text("{}", encoding="utf-8")
    s2, e2 = resolve_sync_window(daily_dir, refresh_recent_days=2, today=today)
    assert (s2, e2) == (date(2026, 12, 15), date(2026, 12, 20))

    # Very old cache is clamped by max_auto_lookback_days=30
    (daily_dir / "2026-12-16.json").unlink()
    (daily_dir / "2021-01-01.json").write_text("{}", encoding="utf-8")
    s3, e3 = resolve_sync_window(daily_dir, max_auto_lookback_days=30, today=today)
    assert (s3, e3) == (date(2026, 11, 21), date(2026, 12, 20))

    # Explicit --days and --start overrides
    assert resolve_sync_window(daily_dir, days=5, today=today) == (date(2026, 12, 16), date(2026, 12, 20))
    assert resolve_sync_window(daily_dir, start=date(2025, 1, 1), today=today) == (
        date(2025, 1, 1),
        date(2026, 12, 20),
    )


def test_run_full_pipeline_skip_fetch_and_non_interactive_mfa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)
    settings.raw_daily_dir.mkdir(parents=True, exist_ok=True)
    settings.raw_activities_dir.mkdir(parents=True, exist_ok=True)

    # Seed minimal raw daily + activity JSON
    (settings.raw_daily_dir / "2026-12-16.json").write_text(
        json.dumps({"date": "2026-12-16", "stats": {"restingHeartRate": 45}}),
        encoding="utf-8",
    )
    (settings.raw_activities_dir / "101.json").write_text(
        json.dumps(
            {
                "activityId": 101,
                "startTimeLocal": "2026-12-16 07:00:00",
                "startTimeGMT": "2026-12-15 23:00:00",
                "activityType": {"typeKey": "running"},
                "duration": 1800.0,
                "averageHR": 148.0,
                "activityTrainingLoad": 80.0,
            }
        ),
        encoding="utf-8",
    )

    # skip_fetch must NOT touch get_garmin_client
    def _fail_if_called(*args, **kwargs):
        raise AssertionError("get_garmin_client should not be called when skip_fetch=True")

    monkeypatch.setattr("src.pipeline.get_garmin_client", _fail_if_called)

    res = run_full_pipeline(
        settings=settings,
        skip_fetch=True,
        non_interactive=True,
        workers=1,
    )
    assert res.daily_build is not None and res.daily_build.rows_written == 1
    assert res.activity_build is not None and res.activity_build.rows_written == 1
    assert res.load_metrics is not None and res.load_metrics.days_written == 1
    assert (settings.processed_dir / "metrics_daily_load_recovery.parquet").is_file()
    df_load = pd.read_parquet(settings.processed_dir / "metrics_daily_load_recovery.parquet")
    assert len(df_load) == 1

    # non_interactive=True passes fail-fast MFA guard
    captured_prompt_mfa = {}

    def _fake_get_client(s, prompt_mfa=None, interactive_fallback=False):
        captured_prompt_mfa["fn"] = prompt_mfa
        raise GarminConnectAuthenticationError("token expired")

    monkeypatch.setattr("src.pipeline.get_garmin_client", _fake_get_client)
    with pytest.raises(GarminConnectAuthenticationError):
        run_full_pipeline(settings=settings, non_interactive=True)
    assert callable(captured_prompt_mfa["fn"])
    with pytest.raises(GarminConnectAuthenticationError):
        captured_prompt_mfa["fn"]()


def test_run_full_pipeline_rate_limit_continues_offline_stages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)

    monkeypatch.setattr("src.pipeline.get_garmin_client", lambda *a, **kw: object())

    def _raise_429(*args, **kwargs):
        raise GarminConnectTooManyRequestsError("429")

    monkeypatch.setattr("src.pipeline.sync_activities", _raise_429)

    res = run_full_pipeline(
        settings=settings,
        days=2,
        non_interactive=True,
        workers=1,
    )
    assert res.rate_limited is True
    assert res.daily_build is not None
    assert res.activity_build is not None
    assert res.fit_build is not None
    assert res.load_metrics is not None
