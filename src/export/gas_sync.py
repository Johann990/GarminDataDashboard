"""Track B exporter: sends PII/GPS-free summary tables to Google Apps Script / Sheets."""

from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.coach import (
    build_concise_reminders,
    build_post_race_review,
    build_today_action_card,
    build_weekly_compliance,
    generate_coach_diagnostics,
)
from src.config import Settings
from src.fetch.rate_limit import write_bytes_atomic
from src.viz.dashboard import compute_kpi_cards
from src.viz.theme import format_pace_str


@dataclass
class GasSyncResult:
    """Outcome of exporting CSV snapshots and optionally pushing to GAS Web App."""

    csv_paths: list[Path]
    pushed: bool
    response: dict[str, Any] | None
    row_counts: dict[str, int]


def _read_parquet_or_empty(path: Path) -> pd.DataFrame:
    if path.is_file():
        return pd.read_parquet(path, engine="pyarrow")
    return pd.DataFrame()


def _sanitize_scalar(value: Any, decimals: int = 2) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (bool,)):
        return bool(value)
    if isinstance(value, (int,)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(float(value), decimals)
    if hasattr(value, "item"):
        try:
            return _sanitize_scalar(value.item(), decimals=decimals)
        except Exception:
            pass
    return str(value)


def _format_duration_hm(seconds: Any) -> str:
    """Format duration as `Xh Ym` or `Xm` (avoids Google Sheets auto-date parsing)."""
    if seconds is None or pd.isna(seconds):
        return "—"
    try:
        total_min = round(float(seconds) / 60.0)
    except (TypeError, ValueError):
        return "—"
    if total_min <= 0:
        return "—"
    hours, mins = divmod(total_min, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def _format_time_per_1000m(vam_mph: Any) -> str:
    """Convert uphill VAM (m/h) into intuitive time per +1,000 m climb."""
    if vam_mph is None or pd.isna(vam_mph):
        return "—"
    try:
        vam = float(vam_mph)
    except (TypeError, ValueError):
        return "—"
    if vam < 100.0:
        return "—"
    return _format_duration_hm((1000.0 / vam) * 3600.0)


def _trail_category_zh(act_type: Any) -> str:
    key = str(act_type or "").strip().lower()
    if key == "trail_running":
        return "🏔️ 越野跑"
    if key == "hiking":
        return "🥾 登山健行"
    if key == "walking":
        return "🚶 健走"
    return "🛣️ 丘陵跑"


def _trail_difficulty_label(density: Any) -> str:
    if density is None or pd.isna(density):
        return "🟢 緩坡丘陵"
    val = float(density)
    if val >= 100.0:
        return "🔴 百岳/極陡"
    if val >= 60.0:
        return "🟠 陡峭山徑"
    if val >= 30.0:
        return "🟡 中階山徑"
    return "🟢 緩坡丘陵"


def _downhill_impact_label(load: Any) -> str:
    if load is None or pd.isna(load):
        return "—"
    val = float(load)
    if val >= 300.0:
        return "🔴 高衝擊"
    if val >= 150.0:
        return "🟡 中衝擊"
    if val > 0.0:
        return "🟢 低衝擊"
    return "—"


def _uphill_fatigue_label(drift: Any) -> str:
    if drift is None or pd.isna(drift):
        return "—"
    val = float(drift)
    if val > 8.0:
        return "🔴 明顯掉速"
    if val > 3.0:
        return "🟡 略衰退"
    return "🟢 穩健"


def _df_to_sheet_dict(df: pd.DataFrame, headers: list[str], decimals: int = 2) -> dict[str, Any]:
    if df.empty:
        return {"headers": headers, "rows": []}
    rows: list[list[Any]] = []
    for record in df[headers].to_dict(orient="records"):
        rows.append([_sanitize_scalar(record.get(col), decimals=decimals) for col in headers])
    return {"headers": headers, "rows": rows}


def build_gas_payload(
    settings: Settings,
    daily_limit: int = 180,
    economy_limit: int = 150,
    trail_limit: int = 150,
) -> dict[str, Any]:
    """Build a strict allowlist, GPS-free JSON payload from Phase 4 Parquet outputs."""
    acts_df = _read_parquet_or_empty(settings.processed_dir / "activities.parquet")
    load_df = _read_parquet_or_empty(settings.processed_dir / "metrics_daily_load_recovery.parquet")
    econ_df = _read_parquet_or_empty(settings.processed_dir / "metrics_running_economy.parquet")
    trail_df = _read_parquet_or_empty(settings.processed_dir / "metrics_trail_summary.parquet")
    insights_df = _read_parquet_or_empty(settings.processed_dir / "coach_insights.parquet")
    weekly_plan_df = _read_parquet_or_empty(settings.processed_dir / "coach_weekly_plan.parquet")

    # 1. Daily_Summary (latest N calendar days)
    daily_headers = [
        "date",
        "activity_count",
        "daily_load",
        "ewma_acute_load",
        "ewma_chronic_load",
        "ewma_acwr",
        "acwr_zone",
        "garmin_acwr",
        "resting_hr",
        "rhr_7d_baseline",
        "rhr_delta_bpm",
        "hrv_last_night_avg",
        "hrv_7d_avg",
        "hrv_status",
        "hrv_zscore",
        "sleep_hours",
        "sleep_score",
        "readiness_score",
        "vo2max_running",
        "recovery_flag",
    ]
    if not load_df.empty and "date" in load_df.columns:
        d_view = load_df.copy()
        d_view["date"] = pd.to_datetime(d_view["date"], errors="coerce")
        d_view = d_view.dropna(subset=["date"]).sort_values("date").tail(daily_limit).copy()
        d_view["date"] = d_view["date"].dt.strftime("%Y-%m-%d")
        for col in daily_headers:
            if col not in d_view.columns:
                d_view[col] = None
        daily_sheet = _df_to_sheet_dict(d_view, daily_headers, decimals=2)
    else:
        daily_sheet = {"headers": daily_headers, "rows": []}

    # 2. Running_Economy (latest N running sessions)
    econ_headers = [
        "date",
        "activity_type",
        "distance_km",
        "moving_min",
        "avg_hr_bpm",
        "actual_pace_str",
        "gap_pace_str",
        "ef_speed",
        "ef_gap",
        "ef_power",
        "cardiac_drift_pct",
        "is_steady_aerobic",
        "avg_cadence_spm",
        "avg_gct_ms",
        "avg_vo_mm",
        "gct_drift_ms",
        "z2_pct",
        "z4_pct",
        "z5_pct",
    ]
    if not econ_df.empty and "date" in econ_df.columns:
        e_view = econ_df.copy()
        e_view["date"] = pd.to_datetime(e_view["date"], errors="coerce")
        e_view = e_view.dropna(subset=["date"]).sort_values("date").tail(economy_limit).copy()
        e_view["date"] = e_view["date"].dt.strftime("%Y-%m-%d")
        e_view["distance_km"] = pd.to_numeric(e_view.get("distance_m"), errors="coerce") / 1000.0
        e_view["moving_min"] = pd.to_numeric(e_view.get("moving_sec"), errors="coerce") / 60.0
        e_view["actual_pace_str"] = e_view["avg_pace_sec_per_km"].apply(format_pace_str)
        e_view["gap_pace_str"] = e_view["avg_gap_pace_sec_per_km"].apply(format_pace_str)
        for col in econ_headers:
            if col not in e_view.columns:
                e_view[col] = None
        econ_sheet = _df_to_sheet_dict(e_view, econ_headers, decimals=2)
    else:
        econ_sheet = {"headers": econ_headers, "rows": []}

    # 3. Trail_GAP (hilly >=100m or trail/hiking)
    trail_headers = [
        "date",
        "activity_type",
        "category_zh",
        "activity_name",
        "distance_km",
        "eq_flat_km",
        "moving_time_str",
        "elevation_gain_m",
        "elevation_loss_m",
        "elev_density_m_per_km",
        "difficulty_label",
        "actual_pace_str",
        "gap_pace_str",
        "gap_pace_gain_sec_per_km",
        "uphill_vam_mph",
        "time_per_1000m_str",
        "downhill_eccentric_load",
        "downhill_impact_label",
        "uphill_fatigue_drift_pct",
        "uphill_fatigue_label",
        "uphill_avg_hr",
        "downhill_avg_hr",
    ]
    if not trail_df.empty and "date" in trail_df.columns:
        t_view = trail_df.copy()
        elev = pd.to_numeric(t_view.get("elevation_gain_m"), errors="coerce").fillna(0.0)
        is_hilly = (elev >= 100.0) | t_view["activity_type"].isin(["trail_running", "hiking"])
        t_view = t_view.loc[is_hilly].copy()
        if t_view.empty:
            t_view = trail_df.copy()
        t_view["date"] = pd.to_datetime(t_view["date"], errors="coerce")
        t_view = t_view.dropna(subset=["date"]).sort_values("date").tail(trail_limit).copy()
        t_view["date"] = t_view["date"].dt.strftime("%Y-%m-%d")

        if (
            not acts_df.empty
            and "activity_id" in acts_df.columns
            and "activity_name" in acts_df.columns
            and "activity_id" in t_view.columns
        ):
            name_map = dict(
                zip(
                    acts_df["activity_id"].astype(str),
                    acts_df["activity_name"].fillna("").astype(str),
                )
            )
            t_view["activity_name"] = t_view["activity_id"].astype(str).map(name_map).fillna("")
        else:
            t_view["activity_name"] = ""

        t_view["category_zh"] = t_view["activity_type"].apply(_trail_category_zh)
        dist_km = pd.to_numeric(t_view.get("distance_m"), errors="coerce") / 1000.0
        gain_m = pd.to_numeric(t_view.get("elevation_gain_m"), errors="coerce").fillna(0.0)
        t_view["distance_km"] = dist_km

        if "equivalent_flat_distance_m" in t_view.columns:
            eq_series = pd.to_numeric(t_view["equivalent_flat_distance_m"], errors="coerce") / 1000.0
            t_view["eq_flat_km"] = eq_series.fillna(dist_km + (gain_m / 1000.0) * 8.0)
        else:
            t_view["eq_flat_km"] = dist_km + (gain_m / 1000.0) * 8.0

        t_view["moving_time_str"] = (
            t_view["moving_sec"].apply(_format_duration_hm)
            if "moving_sec" in t_view.columns
            else "—"
        )
        t_view["elev_density_m_per_km"] = gain_m / dist_km.clip(lower=0.5)
        t_view["difficulty_label"] = t_view["elev_density_m_per_km"].apply(_trail_difficulty_label)
        t_view["actual_pace_str"] = t_view["avg_pace_sec_per_km"].apply(format_pace_str)
        t_view["gap_pace_str"] = t_view["avg_gap_pace_sec_per_km"].apply(format_pace_str)
        t_view["time_per_1000m_str"] = (
            t_view["uphill_vam_mph"].apply(_format_time_per_1000m)
            if "uphill_vam_mph" in t_view.columns
            else "—"
        )
        t_view["downhill_impact_label"] = (
            t_view["downhill_eccentric_load"].apply(_downhill_impact_label)
            if "downhill_eccentric_load" in t_view.columns
            else "—"
        )
        t_view["uphill_fatigue_label"] = (
            t_view["uphill_fatigue_drift_pct"].apply(_uphill_fatigue_label)
            if "uphill_fatigue_drift_pct" in t_view.columns
            else "—"
        )
        for col in trail_headers:
            if col not in t_view.columns:
                t_view[col] = None
        trail_sheet = _df_to_sheet_dict(t_view, trail_headers, decimals=1)
    else:
        trail_sheet = {"headers": trail_headers, "rows": []}

    # 4. Coach_Insights
    insight_headers = ["as_of_date", "severity", "category", "title", "detail", "action"]
    if not insights_df.empty:
        for col in insight_headers:
            if col not in insights_df.columns:
                insights_df[col] = None
        insights_sheet = _df_to_sheet_dict(insights_df, insight_headers, decimals=2)
    else:
        insights_sheet = {"headers": insight_headers, "rows": []}

    # 5. Weekly_Plan
    plan_headers = [
        "date",
        "weekday",
        "session_type",
        "workout_title",
        "target_km",
        "target_elev_m",
        "hr_zone",
        "hr_bpm_range",
        "target_gap_pace",
        "auto_reg_status",
        "rationale",
    ]
    if not weekly_plan_df.empty:
        for col in plan_headers:
            if col not in weekly_plan_df.columns:
                weekly_plan_df[col] = None
        plan_sheet = _df_to_sheet_dict(weekly_plan_df, plan_headers, decimals=1)
    else:
        plan_sheet = {"headers": plan_headers, "rows": []}

    # Reference date from load_df (or today)
    ref_date = date.today()
    if not load_df.empty and "date" in load_df.columns:
        valid_dates = pd.to_datetime(load_df["date"], errors="coerce").dropna()
        if not valid_dates.empty:
            ref_date = valid_dates.max().date()

    # 6. Race_Calendar (sorted chronologically)
    race_headers = [
        "priority",
        "priority_label",
        "race_date",
        "days_to_race",
        "race_name",
        "distance_km",
        "elevation_gain_m",
        "goal_note",
    ]
    prio_labels = {"A": "🏆 A 主目標", "B": "🏁 B 次目標", "C": "🧪 C 測試賽"}
    sorted_races = sorted(
        settings.race_goal.all_races(),
        key=lambda r: (r.race_date, r.normalized_priority()),
    )
    race_rows: list[list[Any]] = []
    for ev in sorted_races:
        prio = ev.normalized_priority()
        days_left = (ev.race_date - ref_date).days
        race_rows.append(
            [
                prio,
                prio_labels.get(prio, "🏁 B 次目標"),
                ev.race_date.isoformat(),
                int(days_left),
                str(ev.race_name),
                _sanitize_scalar(float(ev.distance_km), decimals=1),
                _sanitize_scalar(float(ev.elevation_gain_m), decimals=0),
                str(ev.goal_note or ""),
            ]
        )
    race_calendar_sheet = {"headers": race_headers, "rows": race_rows}

    # 7. Coach_Reminders (4-5 crisp 1-line targeted diagnostic bullets)
    reminder_headers = ["icon", "severity", "tag", "summary", "action"]
    diag = generate_coach_diagnostics(
        activities_df=acts_df,
        load_df=load_df,
        econ_df=econ_df,
        trail_df=trail_df,
        athlete=settings.athlete,
        race_goal=settings.race_goal,
        as_of_date=ref_date,
    )
    reminders_list = build_concise_reminders(diag, settings.race_goal, as_of_date=ref_date)
    reminder_rows = [
        [
            str(r.get("icon") or ""),
            str(r.get("severity") or "info"),
            str(r.get("tag") or ""),
            str(r.get("summary") or ""),
            str(r.get("action") or ""),
        ]
        for r in reminders_list
    ]
    reminders_sheet = {"headers": reminder_headers, "rows": reminder_rows}

    # 8. Race_Pacing (primary A-race summary + upcoming B/C race A/B/C tiers & splits)
    pacing_headers = ["section", "race_name", "label", "pace", "hr_target", "finish_or_cue"]
    pacing_rows: list[list[Any]] = []
    pacing_path = settings.processed_dir / "coach_race_pacing.json"
    if pacing_path.is_file():
        try:
            pacing_blob = json.loads(pacing_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pacing_blob = {}
        if isinstance(pacing_blob, dict):
            a_pac = pacing_blob.get("pacing")
            if isinstance(a_pac, dict):
                pacing_rows.append(
                    [
                        "A_SUMMARY",
                        str(a_pac.get("race_name") or settings.race_goal.race_name),
                        "主目標估算",
                        str(a_pac.get("target_flat_gap_pace") or "—"),
                        f"前段上坡 ≤{a_pac.get('early_hr_cap_bpm', '')} bpm",
                        f"預估 {a_pac.get('est_time_range', '—')}｜補給 {a_pac.get('carb_target', '')}",
                    ]
                )
            b_pac = pacing_blob.get("b_race_pacing")
            if isinstance(b_pac, dict):
                b_name = str(b_pac.get("race_name") or "")
                for tier in b_pac.get("tiers") or []:
                    if isinstance(tier, dict):
                        pacing_rows.append(
                            [
                                "B_TIER",
                                b_name,
                                str(tier.get("tier") or ""),
                                str(tier.get("pace_str") or ""),
                                str(tier.get("hr_range") or ""),
                                f"預估 {tier.get('finish_time_str') or ''}",
                            ]
                        )
                for sp in b_pac.get("splits") or []:
                    if isinstance(sp, dict):
                        pacing_rows.append(
                            [
                                "B_SPLIT",
                                b_name,
                                str(sp.get("segment") or ""),
                                str(sp.get("pace") or ""),
                                str(sp.get("hr_cap") or ""),
                                str(sp.get("cue") or ""),
                            ]
                        )
    pacing_sheet = {"headers": pacing_headers, "rows": pacing_rows}

    # 9. Daily_Brief (Today Action Card + Weekly Compliance + Race-Only Auto-Review)
    brief_headers = ["section", "key", "label", "value", "sub"]
    brief_rows: list[list[Any]] = []
    live_today = date.today()
    today_card = build_today_action_card(load_df, weekly_plan_df, today_date=live_today)
    for k in (
        "today_iso",
        "status_icon",
        "status_label",
        "status_tone",
        "status_detail",
        "workout_date",
        "workout_weekday",
        "workout_title",
        "hr_zone",
        "hr_bpm_range",
        "target_gap_pace",
        "rationale",
    ):
        brief_rows.append(["TODAY", k, k, str(today_card.get(k) or ""), ""])

    comp = build_weekly_compliance(acts_df, weekly_plan_df, settings.race_goal, today_date=live_today)
    for k in (
        "week_label",
        "actual_run_km",
        "target_km",
        "km_pct",
        "actual_elev_m",
        "target_elev_m",
        "elev_pct",
        "actual_run_count",
        "target_run_days",
        "run_load",
        "cross_load",
        "cross_load_pct",
        "cross_types_str",
    ):
        brief_rows.append(["WEEKLY", k, k, _sanitize_scalar(comp.get(k), decimals=1), ""])

    race_rev = build_post_race_review(
        acts_df, econ_df, trail_df, settings.race_goal, settings.athlete, as_of_date=live_today
    )
    if race_rev is not None:
        for k in (
            "race_name",
            "race_date",
            "actual_km",
            "elev_m",
            "duration_str",
            "actual_pace_str",
            "gap_pace_str",
            "avg_hr_bpm",
            "ef_gap",
            "cardiac_drift_pct",
            "verdict",
        ):
            val = race_rev.get(k)
            brief_rows.append(["RACE_REVIEW", k, k, _sanitize_scalar(val, decimals=2) if val is not None else "", ""])
    brief_sheet = {"headers": brief_headers, "rows": brief_rows}

    kpis = compute_kpi_cards(load_df, econ_df, trail_df, settings.athlete)
    b1, b2, b3, b4, b5 = settings.athlete.hr_zone_thresholds_bpm()

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "lthr_bpm": settings.athlete.lthr_bpm,
            "max_hr_bpm": settings.athlete.max_hr_bpm,
            "resting_hr_bpm": settings.athlete.resting_hr_bpm,
            "hr_zone_thresholds_bpm": [b1, b2, b3, b4, b5],
            "race_name": settings.race_goal.race_name,
            "race_date": settings.race_goal.race_date.isoformat(),
            "gps_included": False,
        },
        "kpis": kpis,
        "sheets": {
            "Daily_Summary": daily_sheet,
            "Running_Economy": econ_sheet,
            "Trail_GAP": trail_sheet,
            "Coach_Insights": insights_sheet,
            "Weekly_Plan": plan_sheet,
            "Race_Calendar": race_calendar_sheet,
            "Coach_Reminders": reminders_sheet,
            "Race_Pacing": pacing_sheet,
            "Daily_Brief": brief_sheet,
        },
    }


def export_sheets_csv(payload: dict[str, Any], out_dir: Path) -> list[Path]:
    """Write UTF-8-SIG CSV snapshots for each summary sheet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for sheet_name, sheet_data in payload.get("sheets", {}).items():
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(sheet_data.get("headers", []))
        for row in sheet_data.get("rows", []):
            writer.writerow(["" if val is None else val for val in row])
        target = out_dir / f"{sheet_name}.csv"
        write_bytes_atomic(target, buf.getvalue().encode("utf-8-sig"))
        written.append(target)
    return written


def push_payload_to_gas(
    payload: dict[str, Any],
    webhook_url: str,
    sync_secret: str,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """POST the de-identified JSON payload to a deployed Google Apps Script Web App."""
    if not webhook_url or not webhook_url.strip():
        raise ValueError("GAS_WEBHOOK_URL 尚未設定。")
    if not sync_secret or not sync_secret.strip():
        raise ValueError("GAS_SYNC_SECRET 尚未設定。")

    body = {"secret": sync_secret.strip(), **payload}
    resp = requests.post(
        webhook_url.strip(),
        json=body,
        timeout=timeout,
        allow_redirects=True,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"GAS Webhook HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"GAS Webhook 未回傳有效 JSON（請檢查 Web App 部署權限是否設為「任何人」）：{resp.text[:200]}") from exc
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(f"GAS Webhook 回報錯誤：{data}")
    return data


def sync_to_gas(
    settings: Settings,
    export_csv: bool = True,
    push: bool = True,
    daily_limit: int = 180,
    economy_limit: int = 150,
    trail_limit: int = 150,
) -> GasSyncResult:
    """Export summary CSVs and optionally push to the configured Google Apps Script Web App."""
    payload = build_gas_payload(
        settings=settings,
        daily_limit=daily_limit,
        economy_limit=economy_limit,
        trail_limit=trail_limit,
    )

    csv_paths: list[Path] = []
    if export_csv:
        csv_paths = export_sheets_csv(payload, settings.reports_dir / "sheets_export")

    pushed = False
    response: dict[str, Any] | None = None
    if push:
        if not settings.gas_webhook_url or not settings.gas_sync_secret:
            raise ValueError(
                "尚未設定 GAS_WEBHOOK_URL 或 GAS_SYNC_SECRET，請先依 gas/SETUP_GUIDE.md 完成設定，或改用 --export-only。"
            )
        response = push_payload_to_gas(
            payload=payload,
            webhook_url=settings.gas_webhook_url,
            sync_secret=settings.gas_sync_secret,
        )
        pushed = True

    row_counts = {
        name: len(data.get("rows", []))
        for name, data in payload.get("sheets", {}).items()
    }
    return GasSyncResult(
        csv_paths=csv_paths,
        pushed=pushed,
        response=response,
        row_counts=row_counts,
    )
