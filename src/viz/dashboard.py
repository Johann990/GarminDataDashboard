"""Self-contained interactive HTML sports analytics dashboard builder."""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from plotly.offline import get_plotlyjs

from src.coach.summary import (
    format_duration_hm,
    translate_acwr_zone,
    translate_hrv_status,
    translate_recovery_flag,
)
from src.config import AthleteConfig, Settings
from src.fetch.rate_limit import write_bytes_atomic
from src.i18n import normalize_lang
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
from src.viz.theme import format_pace_str

PLOTLY_CDN_URL = "https://cdn.plot.ly/plotly-latest.min.js"


@dataclass
class DashboardBuildResult:
    """Metadata returned after writing the HTML dashboard."""

    output_path: Path
    chart_count: int
    file_size_kb: float
    generated_at: str


def _latest_valid(df: pd.DataFrame, col: str) -> Any:
    if df.empty or col not in df.columns:
        return None
    s = df[col].dropna()
    return s.iloc[-1] if not s.empty else None


def compute_kpi_cards(
    load_df: pd.DataFrame,
    econ_df: pd.DataFrame,
    trail_df: pd.DataFrame,
    athlete: AthleteConfig,
    lang: str = "zh",
) -> list[dict[str, str]]:
    """Compute 6 executive KPI cards summarizing all three analytics goals (`zh` or `en`)."""
    norm_lang = normalize_lang(lang)
    is_en = norm_lang == "en"
    cards: list[dict[str, str]] = []

    # 1. EWMA ACWR
    acwr_val = None
    acwr_zone = "N/A"
    acute_val = None
    chronic_val = None
    if not load_df.empty and "date" in load_df.columns:
        ld = load_df.sort_values("date")
        last_row = ld.iloc[-1]
        if pd.notna(last_row.get("ewma_acwr")):
            acwr_val = float(last_row["ewma_acwr"])
        if pd.notna(last_row.get("acwr_zone")):
            acwr_zone = str(last_row["acwr_zone"])
        if pd.notna(last_row.get("ewma_acute_load")):
            acute_val = float(last_row["ewma_acute_load"])
        if pd.notna(last_row.get("ewma_chronic_load")):
            chronic_val = float(last_row["ewma_chronic_load"])

    acwr_tone = "cyan"
    if acwr_val is not None:
        if 0.8 <= acwr_val <= 1.3:
            acwr_tone = "green"
        elif acwr_val > 1.5:
            acwr_tone = "red"
        elif acwr_val > 1.3 or acwr_val < 0.8:
            acwr_tone = "amber"

    cards.append(
        {
            "title": "EWMA Workload Ratio (ACWR)" if is_en else "EWMA 急慢性負荷比 (ACWR)",
            "value": f"{acwr_val:.2f}" if acwr_val is not None else "N/A",
            "sub": (
                (
                    f"{translate_acwr_zone(acwr_zone, lang=norm_lang)} | Acute {acute_val:.0f} / Chronic {chronic_val:.0f}"
                    if is_en
                    else f"{translate_acwr_zone(acwr_zone, lang=norm_lang)} | 急性 {acute_val:.0f} / 慢性 {chronic_val:.0f}"
                )
                if acute_val is not None and chronic_val is not None
                else ("Requires 28d calendar load" if is_en else "累積滿 28 天日曆負荷後顯示")
            ),
            "tone": acwr_tone,
        }
    )

    # 2. Recovery & HRV
    rhr_val = _latest_valid(load_df, "resting_hr")
    hrv_val = _latest_valid(load_df, "hrv_last_night_avg")
    hrv_status = _latest_valid(load_df, "hrv_status")
    sleep_val = _latest_valid(load_df, "sleep_score")
    flag_val = _latest_valid(load_df, "recovery_flag")
    flag_icon, _, rec_tone = translate_recovery_flag(str(flag_val) if flag_val is not None else None, lang=norm_lang)
    flag_short = (
        {"green": "Green", "amber": "Yellow", "red": "Red"}.get(rec_tone, "Baseline")
        if is_en
        else {"green": "綠燈", "amber": "黃燈", "red": "紅燈"}.get(rec_tone, "建立中")
    )
    hrv_lbl = translate_hrv_status(str(hrv_status) if hrv_status is not None else None, lang=norm_lang)
    cards.append(
        {
            "title": "Recovery Flag & HRV" if is_en else "最新恢復燈號與 HRV",
            "value": f"{flag_icon} {flag_short}" + (f" · HRV {float(hrv_val):.0f} ms" if hrv_val is not None else ""),
            "sub": (
                (
                    f"HRV {hrv_lbl} | RHR {float(rhr_val):.0f} bpm | Sleep {float(sleep_val):.0f}"
                    if is_en
                    else f"HRV {hrv_lbl} | 靜息 {float(rhr_val):.0f} bpm | 睡眠 {float(sleep_val):.0f}"
                )
                if rhr_val is not None and sleep_val is not None
                else ("Sync daily metrics for readiness" if is_en else "補抓每日健康指標後顯示完整恢復監控")
            ),
            "tone": rec_tone if rec_tone in {"green", "amber", "red"} else "cyan",
        }
    )

    # 3. 90d Steady Aerobic EF & Cardiac Drift
    ef_val = None
    drift_val = None
    z2_pace_val = None
    steady_cnt = 0
    if not econ_df.empty and "date" in econ_df.columns:
        ed = econ_df.copy()
        ed["date"] = pd.to_datetime(ed["date"], errors="coerce")
        cutoff_90 = ed["date"].max() - pd.Timedelta(days=90)
        steady = ed.loc[(ed["date"] >= cutoff_90) & ed["is_steady_aerobic"].fillna(False)]
        if steady.empty:
            steady = ed.loc[ed["is_steady_aerobic"].fillna(False)]
        steady_cnt = len(steady)
        if not steady.empty:
            if steady["ef_gap"].notna().any():
                ef_val = float(steady["ef_gap"].median())
            if steady["cardiac_drift_pct"].notna().any():
                drift_val = float(steady["cardiac_drift_pct"].median())
            if "avg_gap_pace_sec_per_km" in steady.columns and steady["avg_gap_pace_sec_per_km"].notna().any():
                z2_pace_val = format_pace_str(float(steady["avg_gap_pace_sec_per_km"].median()))

    drift_tone = "cyan"
    if drift_val is not None:
        drift_tone = "green" if drift_val < 5.0 else ("amber" if drift_val <= 8.0 else "red")

    pace_note = (f"Easy ~{z2_pace_val} | " if is_en else f"穩氧約 {z2_pace_val} | ") if z2_pace_val and z2_pace_val != "N/A" else ""
    cards.append(
        {
            "title": "90d Aerobic Efficiency EF(GAP)" if is_en else "近 90 日有氧效率 EF(GAP)",
            "value": f"{ef_val:.2f}" if ef_val is not None else "N/A",
            "sub": (
                (
                    f"{pace_note}Drift {drift_val:.1f}% ({steady_cnt} runs)"
                    if is_en
                    else f"{pace_note}漂移 {drift_val:.1f}%（{steady_cnt} 場）"
                )
                if drift_val is not None
                else ("Insufficient steady aerobic runs" if is_en else "尚無足夠穩定有氧跑資料")
            ),
            "tone": drift_tone,
        }
    )

    # 4. Running Mechanics (90d or all)
    cad_val = gct_val = vo_val = None
    if not econ_df.empty and "date" in econ_df.columns:
        ed = econ_df.copy()
        ed["date"] = pd.to_datetime(ed["date"], errors="coerce")
        cutoff_90 = ed["date"].max() - pd.Timedelta(days=90)
        recent = ed.loc[ed["date"] >= cutoff_90]
        if "avg_gct_ms" in recent.columns and recent["avg_gct_ms"].notna().sum() < 3:
            recent = ed
        if "avg_cadence_spm" in recent.columns and recent["avg_cadence_spm"].notna().any():
            cad_val = float(recent["avg_cadence_spm"].median())
        if "avg_gct_ms" in recent.columns and recent["avg_gct_ms"].notna().any():
            gct_val = float(recent["avg_gct_ms"].median())
        if "avg_vo_mm" in recent.columns and recent["avg_vo_mm"].notna().any():
            vo_val = float(recent["avg_vo_mm"].median())

    cards.append(
        {
            "title": "90d Running Mechanics" if is_en else "近 90 日跑姿經濟性中位數",
            "value": f"{cad_val:.0f} spm" if cad_val is not None else "N/A",
            "sub": (
                (
                    f"GCT {gct_val:.0f} ms | VO {vo_val:.1f} mm"
                    if is_en
                    else f"觸地 {gct_val:.0f} ms | 垂直振幅 {vo_val:.1f} mm"
                )
                if gct_val is not None and vo_val is not None
                else ("No advanced dynamics fields" if is_en else "無進階動態欄位")
            ),
            "tone": "cyan",
        }
    )

    # 5. Trail & Climb GAP / VAM
    hilly_cnt = 0
    gap_gain = None
    vam_val = None
    if not trail_df.empty and "elevation_gain_m" in trail_df.columns:
        hilly = trail_df.loc[pd.to_numeric(trail_df["elevation_gain_m"], errors="coerce").fillna(0.0) >= 200.0]
        hilly_cnt = len(hilly)
        if not hilly.empty:
            if hilly["gap_pace_gain_sec_per_km"].notna().any():
                gap_gain = float(hilly["gap_pace_gain_sec_per_km"].median())
            if hilly["uphill_vam_mph"].notna().any():
                vam_val = float(hilly["uphill_vam_mph"].median())

    time_1k = format_duration_hm((1000.0 / vam_val) * 3600.0) if vam_val is not None and vam_val >= 100.0 else None
    time_note = (f"~{time_1k}/+1000m | " if is_en else f"每+1000m 約 {time_1k} | ") if time_1k and time_1k != "—" else ""
    cards.append(
        {
            "title": "Hilly Trail (>=200m) Model" if is_en else "高爬升山徑 (≥200m) 模型",
            "value": f"{vam_val:.0f} m/h" if vam_val is not None else (f"{hilly_cnt} acts" if is_en else f"{hilly_cnt} 場"),
            "sub": (
                (
                    f"{time_note}{hilly_cnt} acts · GAP -{gap_gain:.0f}s/km"
                    if is_en
                    else f"{time_note}{hilly_cnt} 場 · GAP 省 {gap_gain:.0f} 秒/km"
                )
                if gap_gain is not None
                else ("Accumulate >=200m climb sessions" if is_en else "累積 ≥200m 爬升活動後顯示")
            ),
            "tone": "green" if hilly_cnt > 0 else "neutral",
        }
    )

    # 6. Athlete Physiological Config & Coverage
    b1, b2, b3, b4, b5 = athlete.hr_zone_thresholds_bpm()
    run_cnt = len(econ_df) if not econ_df.empty else 0
    day_cnt = len(load_df) if not load_df.empty else 0
    cards.append(
        {
            "title": "Jack Daniels %LTHR Zones" if is_en else "Jack Daniels %LTHR 基準",
            "value": f"LTHR {athlete.lthr_bpm:.0f} / Max {athlete.max_hr_bpm:.0f}",
            "sub": (
                f"Z2 {b2}–{b3 - 1} · Z4 {b4}–{b5} bpm | {day_cnt:,}d · {run_cnt} runs"
                if is_en
                else f"Z2 {b2}–{b3 - 1} · Z4 {b4}–{b5} bpm | {day_cnt:,} 天 · {run_cnt} 場跑步"
            ),
            "tone": "neutral",
        }
    )
    return cards


