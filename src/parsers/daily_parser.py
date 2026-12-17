"""Offline parser for raw Garmin Connect daily health JSON snapshots."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import Settings
from src.parsers.cleaning import write_parquet_atomic

logger = logging.getLogger(__name__)

DAILY_COLUMNS: tuple[str, ...] = (
    "date",
    "resting_hr",
    "rhr_7d_avg",
    "steps",
    "active_kcal",
    "avg_stress",
    "max_stress",
    "body_battery_high",
    "body_battery_low",
    "body_battery_wake",
    "body_battery_charged",
    "body_battery_drained",
    "moderate_intensity_min",
    "vigorous_intensity_min",
    "hrv_last_night_avg",
    "hrv_last_night_5min_high",
    "hrv_weekly_avg",
    "hrv_baseline_low",
    "hrv_baseline_balanced_low",
    "hrv_baseline_balanced_upper",
    "hrv_status",
    "sleep_total_sec",
    "sleep_deep_sec",
    "sleep_light_sec",
    "sleep_rem_sec",
    "sleep_awake_sec",
    "sleep_score",
    "sleep_score_qualifier",
    "sleep_avg_hr",
    "sleep_avg_stress",
    "sleep_avg_respiration",
    "readiness_score",
    "readiness_level",
    "recovery_time_min",
    "garmin_acute_load",
    "garmin_chronic_load",
    "garmin_acwr",
    "garmin_acwr_status",
    "garmin_load_tunnel_min",
    "garmin_load_tunnel_max",
    "training_status",
    "vo2max_running",
    "vo2max_cycling",
    "monthly_load_aerobic_low",
    "monthly_load_aerobic_high",
    "monthly_load_anaerobic",
    "heat_acclimation_pct",
    "altitude_acclimation",
)


@dataclass
class DailyBuildResult:
    """Summary of offline daily wellness Parquet build."""

    files_found: int = 0
    rows_written: int = 0
    output_path: Path = Path("data/processed/daily_wellness.parquet")
    errors: list[str] = field(default_factory=list)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _select_primary_device_entry(mapping: Any) -> dict[str, Any]:
    if not isinstance(mapping, dict) or not mapping:
        return {}
    for entry in mapping.values():
        if isinstance(entry, dict) and entry.get("primaryTrainingDevice") is True:
            return entry
    for entry in mapping.values():
        if isinstance(entry, dict):
            return entry
    return {}


def _select_wakeup_readiness(readiness_list: Any) -> dict[str, Any]:
    if isinstance(readiness_list, dict):
        return readiness_list
    if not isinstance(readiness_list, list) or not readiness_list:
        return {}
    for item in readiness_list:
        if isinstance(item, dict) and item.get("inputContext") == "AFTER_WAKEUP_RESET":
            return item
    for item in readiness_list:
        if isinstance(item, dict):
            return item
    return {}


def _extract_rhr(rhr_payload: Any, stats: dict[str, Any]) -> float | None:
    rhr_dict = _as_dict(rhr_payload)
    metrics_map = _as_dict(_as_dict(rhr_dict.get("allMetrics")).get("metricsMap"))
    wellness_rhr = metrics_map.get("WELLNESS_RESTING_HEART_RATE")
    if isinstance(wellness_rhr, list) and wellness_rhr:
        first = _as_dict(wellness_rhr[0])
        val = _as_float(first.get("value"))
        if val is not None:
            return val
    return _as_float(stats.get("restingHeartRate"))


def parse_daily_file(path: Path) -> dict[str, Any]:
    """Parse one `data/raw/daily/YYYY-MM-DD.json` file into a flat wellness record."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: expected JSON object at top level")

    date_str = _as_str(raw.get("date")) or path.stem
    stats = _as_dict(raw.get("stats"))
    hrv_summary = _as_dict(_as_dict(raw.get("hrv")).get("hrvSummary"))
    hrv_baseline = _as_dict(hrv_summary.get("baseline"))

    sleep_dto = _as_dict(_as_dict(raw.get("sleep")).get("dailySleepDTO"))
    sleep_overall = _as_dict(_as_dict(sleep_dto.get("sleepScores")).get("overall"))

    readiness = _select_wakeup_readiness(raw.get("training_readiness"))

    training_status_root = _as_dict(raw.get("training_status"))
    latest_ts_map = _as_dict(
        _as_dict(training_status_root.get("mostRecentTrainingStatus")).get("latestTrainingStatusData")
    )
    ts_entry = _select_primary_device_entry(latest_ts_map)
    acute_load_dto = _as_dict(ts_entry.get("acuteTrainingLoadDTO"))

    load_balance_map = _as_dict(
        _as_dict(training_status_root.get("mostRecentTrainingLoadBalance")).get(
            "metricsTrainingLoadBalanceDTOMap"
        )
    )
    lb_entry = _select_primary_device_entry(load_balance_map)

    vo2max_root = _as_dict(training_status_root.get("mostRecentVO2Max"))
    vo2_generic = _as_dict(vo2max_root.get("generic"))
    vo2_cycling = _as_dict(vo2max_root.get("cycling"))
    heat_alt = _as_dict(vo2max_root.get("heatAltitudeAcclimation"))
    if not heat_alt:
        heat_alt = _as_dict(training_status_root.get("heatAltitudeAcclimationDTO"))

    return {
        "date": date_str,
        "resting_hr": _extract_rhr(raw.get("rhr"), stats),
        "rhr_7d_avg": _as_float(stats.get("lastSevenDaysAvgRestingHeartRate")),
        "steps": _as_float(stats.get("totalSteps")),
        "active_kcal": _as_float(stats.get("activeKilocalories")),
        "avg_stress": _as_float(stats.get("averageStressLevel")),
        "max_stress": _as_float(stats.get("maxStressLevel")),
        "body_battery_high": _as_float(stats.get("bodyBatteryHighestValue")),
        "body_battery_low": _as_float(stats.get("bodyBatteryLowestValue")),
        "body_battery_wake": _as_float(stats.get("bodyBatteryAtWakeTime")),
        "body_battery_charged": _as_float(stats.get("bodyBatteryChargedValue")),
        "body_battery_drained": _as_float(stats.get("bodyBatteryDrainedValue")),
        "moderate_intensity_min": _as_float(stats.get("moderateIntensityMinutes")),
        "vigorous_intensity_min": _as_float(stats.get("vigorousIntensityMinutes")),
        "hrv_last_night_avg": _as_float(hrv_summary.get("lastNightAvg")),
        "hrv_last_night_5min_high": _as_float(hrv_summary.get("lastNight5MinHigh")),
        "hrv_weekly_avg": _as_float(hrv_summary.get("weeklyAvg")),
        "hrv_baseline_low": _as_float(hrv_baseline.get("lowUpper")),
        "hrv_baseline_balanced_low": _as_float(hrv_baseline.get("balancedLow")),
        "hrv_baseline_balanced_upper": _as_float(hrv_baseline.get("balancedUpper")),
        "hrv_status": _as_str(hrv_summary.get("status")),
        "sleep_total_sec": _as_float(sleep_dto.get("sleepTimeSeconds")),
        "sleep_deep_sec": _as_float(sleep_dto.get("deepSleepSeconds")),
        "sleep_light_sec": _as_float(sleep_dto.get("lightSleepSeconds")),
        "sleep_rem_sec": _as_float(sleep_dto.get("remSleepSeconds")),
        "sleep_awake_sec": _as_float(sleep_dto.get("awakeSleepSeconds")),
        "sleep_score": _as_float(sleep_overall.get("value")),
        "sleep_score_qualifier": _as_str(sleep_overall.get("qualifierKey")),
        "sleep_avg_hr": _as_float(sleep_dto.get("avgHeartRate")),
        "sleep_avg_stress": _as_float(sleep_dto.get("avgSleepStress")),
        "sleep_avg_respiration": _as_float(sleep_dto.get("averageRespirationValue")),
        "readiness_score": _as_float(readiness.get("score")),
        "readiness_level": _as_str(readiness.get("level")),
        "recovery_time_min": _as_float(readiness.get("recoveryTime")),
        "garmin_acute_load": _as_float(acute_load_dto.get("dailyTrainingLoadAcute")),
        "garmin_chronic_load": _as_float(acute_load_dto.get("dailyTrainingLoadChronic")),
        "garmin_acwr": _as_float(acute_load_dto.get("dailyAcuteChronicWorkloadRatio")),
        "garmin_acwr_status": _as_str(acute_load_dto.get("acwrStatus")),
        "garmin_load_tunnel_min": _as_float(ts_entry.get("loadTunnelMin")),
        "garmin_load_tunnel_max": _as_float(ts_entry.get("loadTunnelMax")),
        "training_status": _as_str(ts_entry.get("trainingStatus")),
        "vo2max_running": _as_float(vo2_generic.get("vo2MaxPreciseValue") or vo2_generic.get("vo2MaxValue")),
        "vo2max_cycling": _as_float(vo2_cycling.get("vo2MaxPreciseValue") or vo2_cycling.get("vo2MaxValue")),
        "monthly_load_aerobic_low": _as_float(lb_entry.get("monthlyLoadAerobicLow")),
        "monthly_load_aerobic_high": _as_float(lb_entry.get("monthlyLoadAerobicHigh")),
        "monthly_load_anaerobic": _as_float(lb_entry.get("monthlyLoadAnaerobic")),
        "heat_acclimation_pct": _as_float(heat_alt.get("heatAcclimationPercentage")),
        "altitude_acclimation": _as_float(heat_alt.get("altitudeAcclimation")),
    }


