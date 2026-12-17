"""Single-command scheduler-friendly Garmin data pipeline CLI."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from garminconnect import (  # noqa: E402
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from src.config import load_settings  # noqa: E402
from src.pipeline import PipelineResult, run_full_pipeline  # noqa: E402


def _parse_iso_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"日期格式錯誤 '{raw}'，請使用 YYYY-MM-DD。") from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_workers = min(4, os.cpu_count() or 1)
    parser = argparse.ArgumentParser(
        description="整合抓取 (Phase 2) → 離線建置 (Phase 3) → 量化分析 (Phase 4) → 儀表板 (Phase 5) 的單一排程管線。",
    )
    parser.add_argument(
        "--start",
        type=_parse_iso_date,
        default=None,
        help="抓取起始日期 YYYY-MM-DD（未指定時自動從最近已抓取日期接續增量補抓）。",
    )
    parser.add_argument(
        "--end",
        type=_parse_iso_date,
        default=None,
        help="抓取結束日期 YYYY-MM-DD（預設為今天）。",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="指定抓取最近 N 天（會覆寫 --start 與自動偵測）。",
    )
    parser.add_argument(
        "--fetch-only",
        choices=("all", "activities", "daily"),
        default="all",
        help="指定 API 抓取範圍：all（預設）、activities 或 daily。",
    )
    parser.add_argument(
        "--refresh-recent-days",
        type=int,
        default=2,
        help="每日指標重刷最近 N 天（預設 2 天）。",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="覆寫 API 請求最小間隔秒數（預設讀取 .env 的 REQUEST_DELAY_SECONDS）。",
    )
    parser.add_argument("--skip-fetch", action="store_true", help="略過網路抓取，只執行離線建置與分析。")
    parser.add_argument("--skip-build", action="store_true", help="略過 Phase 3 解析建置。")
    parser.add_argument("--skip-analytics", action="store_true", help="略過 Phase 4 量化模型運算。")
    parser.add_argument("--skip-dashboard", action="store_true", help="略過 Phase 5 HTML 儀表板生成。")
    parser.add_argument("--push-gas", action="store_true", help="完成後一併推送去識別化摘要至 Google Sheets / GAS。")
    parser.add_argument(
        "--plotly-js",
        choices=("inline", "cdn"),
        default="inline",
        help="儀表板 Plotly.js 嵌入方式：inline（預設，可離線開啟）或 cdn。",
    )
    parser.add_argument("--force-fetch", action="store_true", help="強制重抓已存在的 raw 檔案。")
    parser.add_argument("--force-build", action="store_true", help="強制重解所有 .fit 檔。")
    parser.add_argument("--drop-gps", action="store_true", help="不在 fit_records/*.parquet 寫入經緯度。")
    parser.add_argument(
        "--workers",
        type=int,
        default=default_workers,
        help=f".fit 解析平行程序數（預設 {default_workers}）。",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="非互動排程模式（停用進度條並禁止 MFA 阻塞；stdin 非終端機時亦自動啟用）。",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="將 UTF-8 執行日誌寫入指定檔案（例如 logs/pipeline.log）。",
    )
    parser.add_argument("--verbose", action="store_true", help="顯示詳細除錯日誌。")
    return parser.parse_args(argv)


def _configure_logging(log_file: Path | None, verbose: bool) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file is not None:
        resolved = log_file if log_file.is_absolute() else (PROJECT_ROOT / log_file)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(resolved, encoding="utf-8"))

    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _print_summary(res: PipelineResult) -> None:
    print("\n================ Garmin Pipeline 執行摘要 ================")
    if res.sync_start is not None and res.sync_end is not None:
        print(f"[Stage 1 抓取] 區間：{res.sync_start.isoformat()} ~ {res.sync_end.isoformat()}")
        if res.activity_sync is not None:
            a = res.activity_sync
            print(
                f"  - 活動：探索 {a.discovered} | 摘要新增 {a.summaries_saved} (略過 {a.summaries_skipped}) | "
                f".fit 下載 {a.fits_downloaded} (略過 {a.fits_skipped}, 無 .fit {a.fits_unavailable})"
            )
        if res.daily_sync is not None:
            d = res.daily_sync
            print(
                f"  - 每日指標：{d.total_days} 天 | 新增 {d.fetched} | 更新 {d.refreshed} | "
                f"略過 {d.skipped} | 失敗 {d.failed}"
            )
        if res.rate_limited:
            print("  - [注意] 本次抓取遭遇 Garmin 427/429 頻率限制，已安全保留已完成檔案。")

    if res.daily_build is not None or res.activity_build is not None or res.fit_build is not None:
        print("[Stage 2 離線建置]")
        if res.daily_build is not None:
            print(f"  - daily_wellness.parquet：{res.daily_build.rows_written} 天")
        if res.activity_build is not None:
            print(f"  - activities.parquet：{res.activity_build.rows_written} 場")
        if res.fit_build is not None:
            fb = res.fit_build
            print(
                f"  - .fit 序列：新解析 {fb.parsed} / 略過 {fb.skipped} / 失敗 {fb.failed} "
                f"（累計 {fb.total_records:,} 秒級紀錄, {fb.total_laps:,} Laps）"
            )

    if res.load_metrics is not None or res.economy_metrics is not None or res.trail_metrics is not None:
        print("[Stage 3 量化模型]")
        if res.load_metrics is not None:
            print(f"  - 負荷與恢復：{res.load_metrics.days_written:,} 天")
        if res.economy_metrics is not None:
            em = res.economy_metrics
            print(f"  - 跑姿與有氧效率：{em.rows_written} 場（穩定有氧 {em.steady_aerobic_runs} 場）")
        if res.trail_metrics is not None:
            tm = res.trail_metrics
            print(f"  - 山徑 GAP 模型：{tm.summary_rows} 場 / {tm.bin_rows:,} 坡度區間列")
        if res.coach is not None:
            c = res.coach
            print(
                f"  - 教練診斷與課表：{c.phase_label}（倒數 {c.days_to_race} 天）｜"
                f"下週目標 {c.weekly_target_km:.1f} km / +{c.weekly_target_elev_m:.0f} m"
            )

    if res.dashboard is not None:
        db = res.dashboard
        print("[Stage 4 視覺化報表]")
        print(f"  - HTML 儀表板：{db.chart_count} 組圖表 ({db.file_size_kb:,.1f} KB) → {db.output_path}")

    if res.gas_sync is not None:
        gs = res.gas_sync
        print("[雲端同步 Google Sheets / GAS]")
        print(f"  - 已推送：{gs.row_counts}")

    print(f"總耗時：{res.elapsed_sec:.2f} 秒")
    print("==========================================================")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _configure_logging(args.log_file, args.verbose)

    non_interactive = args.non_interactive or (not sys.stdin.isatty())
    settings = load_settings(project_root=PROJECT_ROOT)

    try:
        res = run_full_pipeline(
            settings=settings,
            start_date=args.start,
            end_date=args.end,
            days=args.days,
            fetch_scope=args.fetch_only,
            refresh_recent_days=args.refresh_recent_days,
            delay_override=args.delay,
            skip_fetch=args.skip_fetch,
            skip_build=args.skip_build,
            skip_analytics=args.skip_analytics,
            skip_dashboard=args.skip_dashboard,
            push_gas=args.push_gas,
            force_fetch=args.force_fetch,
            force_build=args.force_build,
            drop_gps=args.drop_gps,
            workers=args.workers,
            plotly_js=args.plotly_js,
            non_interactive=non_interactive,
            show_progress=not non_interactive,
        )
    except ValueError as exc:
        print(f"參數錯誤：{exc}", file=sys.stderr)
        return 2
    except (
        GarminConnectAuthenticationError,
        GarminConnectTooManyRequestsError,
        GarminConnectConnectionError,
    ) as exc:
        logging.getLogger(__name__).error("驗證或連線失敗：%s", exc)
        return 1
    except KeyboardInterrupt:
        print("\n已手動中斷管線，已完成寫入的檔案皆已安全保留。", file=sys.stderr)
        return 130

    _print_summary(res)
    return 3 if res.rate_limited else 0


if __name__ == "__main__":
    raise SystemExit(main())
