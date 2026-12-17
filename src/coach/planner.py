"""Adaptive 50K trail periodization roadmap, race pacing estimator, and 7-day auto-regulated planner."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from src.coach.diagnostics import CoachDiagnosticsReport, generate_coach_diagnostics
from src.config import AthleteConfig, RaceEvent, RaceGoalConfig, SchedulePreferences, Settings
from src.fetch.rate_limit import write_json_atomic
from src.parsers.cleaning import write_parquet_atomic
from src.viz.theme import format_pace_str


@dataclass
class CoachBuildResult:
    """Summary of generated Phase 6 diagnostics, roadmap, and weekly plan outputs."""

    as_of_date: date
    days_to_race: int
    phase_label: str
    insights_count: int
    roadmap_weeks: int
    weekly_target_km: float
    weekly_target_elev_m: float
    insights_path: Path
    roadmap_path: Path
    weekly_plan_path: Path
    pacing_path: Path


def determine_training_phase(days_to_race: int) -> tuple[str, str, str]:
    """Return `(phase_key, phase_label, phase_focus)` based on days remaining to race day."""
    if days_to_race < 0:
        return ("post_race", "賽後恢復與重建期", "優先讓肌肉離心損傷與 HRV 完全恢復，前兩週只做 Z1 輕鬆跑與散步。")
    if days_to_race <= 14:
        return ("taper", "賽前減量調整期 (Taper)", "保留少量短間歇維持神經彈性，大幅削減跑量與爬升讓糖原與 HRV 滿血。")
    if days_to_race <= 35:
        return ("race_peak", "賽事專項巔峰期（背靠背模擬）", "執行週末背靠背長距離、賽道補給測試（60–80 g 碳水/hr）與下坡抗離心訓練。")
    if days_to_race <= 63:
        return ("vert_build", "有氧爬升建構期", "穩定推升週跑量與週爬升，加入上坡節奏跑與坡度步態切換（快走 vs 跑動）。")
    return ("base_rebuild", "基礎重建與恢復期", "修復 HRV 基線與週跑量規律性，嚴格鎖定 Z1–Z2 壓低心率漂移，逐步疊加肌力與緩坡。")


def estimate_race_pacing(
    race_goal: RaceGoalConfig,
    anchors: dict[str, Any],
    athlete: AthleteConfig,
) -> dict[str, Any]:
    """Estimate target GAP pace, finish-time window, uphill HR cap, and fueling targets."""
    primary = race_goal.primary_race()
    base_z2_pace = float(anchors.get("z2_gap_pace_sec") or 335.0)
    vam = float(anchors.get("hilly_vam_mph") or 600.0)
    b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()[1:]

    eq_flat_km = primary.distance_km + (primary.elevation_gain_m / 1000.0) * 8.0
    # Ultra durability slowdown relative to 1-hour Z2 flat pace
    durability_fast = 1.12 if primary.distance_km >= 42.0 else 1.05
    durability_cons = 1.24 if primary.distance_km >= 42.0 else 1.14

    est_fast_hr = (eq_flat_km * base_z2_pace * durability_fast) / 3600.0
    est_cons_hr = (eq_flat_km * base_z2_pace * durability_cons) / 3600.0

    def _fmt_hours(hrs: float) -> str:
        total_min = round(hrs * 60.0)
        h, m = divmod(total_min, 60)
        return f"{h}h {m:02d}m"

    return {
        "race_name": primary.race_name,
        "race_date": primary.race_date.isoformat(),
        "race_distance_km": float(primary.distance_km),
        "race_elevation_gain_m": float(primary.elevation_gain_m),
        "equivalent_flat_km": round(eq_flat_km, 1),
        "base_z2_gap_pace": format_pace_str(base_z2_pace),
        "target_flat_gap_pace": format_pace_str(base_z2_pace * durability_fast),
        "target_vam_mph": round(vam),
        "early_hr_cap_bpm": int(b3 - 1),       # top of Z2 (~96% LTHR) for first half
        "late_hr_cap_bpm": int(b5),            # top of Z4 (~102% LTHR) for climbs/final third
        "est_time_fast_hr": round(est_fast_hr, 2),
        "est_time_conservative_hr": round(est_cons_hr, 2),
        "est_time_range": f"{_fmt_hours(est_fast_hr)} – {_fmt_hours(est_cons_hr)}",
        "carb_target": "60–80 g 碳水 / 小時 + 500–700 mg 鈉 / 小時",
        "z2_hr_range": f"{b2}–{b3 - 1} bpm",
        "z4_hr_range": f"{b4}–{b5} bpm",
    }


def _fmt_hms(total_seconds: float) -> str:
    secs = max(0, round(float(total_seconds)))
    hh, rem = divmod(secs, 3600)
    mm, ss = divmod(rem, 60)
    return f"{hh}:{mm:02d}:{ss:02d}"


def _fmt_km(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return f"{int(round(value))}"
    return f"{value:.1f}"


def estimate_b_race_pacing(
    race_name: str,
    distance_km: float,
    econ_df: pd.DataFrame,
    athlete: AthleteConfig,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Estimate A/B/C race pacing tiers & distance-proportional splits using recent EF(GAP)."""
    ef_med = 1.235
    ef_p75 = 1.279
    sample_n = 0

    if not econ_df.empty and "ef_gap" in econ_df.columns and "date" in econ_df.columns:
        ed = econ_df.copy()
        ed["date"] = pd.to_datetime(ed["date"], errors="coerce")
        ed = ed.dropna(subset=["date", "ef_gap"])
        ref_ts = pd.Timestamp(as_of_date) if as_of_date is not None else ed["date"].max()
        sub = ed.loc[(ed["date"] >= (ref_ts - pd.Timedelta(days=65))) & (ed["date"] <= ref_ts)]
        if "distance_m" in sub.columns:
            sub_long = sub.loc[pd.to_numeric(sub["distance_m"], errors="coerce").fillna(0.0) >= 5000.0]
            if len(sub_long) >= 5:
                sub = sub_long
        if len(sub) < 5:
            sub = ed.tail(15)
        if not sub.empty:
            ef_vals = pd.to_numeric(sub["ef_gap"], errors="coerce").dropna()
            if not ef_vals.empty:
                sample_n = int(len(ef_vals))
                ef_med = float(ef_vals.median())
                ef_p75 = float(ef_vals.quantile(0.75))

    lthr = float(athlete.lthr_bpm)
    dist = max(1.0, float(distance_km))
    if dist <= 12.0:
        pct_a, pct_b, pct_c = 1.01, 0.99, 0.965
    elif dist >= 35.0:
        pct_a, pct_b, pct_c = 0.95, 0.925, 0.89
    else:
        pct_a, pct_b, pct_c = 1.00, 0.98, 0.955

    tier_specs = [
        ("A 目標（全力破關／拚極限）", round(lthr * pct_a), f"{round(lthr * (pct_a - 0.01))}–{round(lthr * (pct_a + 0.01))} bpm", ef_p75),
        ("B 目標（推薦主策略·穩進前段）", round(lthr * pct_b), f"{round(lthr * (pct_b - 0.01))}–{round(lthr * (pct_b + 0.01))} bpm", (ef_med + ef_p75) / 2.0),
        ("C 目標（以賽代訓·護腿銜接50K）", round(lthr * pct_c), f"{round(lthr * (pct_c - 0.01))}–{round(lthr * (pct_c + 0.01))} bpm", ef_med),
    ]

    tiers: list[dict[str, Any]] = []
    for label, hr_target, hr_range, ef_val in tier_specs:
        speed_mpm = max(120.0, ef_val * hr_target)
        pace_sec = 1000.0 / (speed_mpm / 60.0)
        finish_sec = pace_sec * dist
        tiers.append(
            {
                "tier": label,
                "target_hr_bpm": int(hr_target),
                "hr_range": hr_range,
                "ef_used": round(ef_val, 3),
                "pace_sec_per_km": round(pace_sec, 1),
                "pace_str": format_pace_str(pace_sec),
                "finish_time_str": _fmt_hms(finish_sec),
            }
        )

    b_pace_sec = float(tiers[1]["pace_sec_per_km"])
    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    s1 = round(max(1.0, min(dist * 0.35, dist * 0.25)), 1)
    s2 = round(min(dist - 0.5, max(s1 + 1.0, dist * 0.72)), 1) if dist >= 3.0 else round(dist * 0.6, 1)
    splits = [
        {
            "segment": f"0–{_fmt_km(s1)} km（起跑壓住節奏）",
            "pace": format_pace_str(b_pace_sec + 8.0),
            "hr_cap": f"{b2 + 8}–{b3 - 1} bpm (Z2 高端)",
            "cue": "前段切忌跟隨人群衝刺，暖機兼顧肝糖與呼吸節奏。",
        },
        {
            "segment": f"{_fmt_km(s1)}–{_fmt_km(s2)} km（平穩巡航＋控心率）",
            "pace": format_pace_str(b_pace_sec),
            "hr_cap": f"{b3}–{b4} bpm (Z3–Z4 低端)",
            "cue": "過橋/上坡看心率不硬追配速，下坡順勢放鬆步幅。",
        },
        {
            "segment": f"{_fmt_km(s2)}–{_fmt_km(dist)} km（後段逐步開推）",
            "pace": format_pace_str(b_pace_sec - 8.0),
            "hr_cap": f"{b4}–{b5} bpm (Z4–Z5)",
            "cue": "進入終段若體感與呼吸順暢，每公里小幅加速 3–5 秒至終點。",
        },
    ]

    return {
        "race_name": race_name,
        "distance_km": dist,
        "sample_runs": sample_n,
        "ef_median": round(ef_med, 3),
        "ef_p75": round(ef_p75, 3),
        "recommended_pace_str": tiers[1]["pace_str"],
        "recommended_finish_time": tiers[1]["finish_time_str"],
        "finish_window": f"{tiers[0]['finish_time_str']} – {tiers[2]['finish_time_str']}",
        "tiers": tiers,
        "splits": splits,
    }


