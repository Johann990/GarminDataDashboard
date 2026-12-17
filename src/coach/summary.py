"""Runner-first daily action card, weekly compliance tracker, and post-race auto-review."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from src.config import AthleteConfig, RaceGoalConfig
from src.i18n import normalize_lang
from src.viz.theme import format_pace_str

RUNNING_TYPES = {"running", "track_running", "trail_running"}

_ACWR_ZONE_ZH: dict[str, str] = {
    "undertrained": "負荷偏低（減量／打底）",
    "optimal": "安全成長甜蜜點",
    "caution": "警戒區（負荷增速偏快）",
    "high_risk": "高負荷風險區",
}

_ACWR_ZONE_EN: dict[str, str] = {
    "undertrained": "Low Load (Taper / Base)",
    "optimal": "Optimal Sweet Spot",
    "caution": "Caution (Rapid Ramp)",
    "high_risk": "High Overload Risk",
}

_HRV_STATUS_ZH: dict[str, str] = {
    "BALANCED": "平衡良好",
    "UNBALANCED": "偏低失衡",
    "LOW": "明顯偏低",
    "POOR": "疲勞警戒",
    "NO_BASELINE": "建立基線中",
}

_HRV_STATUS_EN: dict[str, str] = {
    "BALANCED": "Balanced",
    "UNBALANCED": "Unbalanced",
    "LOW": "Low",
    "POOR": "Poor",
    "NO_BASELINE": "Building Baseline",
}

_SPORT_LABEL_ZH: dict[str, str] = {
    "badminton": "羽球",
    "hiking": "健行",
    "walking": "健走",
    "strength_training": "肌力",
    "cycling": "單車",
    "indoor_cycling": "室內單車",
    "swimming": "游泳",
    "yoga": "瑜珈",
}


def translate_acwr_zone(zone: str | None, lang: str = "zh") -> str:
    """Translate internal ACWR zone code into `'zh'` or `'en'`."""
    key = str(zone or "").strip().lower()
    if normalize_lang(lang) == "en":
        return _ACWR_ZONE_EN.get(key, "Building" if not key or key == "n/a" else key.title())
    return _ACWR_ZONE_ZH.get(key, "建立中" if not key or key == "n/a" else key)


def translate_acwr_zone_zh(zone: str | None) -> str:
    """Translate internal ACWR zone code into plain Traditional Chinese."""
    return translate_acwr_zone(zone, lang="zh")


def translate_hrv_status(status: str | None, lang: str = "zh") -> str:
    """Translate Garmin HRV status code into `'zh'` or `'en'`."""
    key = str(status or "").strip().upper()
    if normalize_lang(lang) == "en":
        return _HRV_STATUS_EN.get(key, "N/A" if not key else key)
    return _HRV_STATUS_ZH.get(key, "N/A" if not key else key)


def translate_hrv_status_zh(status: str | None) -> str:
    """Translate Garmin HRV status code into plain Traditional Chinese."""
    return translate_hrv_status(status, lang="zh")


def translate_recovery_flag(flag: str | None, lang: str = "zh") -> tuple[str, str, str]:
    """Return `(icon, label, tone)` for recovery flag `'green' | 'yellow' | 'red'`."""
    key = str(flag or "").strip().lower()
    is_en = normalize_lang(lang) == "en"
    if key == "red":
        return ("🔴", "Red Caution (Deload / Rest)" if is_en else "紅燈保護（建議減量／休養）", "red")
    if key == "yellow":
        return ("🟡", "Yellow Caution (Stay Z1–Z2)" if is_en else "黃燈偏勞（守住 Z1–Z2 打底）", "amber")
    if key == "green":
        return ("🟢", "Green Ready (On Plan)" if is_en else "綠燈良好（可依課表推進）", "green")
    return ("⚪", "Building Baseline" if is_en else "指標建立中", "neutral")


def translate_recovery_flag_zh(flag: str | None) -> tuple[str, str, str]:
    """Backward-compatible wrapper returning Traditional Chinese recovery status."""
    return translate_recovery_flag(flag, lang="zh")


def format_duration_hm(seconds: Any) -> str:
    """Format duration cleanly as `Xh Ym` or `Xm` (never `H:MM:SS`)."""
    if seconds is None or pd.isna(seconds):
        return "—"
    try:
        total_min = round(float(seconds) / 60.0)
    except (TypeError, ValueError):
        return "—"
    if total_min <= 0:
        return "—"
    hours, mins = divmod(total_min, 60)
    return f"{hours}h {mins:02d}m" if hours > 0 else f"{mins}m"


def build_today_action_card(
    load_df: pd.DataFrame,
    weekly_df: pd.DataFrame,
    today_date: date | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Build today's body readiness + workout action banner."""
    norm_lang = normalize_lang(lang)
    is_en = norm_lang == "en"
    ref_today = today_date or date.today()
    today_iso = ref_today.isoformat()

    icon, status_label, tone = translate_recovery_flag(None, lang=norm_lang)
    detail_parts: list[str] = []
    if not load_df.empty and "date" in load_df.columns:
        ld = load_df.copy()
        ld["date"] = pd.to_datetime(ld["date"], errors="coerce")
        ld = ld.dropna(subset=["date"]).sort_values("date")
        if not ld.empty:
            last = ld.iloc[-1]
            icon, status_label, tone = translate_recovery_flag(last.get("recovery_flag"), lang=norm_lang)
            acwr = last.get("ewma_acwr")
            hrv = last.get("hrv_last_night_avg")
            hrv_lbl = translate_hrv_status(last.get("hrv_status"), lang=norm_lang)
            rhr = last.get("resting_hr")
            rhr_delta = last.get("rhr_delta_bpm")
            if pd.notna(acwr):
                detail_parts.append(f"ACWR {float(acwr):.2f}")
            if pd.notna(hrv):
                detail_parts.append(f"HRV {float(hrv):.0f} ms ({hrv_lbl})" if is_en else f"HRV {float(hrv):.0f} ms（{hrv_lbl}）")
            if pd.notna(rhr):
                delta_txt = f" ({float(rhr_delta):+.1f})" if pd.notna(rhr_delta) else ""
                detail_parts.append(f"RHR {float(rhr):.0f} bpm{delta_txt}" if is_en else f"靜息 {float(rhr):.0f} bpm{delta_txt}")

    status_detail = (" | " if is_en else "｜").join(detail_parts) if detail_parts else (
        "No daily readiness synced yet" if is_en else "尚未同步今日恢復指標"
    )

    chosen_row: pd.Series | None = None
    is_exact = False
    if not weekly_df.empty and "date" in weekly_df.columns:
        wf = weekly_df.copy()
        wf["date_str"] = wf["date"].astype(str).str.slice(0, 10)
        exact = wf.loc[wf["date_str"] == today_iso]
        if not exact.empty:
            chosen_row = exact.iloc[0]
            is_exact = True
        else:
            upcoming = wf.loc[wf["date_str"] >= today_iso].sort_values("date_str")
            chosen_row = upcoming.iloc[0] if not upcoming.empty else wf.iloc[0]

    if chosen_row is None:
        return {
            "today_iso": today_iso,
            "status_icon": icon,
            "status_label": status_label,
            "status_tone": tone,
            "status_detail": status_detail,
            "workout_date": today_iso,
            "workout_weekday": "",
            "session_type": "尚無課表",
            "workout_title": "請先執行更新管線產生本週課表",
            "hr_zone": "—",
            "hr_bpm_range": "—",
            "target_gap_pace": "—",
            "auto_reg_status": "—",
            "rationale": "",
            "is_exact_today": False,
        }

    return {
        "today_iso": today_iso,
        "status_icon": icon,
        "status_label": status_label,
        "status_tone": tone,
        "status_detail": status_detail,
        "workout_date": str(chosen_row.get("date") or today_iso)[:10],
        "workout_weekday": str(chosen_row.get("weekday") or ""),
        "session_type": str(chosen_row.get("session_type") or ""),
        "workout_title": str(chosen_row.get("workout_title") or ""),
        "hr_zone": str(chosen_row.get("hr_zone") or "—"),
        "hr_bpm_range": str(chosen_row.get("hr_bpm_range") or "—"),
        "target_gap_pace": str(chosen_row.get("target_gap_pace") or "—"),
        "auto_reg_status": str(chosen_row.get("auto_reg_status") or "—"),
        "rationale": str(chosen_row.get("rationale") or ""),
        "is_exact_today": is_exact,
    }


