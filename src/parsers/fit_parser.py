"""Offline incremental parser for binary Garmin `.fit` files using garmin-fit-sdk."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from garmin_fit_sdk import Decoder, Stream
from tqdm import tqdm

from src.config import Settings
from src.fetch.rate_limit import write_json_atomic
from src.parsers.cleaning import (
    clean_heart_rate,
    combine_cadence,
    compute_grade_pct,
    compute_is_moving,
    compute_pace_sec_per_km,
    semicircles_to_degrees,
    smooth_altitude,
    write_parquet_atomic,
)

logger = logging.getLogger(__name__)

FIT_MANIFEST_FILENAME = "_fit_manifest.json"

RECORD_BASE_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "elapsed_sec",
    "dt_sec",
    "distance_m",
    "delta_distance_m",
    "speed_mps",
    "pace_sec_per_km",
    "altitude_m",
    "altitude_smooth_m",
    "grade_pct",
    "heart_rate_bpm",
    "cadence_spm",
    "vertical_oscillation_mm",
    "vertical_ratio_pct",
    "stance_time_ms",
    "step_length_mm",
    "power_w",
    "temperature_c",
)

GPS_COLUMNS: tuple[str, ...] = ("lat_deg", "lon_deg")

RECORD_COLUMNS: tuple[str, ...] = (*RECORD_BASE_COLUMNS, *GPS_COLUMNS, "is_moving")
RECORD_COLUMNS_NO_GPS: tuple[str, ...] = (*RECORD_BASE_COLUMNS, "is_moving")

LAP_COLUMNS: tuple[str, ...] = (
    "activity_id",
    "lap_index",
    "sport",
    "start_time",
    "total_elapsed_time_sec",
    "total_timer_time_sec",
    "total_distance_m",
    "avg_speed_mps",
    "avg_hr",
    "max_hr",
    "avg_cadence_spm",
    "total_ascent_m",
    "total_descent_m",
    "avg_power_w",
    "avg_vertical_oscillation_mm",
    "avg_stance_time_ms",
    "avg_step_length_mm",
    "lap_trigger",
    "intensity",
)

_LAP_STRING_COLS = {"activity_id", "sport", "lap_trigger", "intensity"}


@dataclass
class FitBuildResult:
    """Summary of offline `.fit` decoding and Parquet build."""

    files_found: int = 0
    parsed: int = 0
    skipped: int = 0
    failed: int = 0
    total_records: int = 0
    total_laps: int = 0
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


def _extract_numeric_series(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype="float64")
    return pd.to_numeric(df[col], errors="coerce").astype("float64")


def _empty_records_df(drop_gps: bool = False) -> pd.DataFrame:
    cols = RECORD_COLUMNS_NO_GPS if drop_gps else RECORD_COLUMNS
    data: dict[str, pd.Series] = {}
    for col in cols:
        if col == "timestamp":
            data[col] = pd.Series(dtype="datetime64[ns, UTC]")
        elif col == "is_moving":
            data[col] = pd.Series(dtype="bool")
        else:
            data[col] = pd.Series(dtype="float64")
    return pd.DataFrame(data, columns=list(cols))


def _coerce_laps_df(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        data: dict[str, pd.Series] = {}
        for col in LAP_COLUMNS:
            if col == "start_time":
                data[col] = pd.Series(dtype="datetime64[ns, UTC]")
            elif col == "lap_index":
                data[col] = pd.Series(dtype="Int64")
            elif col in _LAP_STRING_COLS:
                data[col] = pd.Series(dtype="string")
            else:
                data[col] = pd.Series(dtype="float64")
        return pd.DataFrame(data, columns=list(LAP_COLUMNS))

    df = pd.DataFrame(rows, columns=list(LAP_COLUMNS))
    df["start_time"] = pd.to_datetime(df["start_time"], utc=True, errors="coerce")
    df["lap_index"] = pd.to_numeric(df["lap_index"], errors="coerce").astype("Int64")
    for col in LAP_COLUMNS:
        if col in ("start_time", "lap_index"):
            continue
        if col in _LAP_STRING_COLS:
            df[col] = df[col].astype("string")
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df


def _build_records_df(
    record_mesgs: list[dict[str, Any]],
    sport: str | None,
    drop_gps: bool,
) -> pd.DataFrame:
    if not record_mesgs:
        return _empty_records_df(drop_gps=drop_gps)

    raw_df = pd.DataFrame(record_mesgs)
    if "timestamp" in raw_df.columns:
        ts = pd.to_datetime(raw_df["timestamp"], utc=True, errors="coerce")
        if ts.notna().any():
            raw_df = raw_df.assign(_ts=ts).sort_values("_ts", kind="mergesort").reset_index(drop=True)
            ts = raw_df["_ts"]
    else:
        ts = pd.Series(pd.NaT, index=raw_df.index, dtype="datetime64[ns, UTC]")

    valid_ts = ts.dropna()
    if not valid_ts.empty:
        t0 = valid_ts.iloc[0]
        elapsed_sec = (ts - t0).dt.total_seconds().astype("float64")
        dt_sec = ts.diff().dt.total_seconds().astype("float64")
    else:
        elapsed_sec = pd.Series(np.nan, index=raw_df.index, dtype="float64")
        dt_sec = pd.Series(np.nan, index=raw_df.index, dtype="float64")

    distance_m = _extract_numeric_series(raw_df, "distance")
    delta_distance_m = distance_m.diff()
    delta_distance_m = delta_distance_m.where(delta_distance_m >= 0.0, np.nan)

    enh_speed = _extract_numeric_series(raw_df, "enhanced_speed")
    raw_speed = _extract_numeric_series(raw_df, "speed")
    speed_mps = enh_speed.where(enh_speed.notna(), raw_speed)

    enh_alt = _extract_numeric_series(raw_df, "enhanced_altitude")
    raw_alt = _extract_numeric_series(raw_df, "altitude")
    altitude_m = enh_alt.where(enh_alt.notna(), raw_alt)

    altitude_smooth_m = smooth_altitude(altitude_m)
    grade_pct = compute_grade_pct(distance_m, altitude_smooth_m)
    pace_sec_per_km = compute_pace_sec_per_km(speed_mps)
    heart_rate_bpm = clean_heart_rate(_extract_numeric_series(raw_df, "heart_rate"))

    frac_cadence = (
        _extract_numeric_series(raw_df, "fractional_cadence")
        if "fractional_cadence" in raw_df.columns
        else None
    )
    cadence_spm = combine_cadence(_extract_numeric_series(raw_df, "cadence"), frac_cadence, sport)

    out: dict[str, pd.Series] = {
        "timestamp": ts,
        "elapsed_sec": elapsed_sec,
        "dt_sec": dt_sec,
        "distance_m": distance_m,
        "delta_distance_m": delta_distance_m,
        "speed_mps": speed_mps,
        "pace_sec_per_km": pace_sec_per_km,
        "altitude_m": altitude_m,
        "altitude_smooth_m": altitude_smooth_m,
        "grade_pct": grade_pct,
        "heart_rate_bpm": heart_rate_bpm,
        "cadence_spm": cadence_spm,
        "vertical_oscillation_mm": _extract_numeric_series(raw_df, "vertical_oscillation"),
        "vertical_ratio_pct": _extract_numeric_series(raw_df, "vertical_ratio"),
        "stance_time_ms": _extract_numeric_series(raw_df, "stance_time"),
        "step_length_mm": _extract_numeric_series(raw_df, "step_length"),
        "power_w": _extract_numeric_series(raw_df, "power"),
        "temperature_c": _extract_numeric_series(raw_df, "temperature"),
    }

    if not drop_gps:
        out["lat_deg"] = semicircles_to_degrees(
            _extract_numeric_series(raw_df, "position_lat"),
            max_abs_deg=90.0,
        )
        out["lon_deg"] = semicircles_to_degrees(
            _extract_numeric_series(raw_df, "position_long"),
            max_abs_deg=180.0,
        )

    out["is_moving"] = compute_is_moving(dt_sec, speed_mps)
    cols = RECORD_COLUMNS_NO_GPS if drop_gps else RECORD_COLUMNS
    return pd.DataFrame(out, columns=list(cols))


def _build_laps_df(
    lap_mesgs: list[dict[str, Any]],
    activity_id: str,
    sport: str | None,
) -> pd.DataFrame:
    is_running = (sport or "").strip().casefold() == "running"
    cadence_mult = 2.0 if is_running else 1.0

    rows: list[dict[str, Any]] = []
    for idx, lap in enumerate(lap_mesgs):
        if not isinstance(lap, dict):
            continue
        raw_lap_idx = lap.get("message_index")
        lap_index = int(raw_lap_idx) if isinstance(raw_lap_idx, int) and not isinstance(raw_lap_idx, bool) else idx

        avg_speed = _as_float(lap.get("enhanced_avg_speed"))
        if avg_speed is None:
            avg_speed = _as_float(lap.get("avg_speed"))

        cad_base = _as_float(lap.get("avg_running_cadence"))
        if cad_base is None:
            cad_base = _as_float(lap.get("avg_cadence"))
        cad_frac = _as_float(lap.get("avg_fractional_cadence")) or 0.0
        avg_cadence_spm = (cad_base + cad_frac) * cadence_mult if cad_base is not None else None

        rows.append(
            {
                "activity_id": activity_id,
                "lap_index": lap_index,
                "sport": sport,
                "start_time": lap.get("start_time"),
                "total_elapsed_time_sec": _as_float(lap.get("total_elapsed_time")),
                "total_timer_time_sec": _as_float(lap.get("total_timer_time")),
                "total_distance_m": _as_float(lap.get("total_distance")),
                "avg_speed_mps": avg_speed,
                "avg_hr": _as_float(lap.get("avg_heart_rate")),
                "max_hr": _as_float(lap.get("max_heart_rate")),
                "avg_cadence_spm": avg_cadence_spm,
                "total_ascent_m": _as_float(lap.get("total_ascent")),
                "total_descent_m": _as_float(lap.get("total_descent")),
                "avg_power_w": _as_float(lap.get("avg_power")),
                "avg_vertical_oscillation_mm": _as_float(lap.get("avg_vertical_oscillation")),
                "avg_stance_time_ms": _as_float(lap.get("avg_stance_time")),
                "avg_step_length_mm": _as_float(lap.get("avg_step_length")),
                "lap_trigger": _as_str(lap.get("lap_trigger")),
                "intensity": _as_str(lap.get("intensity")),
            }
        )

    return _coerce_laps_df(rows)


def parse_fit_file(
    fit_path: Path,
    drop_gps: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Decode one binary `.fit` file into cleaned 1Hz records, lap summary, and metadata."""
    stream = Stream.from_file(str(fit_path))
    decoder = Decoder(stream)
    messages, errors = decoder.read()
    if errors and not messages:
        raise ValueError(f"FIT decode failed: {errors}")

    session_mesgs = messages.get("session_mesgs") or []
    session = session_mesgs[0] if session_mesgs and isinstance(session_mesgs[0], dict) else {}
    sport = _as_str(session.get("sport"))
    sub_sport = _as_str(session.get("sub_sport"))

    activity_id = fit_path.stem
    records_df = _build_records_df(messages.get("record_mesgs") or [], sport=sport, drop_gps=drop_gps)
    laps_df = _build_laps_df(messages.get("lap_mesgs") or [], activity_id=activity_id, sport=sport)

    metadata = {
        "activity_id": activity_id,
        "sport": sport,
        "sub_sport": sub_sport,
        "record_count": int(len(records_df)),
        "lap_count": int(len(laps_df)),
        "decode_errors": len(errors) if errors else 0,
        "drop_gps": drop_gps,
    }
    return records_df, laps_df, metadata