def build_macro_roadmap(
    race_goal: RaceGoalConfig,
    anchors: dict[str, Any],
    as_of_date: date | None = None,
) -> pd.DataFrame:
    """Build week-by-week periodized volume & elevation roadmap through the primary A-race."""
    ref_date = as_of_date or date.fromisoformat(anchors["as_of_date"])
    primary = race_goal.primary_race(as_of=ref_date)
    sec_races = race_goal.secondary_races(as_of=ref_date)

    cols = [
        "week_num",
        "week_start",
        "week_end",
        "phase_key",
        "phase_label",
        "is_deload",
        "target_km",
        "target_elev_m",
        "long_run_km",
        "long_run_elev_m",
        "key_workout",
    ]
    if primary.race_date < ref_date:
        return pd.DataFrame(columns=cols)

    current_monday = ref_date - timedelta(days=ref_date.weekday())
    race_monday = primary.race_date - timedelta(days=primary.race_date.weekday())
    total_weeks = ((race_monday - current_monday).days // 7) + 1

    start_km = max(24.0, min(55.0, float(anchors.get("weekly_km_4w") or 26.0) * 1.15))
    peak_km = min(68.0, max(50.0, primary.distance_km * 1.16))
    start_elev = max(300.0, min(1000.0, float(anchors.get("weekly_elev_4w") or 300.0) * 1.2))
    peak_elev = max(1200.0, primary.elevation_gain_m * 0.85)

    rows: list[dict[str, Any]] = []
    build_km = start_km
    build_elev = start_elev

    for idx in range(total_weeks):
        w_start = current_monday + timedelta(days=idx * 7)
        w_end = min(primary.race_date, w_start + timedelta(days=6))
        days_left_at_end = (primary.race_date - w_end).days
        phase_key, phase_label, _ = determine_training_phase(days_left_at_end)

        is_race_week = idx == (total_weeks - 1)
        is_taper_pre = total_weeks >= 2 and idx == (total_weeks - 2)
        week_sec_races = [r for r in sec_races if w_start <= r.race_date <= w_end] if not is_race_week else []
        b_sec = next((r for r in week_sec_races if r.normalized_priority() == "B"), None)
        c_sec = next((r for r in week_sec_races if r.normalized_priority() == "C"), None)
        post_b_sec = next(
            (
                r
                for r in sec_races
                if r.normalized_priority() == "B"
                and r.distance_km >= 15.0
                and 0 < (w_start - r.race_date).days <= 3
                and not is_race_week
            ),
            None,
        )
        is_deload = (
            (not is_race_week)
            and (not is_taper_pre)
            and ((b_sec is not None) or (post_b_sec is not None) or ((idx + 1) % 4 == 0))
        )

        if is_race_week:
            target_km = round(peak_km * 0.32, 1)
            target_elev = round(peak_elev * 0.15, -1)
            long_km = primary.distance_km
            long_elev = primary.elevation_gain_m
            key_workout = f"主目標比賽週：前段 2–3 天超短 Z1 + {primary.race_date.isoformat()} {primary.race_name}"
        elif b_sec is not None:
            b_km = float(b_sec.distance_km)
            target_km = round(max(b_km + 6.0, build_km * 0.95), 1)
            target_elev = round(max(120.0, b_sec.elevation_gain_m), -1)
            long_km = b_km
            long_elev = float(b_sec.elevation_gain_m or 40.0)
            phase_label = f"次目標賽事週 ({b_sec.race_name})"
            key_workout = f"賽前減量 + {b_sec.race_date.isoformat()} {b_sec.race_name} ({b_km:.1f} km)"
        elif post_b_sec is not None:
            target_km = round(build_km * 0.78, 1)
            target_elev = round(build_elev * 0.65, -1)
            long_km = round(target_km * 0.38, 1)
            long_elev = round(target_elev * 0.55, -1)
            phase_label = "中繼賽後恢復吸收週"
            key_workout = f"{post_b_sec.race_name} 賽後修復：前 3 天 Z1 排酸，週末輕緩坡銜接"
        elif c_sec is not None:
            if idx > 0:
                build_km = min(peak_km, build_km * 1.08)
                build_elev = min(peak_elev, build_elev * 1.10)
            target_km = round(max(float(c_sec.distance_km) + 10.0, build_km), 1)
            target_elev = round(build_elev, -1)
            long_km = float(c_sec.distance_km)
            long_elev = float(c_sec.elevation_gain_m)
            phase_label = f"測試賽週 ({c_sec.race_name})"
            key_workout = f"以賽代練：{c_sec.race_date.isoformat()} {c_sec.race_name} ({c_sec.distance_km:.1f} km)"
        elif is_taper_pre:
            target_km = round(peak_km * 0.65, 1)
            target_elev = round(peak_elev * 0.50, -1)
            long_km = round(min(22.0, primary.distance_km * 0.42), 1)
            long_elev = round(long_km / max(1.0, primary.distance_km) * primary.elevation_gain_m * 0.7, -1)
            key_workout = "減量長跑 + 4×30秒 比賽配速喚醒"
        elif is_deload:
            target_km = round(build_km * 0.75, 1)
            target_elev = round(build_elev * 0.70, -1)
            long_km = round(target_km * 0.38, 1)
            long_elev = round(target_elev * 0.55, -1)
            key_workout = "吸收恢復週（全程 Z1–Z2，讓 HRV 回穩）"
        else:
            if idx > 0:
                build_km = min(peak_km, build_km * 1.11)
                build_elev = min(peak_elev, build_elev * 1.16)
            target_km = round(build_km, 1)
            target_elev = round(build_elev, -1)
            if phase_key == "race_peak":
                long_km = round(min(30.0, target_km * 0.46), 1)
                long_elev = round(target_elev * 0.60, -1)
                key_workout = f"週末背靠背模擬（六 {long_km:.0f}km +{long_elev:.0f}m / 日 {round(long_km*0.55):.0f}km）"
            elif phase_key == "vert_build":
                long_km = round(min(26.0, target_km * 0.44), 1)
                long_elev = round(target_elev * 0.62, -1)
                key_workout = "週中上坡巡航間歇 + 週末山徑長跑"
            else:
                long_km = round(min(18.0, target_km * 0.40), 1)
                long_elev = round(target_elev * 0.55, -1)
                key_workout = "有氧基礎累積 + Strides 維持步頻"

        rows.append(
            {
                "week_num": idx + 1,
                "week_start": w_start.isoformat(),
                "week_end": w_end.isoformat(),
                "phase_key": phase_key,
                "phase_label": phase_label,
                "is_deload": bool(is_deload or is_taper_pre or is_race_week),
                "target_km": float(target_km),
                "target_elev_m": float(target_elev),
                "long_run_km": float(long_km),
                "long_run_elev_m": float(long_elev),
                "key_workout": key_workout,
            }
        )

    return pd.DataFrame(rows, columns=cols)


_WEEKDAY_ZH = ("週一", "週二", "週三", "週四", "週五", "週六", "週日")


def _match_race_day_override(
    target_date: date,
    wd_name: str,
    races: list[RaceEvent],
    athlete: AthleteConfig,
    z1_pace: str,
    b_pace_str: str,
    race_pace_str: str,
) -> dict[str, Any] | None:
    """Return a locked workout row if `target_date` falls inside an A/B/C race taper or recovery window."""
    b1, b2, b3, _, _ = athlete.hr_zone_thresholds_bpm()
    # Check A first, then B, then C; on race day delta==0 always wins over nearby taper
    prioritized = sorted(races, key=lambda r: (0 if (r.race_date - target_date).days == 0 else 1, {"A": 0, "B": 1, "C": 2}.get(r.normalized_priority(), 1)))
    for ev in prioritized:
        prio = ev.normalized_priority()
        delta = (ev.race_date - target_date).days
        note_suffix = f"（目標：{ev.goal_note}）" if ev.goal_note else ""
        if prio == "A":
            if delta == 0:
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "🏆 主目標賽事",
                    "workout_title": f"主賽：{ev.race_name} ({ev.distance_km:.1f} km / +{ev.elevation_gain_m:.0f} m){note_suffix}",
                    "target_km": float(ev.distance_km),
                    "target_elev_m": float(ev.elevation_gain_m),
                    "hr_zone": "前段 Z2 / 後段 Z3–Z4",
                    "hr_bpm_range": f"≤{b3 - 1} bpm（爬坡 {b4}–{b5}）",
                    "target_gap_pace": race_pace_str,
                    "auto_reg_status": "主目標比賽日 (A-Race)",
                    "rationale": f"嚴格執行前半段低心率與每小時 60–80g 碳水補給。{ev.goal_note}".strip(),
                }
            if delta in (1, 2):
                km = 2.5 if delta == 1 else 0.0
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "賽前減量" if delta == 1 else "賽前休養",
                    "workout_title": "主賽前激活微跑 2.5 km（含 3×15s 輕加速）" if delta == 1 else "完全休息＋裝備與補給最終確認",
                    "target_km": km,
                    "target_elev_m": 0.0,
                    "hr_zone": "Z0–Z1" if delta == 1 else "Rest",
                    "hr_bpm_range": f"<{b2} bpm" if delta == 1 else "—",
                    "target_gap_pace": z1_pace if delta == 1 else "—",
                    "auto_reg_status": "主賽減量 (A-Taper)",
                    "rationale": "保持糖原滿載與睡眠品質，不新增任何疲勞。",
                }
            if delta in (-1, -2):
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "賽後修復",
                    "workout_title": "主賽後完全休養（補水＋蛋白質＋睡眠）",
                    "target_km": 0.0,
                    "target_elev_m": 0.0,
                    "hr_zone": "Rest",
                    "hr_bpm_range": "—",
                    "target_gap_pace": "—",
                    "auto_reg_status": "主賽後恢復",
                    "rationale": "優先修復長時間爬升造成的下肢離心微損傷。",
                }
        elif prio == "B":
            if delta == 0:
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "🏁 次目標賽事",
                    "workout_title": f"比賽日：{ev.race_name} ({ev.distance_km:.1f} km){note_suffix}",
                    "target_km": float(ev.distance_km),
                    "target_elev_m": float(ev.elevation_gain_m or 40.0),
                    "hr_zone": "Z3–Z4（前段Z2）",
                    "hr_bpm_range": f"{round(athlete.lthr_bpm * 0.97)}–{round(athlete.lthr_bpm * 0.99)} bpm",
                    "target_gap_pace": b_pace_str,
                    "auto_reg_status": "賽事日 (B-Race)",
                    "rationale": "前段壓在 Z2 暖機，中段穩住 Z3–Z4 低端，終段依體感推進。",
                }
            if delta == 1:
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "賽前減量",
                    "workout_title": "賽前激活微跑 2.5 km（含 3×15s 輕加速）",
                    "target_km": 2.5,
                    "target_elev_m": 0.0,
                    "hr_zone": "Z0–Z1",
                    "hr_bpm_range": f"<{b2} bpm",
                    "target_gap_pace": z1_pace,
                    "auto_reg_status": "賽前減量 (Taper)",
                    "rationale": "維持肌腱彈性與睡眠品質；中午起補碳水與電解質。",
                }
            if ev.distance_km >= 15.0:
                if delta == 2:
                    return {
                        "date": target_date.isoformat(),
                        "weekday": wd_name,
                        "session_type": "賽前休養",
                        "workout_title": "完全休息＋補眠（嚴禁高強度球類／重訓）",
                        "target_km": 0.0,
                        "target_elev_m": 0.0,
                        "hr_zone": "Rest",
                        "hr_bpm_range": "—",
                        "target_gap_pace": "—",
                        "auto_reg_status": "賽前減量 (Taper)",
                        "rationale": "拉高 HRV 與壓低靜息心率，讓雙腿滿血站上起跑線。",
                    }
                if delta in (3, 4):
                    return {
                        "date": target_date.isoformat(),
                        "weekday": wd_name,
                        "session_type": "賽前減量",
                        "workout_title": "賽前輕鬆跑 4.5 km ＋ 3×15s Strides",
                        "target_km": 4.5,
                        "target_elev_m": 0.0,
                        "hr_zone": "Z1",
                        "hr_bpm_range": f"{b1}–{b2 - 1} bpm",
                        "target_gap_pace": z1_pace,
                        "auto_reg_status": "賽前減量 (Taper)",
                        "rationale": "純低心率代謝循環，不累積任何新疲勞。",
                    }
                if delta in (-1, -2):
                    return {
                        "date": target_date.isoformat(),
                        "weekday": wd_name,
                        "session_type": "賽後恢復",
                        "workout_title": f"{ev.race_name} 賽後完全休息（伸展 + 補眠 + 蛋白質）",
                        "target_km": 0.0,
                        "target_elev_m": 0.0,
                        "hr_zone": "Rest",
                        "hr_bpm_range": "—",
                        "target_gap_pace": "—",
                        "auto_reg_status": "中繼賽後恢復",
                        "rationale": "讓路面衝擊微損傷修復，避免硬跑影響後續 A-Race 週期。",
                    }
                if delta in (-3, -4):
                    return {
                        "date": target_date.isoformat(),
                        "weekday": wd_name,
                        "session_type": "賽後排酸",
                        "workout_title": "賽後排酸恢復跑 4.5 km（暫緩高強度交叉運動）",
                        "target_km": 4.5,
                        "target_elev_m": 0.0,
                        "hr_zone": "Z1",
                        "hr_bpm_range": f"{b1}–{b2 - 1} bpm",
                        "target_gap_pace": z1_pace,
                        "auto_reg_status": "中繼賽後恢復",
                        "rationale": "輕度慢跑確認雙腿無痛感，待 HRV 回穩後恢復正常累積。",
                    }
            else:
                if delta == -1:
                    return {
                        "date": target_date.isoformat(),
                        "weekday": wd_name,
                        "session_type": "賽後恢復",
                        "workout_title": f"{ev.race_name} 賽後休養＋伸展",
                        "target_km": 0.0,
                        "target_elev_m": 0.0,
                        "hr_zone": "Rest",
                        "hr_bpm_range": "—",
                        "target_gap_pace": "—",
                        "auto_reg_status": "賽後恢復",
                        "rationale": "短程高強度衝擊後給予 24h 修復再恢復有氧訓練。",
                    }
        else:  # Priority C: 測試賽 / 以賽代練
            if delta == 0:
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "🧪 測試賽",
                    "workout_title": f"以賽代練：{ev.race_name} ({ev.distance_km:.1f} km){note_suffix}",
                    "target_km": float(ev.distance_km),
                    "target_elev_m": float(ev.elevation_gain_m or 0.0),
                    "hr_zone": "Z2–Z3（依目標執行）",
                    "hr_bpm_range": f"{b2}–{b3} bpm",
                    "target_gap_pace": b_pace_str,
                    "auto_reg_status": "測試賽 (C-Race)",
                    "rationale": f"作為結構化長課／補給實測，不盲目拚至力竭。{ev.goal_note}".strip(),
                }
            if delta == 1:
                return {
                    "date": target_date.isoformat(),
                    "weekday": wd_name,
                    "session_type": "賽前輕跑",
                    "workout_title": "測試賽前輕鬆跑 4.0 km",
                    "target_km": 4.0,
                    "target_elev_m": 0.0,
                    "hr_zone": "Z1",
                    "hr_bpm_range": f"{b1}–{b2 - 1} bpm",
                    "target_gap_pace": z1_pace,
                    "auto_reg_status": "測試賽前減量",
                    "rationale": "維持腳感即可，不影響隔天測試表現。",
                }
    return None


