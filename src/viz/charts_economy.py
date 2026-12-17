"""Goal 2 interactive Plotly charts: EF, Cardiac Drift, Running Mechanics & %LTHR Zones."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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


def build_ef_drift_chart(econ_df: pd.DataFrame) -> go.Figure:
    """Build 2-panel Steady Aerobic EF (GAP & Speed) and Cardiac Drift trend chart."""
    title = "目標 2A：穩定有氧跑效率（EF）與心率漂移（Cardiac Drift）長期趨勢"
    if econ_df.empty or "date" not in econ_df.columns:
        return empty_placeholder_figure(title, "尚無跑步經濟性資料。")

    df = econ_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    steady = df.loc[df["is_steady_aerobic"].fillna(False) & df["ef_gap"].notna()].sort_values("date")
    if steady.empty:
        steady = df.loc[df["drift_eligible"].fillna(False) & df["ef_gap"].notna()].sort_values("date")
    if steady.empty:
        return empty_placeholder_figure(title, "尚無符合條件（≥20 分鐘且 ≥3 km）的穩定跑步資料。")

    steady = steady.set_index("date")
    ef_roll = steady["ef_gap"].rolling("30D", min_periods=2).median()
    drift_roll = steady["cardiac_drift_pct"].rolling("30D", min_periods=2).median()
    steady = steady.reset_index()

    dates = steady["date"].dt.strftime("%Y-%m-%d").tolist()
    drift_vals = pd.to_numeric(steady["cardiac_drift_pct"], errors="coerce")
    drift_colors = [
        SLATE if pd.isna(v) else (GREEN if v < 5.0 else (AMBER if v <= 8.0 else RED))
        for v in drift_vals
    ]

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.10,
        row_heights=[0.52, 0.48],
        subplot_titles=(
            "有氧效率 EF = 速度 (m/min) ÷ 心率（越高代表同心率跑更快）",
            "心率漂移 Cardiac Drift (%)（<5% 代表有氧基礎穩固）",
        ),
    )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(steady["ef_gap"]),
            name="EF (GAP 坡度校正)",
            mode="markers",
            marker={"color": "rgba(6, 182, 212, 0.55)", "size": 7},
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(ef_roll.reset_index(drop=True)),
            name="EF(GAP) 30日趨勢",
            mode="lines",
            line={"color": CYAN, "width": 2.6},
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(steady["ef_speed"]),
            name="EF (平路原速)",
            mode="markers",
            visible="legendonly",
            marker={"color": "rgba(59, 130, 246, 0.55)", "size": 6},
        ),
        row=1,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(drift_vals),
            name="單場心率漂移 (%)",
            mode="markers",
            marker={"color": drift_colors, "size": 7},
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(drift_roll.reset_index(drop=True)),
            name="漂移 30日趨勢",
            mode="lines",
            line={"color": VIOLET, "width": 2.4},
        ),
        row=2,
        col=1,
    )
    fig.add_hline(y=5.0, line_dash="dash", line_color=GREEN, line_width=1.4, row=2, col=1)
    fig.add_hline(y=0.0, line_dash="dot", line_color=SLATE, line_width=1.0, row=2, col=1)

    apply_base_layout(fig, title=title, height=560)
    fig.update_yaxes(title_text="EF", row=1, col=1)
    fig.update_yaxes(title_text="Drift (%)", row=2, col=1)
    return fig


def build_mechanics_chart(econ_df: pd.DataFrame) -> go.Figure:
    """Build 2x2 Running Mechanics Economy & Fatigue Drift diagnostic matrix."""
    title = "目標 2B：配速與跑姿經濟性關係（步頻 / 觸地時間 / 垂直振幅 / 疲勞退化）"
    if econ_df.empty:
        return empty_placeholder_figure(title, "尚無跑姿動態資料。")

    df = econ_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["pace_min_per_km"] = pd.to_numeric(df["avg_pace_sec_per_km"], errors="coerce") / 60.0
    valid = df.loc[
        df["pace_min_per_km"].notna()
        & (df["pace_min_per_km"] >= 2.5)
        & (df["pace_min_per_km"] <= 12.0)
    ].copy()
    if valid.empty:
        return empty_placeholder_figure(title, "尚無有效配速與跑姿資料。")

    valid["year_str"] = valid["date"].dt.year.fillna(0).astype(int).astype(str)
    years = sorted(valid["year_str"].unique())
    palette = [SLATE, BLUE, CYAN, GREEN, AMBER, VIOLET]
    year_colors = {yr: palette[idx % len(palette)] for idx, yr in enumerate(years)}

    fig = make_subplots(
        rows=2,
        cols=2,
        vertical_spacing=0.14,
        horizontal_spacing=0.10,
        subplot_titles=(
            "配速 (min/km) vs 步頻 (spm)",
            "配速 (min/km) vs 觸地時間 GCT (ms)",
            "配速 (min/km) vs 垂直振幅 VO (mm)",
            "心率漂移 (%) vs 後半程觸地拉長 (ms)",
        ),
    )

    for yr in years:
        sub = valid.loc[valid["year_str"] == yr]
        hover_dates = sub["date"].dt.strftime("%Y-%m-%d").tolist()
        col = year_colors[yr]

        # (1,1) Cadence
        c_mask = sub["avg_cadence_spm"].notna()
        if c_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[c_mask, "pace_min_per_km"]),
                    y=_clean_float_list(sub.loc[c_mask, "avg_cadence_spm"]),
                    text=[hover_dates[i] for i in np.flatnonzero(c_mask.to_numpy())],
                    name=yr,
                    legendgroup=yr,
                    mode="markers",
                    marker={"color": col, "size": 6, "opacity": 0.72},
                ),
                row=1,
                col=1,
            )

        # (1,2) GCT
        g_mask = sub["avg_gct_ms"].notna()
        if g_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[g_mask, "pace_min_per_km"]),
                    y=_clean_float_list(sub.loc[g_mask, "avg_gct_ms"]),
                    text=[hover_dates[i] for i in np.flatnonzero(g_mask.to_numpy())],
                    name=yr,
                    legendgroup=yr,
                    showlegend=False,
                    mode="markers",
                    marker={"color": col, "size": 6, "opacity": 0.72},
                ),
                row=1,
                col=2,
            )

        # (2,1) VO
        v_mask = sub["avg_vo_mm"].notna()
        if v_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[v_mask, "pace_min_per_km"]),
                    y=_clean_float_list(sub.loc[v_mask, "avg_vo_mm"]),
                    text=[hover_dates[i] for i in np.flatnonzero(v_mask.to_numpy())],
                    name=yr,
                    legendgroup=yr,
                    showlegend=False,
                    mode="markers",
                    marker={"color": col, "size": 6, "opacity": 0.72},
                ),
                row=2,
                col=1,
            )

        # (2,2) Drift vs GCT Drift
        d_mask = sub["cardiac_drift_pct"].notna() & sub["gct_drift_ms"].notna()
        if d_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[d_mask, "cardiac_drift_pct"]),
                    y=_clean_float_list(sub.loc[d_mask, "gct_drift_ms"]),
                    text=[hover_dates[i] for i in np.flatnonzero(d_mask.to_numpy())],
                    name=yr,
                    legendgroup=yr,
                    showlegend=False,
                    mode="markers",
                    marker={"color": col, "size": 6, "opacity": 0.72},
                ),
                row=2,
                col=2,
            )

    fig.add_vline(x=5.0, line_dash="dash", line_color=GREEN, line_width=1.1, row=2, col=2)
    fig.add_hline(y=0.0, line_dash="dot", line_color=SLATE, line_width=1.1, row=2, col=2)

    apply_base_layout(fig, title=title, height=620, hovermode="closest")
    fig.update_xaxes(title_text="配速 (min/km)", row=1, col=1)
    fig.update_xaxes(title_text="配速 (min/km)", row=1, col=2)
    fig.update_xaxes(title_text="配速 (min/km)", row=2, col=1)
    fig.update_xaxes(title_text="心率漂移 (%)", row=2, col=2)
    fig.update_yaxes(title_text="步頻 (spm)", row=1, col=1)
    fig.update_yaxes(title_text="觸地 (ms)", row=1, col=2)
    fig.update_yaxes(title_text="垂直振幅 (mm)", row=2, col=1)
    fig.update_yaxes(title_text="GCT 漂移 (ms)", row=2, col=2)
    return fig


def build_hr_zone_mix_chart(econ_df: pd.DataFrame) -> go.Figure:
    """Build monthly Jack Daniels %LTHR zone distribution stacked bar chart."""
    title = "目標 2C：每月跑步心率強度分布（Jack Daniels %LTHR：Z0–Z5）"
    if econ_df.empty or "date" not in econ_df.columns:
        return empty_placeholder_figure(title, "尚無跑步心率區間資料。")

    df = econ_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    df = df.loc[df["moving_sec"].fillna(0.0) > 0.0]
    if df.empty:
        return empty_placeholder_figure(title, "尚無有效移動心率資料。")

    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    zone_cols = [f"z{i}_pct" for i in range(6)]
    for zc in zone_cols:
        df[f"_sec_{zc}"] = df["moving_sec"] * (pd.to_numeric(df[zc], errors="coerce").fillna(0.0) / 100.0)

    monthly = df.groupby("month", as_index=False).agg(
        total_sec=("moving_sec", "sum"),
        **{f"_sec_{zc}": (f"_sec_{zc}", "sum") for zc in zone_cols},
    ).sort_values("month")

    months = monthly["month"].dt.strftime("%Y-%m").tolist()
    fig = go.Figure()
    for i in range(6):
        z_name = f"Z{i}"
        zc = f"z{i}_pct"
        pcts = (monthly[f"_sec_{zc}"] / monthly["total_sec"] * 100.0).fillna(0.0)
        fig.add_trace(
            go.Bar(
                x=months,
                y=[round(float(v), 1) for v in pcts],
                name=ZONE_LABELS[z_name],
                marker_color=ZONE_COLORS[z_name],
            )
        )

    apply_base_layout(fig, title=title, height=380, barmode="stack")
    fig.update_yaxes(title_text="時間占比 (%)", range=[0, 100])
    fig.update_xaxes(title_text="月份")
    return fig