def build_weekly_compliance(
    activities_df: pd.DataFrame,
    weekly_df: pd.DataFrame,
    race_goal: RaceGoalConfig,
    today_date: date | None = None,
) -> dict[str, Any]:
    """Compare actual current calendar-week (Mon-Sun) running & cross-training vs planned targets."""
    ref_today = today_date or date.today()
    mon = ref_today - timedelta(days=ref_today.weekday())
    sun = mon + timedelta(days=6)
    week_label = f"{mon.strftime('%m/%d')} – {sun.strftime('%m/%d')}"

    actual_run_km = 0.0
    actual_elev_m = 0.0
    actual_run_count = 0
    run_load = 0.0
    cross_load = 0.0
    cross_types: list[str] = []

    if not activities_df.empty and "date" in activities_df.columns:
        acts = activities_df.copy()
        acts["dt"] = pd.to_datetime(acts["date"], errors="coerce").dt.date
        wk = acts.loc[(acts["dt"] >= mon) & (acts["dt"] <= sun)].copy()
        if not wk.empty:
            act_types = wk.get("activity_type", pd.Series("", index=wk.index)).astype(str).str.lower()
            is_run = act_types.isin(RUNNING_TYPES)
            run_rows = wk.loc[is_run]
            cross_rows = wk.loc[~is_run]

            actual_run_count = int(len(run_rows))
            actual_run_km = float(pd.to_numeric(run_rows.get("distance_m"), errors="coerce").fillna(0.0).sum() / 1000.0)
            run_elev = float(pd.to_numeric(run_rows.get("elevation_gain_m"), errors="coerce").fillna(0.0).sum())
            hike_mask = cross_rows.get("activity_type", pd.Series("", index=cross_rows.index)).astype(str).str.lower() == "hiking"
            hike_elev = float(pd.to_numeric(cross_rows.loc[hike_mask].get("elevation_gain_m"), errors="coerce").fillna(0.0).sum())
            actual_elev_m = run_elev + hike_elev

            run_load = float(pd.to_numeric(run_rows.get("activity_training_load"), errors="coerce").fillna(0.0).sum())
            cross_load = float(pd.to_numeric(cross_rows.get("activity_training_load"), errors="coerce").fillna(0.0).sum())

            seen_labels: list[str] = []
            for raw_tp in cross_rows.get("activity_type", pd.Series(dtype=str)).dropna().astype(str):
                lbl = _SPORT_LABEL_ZH.get(raw_tp.lower(), raw_tp)
                if lbl not in seen_labels:
                    seen_labels.append(lbl)
            cross_types = seen_labels

    target_km = 0.0
    target_elev_m = 0.0
    target_run_days = int(race_goal.schedule.run_days_per_week or race_goal.run_days_per_week)
    if not weekly_df.empty:
        km_col = pd.to_numeric(weekly_df.get("target_km"), errors="coerce").fillna(0.0)
        elev_col = pd.to_numeric(weekly_df.get("target_elev_m"), errors="coerce").fillna(0.0)
        target_km = float(km_col.sum())
        target_elev_m = float(elev_col.sum())
        planned_runs = int((km_col > 0.0).sum())
        if planned_runs > 0:
            target_run_days = planned_runs

    km_pct = round(actual_run_km / target_km * 100.0, 1) if target_km > 0.0 else 0.0
    elev_pct = round(actual_elev_m / target_elev_m * 100.0, 1) if target_elev_m > 0.0 else (100.0 if actual_elev_m > 0.0 else 0.0)
    tot_load = run_load + cross_load
    cross_load_pct = round(cross_load / tot_load * 100.0, 1) if tot_load > 0.0 else 0.0

    return {
        "week_label": week_label,
        "actual_run_km": round(actual_run_km, 1),
        "target_km": round(target_km, 1),
        "km_pct": km_pct,
        "actual_elev_m": round(actual_elev_m, 0),
        "target_elev_m": round(target_elev_m, 0),
        "elev_pct": elev_pct,
        "actual_run_count": actual_run_count,
        "target_run_days": target_run_days,
        "run_load": round(run_load, 0),
        "cross_load": round(cross_load, 0),
        "cross_load_pct": cross_load_pct,
        "cross_types_str": "、".join(cross_types) if cross_types else "無",
    }


