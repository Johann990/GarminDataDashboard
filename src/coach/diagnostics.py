"""Goal-driven longitudinal trend diagnostics & personal fitness anchor extraction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from src.config import AthleteConfig, RaceGoalConfig
from src.viz.theme import format_pace_str

RUNNING_TYPES = {"running", "track_running", "trail_running"}


@dataclass(frozen=True)
class CoachInsight:
    """Single prioritized coaching finding backed by personal data."""

    severity: str  # "good" | "info" | "warning" | "alert"
    category: str
    title: str
    detail: str
    action: str


@dataclass
class CoachDiagnosticsReport:
    """Complete longitudinal diagnostics snapshot and empirical fitness anchors."""

    as_of_date: date
    days_to_race: int
    anchors: dict[str, Any]
    seasonal_trends: pd.DataFrame
    insights: list[CoachInsight]


def _classify_taiwan_season(month: int) -> str:
    if month in (11, 12, 1, 2, 3):
        return "Cool (Nov–Mar)"
    if month in (6, 7, 8, 9):
        return "Summer (Jun–Sep)"
    return "Shoulder (Apr–May/Oct)"


def compute_seasonal_trends(econ_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate steady aerobic EF(GAP) and Cardiac Drift by (year, thermal season)."""
    cols = ["year", "season", "runs", "ef_gap_med", "drift_med", "hr_med", "gap_pace_sec_med"]
    if econ_df.empty or "date" not in econ_df.columns:
        return pd.DataFrame(columns=cols)

    df = econ_df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    if "is_steady_aerobic" in df.columns:
        steady = df.loc[df["is_steady_aerobic"].fillna(False)].copy()
        if steady.empty:
            steady = df.copy()
    else:
        steady = df.copy()

    if steady.empty:
        return pd.DataFrame(columns=cols)

    steady["year"] = steady["date"].dt.year.astype(int)
    steady["season"] = steady["date"].dt.month.astype(int).map(_classify_taiwan_season)

    grouped = (
        steady.groupby(["year", "season"], as_index=False)
        .agg(
            runs=("activity_id", "count"),
            ef_gap_med=("ef_gap", "median"),
            drift_med=("cardiac_drift_pct", "median"),
            hr_med=("avg_hr_bpm", "median"),
            gap_pace_sec_med=("avg_gap_pace_sec_per_km", "median"),
        )
        .sort_values(["year", "season"])
        .reset_index(drop=True)
    )
    return grouped


def _safe_median(series: pd.Series) -> float | None:
    s = pd.to_numeric(series, errors="coerce").dropna()
    return float(s.median()) if not s.empty else None


