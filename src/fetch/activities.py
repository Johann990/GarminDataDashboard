"""Incremental Garmin Connect activity summary and original .fit file downloader."""

from __future__ import annotations

import io
import json
import logging
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from garminconnect import Garmin, GarminConnectTooManyRequestsError
from tqdm import tqdm

from src.config import Settings
from src.fetch.rate_limit import RateLimiter, call_with_backoff, write_bytes_atomic, write_json_atomic

logger = logging.getLogger(__name__)

NON_FIT_INDEX_FILENAME = "_non_fit_ids.json"


@dataclass
class ActivitySyncResult:
    """Counters and errors produced by an activity sync run."""

    discovered: int = 0
    summaries_saved: int = 0
    summaries_skipped: int = 0
    fits_downloaded: int = 0
    fits_skipped: int = 0
    fits_unavailable: int = 0
    errors: list[str] = field(default_factory=list)


def extract_fit_bytes(raw_bytes: bytes) -> bytes | None:
    """Extract binary `.fit` payload from a Garmin ORIGINAL download (ZIP or raw FIT)."""
    if not raw_bytes:
        return None
    if zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
                for info in archive.infolist():
                    if not info.is_dir() and info.filename.casefold().endswith(".fit"):
                        return archive.read(info.filename)
        except zipfile.BadZipFile:
            return None
        return None
    if len(raw_bytes) >= 12 and raw_bytes[8:12] == b".FIT":
        return raw_bytes
    return None


def _load_non_fit_ids(index_path: Path) -> set[str]:
    if not index_path.is_file():
        return set()
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("無法讀取 %s (%s)，將重新建立索引。", index_path, exc)
        return set()
    if isinstance(data, list):
        return {str(item) for item in data if item is not None}
    return set()


def _save_non_fit_ids(index_path: Path, non_fit_ids: set[str]) -> None:
    write_json_atomic(index_path, sorted(non_fit_ids))


def sync_activities(
    client: Garmin,
    settings: Settings,
    start_date: date,
    end_date: date,
    activity_type: str | None = None,
    download_fit: bool = True,
    force: bool = False,
    rate_limiter: RateLimiter | None = None,
    show_progress: bool = True,
) -> ActivitySyncResult:
    """Incrementally sync activity summaries and original `.fit` files into `data/raw/`."""
    if start_date > end_date:
        raise ValueError(f"start_date ({start_date}) must not exceed end_date ({end_date}).")

    settings.raw_activities_dir.mkdir(parents=True, exist_ok=True)
    settings.raw_fit_dir.mkdir(parents=True, exist_ok=True)

    non_fit_index_path = settings.raw_fit_dir / NON_FIT_INDEX_FILENAME
    non_fit_ids = _load_non_fit_ids(non_fit_index_path)
    non_fit_dirty = False

    activities: list[dict[str, Any]] | None = call_with_backoff(
        client.get_activities_by_date,
        start_date.isoformat(),
        end_date.isoformat(),
        activitytype=activity_type,
        rate_limiter=rate_limiter,
    )
    activity_list = activities or []

    result = ActivitySyncResult(discovered=len(activity_list))
    iterator = (
        tqdm(activity_list, desc="Syncing activities", unit="act", disable=not show_progress)
        if activity_list
        else activity_list
    )

    try:
        for activity in iterator:
            raw_id = activity.get("activityId")
            if raw_id is None:
                logger.warning("略過缺少 activityId 的活動紀錄。")
                continue
            activity_id = str(raw_id)

            summary_path = settings.raw_activities_dir / f"{activity_id}.json"
            if summary_path.exists() and not force:
                result.summaries_skipped += 1
            else:
                write_json_atomic(summary_path, activity)
                result.summaries_saved += 1

            if not download_fit:
                continue

            fit_path = settings.raw_fit_dir / f"{activity_id}.fit"
            if fit_path.exists() and not force:
                result.fits_skipped += 1
                continue

            if activity.get("manualActivity") or (not force and activity_id in non_fit_ids):
                result.fits_unavailable += 1
                continue

            try:
                raw_payload = call_with_backoff(
                    client.download_activity,
                    activity_id,
                    dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL,
                    rate_limiter=rate_limiter,
                )
            except GarminConnectTooManyRequestsError:
                raise
            except Exception as exc:
                msg = f"activity {activity_id} (.fit 下載失敗): {exc}"
                logger.warning(msg)
                result.errors.append(msg)
                continue

            fit_bytes = extract_fit_bytes(raw_payload) if raw_payload is not None else None
            if fit_bytes is None:
                if activity_id not in non_fit_ids:
                    non_fit_ids.add(activity_id)
                    non_fit_dirty = True
                result.fits_unavailable += 1
                continue

            write_bytes_atomic(fit_path, fit_bytes)
            if activity_id in non_fit_ids:
                non_fit_ids.remove(activity_id)
                non_fit_dirty = True
            result.fits_downloaded += 1
    finally:
        if non_fit_dirty:
            _save_non_fit_ids(non_fit_index_path, non_fit_ids)

    return result
