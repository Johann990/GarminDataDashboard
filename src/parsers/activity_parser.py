"""Offline parser for raw Garmin Connect activity summary JSON files."""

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

ACTIVITY_COLUMNS: tuple[str, ...] = (
    "activity_id",
    "date",
    "start_time_local",
    "start_time_utc",
    "activity_name",
    "activity_type",
    "sport_type_id",
    "manual_activity",
    "has_fit",
    "distance_m",
    "duration_sec",
    "moving_duration_sec",
    "elapsed_duration_sec",
    "elevation_gain_m",
    "elevation_loss_m",
    "min_elevation_m",
    "max_elevation_m",
    "elevation_corrected",
    "avg_hr",
    "max_hr",
    "activity_training_load",
    "aerobic_te",
    "anaerobic_te",
    "te_label",
    "vo2max_value",
    "hr_zone_1_sec",
    "hr_zone_2_sec",
    "hr_zone_3_sec",
    "hr_zone_4_sec",
    "hr_zone_5_sec",
    "avg_speed_mps",
    "max_speed_mps",
    "avg_cadence_spm",
    "max_cadence_spm",
    "avg_vertical_oscillation_mm",
    "avg_ground_contact_time_ms",
    "avg_stride_length_mm",
    "avg_power_w",
    "norm_power_w",
)


@dataclass
class ActivityBuildResult:
    """Summary of offline activities Parquet build."""

    files_found: int = 0
    rows_written: int = 0
    output_path: Path = Path("data/processed/activities.parquet")
    errors: list[str] = field(default_factory=list)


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


def _scale_cm_to_mm(value: Any) -> float | None:
    val = _as_float(value)
    return val * 10.0 if val is not None else None


def parse_activity_file(path: Path, raw_fit_dir: Path) -> dict[str, Any]:
    """Parse one `data/raw/activities/<activity_id>.json` file into a normalized dict."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: expected JSON object at top level")

    activity_id = _as_str(raw.get("activityId")) or path.stem
    start_local_str = _as_str(raw.get("startTimeLocal"))
    start_utc_str = _as_str(raw.get("startTimeGMT"))
    date_str = start_local_str[:10] if start_local_str else (start_utc_str[:10] if start_utc_str else None)

    act_type_obj = raw.get("activityType")
    activity_type = (
        _as_str(act_type_obj.get("typeKey")) if isinstance(act_type_obj, dict) else None
    )

    avg_cadence = _as_float(raw.get("averageRunningCadenceInStepsPerMinute"))
    if avg_cadence is None:
        avg_cadence = _as_float(raw.get("averageBikingCadenceInRevPerMinute"))

    max_cadence = _as_float(raw.get("maxRunningCadenceInStepsPerMinute"))
    if max_cadence is None:
        max_cadence = _as_float(raw.get("maxBikingCadenceInRevPerMinute"))

    return {
        "activity_id": activity_id,
        "date": date_str,
        "start_time_local": start_local_str,
        "start_time_utc": start_utc_str,
        "activity_name": _as_str(raw.get("activityName")),
        "activity_type": activity_type,
        "sport_type_id": _as_float(raw.get("sportTypeId")),
        "manual_activity": bool(raw.get("manualActivity", False)),
        "has_fit": (raw_fit_dir / f"{activity_id}.fit").is_file(),
        "distance_m": _as_float(raw.get("distance")),
        "duration_sec": _as_float(raw.get("duration")),
        "moving_duration_sec": _as_float(raw.get("movingDuration")),
        "elapsed_duration_sec": _as_float(raw.get("elapsedDuration")),
        "elevation_gain_m": _as_float(raw.get("elevationGain")),
        "elevation_loss_m": _as_float(raw.get("elevationLoss")),
        "min_elevation_m": _as_float(raw.get("minElevation")),
        "max_elevation_m": _as_float(raw.get("maxElevation")),
        "elevation_corrected": bool(raw.get("elevationCorrected", False)),
        "avg_hr": _as_float(raw.get("averageHR")),
        "max_hr": _as_float(raw.get("maxHR")),
        "activity_training_load": _as_float(raw.get("activityTrainingLoad")),
        "aerobic_te": _as_float(raw.get("aerobicTrainingEffect")),
        "anaerobic_te": _as_float(raw.get("anaerobicTrainingEffect")),
        "te_label": _as_str(raw.get("trainingEffectLabel")),
        "vo2max_value": _as_float(raw.get("vO2MaxValue")),
        "hr_zone_1_sec": _as_float(raw.get("hrTimeInZone_1")),
        "hr_zone_2_sec": _as_float(raw.get("hrTimeInZone_2")),
        "hr_zone_3_sec": _as_float(raw.get("hrTimeInZone_3")),
        "hr_zone_4_sec": _as_float(raw.get("hrTimeInZone_4")),
        "hr_zone_5_sec": _as_float(raw.get("hrTimeInZone_5")),
        "avg_speed_mps": _as_float(raw.get("averageSpeed")),
        "max_speed_mps": _as_float(raw.get("maxSpeed")),
        "avg_cadence_spm": avg_cadence,
        "max_cadence_spm": max_cadence,
        "avg_vertical_oscillation_mm": _scale_cm_to_mm(raw.get("avgVerticalOscillation")),
        "avg_ground_contact_time_ms": _as_float(raw.get("avgGroundContactTime")),
        "avg_stride_length_mm": _scale_cm_to_mm(raw.get("avgStrideLength")),
        "avg_power_w": _as_float(raw.get("avgPower")),
        "norm_power_w": _as_float(raw.get("normPower")),
    }


_STRING_COLUMNS = {"activity_id", "activity_name", "activity_type", "te_label"}
_BOOL_COLUMNS = {"manual_activity", "has_fit", "elevation_corrected"}


def build_activities_table(settings: Settings) -> ActivityBuildResult:
    """Parse all raw activity JSON files and write `data/processed/activities.parquet`."""
    output_path = settings.processed_dir / "activities.parquet"
    activity_files = sorted(
        p for p in settings.raw_activities_dir.glob("*.json") if not p.name.startswith("_")
    )

    rows: list[dict[str, Any]] = []
    errors: list[str] = []

    for path in activity_files:
        try:
            rows.append(parse_activity_file(path, settings.raw_fit_dir))
        except Exception as exc:
            msg = f"{path.name}: {exc}"
            logger.warning("解析活動摘要失敗 (%s)", msg)
            errors.append(msg)

    if rows:
        df = pd.DataFrame(rows, columns=list(ACTIVITY_COLUMNS))
    else:
        df = pd.DataFrame({col: pd.Series(dtype="object") for col in ACTIVITY_COLUMNS})

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["start_time_local"] = pd.to_datetime(df["start_time_local"], errors="coerce")
    df["start_time_utc"] = pd.to_datetime(df["start_time_utc"], utc=True, errors="coerce")

    for col in ACTIVITY_COLUMNS:
        if col in ("date", "start_time_local", "start_time_utc"):
            continue
        if col in _STRING_COLUMNS:
            df[col] = df[col].astype("string")
        elif col in _BOOL_COLUMNS:
            df[col] = df[col].fillna(False).astype("bool")
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    df = df.drop_duplicates(subset=["activity_id"], keep="last")
    df = df.sort_values(["start_time_utc", "activity_id"], na_position="last").reset_index(drop=True)

    write_parquet_atomic(df, output_path)
    return ActivityBuildResult(
        files_found=len(activity_files),
        rows_written=len(df),
        output_path=output_path,
        errors=errors,
    )
