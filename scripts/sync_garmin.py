"""CLI entrypoint for incremental Garmin Connect raw data synchronization."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from garminconnect import (  # noqa: E402
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from src.config import ensure_directories, load_settings  # noqa: E402
from src.fetch.activities import ActivitySyncResult, sync_activities  # noqa: E402
from src.fetch.auth import get_garmin_client  # noqa: E402
from src.fetch.daily import DailySyncResult, sync_daily_metrics  # noqa: E402
from src.fetch.rate_limit import RateLimiter  # noqa: E402


def _parse_iso_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"日期格式錯誤 '{raw}'，請使用 YYYY-MM-DD。") from exc


def parse_args(argv: list[str] | None = None, default_start: date | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="增量抓取 Garmin Connect 活動摘要、原始 .fit 檔與每日健康指標至 data/raw/。",
    )
    parser.add_argument(
        "--start",
        type=_parse_iso_date,
        default=default_start,
        help="起始日期 YYYY-MM-DD（預設讀取 .env 的 FETCH_START_DATE）。",
    )
    parser.add_argument(
        "--end",
        type=_parse_iso_date,
        default=date.today(),
        help="結束日期 YYYY-MM-DD（預設為今天）。",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="快速指定抓取最近 N 天（會覆寫 --start，例如 --days 7）。",
    )
    parser.add_argument(
        "--only",
        choices=("all", "activities", "daily"),
        default="all",
        help="指定同步項目：all（預設）、activities 或 daily。",
    )
    parser.add_argument(
        "--activity-type",
        default=None,
        help="篩選活動類型（例如 running、trail_running、cycling）。",
    )
    parser.add_argument(
        "--no-fit",
        action="store_true",
        help="僅下載活動摘要 JSON，略過原始 .fit 檔下載。",
    )
    parser.add_argument(
        "--refresh-recent-days",
        type=int,
        default=2,
        help="每日指標強制重刷最近 N 天（預設 2 天，確保同步最新睡眠與 HRV 結算）。",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="強制重新抓取已存在於 data/raw/ 的檔案。",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="覆寫每次 API 請求的最小間隔秒數（預設讀取 .env 的 REQUEST_DELAY_SECONDS）。",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="顯示詳細除錯日誌。",
    )
    return parser.parse_args(argv)


def _print_activity_summary(res: ActivitySyncResult) -> None:
    print("\n=== 活動與 .fit 同步結果 ===")
    print(f"探索活動數：{res.discovered}")
    print(f"活動摘要 JSON：新增 {res.summaries_saved} / 略過 {res.summaries_skipped}")
    print(
        f"原始 .fit 檔：下載 {res.fits_downloaded} / 略過 {res.fits_skipped} / 無 .fit {res.fits_unavailable}"
    )
    if res.errors:
        print(f"活動異常 ({len(res.errors)} 筆)：")
        for err in res.errors:
            print(f"  - {err}")


def _print_daily_summary(res: DailySyncResult) -> None:
    print("\n=== 每日健康指標同步結果 ===")
    print(
        f"總天數：{res.total_days} | 新增 {res.fetched} | 更新近況 {res.refreshed} | 略過 {res.skipped} | 失敗 {res.failed}"
    )
    if res.errors:
        print(f"子端點異常 ({len(res.errors)} 筆)：")
        for err in res.errors[:10]:
            print(f"  - {err}")
        if len(res.errors) > 10:
            print(f"  ... 其餘 {len(res.errors) - 10} 筆請加 --verbose 檢視。")


def main(argv: list[str] | None = None) -> int:
    settings = load_settings(project_root=PROJECT_ROOT)
    args = parse_args(argv, default_start=settings.fetch_start_date)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    end_date: date = args.end
    if args.days is not None:
        if args.days < 1:
            print("參數錯誤：--days 必須 >= 1。", file=sys.stderr)
            return 2
        start_date = end_date - timedelta(days=args.days - 1)
    else:
        start_date = args.start or settings.fetch_start_date

    if start_date > end_date:
        print(f"參數錯誤：起始日期 ({start_date}) 不可晚於結束日期 ({end_date})。", file=sys.stderr)
        return 2

    if args.refresh_recent_days < 0:
        print("參數錯誤：--refresh-recent-days 必須 >= 0。", file=sys.stderr)
        return 2

    delay = settings.request_delay_seconds if args.delay is None else args.delay
    if delay < 0.0:
        print("參數錯誤：--delay 必須 >= 0.0。", file=sys.stderr)
        return 2

    ensure_directories(settings)
    rate_limiter = RateLimiter(min_interval=delay)

    try:
        client = get_garmin_client(settings, interactive_fallback=False)
    except (
        GarminConnectAuthenticationError,
        GarminConnectTooManyRequestsError,
        GarminConnectConnectionError,
    ) as exc:
        print(f"驗證或連線失敗：{exc}", file=sys.stderr)
        return 1

    print(f"開始增量同步：{start_date.isoformat()} ~ {end_date.isoformat()}（模式：{args.only}，節流：{delay:.1f}s）")

    try:
        if args.only in ("all", "activities"):
            act_res = sync_activities(
                client=client,
                settings=settings,
                start_date=start_date,
                end_date=end_date,
                activity_type=args.activity_type,
                download_fit=not args.no_fit,
                force=args.force,
                rate_limiter=rate_limiter,
            )
            _print_activity_summary(act_res)

        if args.only in ("all", "daily"):
            daily_res = sync_daily_metrics(
                client=client,
                settings=settings,
                start_date=start_date,
                end_date=end_date,
                refresh_recent_days=args.refresh_recent_days,
                force=args.force,
                rate_limiter=rate_limiter,
            )
            _print_daily_summary(daily_res)
    except GarminConnectTooManyRequestsError:
        print(
            "\n已觸發 Garmin API 頻率限制 (427/429)，程式已安全中止。"
            "已完成下載的檔案皆已保留，請稍候數分鐘後重新執行相同指令即可斷點續傳。",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print(
            "\n已手動中斷執行。已完成下載的檔案皆已安全寫入，重新執行相同指令即可斷點續傳。",
            file=sys.stderr,
        )
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
