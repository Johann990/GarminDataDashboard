"""CLI entrypoint to generate the interactive Garmin Sports Analytics HTML dashboard."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import ensure_directories, load_settings  # noqa: E402
from src.viz.dashboard import build_dashboard  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="讀取 data/processed/ 量化模型資料表，生成互動式 HTML 儀表板至 reports/dashboard.html。",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="自訂輸出 HTML 路徑（預設 reports/dashboard.html）。",
    )
    parser.add_argument(
        "--plotly-js",
        choices=("inline", "cdn"),
        default="inline",
        help="Plotly.js 嵌入方式：inline（預設，完全離線可開）或 cdn（檔案較小）。",
    )
    parser.add_argument(
        "--load-days",
        type=int,
        default=365,
        help="ACWR 圖表預設顯示最近 N 天視窗（預設 365 天，仍可按 ALL 檢視全部歷史紀錄）。",
    )
    parser.add_argument("--verbose", action="store_true", help="顯示詳細除錯日誌。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.load_days < 7:
        print("參數錯誤：--load-days 必須 >= 7。", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)
    ensure_directories(settings)

    t_start = time.monotonic()
    res = build_dashboard(
        settings=settings,
        output_path=args.output,
        plotly_js=args.plotly_js,
        load_lookback_days=args.load_days,
    )
    elapsed = time.monotonic() - t_start

    print("\n=== Phase 5 互動式儀表板建置完成 ===")
    print(f"圖表數量：{res.chart_count} 組（涵蓋三大核心分析目標）")
    print(f"檔案大小：{res.file_size_kb:,.1f} KB")
    print(f"輸出路徑：{res.output_path}")
    print(f"耗時：{elapsed:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
