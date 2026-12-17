"""Offline CLI entrypoint to run Phase 4 quantitative sports analytics models."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import ensure_directories, load_settings  # noqa: E402
from src.metrics.running_economy import build_running_economy_metrics  # noqa: E402
from src.metrics.trail_gap import build_trail_gap_metrics  # noqa: E402
from src.metrics.training_load import build_training_load_metrics  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="純離線執行三大量化運動分析模型（ACWR/HRV、EF/Cardiac Drift、GAP/山徑爬升）。",
    )
    parser.add_argument(
        "--only",
        choices=("all", "load", "economy", "trail"),
        default="all",
        help="指定執行模型：all（預設）、load、economy 或 trail。",
    )
    parser.add_argument("--lthr", type=float, default=None, help="覆寫乳酸閾值心率 LTHR (bpm)。")
    parser.add_argument("--max-hr", type=float, default=None, help="覆寫最大心率 HR_max (bpm)。")
    parser.add_argument("--resting-hr", type=float, default=None, help="覆寫靜息心率 RHR (bpm)。")
    parser.add_argument("--ftp", type=float, default=None, help="覆寫跑步功能閾值功率 FTP (W)。")
    parser.add_argument("--verbose", action="store_true", help="顯示詳細除錯日誌。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)
    athlete = settings.athlete
    athlete = replace(
        athlete,
        lthr_bpm=args.lthr if args.lthr is not None else athlete.lthr_bpm,
        max_hr_bpm=args.max_hr if args.max_hr is not None else athlete.max_hr_bpm,
        resting_hr_bpm=args.resting_hr if args.resting_hr is not None else athlete.resting_hr_bpm,
        ftp_watts=args.ftp if args.ftp is not None else athlete.ftp_watts,
    )
    if min(athlete.lthr_bpm, athlete.max_hr_bpm, athlete.resting_hr_bpm, athlete.ftp_watts) <= 0.0:
        print("參數錯誤：生理參數必須 > 0。", file=sys.stderr)
        return 2
    if athlete.resting_hr_bpm >= athlete.max_hr_bpm:
        print("參數錯誤：靜息心率必須小於最大心率。", file=sys.stderr)
        return 2

    settings = replace(settings, athlete=athlete)
    ensure_directories(settings)

    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    print(
        f"生理基準參數：LTHR={athlete.lthr_bpm:.0f} | HRmax={athlete.max_hr_bpm:.0f} | "
        f"RHR={athlete.resting_hr_bpm:.0f} | FTP={athlete.ftp_watts:.0f}W"
    )
    print(f"Jack Daniels %LTHR 區間上限 (bpm)：Z0<{b1} | Z1<{b2} | Z2<{b3} | Z3<{b4} | Z4<={b5} | Z5>{b5}")

    t_start = time.monotonic()

    if args.only in ("all", "load"):
        res_load = build_training_load_metrics(settings)
        print("\n=== 目標 1：訓練負荷 (EWMA ACWR) 與恢復監控 ===")
        print(
            f"輸出天數：{res_load.days_written:,} 天 | 納入活動：{res_load.activities_used} 場 | "
            f"TRIMP 補齊：{res_load.trimp_fallback_activities} 場（校正係數 {res_load.trimp_scale_factor:.3f}）"
        )
        print(f"輸出路徑：{res_load.output_path}")
        if res_load.days_written > 0:
            df_l = pd.read_parquet(res_load.output_path)
            latest = df_l.iloc[-1]
            acwr_str = f"{latest['ewma_acwr']:.2f}" if pd.notna(latest["ewma_acwr"]) else "N/A"
            print(
                f"最新一日 ({latest['date'].strftime('%Y-%m-%d')})：EWMA ACWR={acwr_str} ({latest['acwr_zone']}) | "
                f"恢復燈號={latest['recovery_flag']}"
            )

    if args.only in ("all", "economy"):
        res_econ = build_running_economy_metrics(settings)
        print("\n=== 目標 2：跑姿經濟性、有氧效率 (EF) 與心率漂移 ===")
        print(
            f"解析跑步場次：{res_econ.activities_processed} 場 | 穩定有氧合格場：{res_econ.steady_aerobic_runs} 場"
        )
        print(f"輸出路徑：{res_econ.output_path}")
        if res_econ.rows_written > 0:
            df_e = pd.read_parquet(res_econ.output_path)
            steady = df_e[df_e["is_steady_aerobic"]]
            if not steady.empty:
                print(
                    f"穩定有氧跑中位數：EF(speed)={steady['ef_speed'].median():.2f} | "
                    f"EF(GAP)={steady['ef_gap'].median():.2f} | "
                    f"Cardiac Drift={steady['cardiac_drift_pct'].median():.2f}%"
                )

    if args.only in ("all", "trail"):
        res_trail = build_trail_gap_metrics(settings)
        print("\n=== 目標 3：山徑越野 GAP 與坡度爬升模型 ===")
        print(
            f"解析場次：{res_trail.activities_processed} 場 | 分坡度區間列數：{res_trail.bin_rows:,} 列"
        )
        print(f"總表路徑：{res_trail.summary_path}")
        print(f"分坡度表：{res_trail.bins_path}")
        if res_trail.summary_rows > 0:
            df_t = pd.read_parquet(res_trail.summary_path)
            hilly = df_t[df_t["elevation_gain_m"].fillna(0) >= 200]
            if not hilly.empty:
                print(
                    f"高爬升活動 (>=200m, {len(hilly)} 場) 中位數：GAP 節省配速="
                    f"{hilly['gap_pace_gain_sec_per_km'].median():.1f} 秒/km | "
                    f"上坡 VAM={hilly['uphill_vam_mph'].median():.0f} m/h"
                )

    elapsed = time.monotonic() - t_start
    print(f"\nPhase 4 量化模型運算完成（耗時 {elapsed:.2f} 秒）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
