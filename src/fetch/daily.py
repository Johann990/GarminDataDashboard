"""Incremental Garmin Connect daily health, recovery, and training status downloader."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta, timezone, datetime
from typing import Any

from garminconnect import Garmin, GarminConnectTooManyRequestsError
from tqdm import tqdm

from src.config import Settings
from src.fetch.rate_limit import RateLimiter, call_with_backoff, write_json_atomic

logger = logging.getLogger(__name__)

DAILY_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("stats", "get_stats"),
    ("hrv", "get_hrv_data"),
    ("rhr", "get_rhr_day"),
    ("sleep", "get_sleep_data"),
    ("training_readiness", "get_training_readiness"),
    ("training_status", "get_training_status"),
    ("stress", "get_stress_data"),
)


@dataclass
class DailySyncResult:
    """Counters and errors produced by a daily metrics sync run."""

    total_days: int = 0
    fetched: int = 0
    refreshed: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def iter_dates(start_date: date, end_date: date) -> list[date]:
    """Return inclusive chronological dates from `start_date` to `end_date`."""
    if start_date > end_date:
        raise ValueError(f"start_date ({start_date}) must not exceed end_date ({end_date}).")
    span = (end_date - start_date).days + 1
    return [start_date + timedelta(days=offset) for offset in range(span)]


def sync_daily_metrics(
    client: Garmin,
    settings: Settings,
    start_date: date,
    end_date: date,
    refresh_recent_days: int = 2,
    force: bool = False,
    rate_limiter: RateLimiter | None = None,
    show_progress: bool = True,
    today: date | None = None,
) -> DailySyncResult:
    """Incrementally sync daily wellness/recovery JSON snapshots into `data/raw/daily/`."""
    if refresh_recent_days < 0:
        raise ValueError("refresh_recent_days must be >= 0.")

    settings.raw_daily_dir.mkdir(parents=True, exist_ok=True)
    dates = iter_dates(start_date, end_date)
    ref_today = today or date.today()
    refresh_cutoff = (
        ref_today - timedelta(days=refresh_recent_days - 1)
        if refresh_recent_days > 0
        else None
    )

    result = DailySyncResult(total_days=len(dates))
    iterator = (
        tqdm(dates, desc="Syncing daily metrics", unit="day", disable=not show_progress)
        if dates
        else dates
    )

    for target_date in iterator:
        date_str = target_date.isoformat()
        target_path = settings.raw_daily_dir / f"{date_str}.json"
        exists = target_path.exists()
        is_recent = refresh_cutoff is not None and target_date >= refresh_cutoff

        if exists and not force and not is_recent:
            result.skipped += 1
            continue

        day_payload: dict[str, Any] = {
            "date": date_str,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        endpoint_errors: dict[str, str] = {}

        for field_name, method_name in DAILY_ENDPOINTS:
            endpoint_fn = getattr(client, method_name)
            try:
                day_payload[field_name] = call_with_backoff(
                    endpoint_fn,
                    date_str,
                    rate_limiter=rate_limiter,
                )
            except GarminConnectTooManyRequestsError:
                raise
            except Exception as exc:
                err_msg = str(exc)
                logger.warning("抓取 %s 的 %s 失敗: %s", date_str, field_name, err_msg)
                endpoint_errors[field_name] = err_msg
                day_payload[field_name] = None

        day_payload["errors"] = endpoint_errors
        write_json_atomic(target_path, day_payload)

        if len(endpoint_errors) == len(DAILY_ENDPOINTS):
            result.failed += 1
        elif exists:
            result.refreshed += 1
        else:
            result.fetched += 1

        for field_name, err_msg in endpoint_errors.items():
            result.errors.append(f"{date_str}.{field_name}: {err_msg}")

    return result
