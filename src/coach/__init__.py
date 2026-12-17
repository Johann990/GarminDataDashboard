"""Phase 6 adaptive sports coaching: longitudinal diagnostics & 50K trail training planner."""

from src.coach.diagnostics import (
    CoachDiagnosticsReport,
    CoachInsight,
    build_concise_reminders,
    compute_pace_hr_anchors,
    compute_seasonal_trends,
    generate_coach_diagnostics,
)
from src.coach.planner import (
    CoachBuildResult,
    build_coach_outputs,
    build_macro_roadmap,
    determine_training_phase,
    estimate_b_race_pacing,
    estimate_race_pacing,
    generate_weekly_plan,
)
from src.coach.summary import (
    build_post_race_review,
    build_today_action_card,
    build_weekly_compliance,
    translate_acwr_zone_zh,
    translate_hrv_status_zh,
    translate_recovery_flag_zh,
)

__all__ = [
    "CoachBuildResult",
    "CoachDiagnosticsReport",
    "CoachInsight",
    "build_coach_outputs",
    "build_concise_reminders",
    "build_macro_roadmap",
    "build_post_race_review",
    "build_today_action_card",
    "build_weekly_compliance",
    "compute_pace_hr_anchors",
    "compute_seasonal_trends",
    "determine_training_phase",
    "estimate_b_race_pacing",
    "estimate_race_pacing",
    "generate_coach_diagnostics",
    "generate_weekly_plan",
    "translate_acwr_zone_zh",
    "translate_hrv_status_zh",
    "translate_recovery_flag_zh",
]