def _parse_and_write_single_fit(task: tuple[str, str, bool]) -> dict[str, Any]:
    """Picklable top-level worker for sequential or multi-process FIT decoding."""
    fit_path_str, out_dir_str, drop_gps = task
    fit_path = Path(fit_path_str)
    out_dir = Path(out_dir_str)
    activity_id = fit_path.stem
    stat = fit_path.stat()

    try:
        records_df, laps_df, meta = parse_fit_file(fit_path, drop_gps=drop_gps)
        out_path = out_dir / f"{activity_id}.parquet"
        write_parquet_atomic(records_df, out_path)
        meta["mtime_ns"] = stat.st_mtime_ns
        meta["size"] = stat.st_size
        laps_rows = laps_df.to_dict(orient="records")
        return {
            "ok": True,
            "activity_id": activity_id,
            "meta": meta,
            "laps_rows": laps_rows,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "activity_id": activity_id,
            "meta": None,
            "laps_rows": [],
            "error": f"{fit_path.name}: {exc}",
        }


def _load_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    if not manifest_path.is_file():
        return {}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def build_fit_datasets(
    settings: Settings,
    force: bool = False,
    drop_gps: bool = False,
    workers: int = 1,
    show_progress: bool = True,
) -> FitBuildResult:
    """Incrementally parse `.fit` files into `fit_records/<id>.parquet` and `fit_laps.parquet`."""
    fit_files = sorted(settings.raw_fit_dir.glob("*.fit"))
    records_dir = settings.processed_fit_records_dir
    records_dir.mkdir(parents=True, exist_ok=True)
    laps_path = settings.processed_dir / "fit_laps.parquet"
    manifest_path = records_dir / FIT_MANIFEST_FILENAME

    manifest = _load_manifest(manifest_path)
    laps_exists = laps_path.is_file()

    tasks: list[tuple[str, str, bool]] = []
    skipped_ids: set[str] = set()
    active_ids: set[str] = set()

    for fit_path in fit_files:
        activity_id = fit_path.stem
        active_ids.add(activity_id)
        stat = fit_path.stat()
        prev = manifest.get(activity_id)
        record_file = records_dir / f"{activity_id}.parquet"

        is_up_to_date = (
            not force
            and laps_exists
            and prev is not None
            and prev.get("mtime_ns") == stat.st_mtime_ns
            and prev.get("size") == stat.st_size
            and prev.get("drop_gps") == drop_gps
            and record_file.is_file()
        )
        if is_up_to_date:
            skipped_ids.add(activity_id)
        else:
            tasks.append((str(fit_path), str(records_dir), drop_gps))

    result = FitBuildResult(files_found=len(fit_files), skipped=len(skipped_ids))

    # Preserve laps from skipped activities (and drop any removed .fit files).
    preserved_laps_df = _coerce_laps_df([])
    if laps_exists and skipped_ids:
        existing_laps = pd.read_parquet(laps_path, engine="pyarrow")
        if not existing_laps.empty and "activity_id" in existing_laps.columns:
            keep_mask = existing_laps["activity_id"].astype("string").isin(skipped_ids)
            preserved_laps_df = existing_laps.loc[keep_mask].copy()

    # Clean stale manifest entries for deleted .fit files.
    for stale_id in list(manifest.keys()):
        if stale_id not in active_ids:
            manifest.pop(stale_id, None)

    new_lap_rows: list[dict[str, Any]] = []
    if tasks:
        if workers > 1 and len(tasks) > 1:
            with ProcessPoolExecutor(max_workers=workers) as executor:
                outcomes = list(
                    tqdm(
                        executor.map(_parse_and_write_single_fit, tasks),
                        total=len(tasks),
                        desc="Parsing FIT files",
                        unit="fit",
                        disable=not show_progress,
                    )
                )
        else:
            outcomes = [
                _parse_and_write_single_fit(t)
                for t in tqdm(tasks, desc="Parsing FIT files", unit="fit", disable=not show_progress)
            ]

        for outcome in outcomes:
            if outcome["ok"]:
                aid = outcome["activity_id"]
                manifest[aid] = outcome["meta"]
                new_lap_rows.extend(outcome["laps_rows"])
                result.parsed += 1
            else:
                result.failed += 1
                err_msg = outcome["error"] or f"{outcome['activity_id']}: unknown error"
                logger.warning("解析 .fit 失敗 (%s)", err_msg)
                result.errors.append(err_msg)

    new_laps_df = _coerce_laps_df(new_lap_rows)
    if preserved_laps_df.empty:
        combined_laps_df = new_laps_df
    elif new_laps_df.empty:
        combined_laps_df = preserved_laps_df
    else:
        combined_laps_df = pd.concat([preserved_laps_df, new_laps_df], ignore_index=True)

    if not combined_laps_df.empty:
        combined_laps_df = combined_laps_df.sort_values(
            ["start_time", "activity_id", "lap_index"],
            na_position="last",
        ).reset_index(drop=True)

    write_parquet_atomic(combined_laps_df, laps_path)
    write_json_atomic(manifest_path, manifest)

    result.total_records = sum(
        int(entry.get("record_count", 0)) for entry in manifest.values() if isinstance(entry, dict)
    )
    result.total_laps = int(len(combined_laps_df))
    return result
