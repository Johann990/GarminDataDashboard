"""Visualization & reporting layer: generates interactive HTML dashboard and charts."""

from src.viz.charts_activity import (
    build_activity_zone_bar_chart,
    build_single_activity_timeseries_chart,
)
from src.viz.charts_economy import (
    build_ef_drift_chart,
    build_hr_zone_mix_chart,
    build_mechanics_chart,
)
from src.viz.charts_load import build_acwr_chart, build_recovery_chart
from src.viz.charts_trail import (
    build_gap_comparison_chart,
    build_grade_profile_chart,
    build_trail_fatigue_chart,
)
from src.viz.dashboard import DashboardBuildResult, build_dashboard, render_dashboard_html

__all__ = [
    "DashboardBuildResult",
    "build_acwr_chart",
    "build_activity_zone_bar_chart",
    "build_dashboard",
    "build_ef_drift_chart",
    "build_gap_comparison_chart",
    "build_grade_profile_chart",
    "build_hr_zone_mix_chart",
    "build_mechanics_chart",
    "build_recovery_chart",
    "build_single_activity_timeseries_chart",
    "build_trail_fatigue_chart",
    "render_dashboard_html",
]
