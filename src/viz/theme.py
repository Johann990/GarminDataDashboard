"""Shared dark sports-analytics theme and formatting utilities for Plotly charts."""

from __future__ import annotations

import math
from typing import Any

import plotly.graph_objects as go

BG_PAGE = "#0b1120"
BG_CARD = "#111827"
BG_PLOT = "#0f172a"
BORDER = "#1f2937"
GRID_COLOR = "rgba(148, 163, 184, 0.14)"
TEXT_PRIMARY = "#f8fafc"
TEXT_MUTED = "#94a3b8"

GREEN = "#10b981"
AMBER = "#f59e0b"
RED = "#ef4444"
CYAN = "#06b6d4"
BLUE = "#3b82f6"
VIOLET = "#8b5cf6"
SLATE = "#64748b"

ZONE_COLORS: dict[str, str] = {
    "Z0": "#64748b",
    "Z1": "#38bdf8",
    "Z2": "#10b981",
    "Z3": "#eab308",
    "Z4": "#f97316",
    "Z5": "#ef4444",
}

ZONE_LABELS: dict[str, str] = {
    "Z0": "Z0 恢復 (<71% LTHR)",
    "Z1": "Z1 熱身 (71–86%)",
    "Z2": "Z2 有氧輕鬆 (86–96%)",
    "Z3": "Z3 節奏有氧 (96–99%)",
    "Z4": "Z4 乳酸閾值 (99–102%)",
    "Z5": "Z5 最大攝氧 (>102%)",
}

FONT_FAMILY = '"Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif'


def apply_base_layout(
    fig: go.Figure,
    title: str,
    height: int = 440,
    hovermode: str = "x unified",
    **kwargs: Any,
) -> go.Figure:
    """Apply consistent dark sports-analytics styling to a Plotly figure."""
    layout_kwargs: dict[str, Any] = {
        "title": {
            "text": title,
            "x": 0.01,
            "xanchor": "left",
            "font": {"size": 16, "color": TEXT_PRIMARY, "family": FONT_FAMILY},
        },
        "height": height,
        "paper_bgcolor": BG_CARD,
        "plot_bgcolor": BG_PLOT,
        "font": {"color": TEXT_PRIMARY, "family": FONT_FAMILY, "size": 12},
        "hovermode": hovermode,
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1.0,
            "bgcolor": "rgba(17, 24, 39, 0.7)",
            "font": {"size": 11},
        },
        "margin": {"l": 56, "r": 28, "t": 68, "b": 46},
    }
    layout_kwargs.update(kwargs)
    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(
        gridcolor=GRID_COLOR,
        zerolinecolor=GRID_COLOR,
        linecolor=BORDER,
        tickfont={"color": TEXT_MUTED},
    )
    fig.update_yaxes(
        gridcolor=GRID_COLOR,
        zerolinecolor=GRID_COLOR,
        linecolor=BORDER,
        tickfont={"color": TEXT_MUTED},
    )
    return fig


def empty_placeholder_figure(
    title: str,
    message: str,
    height: int = 320,
) -> go.Figure:
    """Return a clean placeholder figure when input data is empty or insufficient."""
    fig = go.Figure()
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font={"size": 14, "color": TEXT_MUTED, "family": FONT_FAMILY},
    )
    apply_base_layout(fig, title=title, height=height, hovermode="closest")
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig


def format_pace_str(sec_per_km: float | None) -> str:
    """Format pace in seconds/km as `M:SS /km`."""
    if sec_per_km is None or not math.isfinite(float(sec_per_km)) or float(sec_per_km) <= 0.0:
        return "N/A"
    total = round(float(sec_per_km))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d} /km"