def generate_weekly_plan(
    race_goal: RaceGoalConfig,
    report: CoachDiagnosticsReport,
    athlete: AthleteConfig,
    run_days_per_week: int | None = None,
    cross_train_day: str = "週三",
    as_of_date: date | None = None,
    b_race_pacing: dict[str, Any] | None = None,
    schedule: SchedulePreferences | None = None,
) -> pd.DataFrame:
    """Generate concrete next-7-day auto-regulated, conflict-aware training schedule."""
    ref_date = as_of_date or report.as_of_date
    anchors = report.anchors
    sched = schedule or race_goal.schedule

    if run_days_per_week is not None:
        run_days = max(1, min(6, int(run_days_per_week)))
    elif sched.run_days_per_week != 4:
        run_days = max(1, min(6, int(sched.run_days_per_week)))
    else:
        run_days = max(1, min(6, int(race_goal.run_days_per_week)))

    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    z1_pace = format_pace_str(anchors.get("z1_gap_pace_sec") or 355.0)
    z2_pace = format_pace_str(anchors.get("z2_gap_pace_sec") or 335.0)
    z34_pace = format_pace_str(anchors.get("z3_z4_gap_pace_sec") or 310.0)
    race_pace_str = estimate_race_pacing(race_goal, anchors, athlete)["target_flat_gap_pace"]

    roadmap = build_macro_roadmap(race_goal, anchors, as_of_date=ref_date)
    if not roadmap.empty:
        base_week_km = float(roadmap.iloc[0]["target_km"])
        base_week_elev = float(roadmap.iloc[0]["target_elev_m"])
        phase_key = str(roadmap.iloc[0]["phase_key"])
    else:
        base_week_km = 28.0
        base_week_elev = 400.0
        phase_key, _, _ = determine_training_phase(report.days_to_race)

    rec_flag = str(anchors.get("latest_recovery_flag") or "green").lower()
    acwr = anchors.get("latest_acwr")
    hrv_status = str(anchors.get("latest_hrv_status") or "").upper()

    if rec_flag == "red" or (acwr is not None and acwr > 1.5):
        vol_mult = 0.70
        auto_reg = "降階保護 (RED)"
    elif rec_flag == "yellow" or hrv_status == "UNBALANCED":
        vol_mult = 0.85
        auto_reg = "保守調整 (YELLOW)"
    else:
        vol_mult = 1.00
        auto_reg = "正常執行 (GREEN)"

    week_km = round(base_week_km * vol_mult, 1)
    week_elev = round(base_week_elev * vol_mult, -1)

    if cross_train_day != "週三":
        try:
            cross_wds = {_WEEKDAY_ZH.index(cross_train_day)}
        except ValueError:
            cross_wds = {2}
    else:
        cross_wds = {int(d) % 7 for d in sched.cross_train_weekdays}

    long_run_wd = int(sched.long_run_weekday) % 7
    unavailable_wds = {int(d) % 7 for d in sched.unavailable_weekdays}
    busy_dates = set(sched.busy_dates)
    all_races = race_goal.all_races()

    b_pace_str = (
        str(b_race_pacing["recommended_pace_str"])
        if b_race_pacing and b_race_pacing.get("recommended_pace_str")
        else format_pace_str(anchors.get("z3_z4_gap_pace_sec") or 300.0)
    )

    dates = [ref_date + timedelta(days=offset + 1) for offset in range(7)]
    slots: list[dict[str, Any] | None] = [None] * 7
    free_indices: list[int] = []

    for i, d in enumerate(dates):
        wd_idx = d.weekday()
        wd_name = _WEEKDAY_ZH[wd_idx]
        race_row = _match_race_day_override(d, wd_name, all_races, athlete, z1_pace, b_pace_str, race_pace_str)
        if race_row is not None:
            slots[i] = race_row
            continue
        if d.isoformat() in busy_dates:
            slots[i] = {
                "date": d.isoformat(),
                "weekday": wd_name,
                "session_type": "行程衝突",
                "workout_title": "行程衝突（排休，課表已自動挪移）",
                "target_km": 0.0,
                "target_elev_m": 0.0,
                "hr_zone": "Rest",
                "hr_bpm_range": "—",
                "target_gap_pace": "—",
                "auto_reg_status": auto_reg,
                "rationale": "此日標記為臨時有事／沒空，原訓練量已自動挪至本週其他空檔日。",
            }
            continue
        if wd_idx in unavailable_wds:
            slots[i] = {
                "date": d.isoformat(),
                "weekday": wd_name,
                "session_type": "固定休跑",
                "workout_title": "固定休跑日（依每週作息設定）",
                "target_km": 0.0,
                "target_elev_m": 0.0,
                "hr_zone": "Rest",
                "hr_bpm_range": "—",
                "target_gap_pace": "—",
                "auto_reg_status": auto_reg,
                "rationale": "依您設定的每週固定沒空日保留休息，課表優先排入其他日子。",
            }
            continue
        free_indices.append(i)

    # Deduplicated priority order matching default [5, 1, 3, 6, 2, 4, 0] when long_run_wd == 5
    base_order = [long_run_wd, 1, 3, 6, 5, 2, 4, 0]
    wd_priority: list[int] = []
    for wd in base_order:
        if wd not in wd_priority:
            wd_priority.append(wd)

    sorted_free = sorted(
        free_indices,
        key=lambda idx: (1 if dates[idx].weekday() in cross_wds else 0, wd_priority.index(dates[idx].weekday())),
    )
    actual_runs = min(run_days, len(sorted_free))
    chosen_run_indices = set(sorted_free[:actual_runs])

    # Assign workout roles among chosen run days
    long_idx: int | None = sorted_free[0] if actual_runs > 0 else None
    recovery_idx: int | None = None
    quality_idx: int | None = None
    if actual_runs >= 2 and long_idx is not None:
        next_idx = long_idx + 1
        if next_idx in chosen_run_indices and next_idx != long_idx:
            recovery_idx = next_idx
        else:
            weekend_alt = [i for i in chosen_run_indices if i != long_idx and dates[i].weekday() in (5, 6)]
            if weekend_alt:
                recovery_idx = weekend_alt[0]

    remaining_for_quality = [
        i for i in sorted(chosen_run_indices) if i not in {long_idx, recovery_idx}
    ]
    if remaining_for_quality:
        tue_or_thu = [i for i in remaining_for_quality if dates[i].weekday() in (1, 3)]
        quality_idx = tue_or_thu[0] if tue_or_thu else remaining_for_quality[0]

    long_share = 0.38 if actual_runs >= 4 else (0.45 if actual_runs >= 2 else 1.0)
    remain_share = (1.0 - long_share) / max(1, actual_runs - 1)

    for i, d in enumerate(dates):
        if slots[i] is not None:
            continue
        wd_idx = d.weekday()
        wd_name = _WEEKDAY_ZH[wd_idx]

        if i not in chosen_run_indices:
            if wd_idx in cross_wds:
                slots[i] = {
                    "date": d.isoformat(),
                    "weekday": wd_name,
                    "session_type": "交叉訓練",
                    "workout_title": "交叉訓練 / 核心與下肢肌力（離心抗疲勞）",
                    "target_km": 0.0,
                    "target_elev_m": 0.0,
                    "hr_zone": "Z1–Z2 為主",
                    "hr_bpm_range": f"<{b3} bpm",
                    "target_gap_pace": "—",
                    "auto_reg_status": auto_reg,
                    "rationale": "控制單場總負荷 ≤120，避免加重跟腱／股四頭疲勞。",
                }
            else:
                slots[i] = {
                    "date": d.isoformat(),
                    "weekday": wd_name,
                    "session_type": "完全休息",
                    "workout_title": "休息恢復日（泡棉軸放鬆 + 補眠）",
                    "target_km": 0.0,
                    "target_elev_m": 0.0,
                    "hr_zone": "Rest",
                    "hr_bpm_range": "—",
                    "target_gap_pace": "—",
                    "auto_reg_status": auto_reg,
                    "rationale": "確保睡眠與 HRV 在下次關鍵課表前回升。",
                }
            continue

        shifted_note = "（已依衝突避讓自動調整至本日）" if busy_dates or unavailable_wds else ""
        if i == long_idx:
            km = round(week_km * long_share, 1)
            elev = round(week_elev * 0.60, -1)
            if auto_reg.startswith("降階"):
                title = f"減壓有氧跑 {km:.0f} km（平緩為主）"
                hz, hr_r, gp = "Z1", f"{b1}–{b2 - 1} bpm", z1_pace
                why = f"觸發紅燈保護，改為低心率平路累積。{shifted_note}".strip()
            elif auto_reg.startswith("保守"):
                title = f"穩定有氧長跑 {km:.0f} km（+{elev:.0f} m 緩坡）"
                hz, hr_r, gp = "Z1–Z2 低端", f"{b1}–{round((b2 + b3) / 2)} bpm", z2_pace
                why = f"檢視 Z2 心率漂移是否壓回 <5%，爬坡陡處改快走。{shifted_note}".strip()
            else:
                title = f"山徑爬升長跑 {km:.0f} km（+{elev:.0f} m）"
                hz, hr_r, gp = "Z2（上坡頂 Z3）", f"{b2}–{b4 - 1} bpm", z2_pace
                why = f"練習 50K 節奏補給（每 30–40 分補碳水）與下坡落腳控制。{shifted_note}".strip()
            s_type = "長距離爬升"
        elif i == recovery_idx:
            km = round(week_km * remain_share, 1)
            elev = round(week_elev * 0.20, -1) if phase_key == "race_peak" else 0.0
            if phase_key == "race_peak" and auto_reg.startswith("正常"):
                title = f"背靠背疲勞腿有氧 {km:.0f} km（+{elev:.0f} m）"
                hz, hr_r, gp = "Z1–Z2", f"{b1}–{b3 - 1} bpm", z2_pace
                why = "模擬 50K 後半程雙腿疲勞狀態下的跑姿穩定度。"
            else:
                title = f"超輕鬆恢復跑 {km:.0f} km"
                hz, hr_r, gp = "Z1", f"{b1}–{b2 - 1} bpm", z1_pace
                why = "促進下肢排酸與毛細血管循環，為下週儲備體能。"
            s_type = "背靠背 / 恢復"
        elif i == quality_idx:
            km = round(week_km * remain_share, 1)
            elev = round(week_elev * 0.15, -1) if phase_key in ("vert_build", "race_peak") else 0.0
            if auto_reg.startswith("正常") and phase_key in ("vert_build", "race_peak"):
                title = f"上坡節奏 / 閾值間歇 {km:.0f} km（4×4 min 上坡 Z3–Z4）"
                hz, hr_r, gp = "Z3–Z4（主段）", f"{b3}–{b5} bpm", z34_pace
                why = f"提升爬升 VAM 與乳酸清除能力；間休慢跑回 Z1。{shifted_note}".strip()
                s_type = "品質課表"
            else:
                title = f"有氧輕鬆跑 {km:.0f} km ＋ 4×20 秒加速跑 (Strides)"
                hz, hr_r, gp = "Z1–Z2", f"{b1}–{b3 - 1} bpm", z2_pace
                why = f"以 Strides 維持 ~180 spm 步頻與彈跳感，不堆積額外乳酸。{shifted_note}".strip()
                s_type = "有氧 + 技術"
        else:
            km = round(week_km * remain_share, 1)
            elev = round(week_elev * 0.05, -1)
            title = f"穩定有氧跑 {km:.0f} km"
            hz, hr_r, gp = "Z1–Z2", f"{b1}–{b3 - 1} bpm", z2_pace
            why = f"穩定拉高週跑頻率，改善近 8 週跑量震盪問題。{shifted_note}".strip()
            s_type = "有氧累積"

        slots[i] = {
            "date": d.isoformat(),
            "weekday": wd_name,
            "session_type": s_type,
            "workout_title": title,
            "target_km": float(km),
            "target_elev_m": float(elev),
            "hr_zone": hz,
            "hr_bpm_range": hr_r,
            "target_gap_pace": gp,
            "auto_reg_status": auto_reg,
            "rationale": why,
        }

    # Apply explicit two-day swaps (preserving calendar date & weekday per row)
    date_to_idx = {r["date"]: idx for idx, r in enumerate(slots) if r is not None}
    swap_cols = (
        "session_type",
        "workout_title",
        "target_km",
        "target_elev_m",
        "hr_zone",
        "hr_bpm_range",
        "target_gap_pace",
        "auto_reg_status",
        "rationale",
    )
    for d1, d2 in sched.date_swaps:
        idx1, idx2 = date_to_idx.get(d1), date_to_idx.get(d2)
        if idx1 is None or idx2 is None or idx1 == idx2:
            continue
        r1, r2 = slots[idx1], slots[idx2]
        assert r1 is not None and r2 is not None
        for col in swap_cols:
            r1[col], r2[col] = r2[col], r1[col]
        for r in (r1, r2):
            if "（已手動對調）" not in str(r["rationale"]):
                r["rationale"] = f"{r['rationale']}（已手動對調）"

    return pd.DataFrame([r for r in slots if r is not None])


