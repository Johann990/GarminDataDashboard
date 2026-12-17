"""Single-activity 1Hz FIT time-series and Jack Daniels %LTHR zone charts for Streamlit App."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.config import AthleteConfig
from src.metrics.hr_zones import HR_ZONE_NAMES, compute_hr_zone_distribution
from src.metrics.trail_gap import compute_gap_speed_mps
from src.viz.theme import (
    AMBER,
    BLUE,
    CYAN,
    GREEN,
    RED,
    SLATE,
    VIOLET,
    ZONE_COLORS,
    ZONE_LABELS,
    apply_base_layout,
    empty_placeholder_figure,
)


def _clean_float_list(series: pd.Series) -> list[float | None]:
    vals = pd.to_numeric(series, errors="coerce")
    return [None if pd.isna(v) else float(v) for v in vals]


def _rolling_pace_min_per_km(
    speed_mps: pd.Series,
    window: int,
    min_speed_mps: float = 0.3,
) -> pd.Series:
    spd = pd.to_numeric(speed_mps, errors="coerce").astype("float64")
    spd = spd.where(spd >= min_speed_mps, np.nan)
    smooth_spd = spd.rolling(window=max(1, int(window)), min_periods=1, center=True).mean()
    pace = (1000.0 / smooth_spd) / 60.0
    return pace.clip(lower=2.5, upper=15.0)


def build_single_activity_timeseries_chart(
    records_df: pd.DataFrame,
    athlete: AthleteConfig,
    x_axis: str = "distance",
    smooth_window_sec: int = 20,
    title: str = "單場 1Hz 秒級深度診斷（海拔 / 配速 vs GAP / 心率區間 / 跑姿動態）",
) -> go.Figure:
    """Build 4-row synchronized 1Hz chart for a single `.fit` activity."""
    if records_df.empty:
        return empty_placeholder_figure(title, "此活動沒有 1Hz 時間序列資料。")

    df = records_df.copy()
    if "is_moving" in df.columns:
        mv = df.loc[df["is_moving"].fillna(False)].copy()
        if not mv.empty:
            df = mv

    if df.empty:
        return empty_placeholder_figure(title, "此活動沒有有效移動紀錄。")

    use_dist = (
        x_axis == "distance"
        and "distance_m" in df.columns
        and pd.to_numeric(df["distance_m"], errors="coerce").notna().any()
    )
    if use_dist:
        x_vals = pd.to_numeric(df["distance_m"], errors="coerce").astype("float64") / 1000.0
        x_title = "距離 (km)"
    elif "elapsed_sec" in df.columns and pd.to_numeric(df["elapsed_sec"], errors="coerce").notna().any():
        x_vals = pd.to_numeric(df["elapsed_sec"], errors="coerce").astype("float64") / 60.0
        x_title = "時間 (min)"
    else:
        x_vals = pd.Series(np.arange(len(df), dtype="float64") / 60.0, index=df.index)
        x_title = "樣本時間 (min)"

    speed = pd.to_numeric(df.get("speed_mps"), errors="coerce").astype("float64")
    grade = pd.to_numeric(df.get("grade_pct"), errors="coerce").astype("float64")
    gap_speed = compute_gap_speed_mps(speed, grade)

    actual_pace = _rolling_pace_min_per_km(speed, smooth_window_sec)
    gap_pace = _rolling_pace_min_per_km(gap_speed, smooth_window_sec)

    alt = pd.to_numeric(df.get("altitude_smooth_m"), errors="coerce").astype("float64")
    if alt.isna().all() and "altitude_m" in df.columns:
        alt = pd.to_numeric(df["altitude_m"], errors="coerce").astype("float64")

    hr = pd.to_numeric(df.get("heart_rate_bpm"), errors="coerce").astype("float64")
    cadence = pd.to_numeric(df.get("cadence_spm"), errors="coerce").astype("float64")
    cadence = cadence.where(cadence > 0.0, np.nan)
    gct = pd.to_numeric(df.get("stance_time_ms"), errors="coerce").astype("float64")
    power = pd.to_numeric(df.get("power_w"), errors="coerce").astype("float64")

    x_list = _clean_float_list(x_vals)

    fig = make_subplots(
        rows=4,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=[0.20, 0.28, 0.28, 0.24],
        specs=[
            [{"secondary_y": True}],
            [{"secondary_y": False}],
            [{"secondary_y": False}],
            [{"secondary_y": True}],
        ],
        subplot_titles=(
            "海拔剖面 (m) 與坡度 (%)",
            f"實際配速 vs Minetti GAP 等效平路配速（{smooth_window_sec}s 平滑，上方較快）",
            "心率 (bpm) 與 Jack Daniels %LTHR 區間色帶",
            "跑姿動態：步頻 (spm) 與觸地時間 GCT (ms) / 功率 (W)",
        ),
    )

    # Row 1: Elevation & Grade
    if alt.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(alt),
                name="海拔 (m)",
                mode="lines",
                fill="tozeroy",
                fillcolor="rgba(6, 182, 212, 0.16)",
                line={"color": CYAN, "width": 1.8},
            ),
            row=1,
            col=1,
            secondary_y=False,
        )
    if grade.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(grade),
                name="坡度 (%)",
                mode="lines",
                line={"color": AMBER, "width": 1.2, "dash": "dot"},
                opacity=0.85,
            ),
            row=1,
            col=1,
            secondary_y=True,
        )

    # Row 2: Pace vs GAP Pace
    if actual_pace.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(actual_pace),
                name="實際配速 (min/km)",
                mode="lines",
                line={"color": BLUE, "width": 2.0},
            ),
            row=2,
            col=1,
        )
    if gap_pace.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(gap_pace),
                name="GAP 配速 (min/km)",
                mode="lines",
                line={"color": GREEN, "width": 2.0},
            ),
            row=2,
            col=1,
        )

    # Row 3: Heart Rate + %LTHR Zone Bands
    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    y_top = max(float(athlete.max_hr_bpm) + 8.0, float(hr.max()) + 5.0 if hr.notna().any() else 185.0)
    y_bot = max(40.0, min(float(b1) - 15.0, float(hr.min()) - 5.0 if hr.notna().any() else 90.0))

    zone_bands = [
        (y_bot, float(b1), "rgba(100, 116, 139, 0.10)"),
        (float(b1), float(b2), "rgba(56, 189, 248, 0.10)"),
        (float(b2), float(b3), "rgba(16, 185, 129, 0.12)"),
        (float(b3), float(b4), "rgba(234, 179, 8, 0.13)"),
        (float(b4), float(b5), "rgba(249, 115, 22, 0.14)"),
        (float(b5), y_top, "rgba(239, 68, 68, 0.14)"),
    ]
    for z_low, z_high, fill_c in zone_bands:
        if z_high > z_low:
            fig.add_hrect(
                y0=z_low,
                y1=z_high,
                fillcolor=fill_c,
                line_width=0,
                layer="below",
                row=3,
                col=1,
            )

    if hr.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(hr),
                name="心率 (bpm)",
                mode="lines",
                line={"color": RED, "width": 2.0},
            ),
            row=3,
            col=1,
        )
    fig.add_hline(y=float(athlete.lthr_bpm), line_dash="dash", line_color=AMBER, line_width=1.2, row=3, col=1)

    # Row 4: Cadence + GCT (or Power fallback)
    if cadence.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(cadence),
                name="步頻 (spm)",
                mode="lines",
                line={"color": VIOLET, "width": 1.8},
            ),
            row=4,
            col=1,
            secondary_y=False,
        )
    if gct.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(gct),
                name="觸地時間 GCT (ms)",
                mode="lines",
                line={"color": AMBER, "width": 1.6},
            ),
            row=4,
            col=1,
            secondary_y=True,
        )
        sec_y_title = "GCT (ms)"
    elif power.notna().any():
        fig.add_trace(
            go.Scatter(
                x=x_list,
                y=_clean_float_list(power),
                name="跑步功率 (W)",
                mode="lines",
                line={"color": AMBER, "width": 1.6},
            ),
            row=4,
            col=1,
            secondary_y=True,
        )
        sec_y_title = "功率 (W)"
    else:
        sec_y_title = ""

    apply_base_layout(fig, title=title, height=780)
    fig.update_yaxes(title_text="海拔 (m)", row=1, col=1, secondary_y=False)
    fig.update_yaxes(title_text="坡度 (%)", row=1, col=1, secondary_y=True)
    fig.update_yaxes(title_text="配速 (min/km)", autorange="reversed", row=2, col=1)
    fig.update_yaxes(title_text="心率 (bpm)", range=[y_bot, y_top], row=3, col=1)
    fig.update_yaxes(title_text="步頻 (spm)", row=4, col=1, secondary_y=False)
    if sec_y_title:
        fig.update_yaxes(title_text=sec_y_title, row=4, col=1, secondary_y=True)
    fig.update_xaxes(title_text=x_title, row=4, col=1)
    return fig


def build_activity_zone_bar_chart(
    records_df: pd.DataFrame,
    athlete: AthleteConfig,
) -> go.Figure:
    """Build horizontal Jack Daniels %LTHR zone breakdown for one activity."""
    title = "本場活動 Jack Daniels %LTHR 心率區間分布"
    if records_df.empty or "heart_rate_bpm" not in records_df.columns:
        return empty_placeholder_figure(title, "尚無心率樣本資料。", height=300)

    df = records_df.copy()
    if "is_moving" in df.columns:
        mv = df.loc[df["is_moving"].fillna(False)]
        if not mv.empty:
            df = mv

    dt = df["dt_sec"] if "dt_sec" in df.columns else pd.Series(1.0, index=df.index)
    dist = compute_hr_zone_distribution(df["heart_rate_bpm"], dt, athlete)

    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    bpm_ranges = {
        "Z0": f"<{b1}",
        "Z1": f"{b1}–{b2 - 1}",
        "Z2": f"{b2}–{b3 - 1}",
        "Z3": f"{b3}–{b4 - 1}",
        "Z4": f"{b4}–{b5}",
        "Z5": f">{b5}",
    }

    y_labels: list[str] = []
    pcts: list[float] = []
    texts: list[str] = []
    colors: list[str] = []
    for z_name in HR_ZONE_NAMES:
        key = z_name.lower()
        pct = float(dist[f"{key}_pct"])
        mins = float(dist[f"{key}_sec"]) / 60.0
        y_labels.append(f"{ZONE_LABELS[z_name]} [{bpm_ranges[z_name]}]")
        pcts.append(round(pct, 1))
        texts.append(f"{pct:.1f}% ({mins:.1f} min)")
        colors.append(ZONE_COLORS[z_name])

    fig = go.Figure(
        go.Bar(
            x=pcts,
            y=y_labels,
            orientation="h",
            marker_color=colors,
            text=texts,
            textposition="auto",
        )
    )
    apply_base_layout(fig, title=title, height=310, hovermode="y unified", showlegend=False)
    fig.update_xaxes(title_text="時間占比 (%)", range=[0, max(100.0, max(pcts) * 1.18 if pcts else 100.0)])
    fig.update_yaxes(autorange="reversed")
    return fig
