"""Offline unit tests for Streamlit Track A single-activity 1Hz diagnostic charts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.config import AthleteConfig
from src.viz.charts_activity import (
    build_activity_zone_bar_chart,
    build_single_activity_timeseries_chart,
)


def _sample_1hz_records(n: int = 120, include_gct: bool = True) -> pd.DataFrame:
    t0 = datetime(2026, 12, 10, 6, 0, 0, tzinfo=timezone.utc)
    return pd.DataFrame(
        {
            "timestamp": [t0 + timedelta(seconds=i) for i in range(n)],
            "elapsed_sec": np.arange(n, dtype="float64"),
            "dt_sec": np.ones(n, dtype="float64"),
            "distance_m": np.arange(n, dtype="float64") * 3.0,
            "speed_mps": np.full(n, 3.0),
            "altitude_m": 50.0 + np.sin(np.linspace(0, 3.14, n)) * 20.0,
            "altitude_smooth_m": 50.0 + np.sin(np.linspace(0, 3.14, n)) * 20.0,
            "grade_pct": np.linspace(-5.0, 8.0, n),
            "heart_rate_bpm": np.linspace(125.0, 166.0, n),
            "cadence_spm": np.full(n, 178.0),
            "stance_time_ms": np.full(n, 245.0) if include_gct else np.full(n, np.nan),
            "power_w": np.full(n, 275.0),
            "is_moving": np.ones(n, dtype="bool"),
        }
    )


def test_single_activity_timeseries_empty_and_axes():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)

    fig_empty = build_single_activity_timeseries_chart(pd.DataFrame(), athlete)
    assert isinstance(fig_empty, go.Figure)

    df = _sample_1hz_records()
    fig_dist = build_single_activity_timeseries_chart(df, athlete, x_axis="distance", smooth_window_sec=15)
    assert isinstance(fig_dist, go.Figure)
    assert len(fig_dist.data) >= 6

    fig_time = build_single_activity_timeseries_chart(df, athlete, x_axis="time", smooth_window_sec=15)
    assert isinstance(fig_time, go.Figure)
    assert len(fig_time.data) >= 6

    # Missing GCT falls back cleanly to power_w
    df_no_gct = _sample_1hz_records(include_gct=False)
    fig_pwr = build_single_activity_timeseries_chart(df_no_gct, athlete)
    assert any(trace.name == "跑步功率 (W)" for trace in fig_pwr.data)


def test_activity_zone_bar_chart_empty_and_populated():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)

    fig_empty = build_activity_zone_bar_chart(pd.DataFrame(), athlete)
    assert isinstance(fig_empty, go.Figure)

    df = _sample_1hz_records()
    fig_ok = build_activity_zone_bar_chart(df, athlete)
    assert isinstance(fig_ok, go.Figure)
    assert len(fig_ok.data) == 1
    assert len(fig_ok.data[0].y) == 6