def _read_parquet_or_empty(path: Path) -> pd.DataFrame:
    if path.is_file():
        return pd.read_parquet(path, engine="pyarrow")
    return pd.DataFrame()


def build_coach_outputs(settings: Settings) -> CoachBuildResult:
    """Run Phase 6 diagnostics, pacing, macro roadmap, and weekly plan, writing to data/processed/."""
    acts_df = _read_parquet_or_empty(settings.processed_dir / "activities.parquet")
    load_df = _read_parquet_or_empty(settings.processed_dir / "metrics_daily_load_recovery.parquet")
    econ_df = _read_parquet_or_empty(settings.processed_dir / "metrics_running_economy.parquet")
    trail_df = _read_parquet_or_empty(settings.processed_dir / "metrics_trail_summary.parquet")

    report = generate_coach_diagnostics(
        activities_df=acts_df,
        load_df=load_df,
        econ_df=econ_df,
        trail_df=trail_df,
        athlete=settings.athlete,
        race_goal=settings.race_goal,
    )
    pacing = estimate_race_pacing(settings.race_goal, report.anchors, settings.athlete)
    next_sec = settings.race_goal.next_secondary_race(report.as_of_date, window_before_days=45, window_after_days=7)
    b_race_pacing = None
    if next_sec is not None:
        b_race_pacing = estimate_b_race_pacing(
            race_name=next_sec.race_name,
            distance_km=float(next_sec.distance_km),
            econ_df=econ_df,
            athlete=settings.athlete,
            as_of_date=report.as_of_date,
        )
    elif settings.race_goal.b_race_date is not None:
        b_race_pacing = estimate_b_race_pacing(
            race_name=settings.race_goal.b_race_name or "中繼賽事",
            distance_km=float(settings.race_goal.b_race_distance_km or 21.1),
            econ_df=econ_df,
            athlete=settings.athlete,
            as_of_date=report.as_of_date,
        )
    roadmap_df = build_macro_roadmap(settings.race_goal, report.anchors, as_of_date=report.as_of_date)
    weekly_df = generate_weekly_plan(
        race_goal=settings.race_goal,
        report=report,
        athlete=settings.athlete,
        as_of_date=report.as_of_date,
        b_race_pacing=b_race_pacing,
        schedule=settings.race_goal.schedule,
    )

    insights_df = pd.DataFrame(
        [
            {
                "as_of_date": report.as_of_date.isoformat(),
                "severity": ins.severity,
                "category": ins.category,
                "title": ins.title,
                "detail": ins.detail,
                "action": ins.action,
            }
            for ins in report.insights
        ]
    )

    insights_path = settings.processed_dir / "coach_insights.parquet"
    roadmap_path = settings.processed_dir / "coach_macro_roadmap.parquet"
    weekly_plan_path = settings.processed_dir / "coach_weekly_plan.parquet"
    pacing_path = settings.processed_dir / "coach_race_pacing.json"

    write_parquet_atomic(insights_df, insights_path)
    write_parquet_atomic(roadmap_df, roadmap_path)
    write_parquet_atomic(weekly_df, weekly_plan_path)
    write_json_atomic(
        pacing_path,
        {
            "as_of_date": report.as_of_date.isoformat(),
            "days_to_race": report.days_to_race,
            "pacing": pacing,
            "b_race_pacing": b_race_pacing,
            "b_race_date": next_sec.race_date.isoformat() if next_sec else (settings.race_goal.b_race_date.isoformat() if settings.race_goal.b_race_date else None),
            "races": [
                {
                    "race_name": r.race_name,
                    "race_date": r.race_date.isoformat(),
                    "distance_km": float(r.distance_km),
                    "elevation_gain_m": float(r.elevation_gain_m),
                    "priority": r.normalized_priority(),
                    "goal_note": r.goal_note,
                }
                for r in settings.race_goal.all_races()
            ],
            "anchors": report.anchors,
        },
    )

    _, phase_label, _ = determine_training_phase(report.days_to_race)
    weekly_km = float(weekly_df["target_km"].sum()) if not weekly_df.empty else 0.0
    weekly_elev = float(weekly_df["target_elev_m"].sum()) if not weekly_df.empty else 0.0

    return CoachBuildResult(
        as_of_date=report.as_of_date,
        days_to_race=report.days_to_race,
        phase_label=phase_label,
        insights_count=len(insights_df),
        roadmap_weeks=len(roadmap_df),
        weekly_target_km=weekly_km,
        weekly_target_elev_m=weekly_elev,
        insights_path=insights_path,
        roadmap_path=roadmap_path,
        weekly_plan_path=weekly_plan_path,
        pacing_path=pacing_path,
    )
