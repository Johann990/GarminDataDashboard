"""Generate 4 de-identified dark-mode demo PNG screenshots from synthetic data for README.md."""

from __future__ import annotations

import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "mpl_garmin_demo"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Ellipse, FancyBboxPatch  # noqa: E402

BG = "#0b1120"
CARD = "#111827"
CARD_ALT = "#0f172a"
BORDER = "#1f2937"
TEXT = "#f8fafc"
MUTED = "#94a3b8"
CYAN = "#06b6d4"
BLUE = "#3b82f6"
GREEN = "#10b981"
AMBER = "#f59e0b"
RED = "#ef4444"
VIOLET = "#8b5cf6"
SLATE = "#64748b"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "docs" / "images"


def _configure_style() -> None:
    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft JhengHei", "Microsoft YaHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "figure.facecolor": BG,
            "axes.facecolor": CARD,
            "axes.edgecolor": BORDER,
            "axes.labelcolor": TEXT,
            "text.color": TEXT,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "grid.color": "#1e293b",
            "grid.alpha": 0.9,
            "savefig.facecolor": BG,
        }
    )


def _draw_kpi_card(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    accent: str,
    title: str,
    value: str,
    sub: str,
    dot_color: str | None = None,
) -> None:
    box = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle="round,pad=0.0,rounding_size=0.015",
        facecolor=CARD,
        edgecolor=BORDER,
        linewidth=1.1,
    )
    ax.add_patch(box)
    top_bar = FancyBboxPatch(
        (x + 0.003, y + h - 0.012),
        w - 0.006,
        0.010,
        boxstyle="square,pad=0.0",
        facecolor=accent,
        edgecolor="none",
    )
    ax.add_patch(top_bar)
    ax.text(x + 0.014, y + h * 0.72, title, fontsize=9.5, color=MUTED, va="center")
    vx = x + 0.014
    if dot_color:
        ax.add_patch(Ellipse((vx + 0.005, y + h * 0.43), width=0.009, height=0.055, facecolor=dot_color, edgecolor="none"))
        vx += 0.016
    ax.text(vx, y + h * 0.43, value, fontsize=14.5, fontweight="bold", color=TEXT, va="center")
    ax.text(x + 0.014, y + h * 0.16, sub, fontsize=8.8, color=MUTED, va="center")


