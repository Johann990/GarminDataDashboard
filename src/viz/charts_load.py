"""Goal 1 interactive Plotly charts: EWMA ACWR, HRV baseline, RHR & sleep recovery."""

from __future__ import annotations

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
    TEXT_MUTED,
    VIOLET,
    apply_base_layout,
    empty_placeholder_figure,
)


def _clean_float_list(series: pd.Series) -> list[float | None]:
    vals = pd.to_numeric(series, errors="coerce")
    return [None if pd.isna(v) else float(v) for v in vals]


def build_acwr_chart(
    load_df: pd.DataFrame,
    lookback_days: int | None = 365,
) -> go.Figure:
    """Build 2-panel EWMA Training Load & ACWR risk-zone chart with range selector."""
    title = "目標 1A：每日訓練負荷（Garmin / TRIMP 補齊）與 EWMA ACWR 監控"
    if load_df.empty or "date" not in load_df.columns:
        return empty_placeholder_figure(title, "尚無訓練負荷資料，請先執行管線建置。")

    df = load_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if df.empty:
        return empty_placeholder_figure(title, "尚無有效日期之負荷資料。")

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.09,
        row_heights=[0.54, 0.46],
        subplot_titles=("每日負荷與急性 / 慢性 EWMA 曲線", "急慢性訓練負荷比（EWMA ACWR vs 原廠 ACWR）"),
    )

    dates = df["date"].dt.strftime("%Y-%m-%d").tolist()

    fig.add_trace(
        go.Bar(
            x=dates,
            y=_clean_float_list(df["daily_garmin_load"]),
            name="Garmin 原廠負荷",
            marker_color="rgba(59, 130, 246, 0.55)",
        ),
        row=1,
        col=1,
    )
    if df["daily_trimp_load"].fillna(0.0).sum() > 0.0:
        fig.add_trace(
            go.Bar(
                x=dates,
                y=_clean_float_list(df["daily_trimp_load"]),
                name="TRIMP 校準補齊負荷",
                marker_color="rgba(139, 92, 246, 0.55)",
            ),
            row=1,
            col=1,
        )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["ewma_acute_load"]),
            name="急性負荷 EWMA (7d)",
            mode="lines",
            line={"color": AMBER, "width": 2.2},
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["ewma_chronic_load"]),
            name="慢性負荷 EWMA (28d)",
            mode="lines",
            line={"color": CYAN, "width": 2.2},
        ),
        row=1,
        col=1,
    )

    # Row 2: ACWR shaded risk zones
    for y0, y1, fill_color in (
        (0.0, 0.8, "rgba(100, 116, 139, 0.12)"),
        (0.8, 1.3, "rgba(16, 185, 129, 0.14)"),
        (1.3, 1.5, "rgba(245, 158, 11, 0.14)"),
        (1.5, 2.2, "rgba(239, 68, 68, 0.14)"),
    ):
        fig.add_hrect(
            y0=y0,
            y1=y1,
            fillcolor=fill_color,
            line_width=0,
            layer="below",
            row=2,
            col=1,
        )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["ewma_acwr"]),
            name="EWMA ACWR",
            mode="lines",
            line={"color": GREEN, "width": 2.4},
        ),
        row=2,
        col=1,
    )

    if df["garmin_acwr"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["garmin_acwr"]),
                name="Garmin 原廠 ACWR",
                mode="markers+lines",
                marker={"color": "#f472b6", "size": 6},
                line={"color": "#f472b6", "width": 1.4, "dash": "dot"},
            ),
            row=2,
            col=1,
        )

    fig.add_hline(y=0.8, line_dash="dash", line_color=SLATE, line_width=1, row=2, col=1)
    fig.add_hline(y=1.3, line_dash="dash", line_color=AMBER, line_width=1, row=2, col=1)
    fig.add_hline(y=1.5, line_dash="dash", line_color=RED, line_width=1, row=2, col=1)

    apply_base_layout(fig, title=title, height=560, barmode="stack")

    max_date = df["date"].max()
    min_date = df["date"].min()
    xaxis_range = None
    if lookback_days is not None and (max_date - min_date).days > lookback_days:
        start_view = max_date - pd.Timedelta(days=lookback_days)
        xaxis_range = [start_view.strftime("%Y-%m-%d"), max_date.strftime("%Y-%m-%d")]

    fig.update_xaxes(
        rangeselector={
            "buttons": [
                {"count": 30, "label": "30D", "step": "day", "stepmode": "backward"},
                {"count": 90, "label": "90D", "step": "day", "stepmode": "backward"},
                {"count": 6, "label": "6M", "step": "month", "stepmode": "backward"},
                {"count": 1, "label": "1Y", "step": "year", "stepmode": "backward"},
                {"step": "all", "label": "ALL"},
            ],
            "bgcolor": "#1e293b",
            "activecolor": BLUE,
            "font": {"color": "#f8fafc", "size": 11},
        },
        row=1,
        col=1,
    )
    if xaxis_range is not None:
        fig.update_xaxes(range=xaxis_range, row=1, col=1)
        fig.update_xaxes(range=xaxis_range, row=2, col=1)

    fig.update_yaxes(title_text="訓練負荷", row=1, col=1)
    fig.update_yaxes(title_text="ACWR 比值", range=[0.0, 2.2], row=2, col=1)
    return fig