def render_dashboard_html(
    load_df: pd.DataFrame,
    econ_df: pd.DataFrame,
    trail_summary_df: pd.DataFrame,
    trail_bins_df: pd.DataFrame,
    athlete: AthleteConfig,
    plotly_js: str = "inline",
    load_lookback_days: int = 365,
) -> tuple[str, int]:
    """Render all 8 charts and KPI summary into a responsive dark-theme HTML page."""
    if plotly_js not in ("inline", "cdn"):
        raise ValueError("plotly_js must be 'inline' or 'cdn'.")

    figures_by_section: list[tuple[str, str, list[Any]]] = [
        (
            "load",
            "1. 訓練負荷與恢復監控",
            [
                build_acwr_chart(load_df, lookback_days=load_lookback_days),
                build_recovery_chart(load_df, lookback_days=90),
            ],
        ),
        (
            "economy",
            "2. 跑姿經濟性與有氧效率",
            [
                build_ef_drift_chart(econ_df),
                build_mechanics_chart(econ_df),
                build_hr_zone_mix_chart(econ_df),
            ],
        ),
        (
            "trail",
            "3. 山徑越野與爬升模型",
            [
                build_gap_comparison_chart(trail_summary_df),
                build_grade_profile_chart(trail_bins_df),
                build_trail_fatigue_chart(trail_summary_df),
            ],
        ),
    ]

    plot_config = {"responsive": True, "displaylogo": False}
    chart_count = 0
    sections_html: list[str] = []

    for sec_id, sec_title, figs in figures_by_section:
        cards_html: list[str] = []
        for fig in figs:
            chart_count += 1
            fig_html = fig.to_html(
                full_html=False,
                include_plotlyjs=False,
                config=plot_config,
            )
            cards_html.append(f'<div class="chart-card">{fig_html}</div>')
        sections_html.append(
            f'<section class="dashboard-section" data-section="{html.escape(sec_id)}">'
            f'<h2 class="section-heading">{html.escape(sec_title)}</h2>'
            f'{"".join(cards_html)}'
            f"</section>"
        )

    kpis = compute_kpi_cards(load_df, econ_df, trail_summary_df, athlete)
    kpi_html_parts: list[str] = []
    for kpi in kpis:
        tone = html.escape(kpi["tone"])
        kpi_html_parts.append(
            f'<div class="kpi-card tone-{tone}">'
            f'<div class="kpi-title">{html.escape(kpi["title"])}</div>'
            f'<div class="kpi-value">{html.escape(kpi["value"])}</div>'
            f'<div class="kpi-sub">{html.escape(kpi["sub"])}</div>'
            f"</div>"
        )

    if plotly_js == "inline":
        plotly_script = f"<script>{get_plotlyjs()}</script>"
    else:
        plotly_script = f'<script src="{PLOTLY_CDN_URL}"></script>'

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    page_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Garmin 運動量化分析儀表板</title>
  {plotly_script}
  <style>
    :root {{
      --bg-page: #0b1120;
      --bg-card: #111827;
      --border: #1f2937;
      --text-main: #f8fafc;
      --text-muted: #94a3b8;
      --green: #10b981;
      --amber: #f59e0b;
      --red: #ef4444;
      --cyan: #06b6d4;
      --blue: #3b82f6;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px 28px 48px;
      background: var(--bg-page);
      color: var(--text-main);
      font-family: "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif;
    }}
    .container {{
      max-width: 1440px;
      margin: 0 auto;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-end;
      gap: 12px;
      margin-bottom: 20px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{
      margin: 0;
      font-size: 24px;
      font-weight: 700;
      letter-spacing: 0.3px;
    }}
    .meta {{
      color: var(--text-muted);
      font-size: 13px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 14px;
      margin-bottom: 22px;
    }}
    .kpi-card {{
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-top: 3px solid var(--cyan);
      border-radius: 10px;
      padding: 14px 16px;
    }}
    .kpi-card.tone-green {{ border-top-color: var(--green); }}
    .kpi-card.tone-amber {{ border-top-color: var(--amber); }}
    .kpi-card.tone-red {{ border-top-color: var(--red); }}
    .kpi-card.tone-neutral {{ border-top-color: #64748b; }}
    .kpi-title {{
      color: var(--text-muted);
      font-size: 12px;
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 20px;
      font-weight: 700;
      margin-bottom: 4px;
    }}
    .kpi-sub {{
      color: var(--text-muted);
      font-size: 12px;
      line-height: 1.4;
    }}
    .tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 20px;
    }}
    .tab-btn {{
      background: var(--bg-card);
      color: var(--text-muted);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 16px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }}
    .tab-btn:hover {{
      color: var(--text-main);
      border-color: var(--blue);
    }}
    .tab-btn.active {{
      background: var(--blue);
      color: #ffffff;
      border-color: var(--blue);
    }}
    .section-heading {{
      font-size: 18px;
      margin: 22px 0 12px;
      color: var(--text-main);
      border-left: 4px solid var(--cyan);
      padding-left: 10px;
    }}
    .chart-card {{
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px;
      margin-bottom: 18px;
      overflow: hidden;
    }}
    .dashboard-section.hidden {{
      display: none;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Garmin 運動量化分析儀表板</h1>
        <div class="meta">三大核心目標：訓練負荷與恢復 · 跑姿經濟性與有氧效率 · 山徑越野 GAP 爬升模型</div>
      </div>
      <div class="meta">更新時間：{html.escape(generated_at)}（離線生成 · 不含 GPS 座標）</div>
    </header>

    <div class="kpi-grid">
      {"".join(kpi_html_parts)}
    </div>

    <div class="tabs" role="tablist">
      <button class="tab-btn active" data-target="all">總覽全部</button>
      <button class="tab-btn" data-target="load">1. 訓練負荷與恢復</button>
      <button class="tab-btn" data-target="economy">2. 跑姿與有氧效率</button>
      <button class="tab-btn" data-target="trail">3. 山徑越野與爬升</button>
    </div>

    {"".join(sections_html)}
  </div>

  <script>
    (function () {{
      const buttons = document.querySelectorAll('.tab-btn');
      const sections = document.querySelectorAll('.dashboard-section');
      function resizeVisiblePlots() {{
        document.querySelectorAll('.dashboard-section:not(.hidden) .js-plotly-plot').forEach((el) => {{
          if (window.Plotly && window.Plotly.Plots) {{
            window.Plotly.Plots.resize(el);
          }}
        }});
      }}
      buttons.forEach((btn) => {{
        btn.addEventListener('click', () => {{
          const target = btn.dataset.target;
          buttons.forEach((b) => b.classList.toggle('active', b === btn));
          sections.forEach((sec) => {{
            const show = target === 'all' || sec.dataset.section === target;
            sec.classList.toggle('hidden', !show);
          }});
          setTimeout(resizeVisiblePlots, 50);
        }});
      }});
    }})();
  </script>
</body>
</html>
"""
    return page_html, chart_count


def _read_parquet_or_empty(path: Path) -> pd.DataFrame:
    if path.is_file():
        return pd.read_parquet(path, engine="pyarrow")
    return pd.DataFrame()


def build_dashboard(
    settings: Settings,
    output_path: Path | None = None,
    plotly_js: str = "inline",
    load_lookback_days: int = 365,
) -> DashboardBuildResult:
    """Read Phase 4 analytics Parquet tables and atomically write interactive HTML dashboard."""
    target_path = output_path or (settings.reports_dir / "dashboard.html")
    load_df = _read_parquet_or_empty(settings.processed_dir / "metrics_daily_load_recovery.parquet")
    econ_df = _read_parquet_or_empty(settings.processed_dir / "metrics_running_economy.parquet")
    trail_summary_df = _read_parquet_or_empty(settings.processed_dir / "metrics_trail_summary.parquet")
    trail_bins_df = _read_parquet_or_empty(settings.processed_dir / "metrics_trail_grade_bins.parquet")

    page_html, chart_count = render_dashboard_html(
        load_df=load_df,
        econ_df=econ_df,
        trail_summary_df=trail_summary_df,
        trail_bins_df=trail_bins_df,
        athlete=settings.athlete,
        plotly_js=plotly_js,
        load_lookback_days=load_lookback_days,
    )
    encoded = page_html.encode("utf-8")
    write_bytes_atomic(target_path, encoded)

    return DashboardBuildResult(
        output_path=target_path,
        chart_count=chart_count,
        file_size_kb=len(encoded) / 1024.0,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