def generate_load_acwr_demo(out_path: Path) -> None:
    rng = np.random.default_rng(42)
    n_days = 180
    dates = [date(2026, 6, 20) + timedelta(days=i) for i in range(n_days)]
    x_dates = mdates.date2num(dates)

    daily_load = rng.choice([0.0, 0.0, 65.0, 95.0, 130.0, 180.0], size=n_days, p=[0.28, 0.08, 0.24, 0.20, 0.14, 0.06])
    for idx in (28, 63, 98, 135, 162):
        daily_load[idx] = rng.uniform(340.0, 540.0)
    daily_load[110:117] *= 0.25  # mid-season deload week

    acute = np.zeros(n_days)
    chronic = np.zeros(n_days)
    a_k = 2.0 / (7.0 + 1.0)
    c_k = 2.0 / (28.0 + 1.0)
    acute[0] = chronic[0] = 85.0
    for i in range(1, n_days):
        acute[i] = daily_load[i] * a_k + acute[i - 1] * (1.0 - a_k)
        chronic[i] = daily_load[i] * c_k + chronic[i - 1] * (1.0 - c_k)
    acwr = np.clip(acute / np.maximum(chronic, 25.0), 0.25, 2.0)

    fig = plt.figure(figsize=(14, 8.2), dpi=100)
    ax_hdr = fig.add_axes([0.02, 0.80, 0.96, 0.17], frameon=False)
    ax_hdr.set_xlim(0, 1)
    ax_hdr.set_ylim(0, 1)
    ax_hdr.axis("off")
    ax_hdr.text(0.01, 0.88, "Garmin 運動量化分析實驗室（Synthetic Demo）", fontsize=16, fontweight="bold", color=TEXT)
    ax_hdr.text(0.01, 0.72, "本機互動式 App（Track A）· 資料經去識別化合成呈現，不含任何 GPS 經緯度", fontsize=9.8, color=MUTED)

    _draw_kpi_card(ax_hdr, 0.01, 0.04, 0.235, 0.56, GREEN, "EWMA 急慢性負荷比 (ACWR)", "1.08", "安全成長甜蜜點 | 急性 124 / 慢性 115")
    _draw_kpi_card(ax_hdr, 0.258, 0.04, 0.235, 0.56, GREEN, "最新恢復燈號與 HRV", "綠燈 · HRV 58 ms", "HRV 平衡良好 | 靜息 52 bpm | 睡眠 84", dot_color=GREEN)
    _draw_kpi_card(ax_hdr, 0.506, 0.04, 0.235, 0.56, GREEN, "近 90 日有氧效率 EF(GAP)", "1.32", "穩氧約 5:18 /km | 漂移 3.4%（34 場）")
    _draw_kpi_card(ax_hdr, 0.754, 0.04, 0.235, 0.56, GREEN, "高爬升山徑 (>=200m) 模型", "710 m/h", "每+1000m 約 1h 24m | 18 場 · GAP 省 54s")

    ax1 = fig.add_axes([0.06, 0.45, 0.91, 0.30])
    ax1.bar(x_dates, daily_load, width=0.85, color=BLUE, alpha=0.52, label="每日訓練負荷 (EPOC)")
    ax1.plot(x_dates, acute, color=AMBER, linewidth=2.2, label="急性負荷 EWMA (7d)")
    ax1.plot(x_dates, chronic, color=CYAN, linewidth=2.2, label="慢性負荷 EWMA (28d)")
    ax1.set_title("目標 1A：每日訓練負荷與急慢性負荷比（EWMA ACWR 監控）", fontsize=12.5, fontweight="bold", loc="left", pad=10)
    ax1.set_ylabel("訓練負荷", fontsize=10)
    ax1.grid(True, linestyle="--", linewidth=0.6)
    ax1.legend(loc="upper right", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, ncol=3, fontsize=9)
    ax1.tick_params(labelbottom=False)

    ax2 = fig.add_axes([0.06, 0.09, 0.91, 0.31], sharex=ax1)
    ax2.axhspan(0.0, 0.8, color=SLATE, alpha=0.14)
    ax2.axhspan(0.8, 1.3, color=GREEN, alpha=0.15)
    ax2.axhspan(1.3, 1.5, color=AMBER, alpha=0.16)
    ax2.axhspan(1.5, 2.2, color=RED, alpha=0.16)
    ax2.axhline(0.8, color=SLATE, linestyle="--", linewidth=1.0)
    ax2.axhline(1.3, color=AMBER, linestyle="--", linewidth=1.0)
    ax2.axhline(1.5, color=RED, linestyle="--", linewidth=1.0)

    ax2.plot(x_dates, acwr, color=GREEN, linewidth=2.3, label="EWMA ACWR（Python 補齊全年度）")
    garmin_native = acwr[-14:] + rng.normal(0.0, 0.04, size=14)
    ax2.plot(x_dates[-14:], garmin_native, color="#f472b6", linestyle=":", marker="o", markersize=4.5, linewidth=1.5, label="Garmin 原廠 ACWR（僅保留近期）")

    label_bg = {"facecolor": BG, "alpha": 0.78, "edgecolor": "none", "pad": 2.0}
    ax2.text(x_dates[2], 1.78, "高風險區 (>1.5)", fontsize=8.8, color="#fca5a5", bbox=label_bg)
    ax2.text(x_dates[2], 1.36, "警戒區 (1.3–1.5)", fontsize=8.8, color="#fcd34d", bbox=label_bg)
    ax2.text(x_dates[2], 1.02, "安全成長甜蜜點 (0.8–1.3)", fontsize=8.8, color="#6ee7b7", bbox=label_bg)
    ax2.text(x_dates[2], 0.42, "減量 / 恢復期 (<0.8)", fontsize=8.8, color=MUTED, bbox=label_bg)

    ax2.set_ylim(0.1, 2.05)
    ax2.set_ylabel("ACWR 比值", fontsize=10)
    ax2.grid(True, linestyle="--", linewidth=0.6)
    ax2.legend(loc="upper right", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, ncol=2, fontsize=9)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax2.xaxis.set_major_locator(mdates.MonthLocator())

    fig.savefig(out_path, dpi=100)
    plt.close(fig)


