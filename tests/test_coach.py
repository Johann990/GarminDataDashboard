"""Offline unit tests for Phase 6 coach diagnostics and 50K trail training planner."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.coach import (
    build_concise_reminders,
    build_macro_roadmap,
    build_post_race_review,
    build_today_action_card,
    build_weekly_compliance,
    compute_seasonal_trends,
    determine_training_phase,
    estimate_b_race_pacing,
    estimate_race_pacing,
    generate_coach_diagnostics,
    generate_weekly_plan,
)
from src.config import (
    AthleteConfig,
    RaceEvent,
    RaceGoalConfig,
    SchedulePreferences,
    build_race_goal_from_events,
    load_settings,
    save_user_profile,
)


def test_compute_seasonal_trends():
    econ_df = pd.DataFrame(
        {
            "activity_id": ["1", "2", "3"],
            "date": pd.to_datetime(["2025-01-15", "2025-07-15", "2026-12-10"]),
            "is_steady_aerobic": [True, True, True],
            "ef_gap": [1.30, 1.18, 1.27],
            "cardiac_drift_pct": [2.4, 4.5, 2.6],
            "avg_hr_bpm": [140.0, 146.0, 142.0],
            "avg_gap_pace_sec_per_km": [320.0, 350.0, 325.0],
        }
    )
    trends = compute_seasonal_trends(econ_df)
    assert len(trends) == 3
    cool_years = trends.loc[trends["season"] == "Cool (Nov–Mar)", "year"].tolist()
    assert cool_years == [2025, 2026]
    assert "Summer (Jun–Sep)" in set(trends["season"])


def test_determine_training_phase_regimes():
    assert determine_training_phase(80)[0] == "base_rebuild"
    assert determine_training_phase(50)[0] == "vert_build"
    assert determine_training_phase(21)[0] == "race_peak"
    assert determine_training_phase(7)[0] == "taper"
    assert determine_training_phase(-2)[0] == "post_race"


def test_macro_roadmap_progression_deload_and_taper():
    goal = RaceGoalConfig(
        race_name="50K 越野跑",
        race_date=date(2027, 3, 6),
        race_distance_km=50.0,
        race_elevation_gain_m=2500.0,
    )
    anchors = {"as_of_date": "2026-12-16", "weekly_km_4w": 25.0, "weekly_elev_4w": 400.0}
    rm = build_macro_roadmap(goal, anchors, as_of_date=date(2026, 12, 16))
    assert len(rm) >= 11
    assert rm.iloc[-1]["week_end"] == "2027-03-06"
    assert rm.iloc[-1]["long_run_km"] == 50.0
    assert rm.iloc[-1]["target_km"] < rm.iloc[-3]["target_km"]  # race week taper
    assert rm["is_deload"].any()


def test_weekly_plan_auto_regulation_and_race_pacing():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    goal = RaceGoalConfig(
        race_name="50K 越野跑",
        race_date=date(2027, 3, 6),
        race_distance_km=50.0,
        race_elevation_gain_m=2500.0,
        run_days_per_week=4,
        b_race_date=None,
    )

    acts = pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "date": pd.to_datetime(["2026-12-10", "2026-12-15"]),
            "activity_type": ["running", "running"],
            "distance_m": [10000.0, 15000.0],
            "elevation_gain_m": [200.0, 400.0],
        }
    )
    econ = pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "date": pd.to_datetime(["2026-12-10", "2026-12-15"]),
            "moving_sec": [3000.0, 4500.0],
            "avg_hr_bpm": [148.0, 150.0],
            "avg_gap_pace_sec_per_km": [330.0, 335.0],
            "ef_gap": [1.25, 1.24],
            "cardiac_drift_pct": [6.5, 6.0],
            "is_steady_aerobic": [True, True],
            "z0_pct": [5.0, 5.0],
            "z1_pct": [25.0, 25.0],
            "z2_pct": [60.0, 60.0],
            "z3_pct": [8.0, 8.0],
            "z4_pct": [2.0, 2.0],
            "z5_pct": [0.0, 0.0],
        }
    )
    trail = pd.DataFrame({"elevation_gain_m": [400.0], "uphill_vam_mph": [620.0]})

    # Yellow recovery flag -> conservative adjustment
    load_yellow = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-16"]),
            "ewma_acwr": [0.80],
            "acwr_zone": ["optimal"],
            "recovery_flag": ["yellow"],
            "hrv_last_night_avg": [47.0],
            "hrv_status": ["UNBALANCED"],
            "resting_hr": [47.0],
            "rhr_delta_bpm": [2.5],
        }
    )
    rep_yellow = generate_coach_diagnostics(
        acts, load_yellow, econ, trail, athlete, goal, as_of_date=date(2026, 12, 16)
    )
    plan_yellow = generate_weekly_plan(goal, rep_yellow, athlete, as_of_date=date(2026, 12, 16))
    assert len(plan_yellow) == 7
    assert (plan_yellow["auto_reg_status"] == "保守調整 (YELLOW)").all()

    # Green recovery flag -> normal volume > yellow volume
    load_green = load_yellow.copy()
    load_green["recovery_flag"] = "green"
    load_green["hrv_status"] = "BALANCED"
    rep_green = generate_coach_diagnostics(
        acts, load_green, econ, trail, athlete, goal, as_of_date=date(2026, 12, 16)
    )
    plan_green = generate_weekly_plan(goal, rep_green, athlete, as_of_date=date(2026, 12, 16))
    assert (plan_green["auto_reg_status"] == "正常執行 (GREEN)").all()
    assert plan_green["target_km"].sum() > plan_yellow["target_km"].sum()

    pacing = estimate_race_pacing(goal, rep_green.anchors, athlete)
    assert pacing["equivalent_flat_km"] == pytest.approx(70.0)
    assert pacing["est_time_fast_hr"] > 6.5
    assert pacing["early_hr_cap_bpm"] == 157


def test_b_race_taper_and_post_race_recovery_plan():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    goal = RaceGoalConfig(
        race_name="50K 越野跑",
        race_date=date(2027, 3, 6),
        race_distance_km=50.0,
        race_elevation_gain_m=2500.0,
        b_race_name="Spring Half",
        b_race_date=date(2026, 12, 20),
        b_race_distance_km=21.1,
    )
    econ = pd.DataFrame(
        {
            "activity_id": ["1", "2", "3", "4", "5"],
            "date": pd.to_datetime(["2026-11-15", "2026-11-25", "2026-12-01", "2026-12-06", "2026-12-15"]),
            "distance_m": [10000.0, 12000.0, 8000.0, 21300.0, 6860.0],
            "moving_sec": [3000.0, 3600.0, 2400.0, 6800.0, 2030.0],
            "avg_hr_bpm": [148.0, 150.0, 145.0, 158.6, 151.4],
            "avg_gap_pace_sec_per_km": [320.0, 315.0, 325.0, 319.0, 296.0],
            "ef_gap": [1.26, 1.27, 1.25, 1.19, 1.34],
            "cardiac_drift_pct": [3.0, 3.5, 2.8, 4.0, 8.2],
            "is_steady_aerobic": [True, True, True, True, False],
            "z0_pct": [5.0] * 5,
            "z1_pct": [25.0] * 5,
            "z2_pct": [60.0] * 5,
            "z3_pct": [8.0] * 5,
            "z4_pct": [2.0] * 5,
            "z5_pct": [0.0] * 5,
        }
    )
    load = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-16"]),
            "ewma_acwr": [0.79],
            "acwr_zone": ["undertrained"],
            "recovery_flag": ["yellow"],
            "hrv_last_night_avg": [47.0],
            "hrv_status": ["UNBALANCED"],
            "resting_hr": [47.0],
        }
    )
    rep = generate_coach_diagnostics(pd.DataFrame(), load, econ, pd.DataFrame(), athlete, goal, as_of_date=date(2026, 12, 16))
    b_pacing = estimate_b_race_pacing("Spring Half", 21.1, econ, athlete, as_of_date=date(2026, 12, 16))
    assert len(b_pacing["tiers"]) == 3
    assert len(b_pacing["splits"]) == 3

    plan = generate_weekly_plan(goal, rep, athlete, as_of_date=date(2026, 12, 16), b_race_pacing=b_pacing)
    by_date = plan.set_index("date")
    assert by_date.loc["2026-12-18", "target_km"] == 0.0
    assert by_date.loc["2026-12-19", "target_km"] <= 3.0
    assert by_date.loc["2026-12-20", "target_km"] == pytest.approx(21.1)
    assert "Spring Half" in by_date.loc["2026-12-20", "workout_title"]
    assert by_date.loc["2026-12-21", "target_km"] == 0.0
    assert by_date.loc["2026-12-22", "target_km"] == 0.0


def test_user_profile_persistence_roundtrip(tmp_path):
    athlete = AthleteConfig(lthr_bpm=168.0, max_hr_bpm=180.0, resting_hr_bpm=43.0, ftp_watts=315.0)
    goal = RaceGoalConfig(
        race_name="2027 50K 縱走",
        race_date=date(2027, 3, 6),
        race_distance_km=52.0,
        race_elevation_gain_m=3200.0,
        run_days_per_week=5,
        b_race_name=None,
        b_race_date=None,
        b_race_distance_km=None,
    )
    saved_path = save_user_profile(tmp_path, athlete, goal)
    assert saved_path == tmp_path.resolve() / "data" / "user_profile.json"
    assert saved_path.is_file()

    reloaded = load_settings(env_file=tmp_path / ".env", project_root=tmp_path)
    assert reloaded.athlete.lthr_bpm == pytest.approx(168.0)
    assert reloaded.athlete.max_hr_bpm == pytest.approx(180.0)
    assert reloaded.athlete.resting_hr_bpm == pytest.approx(43.0)
    assert reloaded.athlete.ftp_watts == pytest.approx(315.0)
    assert reloaded.race_goal.race_name == "2027 50K 縱走"
    assert reloaded.race_goal.race_date == date(2027, 3, 6)
    assert reloaded.race_goal.race_distance_km == pytest.approx(52.0)
    assert reloaded.race_goal.race_elevation_gain_m == pytest.approx(3200.0)
    assert reloaded.race_goal.run_days_per_week == 5
    assert reloaded.race_goal.b_race_name is None
    assert reloaded.race_goal.b_race_date is None
    assert reloaded.race_goal.b_race_distance_km is None


def test_multi_race_calendar_and_schedule_persistence(tmp_path):
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    races = [
        RaceEvent("City 11K", date(2027, 1, 10), 11.0, 40.0, "C", "以賽代練測心率"),
        RaceEvent("Spring Half", date(2026, 12, 20), 21.1, 80.0, "B", "穩進 1:48 護腿"),
        RaceEvent("50K 越野跑", date(2027, 3, 6), 50.0, 2500.0, "A", "安全完賽 7.5h 內"),
    ]
    sched = SchedulePreferences(
        run_days_per_week=4,
        long_run_weekday=6,
        cross_train_weekdays=(2,),
        unavailable_weekdays=(0,),
        busy_dates=("2026-12-19",),
        date_swaps=(("2026-12-17", "2026-12-18"),),
    )
    goal = build_race_goal_from_events(races, schedule=sched, as_of=date(2026, 12, 16))
    save_user_profile(tmp_path, athlete, goal)

    reloaded = load_settings(env_file=tmp_path / ".env", project_root=tmp_path)
    rg = reloaded.race_goal
    assert len(rg.all_races()) == 3
    primary = rg.primary_race(as_of=date(2026, 12, 16))
    assert primary.race_name == "50K 越野跑"
    assert primary.goal_note == "安全完賽 7.5h 內"
    assert rg.schedule.long_run_weekday == 6
    assert rg.schedule.unavailable_weekdays == (0,)
    assert rg.schedule.busy_dates == ("2026-12-19",)
    assert rg.schedule.date_swaps == (("2026-12-17", "2026-12-18"),)


def test_b_race_proportional_splits_for_short_race():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    econ = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-01", "2026-12-06", "2026-12-10", "2026-12-12", "2026-12-15"]),
            "distance_m": [10000.0] * 5,
            "ef_gap": [1.24, 1.25, 1.23, 1.26, 1.27],
        }
    )
    res = estimate_b_race_pacing("City 11K", 11.0, econ, athlete, as_of_date=date(2026, 12, 16))
    segs = [s["segment"] for s in res["splits"]]
    assert len(segs) == 3
    assert segs[0].startswith("0–2.8 km")
    assert segs[1].startswith("2.8–7.9 km")
    assert segs[2].startswith("7.9–11 km")


def test_weekly_plan_conflict_rescheduling_and_swaps():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    sched = SchedulePreferences(
        run_days_per_week=4,
        long_run_weekday=5,
        cross_train_weekdays=(2,),
        unavailable_weekdays=(),
        busy_dates=("2026-12-19",),  # Saturday blocked
        date_swaps=(),
    )
    goal = RaceGoalConfig(
        race_name="50K 越野跑",
        race_date=date(2027, 3, 6),
        race_distance_km=50.0,
        race_elevation_gain_m=2500.0,
        b_race_name=None,
        b_race_date=None,
        b_race_distance_km=None,
        schedule=sched,
    )
    load = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-16"]),
            "ewma_acwr": [1.05],
            "acwr_zone": ["optimal"],
            "recovery_flag": ["green"],
            "hrv_last_night_avg": [52.0],
            "hrv_status": ["BALANCED"],
            "resting_hr": [45.0],
        }
    )
    rep = generate_coach_diagnostics(pd.DataFrame(), load, pd.DataFrame(), pd.DataFrame(), athlete, goal, as_of_date=date(2026, 12, 16))
    plan = generate_weekly_plan(goal, rep, athlete, as_of_date=date(2026, 12, 16), schedule=sched)
    by_date = plan.set_index("date")
    assert by_date.loc["2026-12-19", "target_km"] == 0.0
    assert by_date.loc["2026-12-19", "session_type"] == "行程衝突"
    # Long run shifts onto another available day (not Sat 12-19)
    assert "長距離爬升" in plan["session_type"].tolist()
    assert by_date.loc["2026-12-19", "session_type"] != "長距離爬升"

    # Now swap 2026-12-17 and 2026-12-18
    sched_swap = SchedulePreferences(
        run_days_per_week=4,
        long_run_weekday=5,
        cross_train_weekdays=(2,),
        busy_dates=("2026-12-19",),
        date_swaps=(("2026-12-17", "2026-12-18"),),
    )
    plan_swapped = generate_weekly_plan(goal, rep, athlete, as_of_date=date(2026, 12, 16), schedule=sched_swap)
    sw_date = plan_swapped.set_index("date")
    assert sw_date.loc["2026-12-17", "workout_title"] == by_date.loc["2026-12-18", "workout_title"]
    assert sw_date.loc["2026-12-18", "workout_title"] == by_date.loc["2026-12-17", "workout_title"]
    assert sw_date.loc["2026-12-17", "weekday"] == "週四"


def test_concise_reminders_generated():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    goal = build_race_goal_from_events(
        [
            RaceEvent("City 11K", date(2027, 1, 10), 11.0, 0.0, "B", "驗收心率區間"),
            RaceEvent("50K 越野跑", date(2027, 3, 6), 50.0, 2500.0, "A", "無傷完賽"),
        ],
        as_of=date(2026, 12, 16),
    )
    load = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-16"]),
            "ewma_acwr": [0.79],
            "acwr_zone": ["undertrained"],
            "recovery_flag": ["yellow"],
            "hrv_last_night_avg": [47.0],
            "hrv_status": ["UNBALANCED"],
            "resting_hr": [47.0],
            "rhr_delta_bpm": [2.8],
        }
    )
    rep = generate_coach_diagnostics(pd.DataFrame(), load, pd.DataFrame(), pd.DataFrame(), athlete, goal, as_of_date=date(2026, 12, 16))
    reminders = build_concise_reminders(rep, goal, as_of_date=date(2026, 12, 16))
    assert 3 <= len(reminders) <= 5
    for item in reminders:
        assert {"icon", "tag", "summary", "action"}.issubset(item.keys())


def test_today_action_card_and_weekly_compliance():
    load = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-12-17"]),
            "ewma_acwr": [0.85],
            "acwr_zone": ["optimal"],
            "recovery_flag": ["yellow"],
            "hrv_last_night_avg": [48.0],
            "hrv_status": ["UNBALANCED"],
            "resting_hr": [46.0],
            "rhr_delta_bpm": [2.0],
        }
    )
    weekly = pd.DataFrame(
        {
            "date": ["2026-12-17", "2026-12-19"],
            "weekday": ["週四", "週六"],
            "session_type": ["賽前減量", "長距離爬升"],
            "workout_title": ["賽前輕鬆跑 4.5 km", "山徑長跑 12 km"],
            "target_km": [4.5, 12.0],
            "target_elev_m": [0.0, 300.0],
            "hr_zone": ["Z1", "Z2"],
            "hr_bpm_range": ["117–141 bpm", "142–157 bpm"],
            "target_gap_pace": ["5:52 /km", "5:31 /km"],
            "auto_reg_status": ["賽前減量", "保守調整"],
            "rationale": ["暖機", "累積爬升"],
        }
    )
    card = build_today_action_card(load, weekly, today_date=date(2026, 12, 17))
    assert card["is_exact_today"] is True
    assert card["status_icon"] == "🟡"
    assert "黃燈" in card["status_label"]
    assert "偏低失衡" in card["status_detail"]
    assert card["workout_title"] == "賽前輕鬆跑 4.5 km"

    acts = pd.DataFrame(
        {
            "date": ["2026-12-15", "2026-12-16"],
            "activity_type": ["running", "badminton"],
            "distance_m": [6800.0, 0.0],
            "elevation_gain_m": [150.0, 0.0],
            "activity_training_load": [80.0, 120.0],
        }
    )
    goal = RaceGoalConfig(run_days_per_week=4)
    comp = build_weekly_compliance(acts, weekly, goal, today_date=date(2026, 12, 17))
    assert comp["actual_run_km"] == pytest.approx(6.8)
    assert comp["target_km"] == pytest.approx(16.5)
    assert comp["actual_elev_m"] == pytest.approx(150.0)
    assert comp["run_load"] == pytest.approx(80.0)
    assert comp["cross_load"] == pytest.approx(120.0)
    assert comp["cross_load_pct"] == pytest.approx(60.0)
    assert comp["cross_types_str"] == "羽球"


def test_post_race_review_triggers_only_for_completed_scheduled_race():
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    goal = build_race_goal_from_events(
        [
            RaceEvent("Spring Half", date(2026, 12, 20), 21.1, 40.0, "B", "穩進 1:45"),
            RaceEvent("50K 越野跑", date(2027, 3, 6), 50.0, 2500.0, "A", ""),
        ],
        as_of=date(2026, 12, 17),
    )
    acts_pre = pd.DataFrame(
        {
            "activity_id": ["10"],
            "date": ["2026-12-15"],
            "activity_type": ["running"],
            "distance_m": [6860.0],
            "moving_duration_sec": [2030.0],
            "elevation_gain_m": [10.0],
            "avg_speed_mps": [3.38],
            "avg_hr": [151.0],
        }
    )
    # Before race day: returns None (strictly race-only!)
    assert build_post_race_review(acts_pre, pd.DataFrame(), pd.DataFrame(), goal, athlete, as_of_date=date(2026, 12, 17)) is None

    # After 2026-12-20 half marathon completed: returns post-race debrief
    acts_post = pd.DataFrame(
        {
            "activity_id": ["20"],
            "date": ["2026-12-20"],
            "activity_type": ["running"],
            "distance_m": [21200.0],
            "moving_duration_sec": [6200.0],
            "elevation_gain_m": [45.0],
            "avg_speed_mps": [3.42],
            "avg_hr": [161.0],
        }
    )
    econ_post = pd.DataFrame(
        {
            "activity_id": ["20"],
            "avg_gap_pace_sec_per_km": [291.0],
            "ef_gap": [1.28],
            "cardiac_drift_pct": [4.2],
        }
    )
    review = build_post_race_review(acts_post, econ_post, pd.DataFrame(), goal, athlete, as_of_date=date(2026, 12, 21))
    assert review is not None
    assert review["race_name"] == "Spring Half"
    assert review["actual_km"] == pytest.approx(21.2)
    assert review["duration_str"] == "1h 43m"
    assert review["cardiac_drift_pct"] == pytest.approx(4.2)


def test_language_preference_persistence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("APP_LANGUAGE", raising=False)
    athlete = AthleteConfig(lthr_bpm=165.0, max_hr_bpm=177.0, resting_hr_bpm=44.0)
    goal = build_race_goal_from_events(
        [RaceEvent("Demo 50K", date(2027, 3, 6), 50.0, 2500.0, "A", "")],
        as_of=date(2026, 12, 17),
    )
    save_user_profile(tmp_path, athlete, goal, language="en")
    reloaded = load_settings(project_root=tmp_path)
    assert reloaded.language == "en"

    save_user_profile(tmp_path, athlete, goal, language="zh")
    reloaded_zh = load_settings(project_root=tmp_path)
    assert reloaded_zh.language == "zh"
