"""Offline unit tests for Track B Google Sheets / Apps Script exporter."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config import load_settings
from src.export.gas_sync import build_gas_payload, export_sheets_csv, push_payload_to_gas
from src.parsers.cleaning import write_parquet_atomic


def _make_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for key in (
        "GARMIN_EMAIL",
        "GARMIN_PASSWORD",
        "GARMIN_TOKEN_DIR",
        "GARMIN_IS_CN",
        "FETCH_START_DATE",
        "REQUEST_DELAY_SECONDS",
        "GAS_WEBHOOK_URL",
        "GAS_SYNC_SECRET",
    ):
        monkeypatch.delenv(key, raising=False)
    settings = load_settings(env_file=tmp_path / ".env", project_root=tmp_path)
    settings.processed_dir.mkdir(parents=True, exist_ok=True)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    return settings


def test_build_gas_payload_json_safe_and_no_gps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = _make_settings(tmp_path, monkeypatch)

    load_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-15", "2026-12-16"]),
            "activity_count": [1, 0],
            "daily_load": [120.5, 0.0],
            "ewma_acute_load": [100.0, 90.0],
            "ewma_chronic_load": [95.0, 94.0],
            "ewma_acwr": [1.05, np.nan],
            "acwr_zone": ["optimal", None],
            "resting_hr": [45.0, 46.0],
            "hrv_last_night_avg": [52.0, np.nan],
            "recovery_flag": ["green", "yellow"],
        }
    )
    econ_df = pd.DataFrame(
        {
            "activity_id": ["101"],
            "date": pd.to_datetime(["2026-12-15"]),
            "activity_type": ["running"],
            "distance_m": [10000.0],
            "moving_sec": [2800.0],
            "avg_hr_bpm": [150.0],
            "avg_pace_sec_per_km": [280.0],
            "avg_gap_pace_sec_per_km": [275.0],
            "ef_speed": [1.42],
            "ef_gap": [1.45],
            "cardiac_drift_pct": [2.4],
            "is_steady_aerobic": [True],
            "lat_deg": [25.033],
            "lon_deg": [121.565],
        }
    )
    trail_df = pd.DataFrame(
        {
            "activity_id": ["102"],
            "date": pd.to_datetime(["2026-12-14"]),
            "activity_type": ["trail_running"],
            "distance_m": [15000.0],
            "elevation_gain_m": [650.0],
            "elevation_loss_m": [640.0],
            "avg_pace_sec_per_km": [420.0],
            "avg_gap_pace_sec_per_km": [330.0],
            "gap_pace_gain_sec_per_km": [90.0],
            "uphill_vam_mph": [710.0],
            "downhill_eccentric_load": [210.0],
            "uphill_fatigue_drift_pct": [4.1],
        }
    )

    write_parquet_atomic(load_df, settings.processed_dir / "metrics_daily_load_recovery.parquet")
    write_parquet_atomic(econ_df, settings.processed_dir / "metrics_running_economy.parquet")
    write_parquet_atomic(trail_df, settings.processed_dir / "metrics_trail_summary.parquet")

    payload = build_gas_payload(settings)
    serialized = json.dumps(payload, allow_nan=False)
    assert "lat_deg" not in serialized
    assert "lon_deg" not in serialized
    assert "25.033" not in serialized
    assert payload["meta"]["gps_included"] is False
    assert len(payload["kpis"]) == 6
    assert len(payload["sheets"]["Daily_Summary"]["rows"]) == 2
    assert len(payload["sheets"]["Running_Economy"]["rows"]) == 1
    assert len(payload["sheets"]["Trail_GAP"]["rows"]) == 1
    trail_hdrs = set(payload["sheets"]["Trail_GAP"]["headers"])
    assert {
        "category_zh",
        "moving_time_str",
        "eq_flat_km",
        "elev_density_m_per_km",
        "difficulty_label",
        "time_per_1000m_str",
        "downhill_impact_label",
        "uphill_fatigue_label",
    }.issubset(trail_hdrs)
    assert "Coach_Insights" in payload["sheets"]
    assert "Weekly_Plan" in payload["sheets"]
    assert "Race_Calendar" in payload["sheets"]
    assert "Coach_Reminders" in payload["sheets"]
    assert "Race_Pacing" in payload["sheets"]
    assert "Daily_Brief" in payload["sheets"]
    assert len(payload["sheets"]["Daily_Brief"]["rows"]) >= 10

    race_rows = payload["sheets"]["Race_Calendar"]["rows"]
    assert len(race_rows) >= 1
    dates = [row[2] for row in race_rows]
    assert dates == sorted(dates)
    assert len(payload["sheets"]["Coach_Reminders"]["rows"]) >= 2

    csv_paths = export_sheets_csv(payload, settings.reports_dir / "sheets_export")
    assert len(csv_paths) == 9
    for p in csv_paths:
        assert p.is_file()


def test_push_payload_to_gas_mocked(monkeypatch: pytest.MonkeyPatch):
    captured = {}

    class FakeResponse:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body)

        def json(self):
            return self._body

    def _fake_post(url, json=None, timeout=None, allow_redirects=None):
        captured["url"] = url
        captured["json"] = json
        if json.get("secret") != "good_secret":
            return FakeResponse(200, {"ok": False, "error": "Unauthorized"})
        return FakeResponse(200, {"ok": True, "updated": {"Daily_Summary": 2}})

    monkeypatch.setattr("src.export.gas_sync.requests.post", _fake_post)

    res = push_payload_to_gas({"sheets": {}}, "https://script.google.com/macros/s/abc/exec", "good_secret")
    assert res["ok"] is True
    assert captured["json"]["secret"] == "good_secret"

    with pytest.raises(RuntimeError, match="Unauthorized"):
        push_payload_to_gas({"sheets": {}}, "https://script.google.com/macros/s/abc/exec", "bad_secret")
