"""CLI entrypoint to export summary CSVs and push metrics to Google Apps Script."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import ensure_directories, load_settings  # noqa: E402
from src.export.gas_sync import sync_to_gas  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="將去識別化（不含 GPS）量化摘要匯出為 CSV，並可推送至 Google Sheets / Apps Script。",
    )
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="僅匯出 CSV 至 reports/sheets_export/，不發送至 GAS Webhook。",
    )
    parser.add_argument("--daily-limit", type=int, default=180, help="推送最近 N 天每日指標（預設 180）。")
    parser.add_argument("--economy-limit", type=int, default=150, help="推送最近 N 場跑步經濟性（預設 150）。")
    parser.add_argument("--trail-limit", type=int, default=150, help="推送最近 N 場爬升/山徑活動（預設 150）。")
    parser.add_argument("--verbose", action="store_true", help="顯示詳細除錯日誌。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)
    ensure_directories(settings)

    try:
        res = sync_to_gas(
            settings=settings,
            export_csv=True,
            push=not args.export_only,
            daily_limit=args.daily_limit,
            economy_limit=args.economy_limit,
            trail_limit=args.trail_limit,
        )
    except Exception as exc:
        print(f"GAS 同步失敗：{exc}", file=sys.stderr)
        return 1

    print("\n=== Google Sheets / GAS 摘要匯出完成 ===")
    for name, count in res.row_counts.items():
        print(f"  - {name}: {count} 列")
    for p in res.csv_paths:
        print(f"  CSV：{p}")
    if res.pushed:
        print(f"已成功推送至 GAS Web App：{res.response}")
    else:
        print("（僅匯出本地 CSV，未推送雲端）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