def build_post_race_review(
    activities_df: pd.DataFrame,
    econ_df: pd.DataFrame,
    trail_df: pd.DataFrame,
    race_goal: RaceGoalConfig,
    athlete: AthleteConfig,
    as_of_date: date | None = None,
    lookback_days: int = 14,
) -> dict[str, Any] | None:
    """Return an automatic race debrief ONLY if a scheduled race completed within `lookback_days`."""
    if activities_df.empty or "date" not in activities_df.columns:
        return None

    ref_today = as_of_date or date.today()
    recent_races = sorted(
        [
            ev
            for ev in race_goal.all_races()
            if 0 <= (ref_today - ev.race_date).days <= lookback_days
        ],
        key=lambda r: r.race_date,
        reverse=True,
    )
    if not recent_races:
        return None

    acts = activities_df.copy()
    acts["dt"] = pd.to_datetime(acts["date"], errors="coerce").dt.date
    acts["dist_km"] = pd.to_numeric(acts.get("distance_m"), errors="coerce").fillna(0.0) / 1000.0

    for ev in recent_races:
        win_lo = ev.race_date - timedelta(days=1)
        win_hi = ev.race_date + timedelta(days=1)
        cand = acts.loc[
            (acts["dt"] >= win_lo)
            & (acts["dt"] <= win_hi)
            & (acts["dist_km"] >= float(ev.distance_km) * 0.60)
        ].sort_values("dist_km", ascending=False)
        if cand.empty:
            continue

        row = cand.iloc[0]
        aid = str(row.get("activity_id") or "")
        actual_km = round(float(row["dist_km"]), 2)
        dur_sec = row.get("moving_duration_sec") or row.get("duration_sec")
        dur_str = format_duration_hm(dur_sec)
        spd = row.get("avg_speed_mps")
        actual_pace = format_pace_str(1000.0 / float(spd)) if pd.notna(spd) and float(spd) > 0.3 else "—"
        avg_hr = float(row["avg_hr"]) if pd.notna(row.get("avg_hr")) else None
        elev_m = float(row.get("elevation_gain_m") or 0.0)

        gap_pace = "—"
        drift_pct: float | None = None
        ef_gap: float | None = None
        if not econ_df.empty and "activity_id" in econ_df.columns:
            em = econ_df.loc[econ_df["activity_id"].astype(str) == aid]
            if not em.empty:
                er = em.iloc[0]
                gap_pace = format_pace_str(er.get("avg_gap_pace_sec_per_km"))
                if pd.notna(er.get("cardiac_drift_pct")):
                    drift_pct = round(float(er["cardiac_drift_pct"]), 1)
                if pd.notna(er.get("ef_gap")):
                    ef_gap = round(float(er["ef_gap"]), 2)

        # Coaching debrief verdict
        lthr = float(athlete.lthr_bpm)
        if drift_pct is not None and drift_pct > 7.5:
            verdict = f"後半程心率漂移 {drift_pct:.1f}% 偏高，賽後務必執行 3–4 天完全修復，之後長跑前段更要注意補水與控速。"
        elif avg_hr is not None and avg_hr >= lthr * 0.96:
            verdict = f"全程高強度壓線完賽（均心率 {avg_hr:.0f} bpm），肌肉與肝糖消耗大，先讓 HRV 回到平衡帶再接回主目標訓練。"
        else:
            verdict = "配速與心率控管穩健，已成功完成一次高品質以賽代練，吸收 2–3 天後即可無縫銜接下階段課表。"

        return {
            "race_name": ev.race_name,
            "priority": ev.normalized_priority(),
            "race_date": str(row["dt"]),
            "actual_km": actual_km,
            "elev_m": round(elev_m, 0),
            "duration_str": dur_str,
            "actual_pace_str": actual_pace,
            "gap_pace_str": gap_pace,
            "avg_hr_bpm": round(avg_hr) if avg_hr is not None else None,
            "ef_gap": ef_gap,
            "cardiac_drift_pct": drift_pct,
            "verdict": verdict,
        }

    return None
