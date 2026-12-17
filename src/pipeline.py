"""Unified incremental Garmin pipeline: Fetch (Phase 2) -> Build (Phase 3) -> Analytics (Phase 4)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError

from src.coach.planner import CoachBuildResult, build_coach_outputs
from src.config import Settings, ensure_directories
from src.export.gas_sync import GasSyncResult, sync_to_gas
from src.fetch.activities import ActivitySyncResult, sync_activities
from src.fetch.auth import get_garmin_client
from src.fetch.daily import DailySyncResult, sync_daily_metrics
from src.fetch.rate_limit import RateLimiter
from src.metrics.running_economy import EconomyMetricsBuildResult, build_running_economy_metrics
from src.metrics.trail_gap import TrailMetricsBuildResult, build_trail_gap_metrics
from src.metrics.training_load import LoadMetricsBuildResult, build_training_load_metrics
from src.parsers.activity_parser import ActivityBuildResult, build_activities_table
from src.parsers.daily_parser import DailyBuildResult, build_daily_wellness
from src.parsers.fit_parser import FitBuildResult, build_fit_datasets
from src.viz.dashboard import DashboardBuildResult, build_dashboard

logger = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    """Aggregated outcome across all stages of the Garmin data pipeline."""

    sync_start: date | None = None
    sync_end: date | None = None
    activity_sync: ActivitySyncResult | None = None
    daily_sync: DailySyncResult | None = None
    daily_build: DailyBuildResult | None = None
    activity_build: ActivityBuildResult | None = None
    fit_build: FitBuildResult | None = None
    load_metrics: LoadMetricsBuildResult | None = None
    economy_metrics: EconomyMetricsBuildResult | None = None
    trail_metrics: TrailMetricsBuildResult | None = None
    coach: CoachBuildResult | None = None
    dashboard: DashboardBuildResult | None = None
    gas_sync: GasSyncResult | None = None
    rate_limited: bool = False
    elapsed_sec: float = 0.0


def _non_interactive_mfa_guard() -> str:
    raise GarminConnectAuthenticationError(
        "非互動排程模式下無法輸入 MFA 驗證碼，請先手動執行 `python scripts/auth_login.py` 更新 Token。"
    )


def resolve_sync_window(
    raw_daily_dir: Path,
    start: date | None = None,
    end: date | None = None,
    days: int | None = None,
    refresh_recent_days: int = 2,
    default_lookback_days: int = 7,
    max_auto_lookback_days: int = 30,
    today: date | None = None,
) -> tuple[date, date]:
    """Determine `(start_date, end_date)` for manual or automated incremental runs."""
    end_date = end or today or date.today()

    if days is not None:
        if days < 1:
            raise ValueError("days must be >= 1.")
        start_date = end_date - timedelta(days=days - 1)
        return start_date, end_date

    if start is not None:
        if start > end_date:
            raise ValueError(f"start ({start}) must not exceed end ({end_date}).")
        return start, end_date

    # Smart auto-incremental catch-up based on latest cached daily JSON
    valid_dates: list[date] = []
    if raw_daily_dir.is_dir():
        for path in raw_daily_dir.glob("*.json"):
            if path.name.startswith("_"):
                continue
            try:
                parsed = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if parsed <= end_date:
                valid_dates.append(parsed)

    if valid_dates:
        latest = max(valid_dates)
        overlap = max(refresh_recent_days - 1, 0)
        candidate = latest - timedelta(days=overlap)
        floor_date = end_date - timedelta(days=max_auto_lookback_days - 1)
        start_date = max(candidate, floor_date)
    else:
        start_date = end_date - timedelta(days=max(default_lookback_days - 1, 0))

    if start_date > end_date:
        start_date = end_date
    return start_date, end_date


def run_full_pipeline(
    settings: Settings,
    start_date: date | None = None,
    end_date: date | None = None,
    days: int | None = None,
    fetch_scope: str = "all",
    refresh_recent_days: int = 2,
    delay_override: float | None = None,
    skip_fetch: bool = False,
    skip_build: bool = False,
    skip_analytics: bool = False,
    skip_dashboard: bool = False,
    push_gas: bool = False,
    force_fetch: bool = False,
    force_build: bool = False,
    drop_gps: bool = False,
    workers: int = 1,
    plotly_js: str = "inline",
    non_interactive: bool = False,
    show_progress: bool = True,
) -> PipelineResult:
    """Execute Fetch -> Build Processed -> Analytics -> Dashboard in one unified run."""
    if fetch_scope not in ("all", "activities", "daily"):
        raise ValueError(f"Unsupported fetch_scope: {fetch_scope}")
    if refresh_recent_days < 0:
        raise ValueError("refresh_recent_days must be >= 0.")
    if workers < 1:
        raise ValueError("workers must be >= 1.")

    t_start = time.monotonic()
    ensure_directories(settings)
    effective_progress = show_progress and not non_interactive
    result = PipelineResult()

    # === Stage 1: Incremental API Fetch ===
    if not skip_fetch:
        sync_start, sync_end = resolve_sync_window(
            raw_daily_dir=settings.raw_daily_dir,
            start=start_date,
            end=end_date,
            days=days,
            refresh_recent_days=refresh_recent_days,
        )
        result.sync_start = sync_start
        result.sync_end = sync_end

        delay = settings.request_delay_seconds if delay_override is None else delay_override
        if delay < 0.0:
            raise ValueError("delay_override must be >= 0.0.")

        logger.info("Stage 1/4 開始增量抓取：%s ~ %s (scope=%s)", sync_start, sync_end, fetch_scope)
        client = get_garmin_client(
            settings,
            prompt_mfa=_non_interactive_mfa_guard if non_interactive else None,
            interactive_fallback=False,
        )
        rate_limiter = RateLimiter(min_interval=delay)

        try:
            if fetch_scope in ("all", "activities"):
                result.activity_sync = sync_activities(
                    client=client,
                    settings=settings,
                    start_date=sync_start,
                    end_date=sync_end,
                    force=force_fetch,
                    rate_limiter=rate_limiter,
                    show_progress=effective_progress,
                )
            if fetch_scope in ("all", "daily"):
                result.daily_sync = sync_daily_metrics(
                    client=client,
                    settings=settings,
                    start_date=sync_start,
                    end_date=sync_end,
                    refresh_recent_days=refresh_recent_days,
                    force=force_fetch,
                    rate_limiter=rate_limiter,
                    show_progress=effective_progress,
                )
        except GarminConnectTooManyRequestsError:
            logger.warning("抓取階段觸發 Garmin 頻率限制 (427/429)，將繼續處理已下載完成的本地資料。")
            result.rate_limited = True

    # === Stage 2: Offline Build Processed ===
    if not skip_build:
        logger.info("Stage 2/4 開始離線解析與清洗 (data/processed/)...")
        result.daily_build = build_daily_wellness(settings)
        result.activity_build = build_activities_table(settings)
        result.fit_build = build_fit_datasets(
            settings,
            force=force_build,
            drop_gps=drop_gps,
            workers=workers,
            show_progress=effective_progress,
        )

    # === Stage 3: Quantitative Analytics Models ===
    if not skip_analytics:
        logger.info("Stage 3/4 開始執行三大量化分析模型...")
        result.load_metrics = build_training_load_metrics(settings)
        result.economy_metrics = build_running_economy_metrics(
            settings,
            show_progress=effective_progress,
        )
        result.trail_metrics = build_trail_gap_metrics(
            settings,
            show_progress=effective_progress,
        )
        result.coach = build_coach_outputs(settings)

    # === Stage 4: Interactive HTML Dashboard ===
    if not skip_dashboard:
        logger.info("Stage 4/4 開始生成互動式 HTML 儀表板...")
        result.dashboard = build_dashboard(settings, plotly_js=plotly_js)

    # === Optional Stage 5: Push Summary to Google Sheets / GAS ===
    if push_gas:
        if settings.gas_webhook_url and settings.gas_sync_secret:
            logger.info("開始推送去識別化摘要至 Google Apps Script...")
            result.gas_sync = sync_to_gas(settings, export_csv=True, push=True)
        else:
            logger.warning("已指定 push_gas=True，但尚未設定 GAS_WEBHOOK_URL / GAS_SYNC_SECRET，略過雲端推送。")

    result.elapsed_sec = time.monotonic() - t_start
    logger.info("Pipeline 執行完成，總耗時 %.2f 秒。", result.elapsed_sec)
    return result
