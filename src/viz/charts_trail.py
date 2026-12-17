"""Goal 3 interactive Plotly charts: Minetti GAP, Grade Profile & Trail Fatigue."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.metrics.trail_gap import GRADE_BIN_ORDER
from src.viz.theme import (
    AMBER,
    BLUE,
    CYAN,
    GREEN,
    RED,
    VIOLET,
    ZONE_COLORS,
    ZONE_LABELS,
    apply_base_layout,
    empty_placeholder_figure,
    format_pace_str,
)

GRADE_BIN_LABELS: dict[str, str] = {
    "steep_down": "陡下 (<-10%)",
    "mod_down": "緩下 (-10~-3%)",
    "flat": "平路 (±3%)",
    "mod_up": "緩上 (3~10%)",
    "steep_up": "陡上 (>10%)",
}


def _clean_float_list(series: pd.Series) -> list[float | None]:
    vals = pd.to_numeric(series, errors="coerce")
    return [None if pd.isna(v) else float(v) for v in vals]


def _filter_hilly(trail_summary_df: pd.DataFrame) -> pd.DataFrame:
    if trail_summary_df.empty:
        return trail_summary_df
    elev = pd.to_numeric(trail_summary_df["elevation_gain_m"], errors="coerce").fillna(0.0)
    is_trail_type = trail_summary_df["activity_type"].isin(["trail_running", "hiking"])
    hilly = trail_summary_df.loc[(elev >= 100.0) | is_trail_type].copy()
    if hilly.empty:
        hilly = trail_summary_df.loc[elev > 0.0].copy()
    return hilly


def build_gap_comparison_chart(trail_summary_df: pd.DataFrame) -> go.Figure:
    """Compare actual pace vs Minetti GAP pace across hilly and trail sessions."""
    title = "目標 3A：山徑與爬升活動「實際配速 vs 坡度調整配速（Minetti GAP）」"
    hilly = _filter_hilly(trail_summary_df)
    if hilly.empty:
        return empty_placeholder_figure(title, "尚無高爬升或越野活動資料。")

    hilly["actual_pace_min"] = pd.to_numeric(hilly["avg_pace_sec_per_km"], errors="coerce") / 60.0
    hilly["gap_pace_min"] = pd.to_numeric(hilly["avg_gap_pace_sec_per_km"], errors="coerce") / 60.0
    hilly = hilly.loc[
        hilly["actual_pace_min"].notna()
        & hilly["gap_pace_min"].notna()
        & (hilly["actual_pace_min"] <= 20.0)
        & (hilly["gap_pace_min"] <= 20.0)
    ].copy()
    if hilly.empty:
        return empty_placeholder_figure(title, "高爬升活動缺少有效配速紀錄。")

    hilly["date"] = pd.to_datetime(hilly["date"], errors="coerce")
    elev = pd.to_numeric(hilly["elevation_gain_m"], errors="coerce").fillna(50.0).clip(lower=50.0, upper=1500.0)
    sizes = (7.0 + (elev / 1500.0) * 18.0).tolist()
    vam_vals = pd.to_numeric(hilly["uphill_vam_mph"], errors="coerce")

    hover_texts = []
    for _, row in hilly.iterrows():
        d_str = row["date"].strftime("%Y-%m-%d") if pd.notna(row["date"]) else "N/A"
        gain_sec = row.get("gap_pace_gain_sec_per_km")
        gain_str = f"{gain_sec:.1f} 秒/km" if pd.notna(gain_sec) else "N/A"
        vam_val = row.get("uphill_vam_mph")
        vam_str = f"{vam_val:.0f} m/h" if pd.notna(vam_val) else "N/A"
        hover_texts.append(
            f"日期：{d_str} ({row['activity_type']})<br>"
            f"總爬升：{row['elevation_gain_m']:.0f} m<br>"
            f"實際配速：{format_pace_str(row['avg_pace_sec_per_km'])}<br>"
            f"GAP 配速：{format_pace_str(row['avg_gap_pace_sec_per_km'])}<br>"
            f"GAP 節省：{gain_str} | 上坡 VAM：{vam_str}"
        )

    min_p = float(min(hilly["actual_pace_min"].min(), hilly["gap_pace_min"].min())) * 0.95
    max_p = float(max(hilly["actual_pace_min"].max(), hilly["gap_pace_min"].max())) * 1.03

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[min_p, max_p],
            y=[min_p, max_p],
            mode="lines",
            name="1:1 平路基準線",
            line={"color": "#64748b", "dash": "dash", "width": 1.3},
        )
    )

    has_vam = vam_vals.notna()
    if has_vam.any():
        idx_vam = [i for i, flag in enumerate(has_vam) if flag]
        fig.add_trace(
            go.Scatter(
                x=_clean_float_list(hilly.loc[has_vam, "actual_pace_min"]),
                y=_clean_float_list(hilly.loc[has_vam, "gap_pace_min"]),
                text=[hover_texts[i] for i in idx_vam],
                hoverinfo="text",
                name="爬升 / 山徑活動（氣泡大小=爬升量）",
                mode="markers",
                marker={
                    "size": [sizes[i] for i in idx_vam],
                    "color": [float(v) for v in vam_vals.loc[has_vam]],
                    "colorscale": "Viridis",
                    "showscale": True,
                    "colorbar": {"title": "上坡 VAM<br>(m/h)"},
                    "line": {"color": "#f8fafc", "width": 0.7},
                    "opacity": 0.85,
                },
            )
        )
    if (~has_vam).any():
        idx_no_vam = [i for i, flag in enumerate(has_vam) if not flag]
        fig.add_trace(
            go.Scatter(
                x=_clean_float_list(hilly.loc[~has_vam, "actual_pace_min"]),
                y=_clean_float_list(hilly.loc[~has_vam, "gap_pace_min"]),
                text=[hover_texts[i] for i in idx_no_vam],
                hoverinfo="text",
                name="其他爬升活動（無 VAM）",
                mode="markers",
                marker={
                    "size": [sizes[i] for i in idx_no_vam],
                    "color": "#64748b",
                    "line": {"color": "#f8fafc", "width": 0.7},
                    "opacity": 0.75,
                },
            )
        )

    apply_base_layout(fig, title=title, height=440, hovermode="closest")
    fig.update_xaxes(title_text="實際配速 (min/km)")
    fig.update_yaxes(title_text="GAP 等效平路配速 (min/km)")
    return fig


def build_grade_profile_chart(trail_bins_df: pd.DataFrame) -> go.Figure:
    """Build 5-grade-bin physiological profile (HR, EF_GAP, and %LTHR zones)."""
    title = "目標 3B：各坡度區間（陡下 → 平路 → 陡上）心率反應與 %LTHR 區間分布"
    if trail_bins_df.empty or "grade_bin" not in trail_bins_df.columns:
        return empty_placeholder_figure(title, "尚無坡度區間資料。")

    df = trail_bins_df.copy()
    ordered_bins = [b for b in GRADE_BIN_ORDER if b in set(df["grade_bin"].dropna())]
    if not ordered_bins:
        return empty_placeholder_figure(title, "尚無有效坡度區間資料。")

    labels = [GRADE_BIN_LABELS[b] for b in ordered_bins]
    med_hr: list[float | None] = []
    med_ef: list[float | None] = []
    zone_weighted: dict[str, list[float]] = {f"Z{i}": [] for i in range(6)}

    for b in ordered_bins:
        sub = df.loc[df["grade_bin"] == b]
        hr_vals = pd.to_numeric(sub["avg_hr_bpm"], errors="coerce").dropna()
        ef_vals = pd.to_numeric(sub["ef_gap"], errors="coerce").dropna()
        med_hr.append(float(hr_vals.median()) if not hr_vals.empty else None)
        med_ef.append(float(ef_vals.median()) if not ef_vals.empty else None)

        w = pd.to_numeric(sub["moving_sec"], errors="coerce").fillna(0.0)
        w_sum = float(w.sum())
        for i in range(6):
            z_name = f"Z{i}"
            z_pct = pd.to_numeric(sub[f"z{i}_pct"], errors="coerce").fillna(0.0)
            avg_pct = float((z_pct * w).sum() / w_sum) if w_sum > 0.0 else 0.0
            zone_weighted[z_name].append(round(avg_pct, 1))

    fig = make_subplots(
        rows=1,
        cols=2,
        horizontal_spacing=0.11,
        specs=[[{"secondary_y": True}, {"secondary_y": False}]],
        subplot_titles=("各坡度中位心率 (bpm) 與 GAP 有氧效率", "各坡度 Jack Daniels %LTHR 時間占比 (%)"),
    )

    fig.add_trace(
        go.Bar(
            x=labels,
            y=med_hr,
            name="中位心率 (bpm)",
            marker_color="rgba(59, 130, 246, 0.72)",
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=labels,
            y=med_ef,
            name="中位 EF(GAP)",
            mode="markers+lines",
            marker={"color": CYAN, "size": 9},
            line={"color": CYAN, "width": 2.2},
        ),
        row=1,
        col=1,
        secondary_y=True,
    )

    for i in range(6):
        z_name = f"Z{i}"
        fig.add_trace(
            go.Bar(
                x=labels,
                y=zone_weighted[z_name],
                name=ZONE_LABELS[z_name],
                marker_color=ZONE_COLORS[z_name],
            ),
            row=1,
            col=2,
        )

    apply_base_layout(fig, title=title, height=430, barmode="stack", hovermode="x unified")
    fig.update_yaxes(title_text="心率 (bpm)", row=1, col=1, secondary_y=False)
    fig.update_yaxes(title_text="EF (GAP)", row=1, col=1, secondary_y=True)
    fig.update_yaxes(title_text="區間占比 (%)", range=[0, 100], row=1, col=2)
    return fig


def build_trail_fatigue_chart(trail_summary_df: pd.DataFrame) -> go.Figure:
    """Build 2-panel VAM scaling and downhill eccentric load vs uphill fatigue drift chart."""
    title = "目標 3C：爬升速率（VAM）與下坡離心負荷對後半程上坡衰退影響"
    hilly = _filter_hilly(trail_summary_df)
    if hilly.empty:
        return empty_placeholder_figure(title, "尚無高爬升或越野活動資料。")

    hilly["date"] = pd.to_datetime(hilly["date"], errors="coerce")
    types = sorted(hilly["activity_type"].dropna().astype(str).unique())
    type_colors = {
        "running": BLUE,
        "trail_running": GREEN,
        "hiking": AMBER,
        "walking": VIOLET,
    }

    fig = make_subplots(
        rows=1,
        cols=2,
        horizontal_spacing=0.10,
        subplot_titles=("總爬升 (m) vs 上坡垂直速度 VAM (m/h)", "下坡離心負荷指數 vs 上坡後半程效率衰退 (%)"),
    )

    for act_type in types:
        sub = hilly.loc[hilly["activity_type"] == act_type]
        color = type_colors.get(act_type, CYAN)
        dates = sub["date"].dt.strftime("%Y-%m-%d").tolist()

        vam_mask = sub["uphill_vam_mph"].notna() & sub["elevation_gain_m"].notna()
        if vam_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[vam_mask, "elevation_gain_m"]),
                    y=_clean_float_list(sub.loc[vam_mask, "uphill_vam_mph"]),
                    text=[dates[i] for i in range(len(sub)) if vam_mask.iloc[i]],
                    name=act_type,
                    legendgroup=act_type,
                    mode="markers",
                    marker={"color": color, "size": 8, "opacity": 0.8},
                ),
                row=1,
                col=1,
            )

        fat_mask = sub["downhill_eccentric_load"].notna() & sub["uphill_fatigue_drift_pct"].notna()
        if fat_mask.any():
            fig.add_trace(
                go.Scatter(
                    x=_clean_float_list(sub.loc[fat_mask, "downhill_eccentric_load"]),
                    y=_clean_float_list(sub.loc[fat_mask, "uphill_fatigue_drift_pct"]),
                    text=[dates[i] for i in range(len(sub)) if fat_mask.iloc[i]],
                    name=act_type,
                    legendgroup=act_type,
                    showlegend=False,
                    mode="markers",
                    marker={"color": color, "size": 8, "opacity": 0.8},
                ),
                row=1,
                col=2,
            )

    fig.add_hline(y=5.0, line_dash="dash", line_color=RED, line_width=1.2, row=1, col=2)
    fig.add_hline(y=0.0, line_dash="dot", line_color="#64748b", line_width=1.0, row=1, col=2)

    apply_base_layout(fig, title=title, height=410, hovermode="closest")
    fig.update_xaxes(title_text="總爬升 (m)", row=1, col=1)
    fig.update_yaxes(title_text="上坡 VAM (m/h)", row=1, col=1)
    fig.update_xaxes(title_text="下坡離心負荷指數", row=1, col=2)
    fig.update_yaxes(title_text="上坡後半程衰退 (%)", row=1, col=2)
    return fig
