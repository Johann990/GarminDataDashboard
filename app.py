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
from src.viz.chart_guides import CHART_GUIDES  # noqa: E402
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


def _render_chart_with_help(fig: go.Figure, guide_key: str) -> None:
    """Render a chart header with a compact clickable `❓` pop-up reading guide above the plot."""
    guide = CHART_GUIDES[guide_key]
    c_title, c_help = st.columns([0.92, 0.08], vertical_alignment="center")
    c_title.markdown(f"**{guide['title']}**")
    with c_help:
        with st.popover("❓", help="點擊查看圖表圖層與指標判讀說明"):
            st.markdown(f"### {guide['title']}")
            st.markdown(guide["body"])
    st.plotly_chart(fig, width="stretch")


def _clean_goal_note(raw: object) -> str:
    if raw is None or pd.isna(raw):
        return ""
    text = str(raw).strip()
    return "" if text.lower() in {"none", "nan", "null"} else text


def _style_race_calendar_df(events: list[RaceEvent], ref_date: date, ascending: bool = True):
    """Build a date-sorted DataFrame with distinct row background colors for A/B/C priorities."""
    ordered = sorted(
        events,
        key=lambda r: (r.race_date, r.normalized_priority()),
        reverse=not ascending,
    )
    prio_badges = {"A": "🏆 A 主目標", "B": "🏁 B 次目標", "C": "🧪 C 測試賽"}
    rows = []
    for ev in ordered:
        delta = (ev.race_date - ref_date).days
        countdown = f"倒數 {delta} 天" if delta > 0 else ("今日開賽！" if delta == 0 else f"已結束 ({-delta} 天前)")
        rows.append(
            {
                "優先級": prio_badges.get(ev.normalized_priority(), "🏁 B 次目標"),
                "比賽日期": ev.race_date.isoformat(),
                "倒數": countdown,
                "賽事名稱": ev.race_name,
                "距離 (km)": round(float(ev.distance_km), 1),
                "總爬升 (m)": int(round(float(ev.elevation_gain_m))),
                "目標為何": _clean_goal_note(ev.goal_note),
            }
        )
    df = pd.DataFrame(rows)

    def _row_bg(row: pd.Series) -> list[str]:
        prio_str = str(row.get("優先級") or "")
        if prio_str.startswith("🏆"):
            style = "background-color: rgba(245, 158, 11, 0.24); color: #fef3c7; font-weight: 600"
        elif prio_str.startswith("🏁"):
            style = "background-color: rgba(6, 182, 212, 0.20); color: #cffafe"
        else:
            style = "background-color: rgba(139, 92, 246, 0.18); color: #ede9fe"
        return [style] * len(row)

    return df.style.apply(_row_bg, axis=1).format({"距離 (km)": "{:.1f}", "總爬升 (m)": "{:,d}"})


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
        st.header("🏃 運動量化控制面板")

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

        preset = st.radio(
            "顯示時間範圍",
            options=("90 天", "1 年", "全部紀錄", "自訂"),
            index=1,
            horizontal=True,
        )
        if preset == "90 天":
            default_start = max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=89)).date())
            default_end = max_avail
        elif preset == "1 年":
            default_start = max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=364)).date())
            default_end = max_avail
        elif preset == "全部紀錄":
            default_start = min_avail
            default_end = max_avail
        else:
            c1, c2 = st.columns(2)
            default_start = c1.date_input("起始日", value=max(min_avail, (pd.Timestamp(max_avail) - pd.Timedelta(days=179)).date()), min_value=min_avail, max_value=max_avail)
            default_end = c2.date_input("結束日", value=max_avail, min_value=min_avail, max_value=max_avail)

        if default_start > default_end:
            default_start = default_end

        start_ts = pd.Timestamp(default_start)
        end_ts = pd.Timestamp(default_end)

        # Activity type filter
        avail_types: list[str] = []
        if not acts_df.empty and "activity_type" in acts_df.columns:
            avail_types = sorted(acts_df["activity_type"].dropna().astype(str).unique().tolist())
        preferred_defaults = [t for t in ("running", "trail_running", "track_running", "hiking") if t in avail_types]
        selected_types = st.multiselect(
            "篩選運動類型（套用於目標 2 / 目標 3）",
            options=avail_types,
            default=preferred_defaults or avail_types,
        )

        st.divider()
        st.subheader("Jack Daniels %LTHR 區間")
        b1, b2, b3, b4, b5 = settings.athlete.hr_zone_thresholds_bpm()
        st.caption(
            f"LTHR `{settings.athlete.lthr_bpm:.0f}` | HRmax `{settings.athlete.max_hr_bpm:.0f}` | RHR `{settings.athlete.resting_hr_bpm:.0f}`"
        )
        st.dataframe(
            pd.DataFrame(
                {
                    "區間": ["Z0 恢復", "Z1 熱身", "Z2 輕鬆", "Z3 節奏", "Z4 閾值", "Z5 最大"],
                    "心率 (bpm)": [f"<{b1}", f"{b1}–{b2-1}", f"{b2}–{b3-1}", f"{b3}–{b4-1}", f"{b4}–{b5}", f">{b5}"],
                }
            ),
            hide_index=True,
            width="stretch",
        )

        st.divider()
        st.subheader("資料同步與更新")

        gas_configured = bool(settings.gas_webhook_url and settings.gas_sync_secret)
        if st.button("🔄 一鍵更新全部（同步＋算課表＋推手機）", width="stretch", type="primary"):
            with st.spinner("正在增量同步 Garmin、重算模型與課表，並更新手機摘要..."):
                try:
                    res = run_full_pipeline(
                        settings=settings,
                        push_gas=gas_configured,
                        non_interactive=True,
                        show_progress=False,
                    )
                    st.cache_data.clear()
                    gas_note = "＋已推送手機 Google Sheets" if gas_configured else "（未設定 GAS，僅更新本機）"
                    if res.rate_limited:
                        st.warning(f"同步中途遭遇 Garmin 頻率限制 (429)，已保留完成檔案並更新本地圖表{gas_note}。")
                    else:
                        st.success(f"全部更新完成{gas_note}！耗時 {res.elapsed_sec:.1f} 秒。")
                    st.rerun()
                except GarminConnectAuthenticationError:
                    st.error("Garmin 登入憑證已過期，請雙擊專案資料夾的 `relogin_garmin.bat` 重新輸入驗證碼。")
                except GarminConnectTooManyRequestsError:
                    st.warning("Garmin API 限流中 (427/429)，請稍候幾分鐘再試。")
                except Exception as exc:
                    st.error(f"同步失敗：{exc}")

        with st.expander("⚙️ 進階工具", expanded=False):
            if st.button("僅重算本地模型（離線）", width="stretch"):
                with st.spinner("正在離線解析並更新量化模型..."):
                    res = run_full_pipeline(
                        settings=settings,
                        skip_fetch=True,
                        non_interactive=True,
                        show_progress=False,
                    )
                    st.cache_data.clear()
                    st.success(f"本地重算完成（耗時 {res.elapsed_sec:.1f} 秒）。")
                    st.rerun()

            if st.button(
                "僅推送摘要至 Google Sheets",
                width="stretch",
                disabled=not gas_configured,
                help="需於 .env 設定 GAS_WEBHOOK_URL 與 GAS_SYNC_SECRET" if not gas_configured else "同步去識別化摘要至雲端試算表",
            ):
                with st.spinner("正在推送去識別化摘要至 Google Apps Script..."):
                    try:
                        gas_res = sync_to_gas(settings, export_csv=True, push=True)
                        st.success(f"已推送至 Google Sheets（每日 {gas_res.row_counts['Daily_Summary']} 列）。")
                    except Exception as exc:
                        st.error(f"推送失敗：{exc}")

        with st.expander("📖 忘記怎麼用？點這裡", expanded=False):
            st.markdown(
                """
1. **平時不用開程式**：若已執行過 `setup_auto_sync.bat`，每天早上 **07:30** 會自動同步並推送至手機 Google Sheets。
2. **想看詳細圖表**：雙擊桌面捷徑 **「Garmin 運動分析」**，需要手動補抓就按上方 **🔄 一鍵更新全部**。
3. **改賽事 / 調整課表**：到 **Tab 3（🎯 賽事管理與自適應課表）** 修改目標、B/C 賽或衝突調整，按 **💾 儲存賽事清單與課表設定** 即可永久套用。
4. **若出現登入過期**：雙擊專案內的 `relogin_garmin.bat`，依畫面輸入 Garmin 兩步驟驗證碼即可。
                """.strip()
            )

    # === Main Header & KPI Strip ===
    st.title("Garmin Connect 運動量化分析實驗室")
    st.caption("本機互動式 App（Track A）· 資料源：`data/processed/*.parquet`（全流程不含 GPS 經緯度曝光）")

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

    kpis = compute_kpi_cards(load_df, econ_df, trail_sum_df, settings.athlete)
    kpi_cols = st.columns(len(kpis))
    for col, kpi in zip(kpi_cols, kpis):
        col.metric(label=kpi["title"], value=kpi["value"], delta=kpi["sub"], delta_color="off")

    # === Always-Visible Top Today Action Card ===
    saved_weekly_df = _read_parquet_safe(settings.processed_dir / "coach_weekly_plan.parquet")
    today_card = build_today_action_card(load_df, saved_weekly_df, today_date=date.today())
    tc_left, tc_right = st.columns([1.05, 1.35])
    with tc_left:
        status_msg = f"**今日身體狀態｜{today_card['status_icon']} {today_card['status_label']}**\n\n{today_card['status_detail']}"
        if today_card["status_tone"] == "red":
            st.error(status_msg)
        elif today_card["status_tone"] == "amber":
            st.warning(status_msg)
        elif today_card["status_tone"] == "green":
            st.success(status_msg)
        else:
            st.info(status_msg)
    with tc_right:
        day_tag = "今日課表" if today_card["is_exact_today"] else f"最近安排 ({today_card['workout_date']})"
        st.info(
            f"**🏃 {day_tag}（{today_card['workout_date']} {today_card['workout_weekday']}）｜{today_card['workout_title']}**\n\n"
            f"強度 `{today_card['hr_zone']}`（`{today_card['hr_bpm_range']}`）｜參考 GAP `{today_card['target_gap_pace']}`"
        )

    # === 5 Core Tabs ===
    tab_load, tab_econ, tab_coach, tab_fit, tab_trail = st.tabs(
        [
            "📊 1. 訓練負荷與恢復",
            "🏃 2. 跑姿與有氧效率",
            "🎯 3. 賽事管理與自適應課表",
            "🔬 4. 單場 .fit 1Hz 深度診斷",
            "⛰️ 5. 越野與健行（爬升 / GAP）",
        ]
    )

    with tab_load:
        lookback_opt = None if preset == "全部紀錄" else max(7, (end_ts - start_ts).days)
        _render_chart_with_help(build_acwr_chart(load_view if not load_view.empty else load_df, lookback_days=lookback_opt), "acwr")
        _render_chart_with_help(build_recovery_chart(load_view if not load_view.empty else load_df, lookback_days=max(30, (end_ts - start_ts).days)), "recovery")

        if not load_view.empty:
            with st.expander("📋 近期每日負荷與恢復明細（最近 30 天）", expanded=False):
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
                    "下載當前篩選負荷資料 (CSV)",
                    data=load_view[cols].to_csv(index=False).encode("utf-8-sig"),
                    file_name="load_recovery_filtered.csv",
                    mime="text/csv",
                )

    with tab_econ:
        steady_only = st.toggle("僅統計穩定有氧跑（排除間歇與短距離熱身）", value=True)
        econ_display = econ_view.loc[econ_view["is_steady_aerobic"].fillna(False)] if (steady_only and not econ_view.empty) else econ_view

        _render_chart_with_help(build_ef_drift_chart(econ_display), "ef_drift")
        _render_chart_with_help(build_mechanics_chart(econ_display), "mechanics")
        _render_chart_with_help(build_hr_zone_mix_chart(econ_view), "hr_zones")

        if not econ_display.empty:
            with st.expander("📋 跑步場次經濟性明細表", expanded=False):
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
        min_elev = tf1.slider("篩選最低總爬升門檻 (m)", min_value=0, max_value=1000, value=100, step=50)
        trail_cat = tf2.radio(
            "活動分類篩選",
            options=("全部", "🏔️ 越野跑", "🥾 登山健行", "🛣️ 丘陵跑"),
            horizontal=True,
        )

        trail_filtered = trail_sum_view.copy()
        if not trail_filtered.empty and "elevation_gain_m" in trail_filtered.columns:
            trail_filtered = trail_filtered.loc[
                pd.to_numeric(trail_filtered["elevation_gain_m"], errors="coerce").fillna(0.0) >= float(min_elev)
            ].copy()
        if not trail_filtered.empty and trail_cat != "全部" and "activity_type" in trail_filtered.columns:
            if trail_cat == "🏔️ 越野跑":
                trail_filtered = trail_filtered.loc[trail_filtered["activity_type"] == "trail_running"].copy()
            elif trail_cat == "🥾 登山健行":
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
            hr_diff = f"上下坡心率差 {up_med - dn_med:+.0f} bpm" if pd.notna(up_med) and pd.notna(dn_med) else "尚無心率紀錄"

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
            tk1.metric("篩選區間累積爬升", f"+{tot_elev_m:,.0f} m", f"共 {len(trail_filtered)} 場｜約 {eq_races:.1f} 場主目標", delta_color="off")
            tk2.metric("每爬 +1,000m 耗時", f"跑坡 {run_1k}", f"🥾 登山健行 {hike_1k}", delta_color="off")
            tk3.metric("↑上坡 vs ↓下坡均心率", hr_pair, hr_diff, delta_color="off")
            tk4.metric("最硬路線爬升密度", f"{hard_dens:.0f} m/km", hard_name, delta_color="off")

        _render_chart_with_help(build_gap_comparison_chart(trail_filtered), "gap_comparison")
        _render_chart_with_help(build_grade_profile_chart(trail_bins_view), "grade_profile")
        _render_chart_with_help(build_trail_fatigue_chart(trail_filtered), "trail_fatigue")

        if not trail_filtered.empty:
            with st.expander("📋 越野與健行場次白話明細表（硬度 / 每+1000m / 上下坡心率 / 離心衝擊）", expanded=True):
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
        st.subheader("單場 `.fit` 1Hz 秒級深度診斷")
        fit_acts = acts_df.loc[acts_df["has_fit"].fillna(False)].copy() if not acts_df.empty else pd.DataFrame()
        if fit_acts.empty:
            st.info("尚無具備 `.fit` 的活動資料。")
        else:
            fit_acts["date"] = pd.to_datetime(fit_acts["date"], errors="coerce")
            fit_acts["year"] = fit_acts["date"].dt.year
            c_yr, c_tp, c_x, c_sm = st.columns([1, 1.4, 1.2, 1.4])
            years_avail = sorted(fit_acts["year"].dropna().astype(int).unique().tolist(), reverse=True)
            sel_year = c_yr.selectbox("年份", options=["全部"] + years_avail, index=0)
            types_fit = sorted(fit_acts["activity_type"].dropna().astype(str).unique().tolist())
            sel_type = c_tp.selectbox("活動類型", options=["全部"] + types_fit, index=0)
            x_mode = c_x.radio("X 軸基準", options=["距離 (km)", "時間 (min)"], horizontal=True)
            smooth_win = c_sm.slider("配速平滑視窗 (秒)", min_value=5, max_value=60, value=20, step=5)

            cand = fit_acts.copy()
            if sel_year != "全部":
                cand = cand.loc[cand["year"] == int(sel_year)]
            if sel_type != "全部":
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
                    "選擇活動（由新到舊）",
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

                m1.metric("距離 / 時間", f"{dist_val:.2f} km", f"{dur_min:.1f} min", delta_color="off")
                m2.metric("總爬升", f"+{float(act_row.get('elevation_gain_m') or 0):.0f} m")
                m3.metric("平均心率", hr_val)
                m4.metric("實際配速 / GAP", actual_p, f"GAP {gap_p}", delta_color="off")
                m5.metric("有氧效率 EF(GAP)", ef_s)
                m6.metric("心率漂移", drift_s)

                fig_ts = build_single_activity_timeseries_chart(
                    rec_df,
                    athlete=settings.athlete,
                    x_axis="distance" if x_mode == "距離 (km)" else "time",
                    smooth_window_sec=smooth_win,
                    title=f"1Hz 秒級深度診斷 — {labels_map.get(selected_id, selected_id)}",
                )
                _render_chart_with_help(fig_ts, "fit_1hz")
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
        st.subheader("🎯 賽事目標管理 × 近期重點診斷 × 衝突調整課表")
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
        hdr_l.markdown("#### 🏆 已安排賽事清單（依日期排序／主次賽事分色）")
        sort_order = hdr_r.radio(
            "賽事日期排序",
            options=("日期：由近到遠 ↑", "日期：由遠到近 ↓"),
            horizontal=True,
            label_visibility="collapsed",
        )
        race_summary_box = st.container()

        prio_label_map = {"A": "A 主目標", "B": "B 次目標", "C": "C 測試賽"}
        prio_code_map = {"A 主目標": "A", "B 次目標": "B", "C 測試賽": "C"}
        race_rows_init = [
            {
                "priority": prio_label_map.get(r.normalized_priority(), "B 次目標"),
                "race_name": r.race_name,
                "race_date": r.race_date,
                "distance_km": float(r.distance_km),
                "elevation_gain_m": float(r.elevation_gain_m),
                "goal_note": _clean_goal_note(r.goal_note),
            }
            for r in sorted(rg_default.all_races(), key=lambda ev: (ev.race_date, ev.normalized_priority()))
        ]
        with st.expander("✏️ 新增 / 修改 / 刪除賽事（編輯後請按下方 💾 儲存）", expanded=False):
            st.caption(
                "直接點擊儲存格修改，點表格最下方 **＋** 新增賽事，勾選左側即可刪除。"
                "**A 主目標**決定週期主線與爬升高峰；**B 次目標**自動排減量與配速；**C 測試賽**採以賽代練。"
            )
            edited_races_df = st.data_editor(
                pd.DataFrame(race_rows_init),
                key="race_calendar_editor",
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                column_config={
                    "priority": st.column_config.SelectboxColumn(
                        "優先級",
                        options=["A 主目標", "B 次目標", "C 測試賽"],
                        required=True,
                    ),
                    "race_name": st.column_config.TextColumn("賽事名稱", required=True),
                    "race_date": st.column_config.DateColumn("比賽日期", format="YYYY-MM-DD", required=True),
                    "distance_km": st.column_config.NumberColumn(
                        "距離 (km)", min_value=1.0, max_value=250.0, step=0.5, format="%.1f"
                    ),
                    "elevation_gain_m": st.column_config.NumberColumn(
                        "總爬升 (m)", min_value=0.0, max_value=15000.0, step=50.0, format="%.0f"
                    ),
                    "goal_note": st.column_config.TextColumn(
                        "目標為何（例：安全完賽 / 破 1:45 / 測試補給）",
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
            prio_lbl = str(row.get("priority") or "B 次目標")
            prio_code = prio_code_map.get(prio_lbl, prio_lbl[:1].upper() if prio_lbl else "B")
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
                    ascending=sort_order.startswith("日期：由近到遠"),
                ),
                hide_index=True,
                width="stretch",
            )
            st.caption("🟡 **暖金底**：A 主目標（週期核心）｜🔵 **青藍底**：B 次目標（賽前減量＋配速階梯）｜🟣 **紫羅蘭底**：C 測試賽（以賽代練）")

        weekday_names = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
        upcoming_dates = [ref_date_anchor + timedelta(days=i + 1) for i in range(7)]
        date_opt_labels = [f"{d.isoformat()} ({weekday_names[d.weekday()]})" for d in upcoming_dates]
        label_to_iso = dict(zip(date_opt_labels, [d.isoformat() for d in upcoming_dates]))
        iso_to_label = {v: k for k, v in label_to_iso.items()}

        if "coach_date_swaps" not in st.session_state:
            st.session_state["coach_date_swaps"] = list(sched_default.date_swaps)

        st.markdown("#### 📅 未來 7 日課表與時間衝突調整")
        busy_defaults = [iso_to_label[d] for d in sched_default.busy_dates if d in iso_to_label]
        busy_labels = st.multiselect(
            "🗓️ 本週臨時有事／無法練跑的日子（系統將保留當日空檔並自動把跑課挪至本週其他空檔日）",
            options=date_opt_labels,
            default=busy_defaults,
        )
        busy_isos = tuple(sorted(label_to_iso[lbl] for lbl in busy_labels if lbl in label_to_iso))

        with st.expander("⚙️ 調整固定每週作息，或手動對調兩天課表", expanded=False):
            sc1, sc2, sc3, sc4 = st.columns([0.9, 1.0, 1.2, 1.2])
            run_days_in = sc1.slider(
                "每週跑步天數",
                min_value=3,
                max_value=6,
                value=int(sched_default.run_days_per_week),
            )
            long_wd_name = sc2.selectbox(
                "長距離跑偏好日",
                options=weekday_names,
                index=int(sched_default.long_run_weekday) % 7,
            )
            cross_wd_names = sc3.multiselect(
                "交叉訓練日（球類／肌力／單車）",
                options=weekday_names,
                default=[weekday_names[d % 7] for d in sched_default.cross_train_weekdays],
            )
            unavail_wd_names = sc4.multiselect(
                "每週固定沒空／休跑日",
                options=weekday_names,
                default=[weekday_names[d % 7] for d in sched_default.unavailable_weekdays],
            )

            st.divider()
            sw1, sw2, sw3, sw4 = st.columns([1.3, 1.3, 0.9, 0.9])
            swap_a_lbl = sw1.selectbox("對調日期 A", options=date_opt_labels, index=0)
            swap_b_lbl = sw2.selectbox("對調日期 B", options=date_opt_labels, index=min(1, len(date_opt_labels) - 1))
            if sw3.button("🔀 加入對調", width="stretch"):
                a_iso, b_iso = label_to_iso[swap_a_lbl], label_to_iso[swap_b_lbl]
                if a_iso != b_iso:
                    st.session_state["coach_date_swaps"].append((a_iso, b_iso))
            if sw4.button("♻️ 清除對調", width="stretch"):
                st.session_state["coach_date_swaps"] = []
            if st.session_state["coach_date_swaps"]:
                swap_text = "、".join(f"{a} ↔ {b}" for a, b in st.session_state["coach_date_swaps"])
                st.caption(f"目前已套用對調：{swap_text}")

        live_schedule = SchedulePreferences(
            run_days_per_week=int(run_days_in),
            long_run_weekday=weekday_names.index(long_wd_name),
            cross_train_weekdays=tuple(sorted(weekday_names.index(n) for n in cross_wd_names)),
            unavailable_weekdays=tuple(sorted(weekday_names.index(n) for n in unavail_wd_names)),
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

            st.markdown("#### ⚡ 近期訓練重點診斷與提醒")
            bullet_lines = [
                f"- {item['icon']} **{item['tag']}**：{item['summary']} 👉 *{item['action']}*"
                for item in reminders
            ]
            st.info("\n".join(bullet_lines))
            with st.expander("🔎 查看完整長期數據依據（多年度詳細趨勢報告）", expanded=False):
                for ins in diag.insights:
                    msg = f"**[{ins.category}] {ins.title}**\n\n{ins.detail}\n\n👉 **行動建議**：{ins.action}"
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
        st.caption(f"📊 本週實際執行進度（{comp['week_label']}）｜跑步次數 {comp['actual_run_count']} / {comp['target_run_days']} 次")
        cp1, cp2, cp3 = st.columns(3)
        with cp1:
            st.markdown(f"**跑量達成：{comp['actual_run_km']:.1f} / {comp['target_km']:.1f} km**（`{comp['km_pct']:.0f}%`）")
            st.progress(min(1.0, max(0.0, comp["km_pct"] / 100.0)))
        with cp2:
            st.markdown(f"**爬升達成：+{comp['actual_elev_m']:.0f} / +{comp['target_elev_m']:.0f} m**（`{comp['elev_pct']:.0f}%`）")
            st.progress(min(1.0, max(0.0, comp["elev_pct"] / 100.0)))
        with cp3:
            st.markdown(
                f"**本週負荷拆解**：跑步 `{comp['run_load']:.0f}` vs 交叉 `{comp['cross_load']:.0f}`（`{comp['cross_load_pct']:.0f}%`）"
            )
            st.caption(f"交叉訓練項目：{comp['cross_types_str']}")

        show_plan_cols = {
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
        st.dataframe(weekly_df[list(show_plan_cols.keys())].rename(columns=show_plan_cols), hide_index=True, width="stretch")

        act_c1, act_c2 = st.columns([2.2, 1.0])
        if act_c1.button("💾 儲存賽事清單與課表設定（套用至自動排程與手機 GAS）", type="primary", width="stretch"):
            with st.spinner("正在寫入設定並重新計算備賽課表..."):
                save_user_profile(PROJECT_ROOT, settings.athlete, live_goal)
                updated_settings = load_settings(project_root=PROJECT_ROOT)
                build_coach_outputs(updated_settings)
                gas_msg = ""
                if updated_settings.gas_webhook_url and updated_settings.gas_sync_secret:
                    try:
                        sync_to_gas(updated_settings, export_csv=True, push=True)
                        gas_msg = "並已推送更新至 Google Sheets！"
                    except Exception as exc:
                        gas_msg = f"（本地已儲存，但 Google Sheets 推送失敗：{exc}）"
                st.cache_data.clear()
                st.session_state["coach_saved_msg"] = f"已儲存 {len(live_goal.all_races())} 場賽事與排程設定至 data/user_profile.json{gas_msg}"
                st.rerun()
        act_c2.download_button(
            "下載未來 7 日課表 (CSV)",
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
            _render_chart_with_help(fig_rm, "roadmap")

            with st.expander("📋 完整週期化備賽總表（至比賽週）", expanded=False):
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
