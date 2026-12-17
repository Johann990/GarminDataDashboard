"""Track A: Interactive Streamlit Sports Lab App for Garmin Connect Analytics."""

from __future__ import annotations

from datetime import date, timedelta
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError
from plotly.subplots import make_subplots

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.coach import (  # noqa: E402
    build_coach_outputs,
    build_concise_reminders,
    build_macro_roadmap,
    build_post_race_review,
    build_today_action_card,
    build_weekly_compliance,
    determine_training_phase,
    estimate_b_race_pacing,
    estimate_race_pacing,
    generate_coach_diagnostics,
    generate_weekly_plan,
)
from src.config import (  # noqa: E402
    RaceEvent,
    RaceGoalConfig,
    SchedulePreferences,
    build_race_goal_from_events,
    load_settings,
    save_user_profile,
)
from src.viz.theme import AMBER, CYAN, apply_base_layout  # noqa: E402
from src.export.gas_sync import (  # noqa: E402
    _downhill_impact_label,
    _format_duration_hm,
    _format_time_per_1000m,
    _trail_category_zh,
    _trail_difficulty_label,
    _uphill_fatigue_label,
    sync_to_gas,
)
from src.i18n import t  # noqa: E402
from src.pipeline import run_full_pipeline  # noqa: E402
from src.viz.charts_activity import (  # noqa: E402
    build_activity_zone_bar_chart,
    build_single_activity_timeseries_chart,
)
from src.viz.charts_economy import (  # noqa: E402
    build_ef_drift_chart,
    build_hr_zone_mix_chart,
    build_mechanics_chart,
)
from src.viz.charts_load import build_acwr_chart, build_recovery_chart  # noqa: E402
from src.viz.charts_trail import (  # noqa: E402
    build_gap_comparison_chart,
    build_grade_profile_chart,
    build_trail_fatigue_chart,
)
from src.viz.chart_guides import get_chart_guides  # noqa: E402
from src.viz.dashboard import compute_kpi_cards  # noqa: E402
from src.viz.theme import format_pace_str  # noqa: E402

st.set_page_config(
    page_title="Garmin 運動量化分析實驗室",
    page_icon="🏃",
    layout="wide",
)


def _read_parquet_safe(path: Path) -> pd.DataFrame:
    if path.is_file():
        return pd.read_parquet(path, engine="pyarrow")
    return pd.DataFrame()


def _render_chart_with_help(fig: go.Figure, guide_key: str, lang: str = "zh") -> None:
    """Render a chart header with a compact clickable `❓` pop-up reading guide above the plot."""
    guide = get_chart_guides(lang)[guide_key]
    c_title, c_help = st.columns([0.92, 0.08], vertical_alignment="center")
    c_title.markdown(f"**{guide['title']}**")
    with c_help:
        with st.popover("❓", help=t("popover_help", lang)):
            st.markdown(f"### {guide['title']}")
            st.markdown(guide["body"])
    st.plotly_chart(fig, width="stretch")


def _clean_goal_note(raw: object) -> str:
    if raw is None or pd.isna(raw):
        return ""
    text = str(raw).strip()
    return "" if text.lower() in {"none", "nan", "null"} else text


def _style_race_calendar_df(
    events: list[RaceEvent],
    ref_date: date,
    ascending: bool = True,
    lang: str = "zh",
):
    """Build a date-sorted DataFrame with distinct row background colors for A/B/C priorities."""
    is_en = lang == "en"
    ordered = sorted(
        events,
        key=lambda r: (r.race_date, r.normalized_priority()),
        reverse=not ascending,
    )
    prio_badges = (
        {"A": "🏆 A Primary", "B": "🏁 B Secondary", "C": "🧪 C Tune-Up"}
        if is_en
        else {"A": "🏆 A 主目標", "B": "🏁 B 次目標", "C": "🧪 C 測試賽"}
    )
    col_prio = "Priority" if is_en else "優先級"
    col_date = "Date" if is_en else "比賽日期"
    col_cnt = "Countdown" if is_en else "倒數"
    col_name = "Race Name" if is_en else "賽事名稱"
    col_dist = "Distance (km)" if is_en else "距離 (km)"
    col_elev = "Elev Gain (m)" if is_en else "總爬升 (m)"
    col_note = "Target / Goal Note" if is_en else "目標為何"

    rows = []
    for ev in ordered:
        delta = (ev.race_date - ref_date).days
        if is_en:
            countdown = f"In {delta}d" if delta > 0 else ("Race Day!" if delta == 0 else f"{-delta}d ago")
        else:
            countdown = f"倒數 {delta} 天" if delta > 0 else ("今日開賽！" if delta == 0 else f"已結束 ({-delta} 天前)")
        rows.append(
            {
                col_prio: prio_badges.get(ev.normalized_priority(), prio_badges["B"]),
                col_date: ev.race_date.isoformat(),
                col_cnt: countdown,
                col_name: ev.race_name,
                col_dist: round(float(ev.distance_km), 1),
                col_elev: int(round(float(ev.elevation_gain_m))),
                col_note: _clean_goal_note(ev.goal_note),
            }
        )
    df = pd.DataFrame(rows)

    def _row_bg(row: pd.Series) -> list[str]:
        prio_str = str(row.get(col_prio) or "")
        if prio_str.startswith("🏆"):
            style = "background-color: rgba(245, 158, 11, 0.24); color: #fef3c7; font-weight: 600"
        elif prio_str.startswith("🏁"):
            style = "background-color: rgba(6, 182, 212, 0.20); color: #cffafe"
        else:
            style = "background-color: rgba(139, 92, 246, 0.18); color: #ede9fe"
        return [style] * len(row)

    return df.style.apply(_row_bg, axis=1).format({col_dist: "{:.1f}", col_elev: "{:,d}"})


@st.cache_data(ttl=300)
def load_summary_tables(processed_dir: str) -> dict[str, pd.DataFrame]:
    """Load Phase 3 & Phase 4 summary Parquet tables into memory."""
    base = Path(processed_dir)
    return {
        "activities": _read_parquet_safe(base / "activities.parquet"),
        "load": _read_parquet_safe(base / "metrics_daily_load_recovery.parquet"),
        "economy": _read_parquet_safe(base / "metrics_running_economy.parquet"),
        "trail_summary": _read_parquet_safe(base / "metrics_trail_summary.parquet"),
        "trail_bins": _read_parquet_safe(base / "metrics_trail_grade_bins.parquet"),
        "laps": _read_parquet_safe(base / "fit_laps.parquet"),
    }


@st.cache_data(ttl=300)
def load_fit_record(fit_parquet_path: str) -> pd.DataFrame:
    """Load a single activity's 1Hz FIT Parquet (dropping GPS columns for UI privacy)."""
    path = Path(fit_parquet_path)
    if not path.is_file():
        return pd.DataFrame()
    df = pd.read_parquet(path, engine="pyarrow")
    return df.drop(columns=[c for c in ("lat_deg", "lon_deg") if c in df.columns])


def _filter_by_date(df: pd.DataFrame, start_ts: pd.Timestamp, end_ts: pd.Timestamp) -> pd.DataFrame:
    if df.empty or "date" not in df.columns:
        return df
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    return out.loc[(out["date"] >= start_ts) & (out["date"] <= end_ts)].copy()


