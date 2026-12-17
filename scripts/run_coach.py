"""CLI entrypoint for Phase 6 longitudinal diagnostics and 50K trail training planner."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.coach.planner import build_coach_outputs  # noqa: E402
from src.config import ensure_directories, load_settings  # noqa: E402


def _parse_iso_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"日期格式錯誤 '{raw}'，請使用 YYYY-MM-DD。") from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="執行長期趨勢診斷並依最近體能狀態與目標賽事生成 50K 越野備賽課表。",
    )
    parser.add_argument("--race-name", default=None, help="目標賽事名稱。")
    parser.add_argument("--race-date", type=_parse_iso_date, default=None, help="賽事日期 YYYY-MM-DD。")
    parser.add_argument("--race-km", type=float, default=None, help="賽事距離 (km)。")
    parser.add_argument("--race-elev", type=float, default=None, help="賽事總爬升 (m)。")
    parser.add_argument("--run-days", type=int, default=None, help="每週預期跑步天數 (3–6)。")
    parser.add_argument("--verbose", action="store_true", help="顯示詳細除錯日誌。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)
    rg = settings.race_goal
    rg = replace(
        rg,
        race_name=args.race_name if args.race_name is not None else rg.race_name,
        race_date=args.race_date if args.race_date is not None else rg.race_date,
        race_distance_km=args.race_km if args.race_km is not None else rg.race_distance_km,
        race_elevation_gain_m=args.race_elev if args.race_elev is not None else rg.race_elevation_gain_m,
        run_days_per_week=max(3, min(6, args.run_days)) if args.run_days is not None else rg.run_days_per_week,
    )
    settings = replace(settings, race_goal=rg)
    ensure_directories(settings)

    res = build_coach_outputs(settings)
    pacing_meta = json.loads(res.pacing_path.read_text(encoding="utf-8"))
    pacing = pacing_meta.get("pacing", {})
    b_pacing = pacing_meta.get("b_race_pacing")
    b_date_str = pacing_meta.get("b_race_date")
    insights_df = pd.read_parquet(res.insights_path)
    weekly_df = pd.read_parquet(res.weekly_plan_path)

    print("\n================ 50K 越野備賽診斷與課表 ================")
    print(
        f"賽事：{rg.race_name} ({rg.race_date.isoformat()}) | 倒數 {res.days_to_race} 天 | 當前階段：{res.phase_label}"
    )
    print(
        f"預估完賽區間：{pacing.get('est_time_range')} | 等效平路距離 {pacing.get('equivalent_flat_km')} km | "
        f"巡航目標 GAP {pacing.get('target_flat_gap_pace')} | 上坡控心率 ≤ {pacing.get('early_hr_cap_bpm')} bpm"
    )

    if b_pacing and b_date_str:
        print(f"\n--- 🏁 近期中繼賽事：{b_pacing.get('race_name')} ({b_date_str}, {b_pacing.get('distance_km')} km) ---")
        print(
            f"近期 EF(GAP) 中位 {b_pacing.get('ef_median')} / P75 {b_pacing.get('ef_p75')} | "
            f"建議目標配速：{b_pacing.get('recommended_pace_str')} → 完賽 {b_pacing.get('recommended_finish_time')}"
        )
        for t in b_pacing.get("tiers", []):
            print(f"  - {t['tier']}: {t['pace_str']} ({t['hr_range']}) → {t['finish_time_str']}")
        for sp in b_pacing.get("splits", []):
            print(f"  * {sp['segment']}: {sp['pace']} @ {sp['hr_cap']}｜{sp['cue']}")

    print("\n--- 長期趨勢與近期體能診斷 ---")
    for _, row in insights_df.iterrows():
        print(f"  [{row['severity'].upper()}] {row['title']}")
        print(f"      建議：{row['action']}")

    print(
        f"\n--- 未來 7 日自適應課表（週總量 {res.weekly_target_km:.1f} km / +{res.weekly_target_elev_m:.0f} m）---"
    )
    cols = ["date", "weekday", "workout_title", "hr_zone", "hr_bpm_range", "target_gap_pace", "auto_reg_status"]
    print(weekly_df[cols].to_string(index=False))
    print("==========================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
