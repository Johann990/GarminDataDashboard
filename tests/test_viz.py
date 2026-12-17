"""Offline unit tests for Phase 5 Plotly charts and interactive HTML dashboard."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.config import AthleteConfig, load_settings
from src.i18n import STRINGS, normalize_lang, t
from src.parsers.cleaning import write_parquet_atomic
from src.viz import (
    build_acwr_chart,
    build_dashboard,
    build_ef_drift_chart,
    build_gap_comparison_chart,
    build_grade_profile_chart,
    build_hr_zone_mix_chart,
    build_mechanics_chart,
    build_recovery_chart,
    build_trail_fatigue_chart,
)
from src.viz.chart_guides import CHART_GUIDES, CHART_GUIDES_EN, get_chart_guides
from src.viz.dashboard import compute_kpi_cards
from src.viz.theme import format_pace_str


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
    settings.processed_dir.mkdir(parents=True, exist_ok=True)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    return settings


def _synthetic_tables():
    dates = pd.date_range("2026-10-01", periods=40, freq="D")
    load_df = pd.DataFrame(
        {
            "date": dates,
            "daily_garmin_load": np.linspace(50.0, 120.0, 40),
            "daily_trimp_load": np.zeros(40),
            "ewma_acute_load": np.linspace(60.0, 100.0, 40),
            "ewma_chronic_load": np.linspace(70.0, 90.0, 40),
            "ewma_acwr": np.where(np.arange(40) >= 27, 1.05, np.nan),
            "acwr_zone": ["optimal" if i >= 27 else None for i in range(40)],
            "garmin_acwr": np.where(np.arange(40) >= 35, 1.0, np.nan),
            "resting_hr": np.full(40, 45.0),
            "rhr_7d_baseline": np.full(40, 44.5),
            "hrv_last_night_avg": np.linspace(50.0, 62.0, 40),
            "hrv_7d_avg": np.linspace(52.0, 60.0, 40),
            "hrv_baseline_balanced_low": np.full(40, 48.0),
            "hrv_baseline_balanced_upper": np.full(40, 66.0),
            "hrv_status": ["BALANCED"] * 40,
            "sleep_hours": np.full(40, 7.2),
            "sleep_score": np.full(40, 78.0),
            "readiness_score": np.full(40, 72.0),
            "recovery_flag": ["green"] * 40,
        }
    )

    run_dates = pd.date_range("2026-10-05", periods=6, freq="5D")
    econ_df = pd.DataFrame(
        {
            "activity_id": [f"r{i}" for i in range(6)],
            "date": run_dates,
            "activity_type": ["running"] * 6,
            "moving_sec": np.full(6, 2400.0),
            "avg_pace_sec_per_km": np.full(6, 320.0),
            "ef_speed": np.linspace(1.18, 1.25, 6),
            "ef_gap": np.linspace(1.20, 1.28, 6),
            "cardiac_drift_pct": [2.8, 3.5, 4.1, 5.2, 3.1, 2.9],
            "drift_eligible": [True] * 6,
            "is_steady_aerobic": [True] * 6,
            "avg_cadence_spm": np.full(6, 178.0),
            "avg_gct_ms": np.full(6, 248.0),
            "avg_vo_mm": np.full(6, 82.0),
            "gct_drift_ms": [0.5, 1.2, -0.4, 2.1, 0.2, 0.1],
            "z0_pct": [5.0] * 6,
            "z1_pct": [20.0] * 6,
            "z2_pct": [60.0] * 6,
            "z3_pct": [10.0] * 6,
            "z4_pct": [5.0] * 6,
            "z5_pct": [0.0] * 6,
        }
    )

    trail_summary_df = pd.DataFrame(
        {
            "activity_id": ["t1", "t2", "t3"],
            "date": pd.to_datetime(["2026-10-15", "2026-11-01", "2026-11-10"]),
            "activity_type": ["trail_running", "hiking", "running"],
            "elevation_gain_m": [420.0, 750.0, 120.0],
            "avg_pace_sec_per_km": [420.0, 720.0, 350.0],
            "avg_gap_pace_sec_per_km": [340.0, 520.0, 330.0],
            "gap_pace_gain_sec_per_km": [80.0, 200.0, 20.0],
            "uphill_vam_mph": [720.0, 560.0, np.nan],
            "downhill_eccentric_load": [180.0, 320.0, 40.0],
            "uphill_fatigue_drift_pct": [3.5, 6.2, np.nan],
        }
    )

    trail_bins_df = pd.DataFrame(
        {
            "activity_id": ["t1"] * 5,
            "date": pd.to_datetime(["2026-10-15"] * 5),
            "activity_type": ["trail_running"] * 5,
            "grade_bin": ["steep_down", "mod_down", "flat", "mod_up", "steep_up"],
            "moving_sec": [300.0, 600.0, 900.0, 800.0, 400.0],
            "avg_hr_bpm": [132.0, 136.0, 145.0, 154.0, 160.0],
            "ef_gap": [0.7, 1.0, 1.25, 1.5, 1.9],
            "z0_pct": [10.0, 5.0, 0.0, 0.0, 0.0],
            "z1_pct": [40.0, 35.0, 20.0, 10.0, 5.0],
            "z2_pct": [45.0, 50.0, 65.0, 50.0, 35.0],
            "z3_pct": [5.0, 10.0, 10.0, 25.0, 35.0],
            "z4_pct": [0.0, 0.0, 5.0, 10.0, 20.0],
            "z5_pct": [0.0, 0.0, 0.0, 5.0, 5.0],
        }
    )
    return load_df, econ_df, trail_summary_df, trail_bins_df


def test_format_pace_str():
    assert format_pace_str(325.0) == "5:25 /km"
    assert format_pace_str(None) == "N/A"
    assert format_pace_str(0.0) == "N/A"


def test_all_charts_handle_empty_and_populated_dataframes():
    empty = pd.DataFrame()
    for builder in (
        build_acwr_chart,
        build_recovery_chart,
        build_ef_drift_chart,
        build_mechanics_chart,
        build_hr_zone_mix_chart,
        build_gap_comparison_chart,
        build_grade_profile_chart,
        build_trail_fatigue_chart,
    ):
        fig = builder(empty)
        assert isinstance(fig, go.Figure)

    load_df, econ_df, trail_summary_df, trail_bins_df = _synthetic_tables()
    figs = [
        build_acwr_chart(load_df),
        build_recovery_chart(load_df),
        build_ef_drift_chart(econ_df),
        build_mechanics_chart(econ_df),
        build_hr_zone_mix_chart(econ_df),
        build_gap_comparison_chart(trail_summary_df),
        build_grade_profile_chart(trail_bins_df),
        build_trail_fatigue_chart(trail_summary_df),
    ]
    for fig in figs:
        assert isinstance(fig, go.Figure)
        assert len(fig.data) > 0


def test_build_dashboard_cdn_and_inline_html(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = _make_settings(tmp_path, monkeypatch)
    load_df, econ_df, trail_summary_df, trail_bins_df = _synthetic_tables()

    write_parquet_atomic(load_df, settings.processed_dir / "metrics_daily_load_recovery.parquet")
    write_parquet_atomic(econ_df, settings.processed_dir / "metrics_running_economy.parquet")
    write_parquet_atomic(trail_summary_df, settings.processed_dir / "metrics_trail_summary.parquet")
    write_parquet_atomic(trail_bins_df, settings.processed_dir / "metrics_trail_grade_bins.parquet")

    # CDN mode
    cdn_path = settings.reports_dir / "dash_cdn.html"
    res_cdn = build_dashboard(settings, output_path=cdn_path, plotly_js="cdn")
    assert res_cdn.chart_count == 8
    assert cdn_path.is_file()
    cdn_text = cdn_path.read_text(encoding="utf-8")
    assert "Garmin 運動量化分析儀表板" in cdn_text
    assert "cdn.plot.ly" in cdn_text
    assert 'data-target="trail"' in cdn_text
    assert f"LTHR {int(settings.athlete.lthr_bpm)}" in cdn_text

    # Inline self-contained mode
    res_inline = build_dashboard(settings, plotly_js="inline")
    assert res_inline.chart_count == 8
    assert res_inline.output_path == settings.reports_dir / "dashboard.html"
    assert res_inline.file_size_kb > 1000.0
    inline_text = res_inline.output_path.read_text(encoding="utf-8")
    assert "Plotly.newPlot" in inline_text
    assert "lat_deg" not in inline_text
    assert "lon_deg" not in inline_text


def test_chart_guides_complete():
    expected_keys = {
        "acwr",
        "recovery",
        "ef_drift",
        "mechanics",
        "hr_zones",
        "gap_comparison",
        "grade_profile",
        "trail_fatigue",
        "fit_1hz",
        "roadmap",
    }
    assert expected_keys.issubset(CHART_GUIDES.keys())
    for key in expected_keys:
        entry = CHART_GUIDES[key]
        assert entry["title"].strip()
        assert len(entry["body"].strip()) >= 40


def test_bilingual_i18n_and_english_kpis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assert normalize_lang("English") == "en"
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("繁體中文") == "zh"
    assert t("page_title", "en") != t("page_title", "zh")

    for key, pair in STRINGS.items():
        assert isinstance(pair.get("zh"), str) and pair["zh"].strip(), f"Missing zh for {key}"
        assert isinstance(pair.get("en"), str) and pair["en"].strip(), f"Missing en for {key}"

    guides_zh = get_chart_guides("zh")
    guides_en = get_chart_guides("en")
    assert set(guides_zh.keys()) == set(guides_en.keys())
    assert set(CHART_GUIDES_EN.keys()) == set(CHART_GUIDES.keys())
    for key, entry in guides_en.items():
        assert entry["title"].strip(), f"Missing EN chart guide title for {key}"
        assert len(entry["body"].strip()) >= 40, f"Too short EN chart guide body for {key}"

    settings = _make_settings(tmp_path, monkeypatch)
    load_df, econ_df, trail_summary_df, _ = _synthetic_tables()
    kpis_en = compute_kpi_cards(load_df, econ_df, trail_summary_df, settings.athlete, lang="en")
    assert len(kpis_en) == 6
    titles = " | ".join(card["title"] for card in kpis_en)
    assert "EWMA Workload Ratio (ACWR)" in titles
    assert "Recovery Flag & HRV" in titles
    assert "EF(GAP)" in titles
    assert "Hilly Trail" in titles
    assert "Jack Daniels %LTHR Zones" in titles