_STRING_COLUMNS = {
    "hrv_status",
    "sleep_score_qualifier",
    "readiness_level",
    "garmin_acwr_status",
    "training_status",
}


def build_daily_wellness(settings: Settings) -> DailyBuildResult:
    """Parse all raw daily JSON files and write `data/processed/daily_wellness.parquet`."""
    output_path = settings.processed_dir / "daily_wellness.parquet"
    daily_files = sorted(
        p for p in settings.raw_daily_dir.glob("*.json") if not p.name.startswith("_")
    )

    rows: list[dict[str, Any]] = []
    errors: list[str] = []

    for path in daily_files:
        try:
            rows.append(parse_daily_file(path))
        except Exception as exc:
            msg = f"{path.name}: {exc}"
            logger.warning("解析每日健康檔失敗 (%s)", msg)
            errors.append(msg)

    if rows:
        df = pd.DataFrame(rows, columns=list(DAILY_COLUMNS))
    else:
        df = pd.DataFrame({col: pd.Series(dtype="object") for col in DAILY_COLUMNS})

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).drop_duplicates(subset=["date"], keep="last")
    df = df.sort_values("date").reset_index(drop=True)

    for col in DAILY_COLUMNS:
        if col == "date":
            continue
        if col in _STRING_COLUMNS:
            df[col] = df[col].astype("string")
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    write_parquet_atomic(df, output_path)
    return DailyBuildResult(
        files_found=len(daily_files),
        rows_written=len(df),
        output_path=output_path,
        errors=errors,
    )