def main() -> None:
    settings = load_settings(project_root=PROJECT_ROOT)
    tables = load_summary_tables(str(settings.processed_dir))

    load_df = tables["load"]
    econ_df = tables["economy"]
    trail_sum_df = tables["trail_summary"]
    trail_bins_df = tables["trail_bins"]
    acts_df = tables["activities"]
    laps_df = tables["laps"]

    # === Sidebar ===
    with st.sidebar:
        lang_choice = st.radio(
            "🌐 語言 / Language",
            options=("繁體中文", "English"),
            index=0 if settings.language == "zh" else 1,
            horizontal=True,
            key="ui_language_selector",
        )
        lang = "en" if lang_choice == "English" else "zh"

        st.header(t("sidebar_header", lang))

        # Global Date Range
        date_candidates: list[pd.Timestamp] = []
        for frame in (load_df, econ_df, acts_df):
            if not frame.empty and "date" in frame.columns:
                valid_d = pd.to_datetime(frame["date"], errors="coerce").dropna()
                if not valid_d.empty:
                    date_candidates.extend([valid_d.min(), valid_d.max()])

        if date_candidates:
            min_avail = min(date_candidates).date()
            max_avail = max(date_candidates).date()
        else:
            max_avail = pd.Timestamp.today().date()
            min_avail = max_avail

        preset_labels = {
            "90d": t("preset_90d", lang),
            "1y": t("preset_1y", lang),
            "all": t("preset_all", lang),
            "custom": t("preset_custom", lang),
        }
        preset = st.radio(
            t("date_range_label", lang),
            options=("90d", "1y", "all", "custom"),
            index=1,
            format_func=lambda k: preset_labels[k],
            horizontal=True,
        )
        if preset == "90d":
            default_start = max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=89)).date())
            default_end = max_avail
        elif preset == "1y":
            default_start = max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=364)).date())
            default_end = max_avail
        elif preset == "all":
            default_start = min_avail
            default_end = max_avail
        else:
            c1, c2 = st.columns(2)
            default_start = c1.date_input(t("start_date", lang), value=max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=179)).date()), min_value=min_avail, max_value=max_avail)
            default_end = c2.date_input(t("end_date", lang), value=max_avail, min_value=min_avail, max_value=max_avail)

        if default_start > default_end:
            default_start = default_end

        start_ts = pd.Timestamp(default_start)
        end_ts = pd.Timestamp(default_end)

        # Activity type filter
        avail_types: list[str] = []
        if not acts_df.empty and "activity_type" in acts_df.columns:
            avail_types = sorted(acts_df["activity_type"].dropna().astype(str).unique().tolist())
        preferred_defaults = [t_tp for t_tp in ("running", "trail_running", "track_running", "hiking") if t_tp in avail_types]
        selected_types = st.multiselect(
            t("activity_filter", lang),
            options=avail_types,
            default=preferred_defaults or avail_types,
        )

        st.divider()
        st.subheader(t("hr_zones_header", lang))
        b1, b2, b3, b4, b5 = settings.athlete.hr_zone_thresholds_bpm()
        st.caption(
            f"LTHR `{settings.athlete.lthr_bpm:.0f}` | HRmax `{settings.athlete.max_hr_bpm:.0f}` | RHR `{settings.athlete.resting_hr_bpm:.0f}`"
        )
        st.dataframe(
            pd.DataFrame(
                {
                    t("hr_col_zone", lang): [t("z0_name", lang), t("z1_name", lang), t("z2_name", lang), t("z3_name", lang), t("z4_name", lang), t("z5_name", lang)],
                    t("hr_col_bpm", lang): [f"<{b1}", f"{b1}–{b2-1}", f"{b2}–{b3-1}", f"{b3}–{b4-1}", f"{b4}–{b5}", f">{b5}"],
                }
            ),
            hide_index=True,
            width="stretch",
        )

        st.divider()
        st.subheader(t("sync_header", lang))

        gas_configured = bool(settings.gas_webhook_url and settings.gas_sync_secret)
        if st.button(t("btn_sync_all", lang), width="stretch", type="primary"):
            with st.spinner(t("sync_spinner", lang)):
                try:
                    res = run_full_pipeline(
                        settings=settings,
                        push_gas=gas_configured,
                        non_interactive=True,
                        show_progress=False,
                    )
                    st.cache_data.clear()
                    gas_note = t("sync_gas_yes", lang) if gas_configured else t("sync_gas_no", lang)
                    if res.rate_limited:
                        st.warning(t("sync_rate_limit", lang, gas_note=gas_note))
                    else:
                        st.success(t("sync_success", lang, gas_note=gas_note, sec=res.elapsed_sec))
                    st.rerun()
                except GarminConnectAuthenticationError:
                    st.error(t("sync_auth_err", lang))
                except GarminConnectTooManyRequestsError:
                    st.warning(t("sync_429_err", lang))
                except Exception as exc:
                    st.error(f"Sync failed: {exc}" if lang == "en" else f"同步失敗：{exc}")

        with st.expander(t("adv_tools", lang), expanded=False):
            if st.button(t("btn_offline_recompute", lang), width="stretch"):
                with st.spinner(t("offline_spinner", lang)):
                    res = run_full_pipeline(
                        settings=settings,
                        skip_fetch=True,
                        non_interactive=True,
                        show_progress=False,
                    )
                    st.cache_data.clear()
                    st.success(t("offline_done", lang, sec=res.elapsed_sec))
                    st.rerun()

            if st.button(
                t("btn_push_gas", lang),
                width="stretch",
                disabled=not gas_configured,
                help=t("gas_help_missing", lang) if not gas_configured else t("gas_help_ok", lang),
            ):
                with st.spinner(t("gas_spinner", lang)):
                    try:
                        gas_res = sync_to_gas(settings, export_csv=True, push=True)
                        st.success(t("gas_done", lang, rows=gas_res.row_counts["Daily_Summary"]))
                    except Exception as exc:
                        st.error(f"Push failed: {exc}" if lang == "en" else f"推送失敗：{exc}")

        with st.expander(t("cheat_sheet_expander", lang), expanded=False):
            st.markdown(t("cheat_sheet_md", lang))

    # === Main Header & KPI Strip ===
    st.title(t("main_title", lang))
    st.caption(t("main_caption", lang))

    load_view = _filter_by_date(load_df, start_ts, end_ts)
    econ_view = _filter_by_date(econ_df, start_ts, end_ts)
    trail_sum_view = _filter_by_date(trail_sum_df, start_ts, end_ts)
    trail_bins_view = _filter_by_date(trail_bins_df, start_ts, end_ts)

    if selected_types:
        if not econ_view.empty and "activity_type" in econ_view.columns:
            econ_view = econ_view.loc[econ_view["activity_type"].isin(selected_types)].copy()
        if not trail_sum_view.empty and "activity_type" in trail_sum_view.columns:
            trail_sum_view = trail_sum_view.loc[trail_sum_view["activity_type"].isin(selected_types)].copy()
        if not trail_bins_view.empty and "activity_type" in trail_bins_view.columns:
            trail_bins_view = trail_bins_view.loc[trail_bins_view["activity_type"].isin(selected_types)].copy()

    kpis = compute_kpi_cards(load_df, econ_df, trail_sum_df, settings.athlete, lang=lang)
    kpi_cols = st.columns(len(kpis))
    for col, kpi in zip(kpi_cols, kpis):
        col.metric(label=kpi["title"], value=kpi["value"], delta=kpi["sub"], delta_color="off")

    # === Always-Visible Top Today Action Card ===
    saved_weekly_df = _read_parquet_safe(settings.processed_dir / "coach_weekly_plan.parquet")
    today_card = build_today_action_card(load_df, saved_weekly_df, today_date=date.today(), lang=lang)
    tc_left, tc_right = st.columns([1.05, 1.35])
    with tc_left:
        status_msg = f"**{t('today_status_title', lang)}｜{today_card['status_icon']} {today_card['status_label']}**\n\n{today_card['status_detail']}"
        if today_card["status_tone"] == "red":
            st.error(status_msg)
        elif today_card["status_tone"] == "amber":
            st.warning(status_msg)
        elif today_card["status_tone"] == "green":
            st.success(status_msg)
        else:
            st.info(status_msg)
    with tc_right:
        day_tag = t("today_plan_tag", lang) if today_card["is_exact_today"] else t("next_plan_tag", lang, d=today_card["workout_date"])
        meta_line = t("today_plan_meta", lang, zone=today_card["hr_zone"], bpm=today_card["hr_bpm_range"], gap=today_card["target_gap_pace"])
        st.info(
            f"**🏃 {day_tag}（{today_card['workout_date']} {today_card['workout_weekday']}）｜{today_card['workout_title']}**\n\n{meta_line}"
        )

    # === 5 Core Tabs ===
    tab_load, tab_econ, tab_coach, tab_fit, tab_trail = st.tabs(
        [t("tab_1", lang), t("tab_2", lang), t("tab_3", lang), t("tab_4", lang), t("tab_5", lang)]
    )

    with tab_load:
        lookback_opt = None if preset == "all" else max(7, (end_ts - start_ts).days)
        _render_chart_with_help(build_acwr_chart(load_view if not load_view.empty else load_df, lookback_days=lookback_opt), "acwr", lang=lang)
        _render_chart_with_help(build_recovery_chart(load_view if not load_view.empty else load_df, lookback_days=max(30, (end_ts - start_ts).days)), "recovery", lang=lang)

        if not load_view.empty:
            with st.expander(t("recent_load_expander", lang), expanded=False):
                cols = [
                    c for c in (
                        "date", "activity_count", "daily_load", "ewma_acute_load", "ewma_chronic_load",
                        "ewma_acwr", "acwr_zone", "garmin_acwr", "resting_hr", "hrv_last_night_avg",
                        "hrv_status", "sleep_hours", "sleep_score", "readiness_score", "recovery_flag",
                    ) if c in load_view.columns
                ]
                recent_load = load_view[cols].sort_values("date", ascending=False).head(30).copy()
                recent_load["date"] = pd.to_datetime(recent_load["date"]).dt.strftime("%Y-%m-%d")
                st.dataframe(recent_load, hide_index=True, width="stretch")
                st.download_button(
                    t("download_load_csv", lang),
                    data=load_view[cols].to_csv(index=False).encode("utf-8-sig"),
                    file_name="load_recovery_filtered.csv",
                    mime="text/csv",
                )

    with tab_econ:
        steady_only = st.toggle(t("steady_toggle", lang), value=True)
        econ_display = econ_view.loc[econ_view["is_steady_aerobic"].fillna(False)] if (steady_only and not econ_view.empty) else econ_view

        _render_chart_with_help(build_ef_drift_chart(econ_display), "ef_drift", lang=lang)
        _render_chart_with_help(build_mechanics_chart(econ_display), "mechanics", lang=lang)
        _render_chart_with_help(build_hr_zone_mix_chart(econ_view), "hr_zones", lang=lang)

        if not econ_display.empty:
            with st.expander(t("econ_table_expander", lang), expanded=False):
                tbl = econ_display.sort_values("date", ascending=False).head(60).copy()
                tbl["日期"] = pd.to_datetime(tbl["date"]).dt.strftime("%Y-%m-%d")
                tbl["距離(km)"] = (pd.to_numeric(tbl["distance_m"], errors="coerce") / 1000.0).round(2)
                tbl["平均配速"] = tbl["avg_pace_sec_per_km"].apply(format_pace_str)
                tbl["GAP配速"] = tbl["avg_gap_pace_sec_per_km"].apply(format_pace_str)
                show_cols = {
                    "日期": "日期",
                    "activity_type": "類型",
                    "距離(km)": "距離(km)",
                    "avg_hr_bpm": "均心率",
                    "平均配速": "平均配速",
                    "GAP配速": "GAP配速",
                    "ef_gap": "EF(GAP)",
                    "cardiac_drift_pct": "心率漂移(%)",
                    "avg_cadence_spm": "步頻(spm)",
                    "avg_gct_ms": "觸地(ms)",
                    "avg_vo_mm": "振幅(mm)",
                    "gct_drift_ms": "GCT漂移(ms)",
                }
                avail_map = {k: v for k, v in show_cols.items() if k in tbl.columns}
                st.dataframe(tbl[list(avail_map.keys())].rename(columns=avail_map).round(2), hide_index=True, width="stretch")

    with tab_trail:
        tf1, tf2 = st.columns([1.2, 1.4], vertical_alignment="center")
        min_elev = tf1.slider(t("trail_min_elev", lang), min_value=0, max_value=1000, value=100, step=50)
        trail_cat_labels = {
            "all": t("trail_cat_all", lang),
            "trail": t("trail_cat_trail", lang),
            "hike": t("trail_cat_hike", lang),
            "hilly": t("trail_cat_hilly", lang),
        }
        trail_cat = tf2.radio(
            t("trail_cat_label", lang),
            options=("all", "trail", "hike", "hilly"),
            format_func=lambda k: trail_cat_labels[k],
            horizontal=True,
        )

        trail_filtered = trail_sum_view.copy()
        if not trail_filtered.empty and "elevation_gain_m" in trail_filtered.columns:
            trail_filtered = trail_filtered.loc[
                pd.to_numeric(trail_filtered["elevation_gain_m"], errors="coerce").fillna(0.0) >= float(min_elev)
            ].copy()
        if not trail_filtered.empty and trail_cat != "all" and "activity_type" in trail_filtered.columns:
            if trail_cat == "trail":
                trail_filtered = trail_filtered.loc[trail_filtered["activity_type"] == "trail_running"].copy()
            elif trail_cat == "hike":
                trail_filtered = trail_filtered.loc[trail_filtered["activity_type"].isin(["hiking", "walking"])].copy()
            else:
                trail_filtered = trail_filtered.loc[~trail_filtered["activity_type"].isin(["trail_running", "hiking", "walking"])].copy()

        # 4 Trail Runner & Hiking KPI summary cards
        if not trail_filtered.empty:
            tot_elev_m = float(pd.to_numeric(trail_filtered["elevation_gain_m"], errors="coerce").fillna(0.0).sum())
            primary_elev = float(settings.race_goal.primary_race().elevation_gain_m or 2500.0)
            eq_races = tot_elev_m / max(1.0, primary_elev)

            run_vam_s = pd.to_numeric(
                trail_filtered.loc[trail_filtered["activity_type"] != "hiking", "uphill_vam_mph"],
                errors="coerce",
            ).dropna()
            hike_vam_s = pd.to_numeric(
                trail_filtered.loc[trail_filtered["activity_type"] == "hiking", "uphill_vam_mph"],
                errors="coerce",
            ).dropna()
            run_1k = _format_time_per_1000m(float(run_vam_s.median())) if not run_vam_s.empty else "—"
            hike_1k = _format_time_per_1000m(float(hike_vam_s.median())) if not hike_vam_s.empty else "—"

            up_med = pd.to_numeric(trail_filtered.get("uphill_avg_hr"), errors="coerce").median()
            dn_med = pd.to_numeric(trail_filtered.get("downhill_avg_hr"), errors="coerce").median()
            hr_pair = f"↑{up_med:.0f} / ↓{dn_med:.0f} bpm" if pd.notna(up_med) and pd.notna(dn_med) else "—"
            hr_diff = (
                f"Diff {up_med - dn_med:+.0f} bpm" if lang == "en" else f"上下坡心率差 {up_med - dn_med:+.0f} bpm"
            ) if pd.notna(up_med) and pd.notna(dn_med) else ("No HR records" if lang == "en" else "尚無心率紀錄")

            dist_km_col = (pd.to_numeric(trail_filtered["distance_m"], errors="coerce") / 1000.0).clip(lower=0.5)
            dens_col = pd.to_numeric(trail_filtered["elevation_gain_m"], errors="coerce").fillna(0.0) / dist_km_col
            hard_idx = dens_col.idxmax()
            hard_dens = float(dens_col.loc[hard_idx])
            hard_row = trail_filtered.loc[hard_idx]
            hard_date = pd.to_datetime(hard_row["date"]).strftime("%Y-%m-%d") if pd.notna(hard_row.get("date")) else ""
            hard_name = hard_date
            if not acts_df.empty and "activity_id" in acts_df.columns and "activity_name" in acts_df.columns:
                m = acts_df.loc[acts_df["activity_id"].astype(str) == str(hard_row.get("activity_id")), "activity_name"]
                if not m.empty and str(m.iloc[0]).strip():
                    hard_name = f"{str(m.iloc[0]).strip()} ({hard_date})"

            tk1, tk2, tk3, tk4 = st.columns(4)
            if lang == "en":
                tk1.metric("Cumulative Elevation Gain", f"+{tot_elev_m:,.0f} m", f"{len(trail_filtered)} acts · ~{eq_races:.1f}x A-Race", delta_color="off")
                tk2.metric("Climb Rate (+1,000m)", f"Run {run_1k}", f"🥾 Hiking ~{hike_1k}", delta_color="off")
                tk3.metric("↑Uphill vs ↓Downhill HR", hr_pair, hr_diff, delta_color="off")
                tk4.metric("Steepest Climb Density", f"{hard_dens:.0f} m/km", hard_name, delta_color="off")
            else:
                tk1.metric("篩選區間累積爬升", f"+{tot_elev_m:,.0f} m", f"共 {len(trail_filtered)} 場｜約 {eq_races:.1f} 場主目標", delta_color="off")
                tk2.metric("每爬 +1,000m 耗時", f"跑坡 {run_1k}", f"🥾 登山健行 {hike_1k}", delta_color="off")
                tk3.metric("↑上坡 vs ↓下坡均心率", hr_pair, hr_diff, delta_color="off")
                tk4.metric("最硬路線爬升密度", f"{hard_dens:.0f} m/km", hard_name, delta_color="off")

        _render_chart_with_help(build_gap_comparison_chart(trail_filtered), "gap_comparison", lang=lang)
        _render_chart_with_help(build_grade_profile_chart(trail_bins_view), "grade_profile", lang=lang)
        _render_chart_with_help(build_trail_fatigue_chart(trail_filtered), "trail_fatigue", lang=lang)

        if not trail_filtered.empty:
            with st.expander(t("trail_table_expander", lang), expanded=True):
                tt = trail_filtered.sort_values("date", ascending=False).head(60).copy()
                if not acts_df.empty and "activity_id" in acts_df.columns and "activity_name" in acts_df.columns and "activity_id" in tt.columns:
                    name_map = dict(zip(acts_df["activity_id"].astype(str), acts_df["activity_name"].fillna("").astype(str)))
                    tt["路線名稱"] = tt["activity_id"].astype(str).map(name_map).fillna("")
                else:
                    tt["路線名稱"] = ""
                tt["日期"] = pd.to_datetime(tt["date"]).dt.strftime("%Y-%m-%d")
                tt["分類"] = tt["activity_type"].apply(_trail_category_zh)
                dist_km = pd.to_numeric(tt["distance_m"], errors="coerce") / 1000.0
                gain_m = pd.to_numeric(tt["elevation_gain_m"], errors="coerce").fillna(0.0)
                dens = gain_m / dist_km.clip(lower=0.5)
                tt["距離(km)"] = dist_km.round(1)
                tt["等效平路(km)"] = (
                    (pd.to_numeric(tt["equivalent_flat_distance_m"], errors="coerce") / 1000.0).fillna(dist_km + (gain_m / 1000.0) * 8.0)
                    if "equivalent_flat_distance_m" in tt.columns
                    else (dist_km + (gain_m / 1000.0) * 8.0)
                ).round(1)
                tt["移動時間"] = tt["moving_sec"].apply(_format_duration_hm) if "moving_sec" in tt.columns else "—"
                tt["爬升(m)"] = gain_m.round(0).astype(int)
                tt["硬度標籤"] = dens.apply(_trail_difficulty_label) + " (" + dens.round(0).astype(int).astype(str) + " m/km)"
                tt["GAP配速"] = tt["avg_gap_pace_sec_per_km"].apply(format_pace_str)
                tt["每+1000m"] = tt["uphill_vam_mph"].apply(_format_time_per_1000m)
                tt["↑↓心率"] = tt.apply(
                    lambda r: f"↑{r['uphill_avg_hr']:.0f} / ↓{r['downhill_avg_hr']:.0f}"
                    if pd.notna(r.get("uphill_avg_hr")) and pd.notna(r.get("downhill_avg_hr"))
                    else "—",
                    axis=1,
                )
                tt["下坡衝擊"] = tt["downhill_eccentric_load"].apply(_downhill_impact_label)
                tt["後段爬坡"] = tt["uphill_fatigue_drift_pct"].apply(_uphill_fatigue_label)

                show_cols = [
                    "日期", "分類", "路線名稱", "硬度標籤", "距離(km)", "爬升(m)",
                    "等效平路(km)", "移動時間", "GAP配速", "每+1000m", "↑↓心率", "下坡衝擊", "後段爬坡",
                ]
                st.dataframe(tt[show_cols], hide_index=True, width="stretch")

    with tab_fit:
        st.subheader(t("fit_header", lang))
        fit_acts = acts_df.loc[acts_df["has_fit"].fillna(False)].copy() if not acts_df.empty else pd.DataFrame()
        if fit_acts.empty:
            st.info(t("fit_no_data", lang))
        else:
            fit_acts["date"] = pd.to_datetime(fit_acts["date"], errors="coerce")
            fit_acts["year"] = fit_acts["date"].dt.year
            c_yr, c_tp, c_x, c_sm = st.columns([1, 1.4, 1.2, 1.4])
            all_lbl = t("all_option", lang)
            years_avail = sorted(fit_acts["year"].dropna().astype(int).unique().tolist(), reverse=True)
            sel_year = c_yr.selectbox(t("fit_year", lang), options=[all_lbl] + years_avail, index=0)
            types_fit = sorted(fit_acts["activity_type"].dropna().astype(str).unique().tolist())
            sel_type = c_tp.selectbox(t("fit_type", lang), options=[all_lbl] + types_fit, index=0)
            x_axis_labels = {"dist": t("x_dist", lang), "time": t("x_time", lang)}
            x_mode = c_x.radio(t("fit_x_axis", lang), options=("dist", "time"), format_func=lambda k: x_axis_labels[k], horizontal=True)
            smooth_win = c_sm.slider(t("fit_smooth", lang), min_value=5, max_value=60, value=20, step=5)

            cand = fit_acts.copy()
            if sel_year != all_lbl:
                cand = cand.loc[cand["year"] == int(sel_year)]
            if sel_type != all_lbl:
                cand = cand.loc[cand["activity_type"] == sel_type]
            cand = cand.sort_values(["start_time_utc", "activity_id"], ascending=[False, False]).reset_index(drop=True)

            if cand.empty:
                st.warning("目前篩選條件下沒有 `.fit` 活動。")
            else:
                options = cand["activity_id"].astype(str).tolist()
                labels_map: dict[str, str] = {}
                for _, r in cand.iterrows():
                    aid = str(r["activity_id"])
                    d_s = r["date"].strftime("%Y-%m-%d") if pd.notna(r["date"]) else "N/A"
                    dist_km = (float(r["distance_m"]) / 1000.0) if pd.notna(r["distance_m"]) else 0.0
                    elev_m = float(r["elevation_gain_m"]) if pd.notna(r["elevation_gain_m"]) else 0.0
                    name_s = str(r.get("activity_name") or "")[:28]
                    labels_map[aid] = f"{d_s} | {r['activity_type']} | {name_s} ({dist_km:.1f} km, +{elev_m:.0f} m)"

                selected_id = st.selectbox(
                    t("fit_select", lang),
                    options=options,
                    format_func=lambda aid: labels_map.get(aid, aid),
                )

                rec_path = settings.processed_fit_records_dir / f"{selected_id}.parquet"
                rec_df = load_fit_record(str(rec_path))

                # Single-activity KPI strip
                act_row = cand.loc[cand["activity_id"].astype(str) == selected_id].iloc[0]
                econ_match = econ_df.loc[econ_df["activity_id"].astype(str) == selected_id] if not econ_df.empty else pd.DataFrame()
                trail_match = trail_sum_df.loc[trail_sum_df["activity_id"].astype(str) == selected_id] if not trail_sum_df.empty else pd.DataFrame()

                m1, m2, m3, m4, m5, m6 = st.columns(6)
                dist_val = float(act_row["distance_m"]) / 1000.0 if pd.notna(act_row.get("distance_m")) else 0.0
                dur_min = float(act_row["moving_duration_sec"] or act_row["duration_sec"] or 0.0) / 60.0
                hr_val = f"{act_row['avg_hr']:.0f} bpm" if pd.notna(act_row.get("avg_hr")) else "N/A"
                actual_p = format_pace_str(1000.0 / float(act_row["avg_speed_mps"])) if pd.notna(act_row.get("avg_speed_mps")) and float(act_row["avg_speed_mps"]) > 0.3 else "N/A"

                gap_p = "N/A"
                ef_s = "N/A"
                drift_s = "N/A"
                if not econ_match.empty:
                    er = econ_match.iloc[0]
                    gap_p = format_pace_str(er.get("avg_gap_pace_sec_per_km"))
                    if pd.notna(er.get("ef_gap")):
                        ef_s = f"{er['ef_gap']:.2f}"
                    if pd.notna(er.get("cardiac_drift_pct")):
                        drift_s = f"{er['cardiac_drift_pct']:.2f}%"
                elif not trail_match.empty:
                    tr = trail_match.iloc[0]
                    gap_p = format_pace_str(tr.get("avg_gap_pace_sec_per_km"))

                if lang == "en":
                    m1.metric("Distance / Time", f"{dist_val:.2f} km", f"{dur_min:.1f} min", delta_color="off")
                    m2.metric("Elevation Gain", f"+{float(act_row.get('elevation_gain_m') or 0):.0f} m")
                    m3.metric("Avg HR", hr_val)
                    m4.metric("Pace / GAP", actual_p, f"GAP {gap_p}", delta_color="off")
                    m5.metric("EF (GAP)", ef_s)
                    m6.metric("Cardiac Drift", drift_s)
                else:
                    m1.metric("距離 / 時間", f"{dist_val:.2f} km", f"{dur_min:.1f} min", delta_color="off")
                    m2.metric("總爬升", f"+{float(act_row.get('elevation_gain_m') or 0):.0f} m")
                    m3.metric("平均心率", hr_val)
                    m4.metric("實際配速 / GAP", actual_p, f"GAP {gap_p}", delta_color="off")
                    m5.metric("有氧效率 EF(GAP)", ef_s)
                    m6.metric("心率漂移", drift_s)

                fig_ts = build_single_activity_timeseries_chart(
                    rec_df,
                    athlete=settings.athlete,
                    x_axis="distance" if x_mode == "dist" else "time",
                    smooth_window_sec=smooth_win,
                    title=f"1Hz Telemetry — {labels_map.get(selected_id, selected_id)}" if lang == "en" else f"1Hz 秒級深度診斷 — {labels_map.get(selected_id, selected_id)}",
                )
                _render_chart_with_help(fig_ts, "fit_1hz", lang=lang)
                st.plotly_chart(build_activity_zone_bar_chart(rec_df, settings.athlete), width="stretch")

                if not laps_df.empty and "activity_id" in laps_df.columns:
                    act_laps = laps_df.loc[laps_df["activity_id"].astype(str) == selected_id].sort_values("lap_index").copy()
                    if not act_laps.empty:
                        with st.expander(f"🏁 單圈分段明細（共 {len(act_laps)} 圈）", expanded=False):
                            act_laps["距離(m)"] = act_laps["total_distance_m"].round(0)
                            act_laps["時間(s)"] = act_laps["total_timer_time_sec"].round(1)
                            act_laps["配速"] = act_laps["avg_speed_mps"].apply(
                                lambda s: format_pace_str(1000.0 / float(s)) if pd.notna(s) and float(s) >= 0.3 else "N/A"
                            )
                            lap_cols = {
                                "lap_index": "圈數",
                                "距離(m)": "距離(m)",
                                "時間(s)": "時間(s)",
                                "配速": "配速",
                                "avg_hr": "均心率",
                                "max_hr": "最大心率",
                                "avg_cadence_spm": "步頻",
                                "total_ascent_m": "爬升(m)",
                                "total_descent_m": "下降(m)",
                                "avg_power_w": "功率(W)",
                            }
                            avail_l = {k: v for k, v in lap_cols.items() if k in act_laps.columns}
                            st.dataframe(act_laps[list(avail_l.keys())].rename(columns=avail_l).round(1), hide_index=True, width="stretch")

    with tab_coach:
        st.subheader(t("coach_header", lang))
        if saved_msg := st.session_state.pop("coach_saved_msg", None):
            st.success(saved_msg)

        # Placeholder container at the top; populated right after live_goal & diag are computed
        top_reminders_box = st.container()

        rg_default = settings.race_goal
        sched_default = rg_default.schedule

        # Determine reference date from loaded data for countdowns & upcoming-week conflict choices
        ref_dates_avail: list[pd.Timestamp] = []
        for df_cand in (load_df, acts_df, econ_df):
            if not df_cand.empty and "date" in df_cand.columns:
                v = pd.to_datetime(df_cand["date"], errors="coerce").dropna()
                if not v.empty:
                    ref_dates_avail.append(v.max())
        ref_date_anchor = max(ref_dates_avail).date() if ref_dates_avail else date.today()

        st.divider()
        hdr_l, hdr_r = st.columns([0.68, 0.32], vertical_alignment="center")
        hdr_l.markdown(t("race_cal_header", lang))
        sort_order = hdr_r.radio(
            "race_sort",
            options=("asc", "desc"),
            format_func=lambda k: t("sort_asc", lang) if k == "asc" else t("sort_desc", lang),
            horizontal=True,
            label_visibility="collapsed",
        )
        race_summary_box = st.container()

        race_rows_init = [
            {
                "priority": r.normalized_priority(),
                "race_name": r.race_name,
                "race_date": r.race_date,
                "distance_km": float(r.distance_km),
                "elevation_gain_m": float(r.elevation_gain_m),
                "goal_note": _clean_goal_note(r.goal_note),
            }
            for r in sorted(rg_default.all_races(), key=lambda ev: (ev.race_date, ev.normalized_priority()))
        ]
        with st.expander(t("race_edit_expander", lang), expanded=False):
            st.caption(t("race_edit_caption", lang))
            edited_races_df = st.data_editor(
                pd.DataFrame(race_rows_init),
                key="race_calendar_editor",
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                column_config={
                    "priority": st.column_config.SelectboxColumn(
                        "Priority" if lang == "en" else "優先級",
                        options=["A", "B", "C"],
                        required=True,
                    ),
                    "race_name": st.column_config.TextColumn("Race Name" if lang == "en" else "賽事名稱", required=True),
                    "race_date": st.column_config.DateColumn("Date" if lang == "en" else "比賽日期", format="YYYY-MM-DD", required=True),
                    "distance_km": st.column_config.NumberColumn(
                        "Dist (km)" if lang == "en" else "距離 (km)", min_value=1.0, max_value=250.0, step=0.5, format="%.1f"
                    ),
                    "elevation_gain_m": st.column_config.NumberColumn(
                        "Elev (m)" if lang == "en" else "總爬升 (m)", min_value=0.0, max_value=15000.0, step=50.0, format="%.0f"
                    ),
                    "goal_note": st.column_config.TextColumn(
                        "Goal Note (e.g. Finish / Sub-1:45)" if lang == "en" else "目標為何（例：安全完賽 / 破 1:45 / 測試補給）",
                        width="large",
                    ),
                },
            )

        parsed_events: list[RaceEvent] = []
        for _, row in edited_races_df.iterrows():
            r_name = str(row.get("race_name") or "").strip()
            raw_dt = row.get("race_date")
            if not r_name or raw_dt is None or pd.isna(raw_dt):
                continue
            try:
                r_date = raw_dt if isinstance(raw_dt, date) and not isinstance(raw_dt, pd.Timestamp) else pd.to_datetime(raw_dt).date()
            except Exception:
                continue
            dist_raw = row.get("distance_km")
            elev_raw = row.get("elevation_gain_m")
            r_dist = float(dist_raw) if pd.notna(dist_raw) and float(dist_raw) > 0 else 10.0
            r_elev = max(0.0, float(elev_raw)) if pd.notna(elev_raw) else 0.0
            prio_lbl = str(row.get("priority") or "B").strip().upper()
            prio_code = prio_lbl[:1] if prio_lbl and prio_lbl[:1] in {"A", "B", "C"} else "B"
            goal_txt = _clean_goal_note(row.get("goal_note"))
            parsed_events.append(
                RaceEvent(
                    race_name=r_name,
                    race_date=r_date,
                    distance_km=r_dist,
                    elevation_gain_m=r_elev,
                    priority=prio_code,
                    goal_note=goal_txt,
                )
            )
        if not parsed_events:
            parsed_events = rg_default.all_races()
        parsed_events.sort(key=lambda ev: (ev.race_date, ev.normalized_priority()))

        with race_summary_box:
            st.dataframe(
                _style_race_calendar_df(
                    parsed_events,
                    ref_date_anchor,
                    ascending=(sort_order == "asc"),
                    lang=lang,
                ),
                hide_index=True,
                width="stretch",
            )
            st.caption(t("race_legend", lang))

        weekday_names = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
        weekday_disp = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] if lang == "en" else weekday_names
        upcoming_dates = [ref_date_anchor + timedelta(days=i + 1) for i in range(7)]
        date_opt_labels = [f"{d.isoformat()} ({weekday_disp[d.weekday()]})" for d in upcoming_dates]
        label_to_iso = dict(zip(date_opt_labels, [d.isoformat() for d in upcoming_dates]))
        iso_to_label = {v: k for k, v in label_to_iso.items()}

        if "coach_date_swaps" not in st.session_state:
            st.session_state["coach_date_swaps"] = list(sched_default.date_swaps)

        st.markdown(t("weekly_plan_header", lang))
        busy_defaults = [iso_to_label[d] for d in sched_default.busy_dates if d in iso_to_label]
        busy_labels = st.multiselect(
            t("busy_dates_label", lang),
            options=date_opt_labels,
            default=busy_defaults,
        )
        busy_isos = tuple(sorted(label_to_iso[lbl] for lbl in busy_labels if lbl in label_to_iso))

        with st.expander(t("sched_expander", lang), expanded=False):
            sc1, sc2, sc3, sc4 = st.columns([0.9, 1.0, 1.2, 1.2])
            run_days_in = sc1.slider(
                t("run_days_slider", lang),
                min_value=3,
                max_value=6,
                value=int(sched_default.run_days_per_week),
            )
            long_wd_idx = sc2.selectbox(
                t("long_run_pref", lang),
                options=list(range(7)),
                index=int(sched_default.long_run_weekday) % 7,
                format_func=lambda idx: weekday_disp[idx],
            )
            cross_wd_idxs = sc3.multiselect(
                t("cross_days_label", lang),
                options=list(range(7)),
                default=[int(d) % 7 for d in sched_default.cross_train_weekdays],
                format_func=lambda idx: weekday_disp[idx],
            )
            unavail_wd_idxs = sc4.multiselect(
                t("unavail_days_label", lang),
                options=list(range(7)),
                default=[int(d) % 7 for d in sched_default.unavailable_weekdays],
                format_func=lambda idx: weekday_disp[idx],
            )

            st.divider()
            sw1, sw2, sw3, sw4 = st.columns([1.3, 1.3, 0.9, 0.9])
            swap_a_lbl = sw1.selectbox(t("swap_a_label", lang), options=date_opt_labels, index=0)
            swap_b_lbl = sw2.selectbox(t("swap_b_label", lang), options=date_opt_labels, index=min(1, len(date_opt_labels) - 1))
            if sw3.button(t("btn_add_swap", lang), width="stretch"):
                a_iso, b_iso = label_to_iso[swap_a_lbl], label_to_iso[swap_b_lbl]
                if a_iso != b_iso:
                    st.session_state["coach_date_swaps"].append((a_iso, b_iso))
            if sw4.button(t("btn_clear_swap", lang), width="stretch"):
                st.session_state["coach_date_swaps"] = []
            if st.session_state["coach_date_swaps"]:
                swap_text = "、".join(f"{a} ↔ {b}" for a, b in st.session_state["coach_date_swaps"])
                st.caption(f"Active swaps: {swap_text}" if lang == "en" else f"目前已套用對調：{swap_text}")

        live_schedule = SchedulePreferences(
            run_days_per_week=int(run_days_in),
            long_run_weekday=int(long_wd_idx),
            cross_train_weekdays=tuple(sorted({int(i) for i in cross_wd_idxs})),
            unavailable_weekdays=tuple(sorted({int(i) for i in unavail_wd_idxs})),
            busy_dates=busy_isos,
            date_swaps=tuple(tuple(p) for p in st.session_state["coach_date_swaps"]),  # type: ignore[misc]
        )
        live_goal = build_race_goal_from_events(parsed_events, schedule=live_schedule, as_of=ref_date_anchor)

        diag = generate_coach_diagnostics(
            activities_df=acts_df,
            load_df=load_df,
            econ_df=econ_df,
            trail_df=trail_sum_df,
            athlete=settings.athlete,
            race_goal=live_goal,
        )
        reminders = build_concise_reminders(diag, live_goal, as_of_date=diag.as_of_date)
        primary_ev = live_goal.primary_race(as_of=diag.as_of_date)
        next_sec = live_goal.next_secondary_race(diag.as_of_date, window_before_days=45, window_after_days=7)

        pacing = estimate_race_pacing(live_goal, diag.anchors, settings.athlete)
        b_pacing = None
        if next_sec is not None:
            b_pacing = estimate_b_race_pacing(
                race_name=next_sec.race_name,
                distance_km=float(next_sec.distance_km),
                econ_df=econ_df,
                athlete=settings.athlete,
                as_of_date=diag.as_of_date,
            )
        roadmap_df = build_macro_roadmap(live_goal, diag.anchors, as_of_date=diag.as_of_date)
        weekly_df = generate_weekly_plan(
            race_goal=live_goal,
            report=diag,
            athlete=settings.athlete,
            run_days_per_week=int(run_days_in),
            as_of_date=diag.as_of_date,
            b_race_pacing=b_pacing,
            schedule=live_schedule,
        )
        _, phase_label, phase_focus = determine_training_phase(diag.days_to_race)

        # Populate top concise diagnostics container (+ automatic post-race review when applicable)
        race_review = build_post_race_review(
            acts_df, econ_df, trail_sum_df, live_goal, settings.athlete, as_of_date=date.today()
        )
        with top_reminders_box:
            if race_review is not None:
                hr_str = f"均心率 `{race_review['avg_hr_bpm']} bpm`" if race_review["avg_hr_bpm"] is not None else "無心率"
                drift_str = f"心率漂移 `{race_review['cardiac_drift_pct']:.1f}%`" if race_review["cardiac_drift_pct"] is not None else ""
                ef_str = f"EF `{race_review['ef_gap']:.2f}`" if race_review["ef_gap"] is not None else ""
                stats_tail = "｜".join(p for p in (hr_str, drift_str, ef_str) if p)
                st.success(
                    f"🏁 **近期賽事自動復盤：{race_review['race_name']} ({race_review['race_date']})**\n\n"
                    f"完賽 `{race_review['actual_km']} km` / `+{race_review['elev_m']:.0f} m`｜耗時 `{race_review['duration_str']}`｜配速 `{race_review['actual_pace_str']}`（GAP `{race_review['gap_pace_str']}`）｜{stats_tail}\n\n"
                    f"👉 **教練講評**：{race_review['verdict']}"
                )

            st.markdown(t("reminders_header", lang))
            bullet_lines = [
                f"- {item['icon']} **{item['tag']}**：{item['summary']} 👉 *{item['action']}*"
                for item in reminders
            ]
            st.info("\n".join(bullet_lines))
            with st.expander(t("full_insights_expander", lang), expanded=False):
                for ins in diag.insights:
                    msg = f"**[{ins.category}] {ins.title}**\n\n{ins.detail}\n\n👉 **{'Action' if lang == 'en' else '行動建議'}**：{ins.action}"
                    if ins.severity == "alert":
                        st.error(msg)
                    elif ins.severity == "warning":
                        st.warning(msg)
                    elif ins.severity == "good":
                        st.success(msg)
                    else:
                        st.info(msg)

        # Weekly actual-vs-plan compliance strip & cross-training load split
        comp = build_weekly_compliance(acts_df, weekly_df, live_goal, today_date=date.today())
        if lang == "en":
            st.caption(f"📊 Weekly Execution ({comp['week_label']}) | Runs {comp['actual_run_count']} / {comp['target_run_days']}")
        else:
            st.caption(f"📊 本週實際執行進度（{comp['week_label']}）｜跑步次數 {comp['actual_run_count']} / {comp['target_run_days']} 次")
        cp1, cp2, cp3 = st.columns(3)
        with cp1:
            lbl = f"**Distance: {comp['actual_run_km']:.1f} / {comp['target_km']:.1f} km** (`{comp['km_pct']:.0f}%`)" if lang == "en" else f"**跑量達成：{comp['actual_run_km']:.1f} / {comp['target_km']:.1f} km**（`{comp['km_pct']:.0f}%`）"
            st.markdown(lbl)
            st.progress(min(1.0, max(0.0, comp["km_pct"] / 100.0)))
        with cp2:
            lbl = f"**Elev Gain: +{comp['actual_elev_m']:.0f} / +{comp['target_elev_m']:.0f} m** (`{comp['elev_pct']:.0f}%`)" if lang == "en" else f"**爬升達成：+{comp['actual_elev_m']:.0f} / +{comp['target_elev_m']:.0f} m**（`{comp['elev_pct']:.0f}%`）"
            st.markdown(lbl)
            st.progress(min(1.0, max(0.0, comp["elev_pct"] / 100.0)))
        with cp3:
            if lang == "en":
                st.markdown(f"**Load Split**: Run `{comp['run_load']:.0f}` vs Cross `{comp['cross_load']:.0f}` (`{comp['cross_load_pct']:.0f}%`)")
                st.caption(f"Cross activities: {comp['cross_types_str']}")
            else:
                st.markdown(
                    f"**本週負荷拆解**：跑步 `{comp['run_load']:.0f}` vs 交叉 `{comp['cross_load']:.0f}`（`{comp['cross_load_pct']:.0f}%`）"
                )
                st.caption(f"交叉訓練項目：{comp['cross_types_str']}")

        show_plan_cols = (
            {
                "date": "Date",
                "weekday": "Day",
                "session_type": "Type",
                "workout_title": "Workout",
                "target_km": "Dist (km)",
                "target_elev_m": "Elev (m)",
                "hr_zone": "Zone",
                "hr_bpm_range": "Target HR",
                "target_gap_pace": "Target GAP",
                "auto_reg_status": "Status",
                "rationale": "Rationale",
            }
            if lang == "en"
            else {
                "date": "日期",
                "weekday": "星期",
                "session_type": "類型",
                "workout_title": "建議課表",
                "target_km": "距離(km)",
                "target_elev_m": "爬升(m)",
                "hr_zone": "強度區間",
                "hr_bpm_range": "心率目標",
                "target_gap_pace": "參考 GAP",
                "auto_reg_status": "狀態/調節",
                "rationale": "設計與調整依據",
            }
        )
        st.dataframe(weekly_df[list(show_plan_cols.keys())].rename(columns=show_plan_cols), hide_index=True, width="stretch")

        act_c1, act_c2 = st.columns([2.2, 1.0])
        if act_c1.button(t("btn_save_coach", lang), type="primary", width="stretch"):
            with st.spinner(t("save_spinner", lang)):
                save_user_profile(PROJECT_ROOT, settings.athlete, live_goal, language=lang)
                updated_settings = load_settings(project_root=PROJECT_ROOT)
                build_coach_outputs(updated_settings)
                gas_msg = ""
                if updated_settings.gas_webhook_url and updated_settings.gas_sync_secret:
                    try:
                        sync_to_gas(updated_settings, export_csv=True, push=True)
                        gas_msg = " & pushed to Google Sheets!" if lang == "en" else "並已推送更新至 Google Sheets！"
                    except Exception as exc:
                        gas_msg = f" (saved locally, GAS push failed: {exc})" if lang == "en" else f"（本地已儲存，但 Google Sheets 推送失敗：{exc}）"
                st.cache_data.clear()
                st.session_state["coach_saved_msg"] = (
                    f"Saved {len(live_goal.all_races())} races & schedule to data/user_profile.json{gas_msg}"
                    if lang == "en"
                    else f"已儲存 {len(live_goal.all_races())} 場賽事與排程設定至 data/user_profile.json{gas_msg}"
                )
                st.rerun()
        act_c2.download_button(
            t("download_plan_csv", lang),
            data=weekly_df.to_csv(index=False).encode("utf-8-sig"),
            file_name="weekly_50k_plan.csv",
            mime="text/csv",
            width="stretch",
        )

        if b_pacing is not None and next_sec is not None:
            b_days = (next_sec.race_date - diag.as_of_date).days
            prio_lbl = "次目標 (B)" if next_sec.normalized_priority() == "B" else "測試賽 (C)"
            st.info(
                f"🏁 **近期{prio_lbl}：{b_pacing['race_name']} ({next_sec.race_date.isoformat()}，倒數 {b_days} 天)**｜"
                f"推薦配速：**{b_pacing['recommended_pace_str']}**（預估完賽 **{b_pacing['recommended_finish_time']}**，"
                f"三級區間 {b_pacing['finish_window']}）。"
            )
            with st.expander(f"⏱️ 查看「{b_pacing['race_name']}」A / B / C 配速階梯與分段策略", expanded=False):
                st.dataframe(
                    pd.DataFrame(b_pacing["tiers"])[["tier", "pace_str", "hr_range", "finish_time_str"]].rename(
                        columns={"tier": "策略目標", "pace_str": "目標配速", "hr_range": "心率區間", "finish_time_str": "預測完賽"}
                    ),
                    hide_index=True,
                    width="stretch",
                )
                st.dataframe(
                    pd.DataFrame(b_pacing["splits"]).rename(
                        columns={"segment": "賽道區段", "pace": "目標配速", "hr_cap": "心率上限", "cue": "執行重點"}
                    ),
                    hide_index=True,
                    width="stretch",
                )

        k1, k2, k3, k4 = st.columns(4)
        k1.metric(f"主目標「{primary_ev.race_name}」倒數", f"{diag.days_to_race} 天", phase_label, delta_color="off")
        k2.metric("主目標預估完賽", pacing["est_time_range"], f"等效平路 {pacing['equivalent_flat_km']} km", delta_color="off")
        k3.metric("建議平路巡航 GAP", pacing["target_flat_gap_pace"], f"前段上坡心率 ≤ {pacing['early_hr_cap_bpm']} bpm", delta_color="off")
        k4.metric("下週建議總量", f"{weekly_df['target_km'].sum():.1f} km", f"+{weekly_df['target_elev_m'].sum():.0f} m 爬升", delta_color="off")

        goal_caption = f"｜主目標設定：{primary_ev.goal_note}" if primary_ev.goal_note else ""
        st.caption(f"階段重心：{phase_focus}{goal_caption}｜賽道補給建議：{pacing['carb_target']}")

        if not roadmap_df.empty:
            fig_rm = make_subplots(specs=[[{"secondary_y": True}]])
            w_labels = [f"W{int(r['week_num'])} ({r['week_start'][5:]})" for _, r in roadmap_df.iterrows()]
            fig_rm.add_trace(
                go.Bar(
                    x=w_labels,
                    y=roadmap_df["target_km"].tolist(),
                    name="週目標跑量 (km)",
                    marker_color=["rgba(100,116,139,0.55)" if d else "rgba(6,182,212,0.70)" for d in roadmap_df["is_deload"]],
                ),
                secondary_y=False,
            )
            fig_rm.add_trace(
                go.Scatter(
                    x=w_labels,
                    y=roadmap_df["target_elev_m"].tolist(),
                    name="週目標爬升 (m)",
                    mode="lines+markers",
                    line={"color": AMBER, "width": 2.4},
                    marker={"size": 7},
                ),
                secondary_y=True,
            )
            apply_base_layout(fig_rm, title="週期化跑量與爬升階梯（灰色柱為減量吸收/減量週）", height=390)
            fig_rm.update_yaxes(title_text="週跑量 (km)", secondary_y=False)
            fig_rm.update_yaxes(title_text="週爬升 (m)", secondary_y=True)
            _render_chart_with_help(fig_rm, "roadmap", lang=lang)

            with st.expander(t("roadmap_table_expander", lang), expanded=False):
                rm_cols = {
                    "week_num": "週次",
                    "week_start": "週起始",
                    "phase_label": "訓練階段",
                    "target_km": "週跑量(km)",
                    "target_elev_m": "週爬升(m)",
                    "long_run_km": "長跑(km)",
                    "long_run_elev_m": "長跑爬升(m)",
                    "key_workout": "關鍵焦點",
                }
                st.dataframe(roadmap_df[list(rm_cols.keys())].rename(columns=rm_cols), hide_index=True, width="stretch")


if __name__ == "__main__":
    main()
