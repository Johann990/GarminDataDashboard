"""Offline CLI entrypoint to parse raw Garmin JSON and .fit files into Parquet."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import ensure_directories, load_settings  # noqa: E402
from src.parsers.activity_parser import build_activities_table  # noqa: E402
from src.parsers.daily_parser import build_daily_wellness  # noqa: E402
from src.parsers.fit_parser import build_fit_datasets  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_workers = min(4, os.cpu_count() or 1)
    parser = argparse.ArgumentParser(
        description="純離線解析 data/raw/ 中的每日健康 JSON、活動摘要與 .fit 檔，輸出 Parquet 至 data/processed/。",
    )
    parser.add_argument(
        "--only",
        choices=("all", "daily", "activities", "fit"),
        default="all",
        help="指定建置項目：all（預設）、daily、activities 或 fit。",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略增量快取，強制重新解析所有 .fit 檔案。",
    )
    parser.add_argument(
        "--drop-gps",
        action="store_true",
        help="不在 fit_records/*.parquet 中儲存 lat_deg 與 lon_deg 經緯度欄位。",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=default_workers,
        help=f"解析 .fit 使用的平行處理序數量（預設 {default_workers}；設為 1 使用單核心）。",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="顯示詳細除錯日誌。",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.workers < 1:
        print("參數錯誤：--workers 必須 >= 1。", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)
    ensure_directories(settings)
    t_start = time.monotonic()

    if args.only in ("all", "daily"):
        daily_res = build_daily_wellness(settings)
        print(f"\n=== 每日健康總表 (daily_wellness.parquet) ===")
        print(f"原始檔：{daily_res.files_found} 筆 | 寫入列數：{daily_res.rows_written} | 錯誤：{len(daily_res.errors)}")
        print(f"輸出路徑：{daily_res.output_path}")
        for err in daily_res.errors[:5]:
            print(f"  - {err}")

    if args.only in ("all", "activities"):
        act_res = build_activities_table(settings)
        print(f"\n=== 活動摘要總表 (activities.parquet) ===")
        print(f"原始檔：{act_res.files_found} 筆 | 寫入列數：{act_res.rows_written} | 錯誤：{len(act_res.errors)}")
        print(f"輸出路徑：{act_res.output_path}")
        for err in act_res.errors[:5]:
            print(f"  - {err}")

    if args.only in ("all", "fit"):
        fit_res = build_fit_datasets(
            settings,
            force=args.force,
            drop_gps=args.drop_gps,
            workers=args.workers,
        )
        print(f"\n=== .fit 秒級時間序列與分段表 ===")
        print(
            f"掃描 .fit：{fit_res.files_found} 份 | 新解析：{fit_res.parsed} | "
            f"增量略過：{fit_res.skipped} | 失敗：{fit_res.failed}"
        )
        print(f"累計 1Hz 紀錄：{fit_res.total_records:,} 列 | 累計分段 (Laps)：{fit_res.total_laps:,} 列")
        print(f"序列目錄：{settings.processed_fit_records_dir}")
        print(f"分段總表：{settings.processed_dir / 'fit_laps.parquet'}")
        for err in fit_res.errors[:10]:
            print(f"  - {err}")

    elapsed = time.monotonic() - t_start
    print(f"\n離線建置完成（耗時 {elapsed:.2f} 秒）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