def compute_pace_hr_anchors(
    activities_df: pd.DataFrame,
    load_df: pd.DataFrame,
    econ_df: pd.DataFrame,
    trail_df: pd.DataFrame,
    athlete: AthleteConfig,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Extract personal GAP pace/HR anchors, weekly volume consistency, and latest recovery state."""
    ref_date = as_of_date
    if ref_date is None:
        max_dates: list[pd.Timestamp] = []
        for df in (load_df, activities_df, econ_df):
            if not df.empty and "date" in df.columns:
                valid = pd.to_datetime(df["date"], errors="coerce").dropna()
                if not valid.empty:
                    max_dates.append(valid.max())
        ref_date = max(max_dates).date() if max_dates else date.today()

    ref_ts = pd.Timestamp(ref_date)
    b1, b2, b3, _, b5 = athlete.hr_zone_thresholds_bpm()

    anchors: dict[str, Any] = {
        "as_of_date": ref_date.isoformat(),
        "z1_gap_pace_sec": None,
        "z2_gap_pace_sec": None,
        "z3_z4_gap_pace_sec": None,
        "z1_drift_med": None,
        "z2_drift_med": None,
        "steady_ef_gap_med": None,
        "hilly_vam_mph": None,
        "weekly_km_4w": 0.0,
        "weekly_elev_4w": 0.0,
        "weekly_km_cv_8w": None,
        "longest_run_90d_km": 0.0,
        "longest_elev_90d_m": 0.0,
        "easy_pct": None,
        "gray_z3_pct": None,
        "high_pct": None,
        "latest_acwr": None,
        "latest_acwr_zone": None,
        "latest_recovery_flag": None,
        "latest_hrv": None,
        "latest_hrv_status": None,
        "latest_rhr": None,
        "latest_rhr_delta": None,
        "latest_vo2max": None,
    }

    # 1. Running economy anchors (90d preferred, fallback 180d)
    if not econ_df.empty and "date" in econ_df.columns:
        ed = econ_df.copy()
        ed["date"] = pd.to_datetime(ed["date"], errors="coerce")
        ed = ed.dropna(subset=["date"])
        recent_e = ed.loc[ed["date"] >= (ref_ts - pd.Timedelta(days=89))]
        if len(recent_e) < 5:
            recent_e = ed.loc[ed["date"] >= (ref_ts - pd.Timedelta(days=179))]
        if recent_e.empty:
            recent_e = ed

        if not recent_e.empty:
            hr = pd.to_numeric(recent_e["avg_hr_bpm"], errors="coerce")
            z1_sub = recent_e.loc[hr < b2]
            z2_sub = recent_e.loc[(hr >= b2) & (hr < b3)]
            z34_sub = recent_e.loc[(hr >= b3) & (hr <= b5)]

            anchors["z1_gap_pace_sec"] = _safe_median(z1_sub["avg_gap_pace_sec_per_km"])
            anchors["z2_gap_pace_sec"] = _safe_median(z2_sub["avg_gap_pace_sec_per_km"])
            anchors["z3_z4_gap_pace_sec"] = _safe_median(z34_sub["avg_gap_pace_sec_per_km"])
            anchors["z1_drift_med"] = _safe_median(z1_sub["cardiac_drift_pct"])
            anchors["z2_drift_med"] = _safe_median(z2_sub["cardiac_drift_pct"])

            steady_sub = recent_e.loc[recent_e["is_steady_aerobic"].fillna(False)] if "is_steady_aerobic" in recent_e.columns else recent_e
            anchors["steady_ef_gap_med"] = _safe_median(steady_sub["ef_gap"])

            w = pd.to_numeric(recent_e.get("moving_sec"), errors="coerce").fillna(0.0) if "moving_sec" in recent_e.columns else pd.Series(dtype=float)
            tot_w = float(w.sum()) if not w.empty else 0.0
            zone_cols = ("z0_pct", "z1_pct", "z2_pct", "z3_pct", "z4_pct", "z5_pct")
            if tot_w > 0.0 and all(col in recent_e.columns for col in zone_cols):
                anchors["easy_pct"] = float(
                    ((recent_e["z0_pct"].fillna(0) + recent_e["z1_pct"].fillna(0) + recent_e["z2_pct"].fillna(0)) * w).sum()
                    / tot_w
                )
                anchors["gray_z3_pct"] = float((recent_e["z3_pct"].fillna(0) * w).sum() / tot_w)
                anchors["high_pct"] = float(((recent_e["z4_pct"].fillna(0) + recent_e["z5_pct"].fillna(0)) * w).sum() / tot_w)

    # 2. Trail VAM anchor
    if not trail_df.empty and "uphill_vam_mph" in trail_df.columns:
        hilly = trail_df.loc[pd.to_numeric(trail_df["elevation_gain_m"], errors="coerce").fillna(0.0) >= 200.0]
        if hilly.empty:
            hilly = trail_df
        anchors["hilly_vam_mph"] = _safe_median(hilly["uphill_vam_mph"])

    # 3. Running volume, elevation & 8-week consistency
    if not activities_df.empty and "date" in activities_df.columns:
        acts = activities_df.copy()
        acts["date"] = pd.to_datetime(acts["date"], errors="coerce")
        acts = acts.dropna(subset=["date"])
        runs = acts.loc[acts["activity_type"].isin(RUNNING_TYPES)].copy()

        # 4-week rolling weekly km & elev
        r4 = runs.loc[(runs["date"] >= (ref_ts - pd.Timedelta(days=27))) & (runs["date"] <= ref_ts)]
        anchors["weekly_km_4w"] = float(pd.to_numeric(r4["distance_m"], errors="coerce").fillna(0.0).sum() / 1000.0 / 4.0)
        anchors["weekly_elev_4w"] = float(pd.to_numeric(r4["elevation_gain_m"], errors="coerce").fillna(0.0).sum() / 4.0)

        # 90d longest run / climb (including hiking for climb readiness)
        r90 = runs.loc[(runs["date"] >= (ref_ts - pd.Timedelta(days=89))) & (runs["date"] <= ref_ts)]
        if not r90.empty:
            anchors["longest_run_90d_km"] = float(pd.to_numeric(r90["distance_m"], errors="coerce").max() / 1000.0)
            anchors["longest_elev_90d_m"] = float(pd.to_numeric(r90["elevation_gain_m"], errors="coerce").max() or 0.0)

        # 8-week CV across full 8-week calendar grid
        w_start = ref_ts - pd.Timedelta(days=55)
        r8 = runs.loc[(runs["date"] >= w_start) & (runs["date"] <= ref_ts)].copy()
        if not r8.empty:
            week_bins = pd.date_range(w_start, ref_ts, freq="7D")
            weekly_kms: list[float] = []
            for idx in range(len(week_bins)):
                ws = week_bins[idx]
                we = ws + pd.Timedelta(days=6)
                sub = r8.loc[(r8["date"] >= ws) & (r8["date"] <= we)]
                weekly_kms.append(float(pd.to_numeric(sub["distance_m"], errors="coerce").fillna(0.0).sum() / 1000.0))
            mean_km = float(np.mean(weekly_kms))
            if mean_km > 1.0 and len(weekly_kms) >= 4:
                anchors["weekly_km_cv_8w"] = float(np.std(weekly_kms, ddof=1) / mean_km)

    # 4. Latest load & recovery state
    if not load_df.empty and "date" in load_df.columns:
        ld = load_df.copy()
        ld["date"] = pd.to_datetime(ld["date"], errors="coerce")
        ld = ld.dropna(subset=["date"]).sort_values("date")
        ld = ld.loc[ld["date"] <= ref_ts]
        if not ld.empty:
            last = ld.iloc[-1]
            for src_col, dst_key in (
                ("ewma_acwr", "latest_acwr"),
                ("hrv_last_night_avg", "latest_hrv"),
                ("resting_hr", "latest_rhr"),
                ("rhr_delta_bpm", "latest_rhr_delta"),
                ("vo2max_running", "latest_vo2max"),
            ):
                if src_col in ld.columns and pd.notna(last.get(src_col)):
                    anchors[dst_key] = float(last[src_col])
            for src_col, dst_key in (
                ("acwr_zone", "latest_acwr_zone"),
                ("recovery_flag", "latest_recovery_flag"),
                ("hrv_status", "latest_hrv_status"),
            ):
                if src_col in ld.columns and pd.notna(last.get(src_col)):
                    anchors[dst_key] = str(last[src_col])

    return anchors


def generate_coach_diagnostics(
    activities_df: pd.DataFrame,
    load_df: pd.DataFrame,
    econ_df: pd.DataFrame,
    trail_df: pd.DataFrame,
    athlete: AthleteConfig,
    race_goal: RaceGoalConfig,
    as_of_date: date | None = None,
) -> CoachDiagnosticsReport:
    """Synthesize multi-year seasonal trends, recovery state, and 50K race readiness insights."""
    seasonal = compute_seasonal_trends(econ_df)
    anchors = compute_pace_hr_anchors(activities_df, load_df, econ_df, trail_df, athlete, as_of_date=as_of_date)
    ref_date = date.fromisoformat(anchors["as_of_date"])
    primary = race_goal.primary_race(as_of=ref_date)
    days_to_race = (primary.race_date - ref_date).days
    b1, b2, b3, _, _ = athlete.hr_zone_thresholds_bpm()

    insights: list[CoachInsight] = []

    # 1. Same-season Cool YoY EF(GAP) trend
    cool = seasonal.loc[seasonal["season"] == "Cool (Nov–Mar)"].sort_values("year")
    if len(cool) >= 2:
        prev_y = cool.iloc[-2]
        curr_y = cool.iloc[-1]
        if pd.notna(prev_y["ef_gap_med"]) and pd.notna(curr_y["ef_gap_med"]):
            pct_diff = (float(curr_y["ef_gap_med"]) - float(prev_y["ef_gap_med"])) / float(prev_y["ef_gap_med"]) * 100.0
            sev = "good" if pct_diff >= 0 else "info"
            insights.append(
                CoachInsight(
                    severity=sev,
                    category="長期有氧趨勢",
                    title=f"涼季（11–3月）有氧效率 EF(GAP)：{int(curr_y['year'])} 年 {curr_y['ef_gap_med']:.2f} vs {int(prev_y['year'])} 年 {prev_y['ef_gap_med']:.2f}（{pct_diff:+.1f}%）",
                    detail=(
                        f"排除夏季高溫干擾後，{int(curr_y['year'])} 涼季穩定有氧均速 {format_pace_str(curr_y['gap_pace_sec_med'])} "
                        f"@ {curr_y['hr_med']:.0f} bpm（心率漂移 {curr_y['drift_med']:.2f}%）。"
                    ),
                    action="維持 80% 以上 Z0–Z2 低強度累積，涼季是把 EF(GAP) 推回或突破歷年高點的最佳窗口。",
                )
            )

    # 2. Recovery & ACWR combined gate
    acwr = anchors.get("latest_acwr")
    rec_flag = str(anchors.get("latest_recovery_flag") or "").lower()
    hrv_status = anchors.get("latest_hrv_status")
    rhr = anchors.get("latest_rhr")
    rhr_delta = anchors.get("latest_rhr_delta")
    if acwr is not None:
        if rec_flag == "red" or acwr > 1.5:
            insights.append(
                CoachInsight(
                    severity="alert",
                    category="負荷與恢復警訊",
                    title=f"恢復紅燈／高負荷警示（ACWR {acwr:.2f}｜恢復燈號 {rec_flag.upper() or 'N/A'}）",
                    detail=f"HRV 狀態 {hrv_status or 'N/A'}，靜息心率 {rhr or 'N/A'} bpm。",
                    action="未來 48–72 小時強制降階為休息或 Z1 恢復跑，暫停高強度與長爬升。",
                )
            )
        elif rec_flag == "yellow" or str(hrv_status).upper() == "UNBALANCED":
            rhr_note = f"、RHR 較基線 {rhr_delta:+.1f} bpm" if rhr_delta is not None else ""
            insights.append(
                CoachInsight(
                    severity="warning",
                    category="負荷與恢復監控",
                    title=f"ACWR {acwr:.2f} 雖低，但恢復訊號偏黃燈（HRV {hrv_status or 'N/A'}{rhr_note}）",
                    detail="近期身體尚未完全恢復時，不宜因為 ACWR < 0.8 就立刻堆高強度課表。",
                    action="下週先以 Z1–Z2 有氧跑重建規律跑量，暫緩 Z4 閾值課表直到 HRV 回到 BALANCED。",
                )
            )
        else:
            insights.append(
                CoachInsight(
                    severity="good",
                    category="負荷與恢復監控",
                    title=f"訓練負荷與恢復狀態良好（ACWR {acwr:.2f}｜恢復燈號 {rec_flag.upper() or 'GREEN'}）",
                    detail="神經系統與心血管恢復均處於可承受漸進負荷的區間。",
                    action="可按目標週期安排一次長距離爬升與一次結構化節奏課表。",
                )
            )

    # 3. Weekly mileage consistency
    cv8 = anchors.get("weekly_km_cv_8w")
    wk4 = anchors.get("weekly_km_4w") or 0.0
    if cv8 is not None and cv8 > 0.45:
        insights.append(
            CoachInsight(
                severity="warning",
                category="週跑量穩定度",
                title=f"近 8 週跑量波動過大（變異係數 CV = {cv8:.2f}，近 4 週均量 {wk4:.1f} km/週）",
                detail="單週衝高後接低谷（大起大落）會讓肌腱與關節來不及建立穩定耐受度，容易在 50K 後半段出現抽筋或傷痛。",
                action="先鎖定每週固定 4 次出門跑、週跑量波動控制在 ±15% 內，比單週暴衝更重要。",
            )
        )

    # 4. Z2 Cardiac Drift audit
    z2_drift = anchors.get("z2_drift_med")
    z1_drift = anchors.get("z1_drift_med")
    if z2_drift is not None and z2_drift > 5.0:
        z1_str = f"（Z1 僅 {z1_drift:.2f}%）" if z1_drift is not None else ""
        insights.append(
            CoachInsight(
                severity="warning",
                category="有氧耐力穩定度",
                title=f"近 90 日 Z2 區間心率漂移偏高：{z2_drift:.2f}%（> 5% 門檻）{z1_str}",
                detail="Z1 非常穩固但進到 Z2 後半段心率開始上漂，代表長時間巡航的粒線體有氧耐久力還有明顯提升空間。",
                action=f"長距離跑前 60% 刻意壓在 Z1–Z2 低端（{b1}–{round((b2 + b3) / 2)} bpm），把長跑漂移壓回 <5%。",
            )
        )
    elif z2_drift is not None:
        insights.append(
            CoachInsight(
                severity="good",
                category="有氧耐力穩定度",
                title=f"Z2 有氧漂移表現穩固：{z2_drift:.2f}%（< 5% 標準）",
                detail="有氧系統在穩定配速下心血管解耦極低，具備良好的長距離巡航基礎。",
                action="可逐步把週末長跑時間拉長至 2.5–3.5 小時，強化越野後段抗疲勞能力。",
            )
        )

    # 5. %LTHR intensity distribution check
    easy_pct = anchors.get("easy_pct")
    gray_pct = anchors.get("gray_z3_pct")
    if easy_pct is not None and gray_pct is not None:
        if easy_pct < 78.0 or gray_pct > 12.0:
            insights.append(
                CoachInsight(
                    severity="info",
                    category="Jack Daniels 強度極化",
                    title=f"強度分布：低強度 Z0–Z2 佔 {easy_pct:.1f}%｜灰色 Z3 佔 {gray_pct:.1f}%",
                    detail="Z3 灰色地帶過多會增加中度疲勞，但對粒線體有氧底盤與乳酸閾值刺激的性價比偏低。",
                    action=f"輕鬆日確實放慢到 Z1–Z2（{b1}–{b3 - 1} bpm），把力氣留給週末爬升長跑。",
                )
            )
        else:
            insights.append(
                CoachInsight(
                    severity="good",
                    category="Jack Daniels 強度極化",
                    title=f"強度極化比例優秀：低強度 Z0–Z2 佔 {easy_pct:.1f}%（Z3 僅 {gray_pct:.1f}%）",
                    detail="符合耐力跑 80/20 原則，有助於累積大量跑量與爬升而不累積慢性疲勞。",
                    action="保持輕鬆跑嚴格控心率紀律。",
                )
            )

    # 6. Primary A-race readiness gap
    long_90 = anchors.get("longest_run_90d_km") or 0.0
    elev_4w = anchors.get("weekly_elev_4w") or 0.0
    if days_to_race >= 0:
        weeks_left = max(1, (days_to_race + 6) // 7)
        goal_suffix = f"（目標：{primary.goal_note}）" if primary.goal_note else ""
        insights.append(
            CoachInsight(
                severity="info",
                category="主目標備賽差距檢核",
                title=f"距離 {primary.race_date.isoformat()}「{primary.race_name}」還有 {days_to_race} 天（約 {weeks_left} 週）{goal_suffix}",
                detail=(
                    f"目標 {primary.distance_km:.0f} km / +{primary.elevation_gain_m:.0f} m；"
                    f"近 90 日最長單次跑步 {long_90:.1f} km，近 4 週平均週爬升 +{elev_4w:.0f} m。"
                ),
                action=(
                    f"需在賽前 3–5 週巔峰期累積至週爬升 +{primary.elevation_gain_m * 0.75:.0f}–{primary.elevation_gain_m * 0.90:.0f} m，"
                    "並完成至少 1–2 次週末「背靠背」（週六山徑 20–24 km + 週日疲勞腿 12–16 km）模擬。"
                ),
            )
        )

    return CoachDiagnosticsReport(
        as_of_date=ref_date,
        days_to_race=days_to_race,
        anchors=anchors,
        seasonal_trends=seasonal,
        insights=insights,
    )


def build_concise_reminders(
    report: CoachDiagnosticsReport,
    race_goal: RaceGoalConfig,
    as_of_date: date | None = None,
) -> list[dict[str, str]]:
    """Return 4-5 crisp, 1-line data-backed diagnostic reminders and actionable cues."""
    ref_date = as_of_date or report.as_of_date
    a = report.anchors
    reminders: list[dict[str, str]] = []

    # 1. 恢復與負荷狀態
    acwr = a.get("latest_acwr")
    rec_flag = str(a.get("latest_recovery_flag") or "green").lower()
    hrv_status = str(a.get("latest_hrv_status") or "N/A").upper()
    rhr_delta = a.get("latest_rhr_delta")
    rhr_text = f"、RHR 較基線 {rhr_delta:+.1f} bpm" if rhr_delta is not None else ""
    if rec_flag == "red" or (acwr is not None and acwr > 1.5):
        reminders.append(
            {
                "icon": "🔴",
                "severity": "alert",
                "tag": "恢復警示",
                "summary": f"ACWR {acwr:.2f} / HRV {hrv_status}{rhr_text}，處於過度負荷區間。",
                "action": "未來 48–72h 嚴格降階為休息或 Z1 恢復跑，暫停高強度與大爬升。",
            }
        )
    elif rec_flag == "yellow" or hrv_status == "UNBALANCED":
        acwr_txt = f"{acwr:.2f}" if acwr is not None else "N/A"
        reminders.append(
            {
                "icon": "🟡",
                "severity": "warning",
                "tag": "恢復偏黃",
                "summary": f"ACWR 僅 {acwr_txt} 但 HRV {hrv_status}{rhr_text}，身體尚未完全回滿。",
                "action": "下週先守 Z1–Z2 打底，暫緩 Z4 閾值課表直到 HRV 回到 BALANCED。",
            }
        )
    else:
        acwr_txt = f"{acwr:.2f}" if acwr is not None else "N/A"
        reminders.append(
            {
                "icon": "🟢",
                "severity": "good",
                "tag": "恢復綠燈",
                "summary": f"ACWR {acwr_txt} / HRV {hrv_status}，神經與心血管恢復良好。",
                "action": "本週可按目標正常安排週末山徑爬升與質課表。",
            }
        )

    # 2. 有氧效率與 Z2 心率漂移
    z2_drift = a.get("z2_drift_med")
    z1_drift = a.get("z1_drift_med")
    z2_pace = format_pace_str(a.get("z2_gap_pace_sec") or 335.0)
    if z2_drift is not None and z2_drift > 5.0:
        z1_note = f"（Z1 僅 {z1_drift:.1f}%）" if z1_drift is not None else ""
        reminders.append(
            {
                "icon": "💓",
                "severity": "warning",
                "tag": "有氧漂移偏高",
                "summary": f"近 90 日 Z2 漂移中位數 {z2_drift:.1f}% > 5%{z1_note}，目前 Z2 基準 {z2_pace}。",
                "action": "長跑前 60% 刻意壓在 Z1–Z2 低端，避免後半程心率失控上飄。",
            }
        )
    elif z2_drift is not None:
        reminders.append(
            {
                "icon": "💓",
                "severity": "good",
                "tag": "有氧底盤穩固",
                "summary": f"近 90 日 Z2 漂移僅 {z2_drift:.1f}%（基準 GAP {z2_pace}），心血管解耦極低。",
                "action": "可循序拉長週末單次長距離至 2.5–3.5 小時。",
            }
        )

    # 3. 週跑量規律與極化比例
    cv8 = a.get("weekly_km_cv_8w")
    wk4 = a.get("weekly_km_4w") or 0.0
    easy_pct = a.get("easy_pct")
    gray_pct = a.get("gray_z3_pct")
    if (cv8 is not None and cv8 > 0.45) or (easy_pct is not None and easy_pct < 78.0):
        parts: list[str] = []
        if cv8 is not None and cv8 > 0.45:
            parts.append(f"8 週跑量波動大 (CV {cv8:.2f}，近 4 週均 {wk4:.1f} km/週)")
        if easy_pct is not None and easy_pct < 78.0:
            z3_txt = f"、Z3 灰區 {gray_pct:.1f}%" if gray_pct is not None else ""
            parts.append(f"低強度僅 {easy_pct:.1f}%{z3_txt}")
        reminders.append(
            {
                "icon": "📊",
                "severity": "warning",
                "tag": "課表紀律修正",
                "summary": "；".join(parts) + "。",
                "action": f"鎖定每週 {race_goal.schedule.run_days_per_week} 跑、週量變動 ≤±15%，輕鬆日確實壓進 Z1–Z2。",
            }
        )
    elif easy_pct is not None:
        reminders.append(
            {
                "icon": "📊",
                "severity": "good",
                "tag": "強度比例達標",
                "summary": f"近 4 週均量 {wk4:.1f} km、低強度佔 {easy_pct:.1f}%（Z3 灰區 {gray_pct or 0:.1f}%）。",
                "action": "維持 80/20 低強度紀律，將體力留給週末關鍵爬升課。",
            }
        )

    # 4. 近期 B/C 賽事銜接
    next_sec = race_goal.next_secondary_race(ref_date, window_before_days=45, window_after_days=7)
    if next_sec is not None:
        b_days = (next_sec.race_date - ref_date).days
        prio_label = "B 次目標" if next_sec.normalized_priority() == "B" else "C 測試賽"
        note_str = f"｜目標：{next_sec.goal_note}" if next_sec.goal_note else ""
        timing_str = f"倒數 {b_days} 天" if b_days >= 0 else f"賽後第 {-b_days} 天"
        reminders.append(
            {
                "icon": "🏁",
                "severity": "info",
                "tag": f"{prio_label}銜接",
                "summary": f"{next_sec.race_date.isoformat()}「{next_sec.race_name}」({next_sec.distance_km:.1f} km，{timing_str}){note_str}。",
                "action": "將依優先級自動調整賽前減量與賽後保護，避免傷害銜接主賽事。",
            }
        )

    # 5. 主目標 A-Race 備賽差距
    primary = race_goal.primary_race(as_of=ref_date)
    p_days = (primary.race_date - ref_date).days
    elev_4w = a.get("weekly_elev_4w") or 0.0
    long_90 = a.get("longest_run_90d_km") or 0.0
    if p_days >= 0:
        goal_txt = f"｜目標：{primary.goal_note}" if primary.goal_note else ""
        reminders.append(
            {
                "icon": "⛰️",
                "severity": "info",
                "tag": "A 主目標差距",
                "summary": (
                    f"{primary.race_date.isoformat()}「{primary.race_name}」倒數 {p_days} 天"
                    f"（近 4 週均爬升 +{elev_4w:.0f} m vs 賽事 +{primary.elevation_gain_m:.0f} m；90 日最長 {long_90:.1f} km{goal_txt}）。"
                ),
                "action": f"巔峰期週爬升需推至 +{primary.elevation_gain_m * 0.75:.0f} m 以上並跑 1–2 次週末背靠背。",
            }
        )

    return reminders[:5]