def generate_economy_ef_demo(out_path: Path) -> None:
    rng = np.random.default_rng(108)
    n_runs = 65
    dates = [date(2026, 4, 15) + timedelta(days=int(i * 3.7)) for i in range(n_runs)]
    x_dates = mdates.date2num(dates)

    # U-shaped seasonal curve (cooler spring & autumn/winter higher EF, summer slight dip)
    season = np.cos(np.linspace(0.0, 2.0 * np.pi, n_runs)) * 0.065
    trend = np.linspace(0.0, 0.05, n_runs)
    ef = 1.27 + season + trend + rng.normal(0.0, 0.022, size=n_runs)
    ef_roll = np.convolve(np.pad(ef, (3, 3), mode="edge"), np.ones(7) / 7.0, mode="valid")

    drift = 4.3 - season * 22.0 + rng.normal(0.0, 1.35, size=n_runs)
    drift = np.clip(drift, 0.5, 10.5)
    drift_roll = np.convolve(np.pad(drift, (3, 3), mode="edge"), np.ones(7) / 7.0, mode="valid")

    fig = plt.figure(figsize=(14, 7.8), dpi=100)
    fig.text(0.05, 0.94, "目標 2：有氧效率 EF(GAP)、心率漂移與 Jack Daniels %LTHR 強度極化（Demo）", fontsize=14.5, fontweight="bold", color=TEXT)
    fig.text(0.05, 0.905, "僅統計 >=20 分鐘且配速穩定之有氧跑步場次，量化同心率推進效率與長距離耐力穩固度", fontsize=9.8, color=MUTED)

    ax1 = fig.add_axes([0.06, 0.52, 0.91, 0.34])
    ax1.scatter(x_dates, ef, color=CYAN, alpha=0.55, s=42, label="單場 EF(GAP)")
    ax1.plot(x_dates, ef_roll, color=CYAN, linewidth=2.6, label="EF(GAP) 30 日滾動中位趨勢")
    ax1.set_title("有氧效率 EF = 坡度校正速度 (m/min) / 平均心率（越高代表同心率跑更快）", fontsize=11, loc="left", pad=8)
    ax1.set_ylabel("EF (GAP)", fontsize=10)
    ax1.grid(True, linestyle="--", linewidth=0.6)
    ax1.legend(loc="lower right", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, fontsize=9)
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))

    ax2 = fig.add_axes([0.06, 0.10, 0.52, 0.32])
    colors = [GREEN if d < 5.0 else (AMBER if d <= 8.0 else RED) for d in drift]
    ax2.scatter(x_dates, drift, c=colors, s=38, alpha=0.82, label="單場心率漂移 (%)")
    ax2.plot(x_dates, drift_roll, color=VIOLET, linewidth=2.2, label="漂移趨勢線")
    ax2.axhline(5.0, color=GREEN, linestyle="--", linewidth=1.4, label="5% 黃金門檻（<5% 表示底盤穩固）")
    ax2.set_title("心率漂移 Cardiac Drift (%)", fontsize=11, loc="left", pad=8)
    ax2.set_ylabel("Drift (%)", fontsize=10)
    ax2.set_ylim(0, 11.5)
    ax2.grid(True, linestyle="--", linewidth=0.6)
    ax2.legend(loc="upper right", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, fontsize=8.5)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))

    ax3 = fig.add_axes([0.65, 0.10, 0.32, 0.32])
    zones = ["Z0\n恢復", "Z1\n熱身", "Z2\n輕鬆", "Z3\n灰區", "Z4\n閾值", "Z5\n最大"]
    pcts = [8.5, 29.0, 45.5, 7.2, 7.6, 2.2]
    z_colors = [SLATE, BLUE, GREEN, AMBER, "#fb923c", RED]
    bars = ax3.bar(zones, pcts, color=z_colors, alpha=0.88, width=0.58)
    for b, p in zip(bars, pcts):
        ax3.text(b.get_x() + b.get_width() / 2.0, p + 1.2, f"{p:.1f}%", ha="center", fontsize=8.8, color=TEXT)
    ax3.set_title("Jack Daniels %LTHR 強度分布（83% 低強度極化）", fontsize=11, loc="left", pad=8)
    ax3.set_ylabel("時間佔比 (%)", fontsize=10)
    ax3.set_ylim(0, 56)
    ax3.grid(True, axis="y", linestyle="--", linewidth=0.6)

    fig.savefig(out_path, dpi=100)
    plt.close(fig)