def build_recovery_chart(
    load_df: pd.DataFrame,
    lookback_days: int = 90,
) -> go.Figure:
    """Build 3-panel HRV baseline, Resting HR, and Sleep/Readiness recovery chart."""
    title = "目標 1B：HRV 基線偏離、靜息心率（RHR）與睡眠恢復趨勢"
    if load_df.empty or "date" not in load_df.columns:
        return empty_placeholder_figure(title, "尚無每日健康指標資料。")

    df = load_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    has_wellness = (
        df["hrv_last_night_avg"].notna()
        | df["resting_hr"].notna()
        | df["sleep_score"].notna()
        | df["readiness_score"].notna()
    )
    df = df.loc[has_wellness].sort_values("date").reset_index(drop=True)
    if df.empty:
        return empty_placeholder_figure(
            title,
            "尚無 HRV / RHR / 睡眠紀錄，請執行 `scripts/run_pipeline.py --fetch-only daily` 補抓每日指標。",
        )

    cutoff = df["date"].max() - pd.Timedelta(days=lookback_days - 1)
    df = df.loc[df["date"] >= cutoff].reset_index(drop=True)
    dates = df["date"].dt.strftime("%Y-%m-%d").tolist()

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.38, 0.30, 0.32],
        specs=[[{"secondary_y": False}], [{"secondary_y": False}], [{"secondary_y": True}]],
        subplot_titles=(
            "夜間 HRV（ms）與平衡基線區間",
            "靜息心率 RHR（bpm）與 7 日基線",
            "睡眠時數（小時）vs 睡眠分數 & 晨起準備度",
        ),
    )

    # Row 1: HRV balanced band + values
    if df["hrv_baseline_balanced_low"].notna().any() and df["hrv_baseline_balanced_upper"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["hrv_baseline_balanced_upper"]),
                mode="lines",
                line={"width": 0},
                showlegend=False,
                hoverinfo="skip",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["hrv_baseline_balanced_low"]),
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(16, 185, 129, 0.15)",
                name="Garmin HRV 平衡帶",
            ),
            row=1,
            col=1,
        )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["hrv_last_night_avg"]),
            name="昨夜 HRV",
            mode="markers+lines",
            marker={"color": CYAN, "size": 7},
            line={"color": CYAN, "width": 2},
        ),
        row=1,
        col=1,
    )
    if df["hrv_7d_avg"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["hrv_7d_avg"]),
                name="HRV 7日均線",
                mode="lines",
                line={"color": GREEN, "width": 2.2, "dash": "dash"},
            ),
            row=1,
            col=1,
        )

    # Row 2: RHR
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["resting_hr"]),
            name="當日 RHR",
            mode="markers+lines",
            marker={"color": RED, "size": 7},
            line={"color": RED, "width": 2},
        ),
        row=2,
        col=1,
    )
    if df["rhr_7d_baseline"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["rhr_7d_baseline"]),
                name="RHR 7日基線",
                mode="lines",
                line={"color": AMBER, "width": 2, "dash": "dash"},
            ),
            row=2,
            col=1,
        )

    # Row 3: Sleep hours + Sleep score & Readiness score
    fig.add_trace(
        go.Bar(
            x=dates,
            y=_clean_float_list(df["sleep_hours"]),
            name="睡眠時數 (h)",
            marker_color="rgba(139, 92, 246, 0.45)",
        ),
        row=3,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=_clean_float_list(df["sleep_score"]),
            name="睡眠分數",
            mode="markers+lines",
            marker={"color": BLUE, "size": 6},
            line={"color": BLUE, "width": 2},
        ),
        row=3,
        col=1,
        secondary_y=True,
    )
    if df["readiness_score"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=_clean_float_list(df["readiness_score"]),
                name="晨起準備度",
                mode="markers+lines",
                marker={"color": GREEN, "size": 6},
                line={"color": GREEN, "width": 2},
            ),
            row=3,
            col=1,
            secondary_y=True,
        )

    apply_base_layout(fig, title=title, height=640)
    if len(df) < 14:
        fig.add_annotation(
            text=f"目前僅有 {len(df)} 天每日健康資料；補抓 2025 至今每日指標後將自動呈現 60 日 HRV 長期基線。",
            xref="paper",
            yref="paper",
            x=0.01,
            y=1.01,
            showarrow=False,
            font={"size": 11, "color": TEXT_MUTED},
        )

    fig.update_yaxes(title_text="HRV (ms)", row=1, col=1)
    fig.update_yaxes(title_text="RHR (bpm)", row=2, col=1)
    fig.update_yaxes(title_text="睡眠 (hr)", row=3, col=1, secondary_y=False)
    fig.update_yaxes(title_text="分數 (0–100)", range=[0, 105], row=3, col=1, secondary_y=True)
    return fig