def generate_trail_gap_demo(out_path: Path) -> None:
    fig = plt.figure(figsize=(14, 7.8), dpi=100)
    ax_hdr = fig.add_axes([0.02, 0.72, 0.96, 0.25], frameon=False)
    ax_hdr.set_xlim(0, 1)
    ax_hdr.set_ylim(0, 1)
    ax_hdr.axis("off")
    ax_hdr.text(0.01, 0.88, "目標 3：越野跑與登山健行 — Minetti GAP、爬升密度與坡度反應（Demo）", fontsize=15, fontweight="bold", color=TEXT)
    ax_hdr.text(0.01, 0.75, "將冷冰冰的 VAM 換算成「每爬 +1,000m 耗時」，並拆開比較越野跑坡 vs 登山健行與上下坡心率", fontsize=9.8, color=MUTED)

    _draw_kpi_card(ax_hdr, 0.01, 0.05, 0.235, 0.56, CYAN, "篩選區間累積爬升", "+6,420 m", "共 18 場 | 約 2.6 場 50K 賽事爬升")
    _draw_kpi_card(ax_hdr, 0.258, 0.05, 0.235, 0.56, AMBER, "每爬 +1,000m 預估耗時", "跑坡 1h 24m", "登山健行約 1h 45m（VAM 570 m/h）")
    _draw_kpi_card(ax_hdr, 0.506, 0.05, 0.235, 0.56, GREEN, "上坡 vs 下坡均心率", "151 / 136 bpm", "上下坡心率差 +15 bpm（下坡恢復佳）")
    _draw_kpi_card(ax_hdr, 0.754, 0.05, 0.235, 0.56, VIOLET, "最硬路線爬升密度", "98 m/km", "山徑縱走模擬路線（陡峭山徑）")

    months = ["7月", "8月", "9月", "10月", "11月", "12月"]
    monthly_elev = [1150, 1480, 1890, 2140, 2420, 1960]
    monthly_vam = [615, 635, 660, 685, 705, 720]

    ax1 = fig.add_axes([0.06, 0.11, 0.42, 0.52])
    ax1.bar(months, monthly_elev, color=CYAN, alpha=0.58, width=0.52, label="月累積爬升 (m)")
    ax1.set_title("每月累積爬升 (m) 與上坡 VAM 進步趨勢", fontsize=11.5, fontweight="bold", loc="left", pad=10)
    ax1.set_ylabel("累積爬升 (m)", fontsize=10, color=CYAN)
    ax1.set_ylim(0, 2900)
    ax1.grid(True, axis="y", linestyle="--", linewidth=0.6)

    ax1_r = ax1.twinx()
    ax1_r.plot(months, monthly_vam, color=AMBER, marker="o", linewidth=2.4, label="平均 VAM (m/h)")
    ax1_r.set_ylabel("VAM (m/h)", fontsize=10, color=AMBER)
    ax1_r.set_ylim(540, 770)
    ax1_r.spines["top"].set_visible(False)
    ax1_r.spines["right"].set_color(BORDER)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax1_r.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper left", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, fontsize=8.8)

    ax2 = fig.add_axes([0.58, 0.11, 0.39, 0.52])
    bins = ["陡下\n(<-10%)", "緩下\n(-10~-3%)", "平路\n(±3%)", "緩上\n(3~10%)", "陡上\n(>10%)"]
    bin_hrs = [132, 138, 144, 152, 159]
    b_colors = [BLUE, CYAN, GREEN, AMBER, RED]
    bars = ax2.bar(bins, bin_hrs, color=b_colors, alpha=0.85, width=0.55)
    for b, hr in zip(bars, bin_hrs):
        ax2.text(b.get_x() + b.get_width() / 2.0, hr + 1.8, f"{hr}", ha="center", fontsize=9.2, fontweight="bold")
    ax2.axhline(160.0, color=RED, linestyle="--", linewidth=1.4, label="LTHR 乳酸閾值 (160 bpm)")
    ax2.set_title("各坡度區間中位數心率對比（檢核陡坡控速）", fontsize=11.5, fontweight="bold", loc="left", pad=10)
    ax2.set_ylabel("平均心率 (bpm)", fontsize=10)
    ax2.set_ylim(110, 174)
    ax2.grid(True, axis="y", linestyle="--", linewidth=0.6)
    ax2.legend(loc="upper left", frameon=True, facecolor=CARD_ALT, edgecolor=BORDER, fontsize=9)

    fig.savefig(out_path, dpi=100)
    plt.close(fig)


def generate_coach_mobile_demo(out_path: Path) -> None:
    fig = plt.figure(figsize=(14, 8.2), dpi=100)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], frameon=False)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(0.03, 0.94, "雙軌體驗：本機自適應教練儀表板（左） × 手機 GAS 速覽 Web App v2.4.0（右）", fontsize=14.5, fontweight="bold", color=TEXT)
    ax.text(0.03, 0.90, "打開首屏立即看見今日身體燈號與課表、主/次賽事排序分色行事曆、本週執行進度條與交叉負荷拆解", fontsize=9.8, color=MUTED)

    # Left Desktop Card Container
    desk = FancyBboxPatch((0.03, 0.05), 0.61, 0.81, boxstyle="round,pad=0.008,rounding_size=0.015", facecolor=CARD, edgecolor=BORDER, linewidth=1.2)
    ax.add_patch(desk)
    ax.text(0.048, 0.825, "Track A：本機 Streamlit — 今日行動卡 × 多賽事行事曆 × 衝突課表", fontsize=11.5, fontweight="bold", color=CYAN)

    # Today Action Banner inside Desktop
    t_left = FancyBboxPatch((0.048, 0.695), 0.278, 0.105, boxstyle="round,pad=0.0,rounding_size=0.01", facecolor="#13251e", edgecolor=GREEN, linewidth=1.1)
    t_right = FancyBboxPatch((0.338, 0.695), 0.282, 0.105, boxstyle="round,pad=0.0,rounding_size=0.01", facecolor="#112236", edgecolor=BLUE, linewidth=1.1)
    ax.add_patch(t_left)
    ax.add_patch(t_right)
    ax.text(0.06, 0.77, "今日身體狀態｜綠燈良好（可依課表推進）", fontsize=9.2, fontweight="bold", color="#6ee7b7")
    ax.text(0.06, 0.725, "ACWR 1.08｜HRV 58 ms（平衡良好）｜靜息 52 bpm", fontsize=8.5, color=TEXT)
    ax.text(0.347, 0.77, "今日課表｜上坡節奏 / 閾值間歇 10 km", fontsize=9.2, fontweight="bold", color="#93c5fd")
    ax.text(0.347, 0.725, "強度 Z3–Z4（154–163 bpm）｜參考 GAP 4:58 /km", fontsize=8.5, color=TEXT)

    # Race Calendar Header & Color-coded Rows
    ax.text(0.048, 0.655, "已安排賽事清單（依日期排序 / 主次分色）", fontsize=10.5, fontweight="bold", color=TEXT)
    race_rows = [
        ("B 次目標", "2027-03-15", "倒數 88 天", "Spring Half", "21.1 km / +80 m", "穩進 1:42 護腿", (0.024, 0.714, 0.831, 0.20), "#cffafe"),
        ("C 測試賽", "2027-04-18", "倒數 122 天", "Mountain 15K", "15.0 km / +650 m", "實測賽道補給", (0.545, 0.361, 0.965, 0.20), "#ede9fe"),
        ("A 主目標", "2027-06-01", "倒數 166 天", "50K Trail Race", "50.0 km / +2,500 m", "安全完賽 7.5h 內", (0.961, 0.620, 0.043, 0.25), "#fef3c7"),
    ]
    for idx, (prio, rdt, cnt, rname, dist, note, bg_rgba, fg_hex) in enumerate(race_rows):
        ry = 0.59 - idx * 0.048
        rbox = FancyBboxPatch((0.048, ry), 0.572, 0.040, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor=bg_rgba, edgecolor="none")
        ax.add_patch(rbox)
        ax.text(0.058, ry + 0.020, prio, fontsize=8.5, fontweight="bold", color=fg_hex, va="center")
        ax.text(0.135, ry + 0.020, rdt, fontsize=8.5, color=fg_hex, va="center")
        ax.text(0.220, ry + 0.020, cnt, fontsize=8.5, color=fg_hex, va="center")
        ax.text(0.305, ry + 0.020, rname, fontsize=8.5, fontweight="bold", color=fg_hex, va="center")
        ax.text(0.415, ry + 0.020, dist, fontsize=8.3, color=fg_hex, va="center")
        ax.text(0.525, ry + 0.020, note, fontsize=8.3, color=fg_hex, va="center")

    # Weekly Progress Bars
    ax.text(0.048, 0.445, "本週實際執行進度（計畫 vs 實際已跑 ＋ 負荷拆解）", fontsize=10.5, fontweight="bold", color=TEXT)
    prog_specs = [
        (0.048, "本週跑量：24.5 / 38.0 km (64%)", 0.64, CYAN, "已完成 2 / 4 次跑步"),
        (0.242, "本週爬升：+680 / +1,100 m (62%)", 0.62, AMBER, "含跑步與登山健行爬升"),
        (0.436, "負荷拆解：交叉佔 28%", 0.28, VIOLET, "跑步 215 vs 交叉 84（球類/肌力）"),
    ]
    for px, ptitle, pct, pcol, psub in prog_specs:
        pbox = FancyBboxPatch((px, 0.335), 0.184, 0.095, boxstyle="round,pad=0.004,rounding_size=0.008", facecolor=CARD_ALT, edgecolor=BORDER, linewidth=1.0)
        ax.add_patch(pbox)
        ax.text(px + 0.008, 0.405, ptitle, fontsize=8.2, fontweight="bold", color=TEXT)
        bar_bg = FancyBboxPatch((px + 0.008, 0.376), 0.168, 0.014, boxstyle="round,pad=0.0,rounding_size=0.005", facecolor="#1e293b", edgecolor="none")
        bar_fg = FancyBboxPatch((px + 0.008, 0.376), max(0.01, 0.168 * pct), 0.014, boxstyle="round,pad=0.0,rounding_size=0.005", facecolor=pcol, edgecolor="none")
        ax.add_patch(bar_bg)
        ax.add_patch(bar_fg)
        ax.text(px + 0.008, 0.350, psub, fontsize=7.8, color=MUTED)

    # Weekly Plan Rows preview
    ax.text(0.048, 0.295, "未來 7 日課表（支援臨時有事自動挪移／手動兩日對調）", fontsize=10.5, fontweight="bold", color=TEXT)
    plan_rows = [
        ("週四", "賽前輕鬆跑 6 km + 4×20s Strides", "Z1–Z2", "134–153 bpm", "5:30 /km"),
        ("週五", "行程衝突（排休，課表已自動挪至週日）", "Rest", "—", "—"),
        ("週六", "山徑爬升長跑 16 km（+650 m）", "Z2 (上坡 Z3)", "138–158 bpm", "5:20 /km"),
        ("週日", "背靠背疲勞腿有氧 8 km（+180 m）", "Z1–Z2", "125–153 bpm", "5:35 /km"),
    ]
    for idx, (wd, title, hz, hrr, gp) in enumerate(plan_rows):
        py = 0.240 - idx * 0.045
        pbg = FancyBboxPatch((0.048, py), 0.572, 0.038, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor=CARD_ALT, edgecolor=BORDER, linewidth=0.8)
        ax.add_patch(pbg)
        ax.text(0.058, py + 0.019, wd, fontsize=8.4, fontweight="bold", color=CYAN, va="center")
        ax.text(0.105, py + 0.019, title, fontsize=8.4, color=TEXT, va="center")
        ax.text(0.395, py + 0.019, hz, fontsize=8.2, color=MUTED, va="center")
        ax.text(0.475, py + 0.019, hrr, fontsize=8.2, color=MUTED, va="center")
        ax.text(0.562, py + 0.019, gp, fontsize=8.2, color=GREEN, va="center")

    # Right Smartphone Mockup (Track B GAS Web App v2.4.0)
    phone_outer = FancyBboxPatch((0.68, 0.05), 0.29, 0.81, boxstyle="round,pad=0.008,rounding_size=0.03", facecolor="#090d16", edgecolor="#334155", linewidth=2.2)
    ax.add_patch(phone_outer)
    ax.text(0.695, 0.828, "Garmin 運動量化速覽", fontsize=11.5, fontweight="bold", color=TEXT)
    ax.text(0.695, 0.802, "GAS Web App ｜ UI v2.4.0 / Code v2.4.0", fontsize=8.0, color=CYAN)

    # Mobile Today Card
    m_today = FancyBboxPatch((0.695, 0.675), 0.26, 0.11, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=CARD, edgecolor=GREEN, linewidth=1.2)
    ax.add_patch(m_today)
    ax.text(0.705, 0.760, "今日身體：綠燈 · ACWR 1.08", fontsize=8.8, fontweight="bold", color="#6ee7b7")
    ax.text(0.705, 0.730, "今日課表：山徑節奏 10 km", fontsize=8.8, fontweight="bold", color=TEXT)
    ax.text(0.705, 0.698, "心率 142–158 bpm ｜ GAP 5:18 /km", fontsize=8.0, color=MUTED)

    # Mobile Tabs bar (Coach active)
    tabs = [("負荷", False), ("有氧", False), ("賽事課表", True), ("越野健行", False)]
    for tidx, (tlbl, active) in enumerate(tabs):
        tx = 0.695 + tidx * 0.066
        tbox = FancyBboxPatch((tx, 0.625), 0.062, 0.034, boxstyle="round,pad=0.002,rounding_size=0.008", facecolor=BLUE if active else CARD, edgecolor=BLUE if active else BORDER)
        ax.add_patch(tbox)
        ax.text(tx + 0.031, 0.642, tlbl, fontsize=7.6, fontweight="bold", color=TEXT if active else MUTED, ha="center", va="center")

    # Mobile Reminders Card
    m_rem = FancyBboxPatch((0.695, 0.455), 0.26, 0.155, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=CARD, edgecolor=BORDER)
    ax.add_patch(m_rem)
    ax.text(0.705, 0.588, "近期訓練重點診斷與提醒", fontsize=8.8, fontweight="bold", color=TEXT)
    ax.text(0.705, 0.555, "• [恢復綠燈] HRV 58 ms 恢復良好", fontsize=7.8, color="#6ee7b7")
    ax.text(0.705, 0.525, "• [有氧底盤] Z2 漂移僅 3.4% (<5%)", fontsize=7.8, color="#67e8f9")
    ax.text(0.705, 0.495, "• [B 次目標] Spring Half 倒數 88 天", fontsize=7.8, color="#fcd34d")
    ax.text(0.705, 0.468, "• [主目標] 50K 巔峰爬升目標 +2,100m", fontsize=7.8, color=MUTED)

    # Mobile Highlighted Today Row in Plan
    m_plan = FancyBboxPatch((0.695, 0.235), 0.26, 0.205, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=CARD, edgecolor=BORDER)
    ax.add_patch(m_plan)
    ax.text(0.705, 0.415, "本週進度與 7 日課表", fontsize=8.8, fontweight="bold", color=TEXT)
    m_prog_bg = FancyBboxPatch((0.705, 0.386), 0.24, 0.012, boxstyle="round,pad=0.0,rounding_size=0.005", facecolor="#1e293b", edgecolor="none")
    m_prog_fg = FancyBboxPatch((0.705, 0.386), 0.155, 0.012, boxstyle="round,pad=0.0,rounding_size=0.005", facecolor=CYAN, edgecolor="none")
    ax.add_patch(m_prog_bg)
    ax.add_patch(m_prog_fg)
    m_hi = FancyBboxPatch((0.703, 0.325), 0.244, 0.044, boxstyle="round,pad=0.002,rounding_size=0.006", facecolor=(0.024, 0.714, 0.831, 0.22), edgecolor=CYAN, linewidth=1.0)
    ax.add_patch(m_hi)
    ax.text(0.710, 0.347, "[今日] 週四 節奏跑 10 km · Z3–Z4", fontsize=7.9, fontweight="bold", color=TEXT, va="center")
    ax.text(0.710, 0.296, "週五  完全休息 / 肌力恢復", fontsize=7.8, color=MUTED)
    ax.text(0.710, 0.260, "週六  山徑爬升長跑 16 km (+650m)", fontsize=7.8, color=MUTED)

    # Privacy footnote inside phone
    m_priv = FancyBboxPatch((0.695, 0.075), 0.26, 0.140, boxstyle="round,pad=0.005,rounding_size=0.01", facecolor=CARD_ALT, edgecolor=BORDER)
    ax.add_patch(m_priv)
    ax.text(0.705, 0.188, "全自動無 GPS 同步架構", fontsize=8.8, fontweight="bold", color=AMBER)
    ax.text(0.705, 0.155, "• 每日 07:30 Windows 排程自動更新", fontsize=7.8, color=TEXT)
    ax.text(0.705, 0.125, "• GAS 僅接收去識別化摘要（無經緯度）", fontsize=7.8, color=TEXT)
    ax.text(0.705, 0.095, "• 支援完賽自動復盤卡 & 每日早報信", fontsize=7.8, color=MUTED)

    fig.savefig(out_path, dpi=100)
    plt.close(fig)


def main() -> None:
    _configure_style()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generate_load_acwr_demo(OUT_DIR / "demo_load_acwr.png")
    generate_economy_ef_demo(OUT_DIR / "demo_economy_ef.png")
    generate_trail_gap_demo(OUT_DIR / "demo_trail_gap.png")
    generate_coach_mobile_demo(OUT_DIR / "demo_coach_mobile.png")
    print(f"Generated 4 de-identified demo images in {OUT_DIR}")


if __name__ == "__main__":
    main()
