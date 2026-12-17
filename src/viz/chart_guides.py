"""Plain-language chart reading guides shown inside clickable `❓` popovers."""

from __future__ import annotations

CHART_GUIDES: dict[str, dict[str, str]] = {
    "acwr": {
        "title": "目標 1A：每日訓練負荷與 EWMA ACWR 監控",
        "body": """
這張圖拆成上下兩個連動視圖：上方看 **「體能底子與單次衝擊」**，下方看 **「急慢性負荷比與受傷風險」**。

#### 1. 上半部：每日負荷與 EWMA 曲線
- **藍色長條（Garmin 原廠負荷）／紫色長條（TRIMP 補齊）**：當天單日總訓練負荷（EPOC）。特別突出的長柱通常對應長距離比賽或高強度大課。
- **橘線（急性負荷 EWMA 7d）**：最近 7 天的疲勞累積速度；跑完一場比賽後橘線會立刻往上衝。
- **青藍線（慢性負荷 EWMA 28d）**：最近 28 天建立的有氧體能底子（Fitness）。青藍線長期穩定墊高且沒有長時間歸零，代表體能基礎紮實。

#### 2. 下半部：急慢性訓練負荷比（EWMA ACWR vs 原廠 ACWR）
- 計算方式即上圖 **「橘線 ÷ 青藍線」**：
  - **綠色實線（EWMA ACWR）**：系統用指數加權演算法回算整年的負荷比。
  - **粉紅虛線點（Garmin 原廠 ACWR）**：只會出現在最右側近期 1–2 週（因 Garmin API 只保留短期原生 ACWR，綠線負責補齊完整年度脈絡）。
- **背景四色風險區間**：
  - **`< 0.8`（灰底）**：訓練不足或賽前減量期（Tapering）。
  - **`0.8 – 1.3`（綠底）**：**安全成長甜蜜點**，適合穩定加量與累積爬升。
  - **`1.3 – 1.5`（橘底）**：警戒區，代表短期負荷增加偏快，須留意睡眠與痠痛。
  - **`> 1.5`（紅底）**：高風險區（大賽或暴衝週常見），建議接下來 48–72 小時安排減壓或 Z1 恢復跑。
""".strip(),
    },
    "recovery": {
        "title": "目標 1B：夜間 HRV、靜息心率 RHR 與睡眠恢復",
        "body": """
這張圖用來判斷 **「身體到底有沒有消化掉昨天的訓練疲勞」**，包含三個指標：

- **上圖 — 夜間 HRV（ms）**：
  - **淺綠陰影帶**：Garmin 依您個人長期數據計算的平衡基線區間。
  - **青藍實線**：昨夜平均 HRV；**綠虛線**：7 日均線。
  - **怎麼看**：若 7 日均線穩在淺綠區間內代表恢復良好；若連續掉出陰影帶下方，代表自律神經疲勞偏高。
- **中圖 — 靜息心率 RHR（bpm）**：
  - **紅線**：當日晨起／夜間靜息心率；**橘虛線**：7 日基線。
  - **怎麼看**：若當日 RHR 比 7 日基線高出 **`+3 bpm` 以上**，通常代表還沒恢復完全、熬夜壓力或快感冒。
- **下圖 — 睡眠與晨起準備度**：
  - **紫色長條（左軸）**：實際睡眠時數；**藍線（右軸）**：睡眠分數；**綠線（右軸）**：Garmin 晨起訓練準備度。

> **判讀黃金法則：** 就算 ACWR 很低，只要看到 HRV 偏低（UNBALANCED）或 RHR 明顯偏高，仍應先以 Z1–Z2 打底，別硬吃高強度課表。
""".strip(),
    },
    "ef_drift": {
        "title": "目標 2A：有氧效率（EF）與心率漂移（Cardiac Drift）",
        "body": """
用來量化有氧耐力有沒有真正變強（僅統計 ≥20 分鐘且配速穩定的跑步）：

- **上圖 — 有氧效率 `EF(GAP) = 坡度校正速度 (m/min) ÷ 平均心率`**：
  - **青藍粗線（30 日趨勢）往上走**：代表「同樣心率可以跑得更快」或「同樣配速心率更低」，是有氧適能進步最直接的證據。
  - 建議與**去年同季節**比較（夏天高溫高濕本來就會暫時壓低 EF，冬天涼季會自然回升）。
- **下圖 — 心率漂移 Cardiac Drift（%）**：
  - 比較單場跑步後半段與前半段的「速度 / 心率比值」衰減幅度：
  - **綠點（`< 5%`）**：有氧基礎穩固，耐力續航佳。
  - **橘點（`5–8%`）**：後半段出現輕微疲勞解耦或天氣略熱。
  - **紅點（`> 8%`）**：起跑偏快、補水不足或該強度之長距離耐力尚待加強。
""".strip(),
    },
    "mechanics": {
        "title": "目標 2B：配速與跑姿經濟性矩陣",
        "body": """
檢視您在不同年份、不同配速下身體的力學運作效率（點顏色代表年份）：

- **左上（步頻 SPM vs 配速）**：多數長跑者輕鬆～巡航落在 **`170–185 spm`** 較節省衝擊；配速變慢時步頻若掉太多，代表容易大步跨步煞車。
- **右上（觸地時間 GCT vs 配速）**：配速越快 GCT 越短；同配速下越短代表腳踝剛性與彈性越好。
- **左下（垂直振幅 VO vs 配速）**：振幅越低代表向前推進效率高，不會浪費體力在上下彈跳。
- **右下（後半程 GCT 漂移 ms）**：正值越大代表跑到後半程雙腿沒力、「拖地」變嚴重，長距離越野後半段特別需要留意。
""".strip(),
    },
    "hr_zones": {
        "title": "目標 2C：Jack Daniels %LTHR 強度極化分布",
        "body": """
依據您的 **乳酸閾值心率（LTHR）** 將每次跑步時間切進 Z0–Z5：

- **耐力／超馬備賽理想比例**：**低強度（Z0 + Z1 + Z2）佔 80% 以上**，**Z3 灰色地帶控制在 10% 以下**，剩下時間精準投入 Z4 閾值／上坡節奏。
- **為什麼要避開太多 Z3（橘色灰區）？** Z3 體感不慢不快、疲勞累積不小，卻既無法像 Z1–Z2 有效養粒線體，也不如 Z4 有效刺激乳酸閾值。
""".strip(),
    },
    "gap_comparison": {
        "title": "目標 3A：實際配速 vs 坡度調整配速（Minetti GAP）",
        "body": """
山徑和爬坡跑不能只看錶面配速！**GAP（Grade Adjusted Pace）** 透過 Minetti 能量代價公式把上下坡換算回「同等耗力的平路配速」：

- **灰色 1:1 虛線**：平路基準線；氣泡落在虛線**下方越遠**，代表山路越陡、GAP 幫您「省下」的換算秒數越多。
- **氣泡大小**：代表單場總爬升（m）。
- **氣泡顏色（上坡 VAM, m/h）**：顏色越黃亮代表每小時純爬升高度越快（越野爬坡專項能力越強）。
""".strip(),
    },
    "grade_profile": {
        "title": "目標 3B：各坡度區間心率與強度反應",
        "body": """
把 1Hz 秒級數據拆成 **陡下（<-10%）／緩下／平路／緩上／陡上（>10%）** 五個地形區間：

- 檢視 **緩上、陡上** 的中位數心率是否太早飆破 LTHR（Z4–Z5）。
- **50K 越野實用技巧**：陡上坡一旦心率快衝進 Z4，立刻從慢跑切換成 **大步快走（Power Hiking）**，可把省下的肝糖留到後半程與平路跑段。
""".strip(),
    },
    "trail_fatigue": {
        "title": "目標 3C：上坡後半程衰退與下坡離心負荷",
        "body": """
長距離越野決勝點通常在最後 1/3：

- **上坡後半程衰退（%）**：比較該場前段與後段上坡的推進效率變化，檢視爬升耐力是否足夠撐過長賽程。
- **下坡離心負荷**：累積陡下坡會對股四頭肌產生劇烈離心微損傷；透過觀察下坡負荷與心率，可協助評估賽前是否要強化下肢離心肌力或控制前段下坡速度。
""".strip(),
    },
    "fit_1hz": {
        "title": "單場 `.fit` 1Hz 秒級深度診斷",
        "body": """
將手錶每秒記錄的原始感測資料全部疊合到同一條時間／距離軸：

- 可用上方下拉選單挑選任何一場活動，並在圖表上用滑鼠 **框選放大** 特定爬坡段或後半程。
- 同時對照 **心率、平滑配速、GAP 配速、海拔坡度**，找出「心率突然失控」或「步頻掉、觸地時間拉長」的準確位置。
- 下方水平柱狀圖統計整場活動各 **`%LTHR` 心率區間** 實際停留的時間與比例。
""".strip(),
    },
    "roadmap": {
        "title": "賽前週期化里程與爬升路線圖",
        "body": """
從本週一路規劃至 **A 主目標比賽日** 的中長期週期階梯：

- **青色長柱**：漸進建構週（每週溫和墊高週跑量與週爬升）。
- **灰色長柱**：吸收減量週（每 3–4 週安排 1 次）、B 次目標賽事週、或賽前 2 週減量期（Taper），讓肌腱與 HRV 有時間吸收適應。
- **橘色折線（右軸）**：每週目標總爬升（m），會在賽前 3–5 週巔峰期拉到最高，再於最後兩週大幅收量讓身體滿血上起跑線。
""".strip(),
    },
}


CHART_GUIDES_EN: dict[str, dict[str, str]] = {
    "acwr": {
        "title": "Goal 1A: Daily Training Load & EWMA ACWR Monitor",
        "body": """
This chart splits into two synchronized views: **absolute load vs. fitness base** on top, and **injury risk ratio (ACWR)** on bottom.

#### 1. Top Panel: Daily Load & EWMA Curves
- **Blue Bars (Garmin Load) / Purple Bars (TRIMP Backfill)**: Daily total training stress (EPOC). Tall spikes represent races or peak long sessions.
- **Orange Line (Acute EWMA 7d)**: Rolling 7-day fatigue buildup; jumps quickly after big efforts.
- **Cyan Line (Chronic EWMA 28d)**: Rolling 28-day aerobic fitness base; steady elevation reflects durable conditioning.

#### 2. Bottom Panel: Acute-to-Chronic Workload Ratio (EWMA ACWR vs Garmin Native)
- **Green Solid Line (EWMA ACWR)**: Full-year workload ratio (`7d / 28d`) computed offline.
- **Pink Dotted Points (Garmin Native ACWR)**: Shown only on recent days because Garmin API retains only short-term native ACWR history.
- **Shaded Risk Zones**:
  - **`< 0.8` (Slate)**: Undertrained or race taper phase.
  - **`0.8 – 1.3` (Green)**: **Optimal sweet spot** for safe progressive overload.
  - **`1.3 – 1.5` (Amber)**: Caution zone; ramp rate is elevated.
  - **`> 1.5` (Red)**: High overload risk; prioritize Z1 recovery for 48–72h.
""".strip(),
    },
    "recovery": {
        "title": "Goal 1B: Nocturnal HRV Baseline, RHR & Sleep Recovery",
        "body": """
Tracks whether your body has absorbed recent training stress across three signals:

- **Top — Nocturnal HRV (ms)**: **Green band** = Garmin balanced baseline; **Cyan line** = last night's HRV; **Green dashed line** = 7d average. Sustained dips below the band signal autonomic fatigue.
- **Middle — Resting HR (bpm)**: **Red line** = daily RHR; **Orange dashed line** = 7d baseline. Spikes `>= +3 bpm` above baseline often indicate incomplete recovery, stress, or illness.
- **Bottom — Sleep & Morning Readiness**: **Purple bars (left)** = sleep hours; **Blue line (right)** = sleep score; **Green line (right)** = readiness score.

> **Rule of thumb:** Even when ACWR is low, keep runs in Z1–Z2 if HRV is unbalanced or RHR is elevated.
""".strip(),
    },
    "ef_drift": {
        "title": "Goal 2A: Aerobic Efficiency (EF GAP) & Cardiac Drift",
        "body": """
Evaluates aerobic durability across steady runs (`>=20 min` and even pacing):

- **Top — Efficiency Factor `EF(GAP) = GAP Speed (m/min) / Avg HR`**: Rising **cyan 30d trend** means faster pace at the same heart rate (compare across similar seasonal heat/humidity).
- **Bottom — Cardiac Drift (%)**: **Green (`< 5%`)** = strong aerobic decoupling durability; **Amber (`5–8%`)** = mild late-run fatigue/heat; **Red (`> 8%`)** = overly fast start, dehydration, or endurance gap.
""".strip(),
    },
    "mechanics": {
        "title": "Goal 2B: Pace vs. Running Economy Biomechanics",
        "body": """
Examines gait mechanics across speeds and calendar years:

- **Top-Left (Cadence spm)**: Most endurance runners maintain lowest braking impact around **`170–185 spm`**.
- **Top-Right (Ground Contact Time ms)**: Shorter GCT at a given pace indicates better tendon stiffness & elastic rebound.
- **Bottom-Left (Vertical Oscillation mm)**: Lower vertical bounce wastes less energy against gravity.
- **Bottom-Right (Late-Run GCT Drift ms)**: Positive spikes indicate form breakdown in the final third of long efforts.
""".strip(),
    },
    "hr_zones": {
        "title": "Goal 2C: Jack Daniels %LTHR Intensity Polarization",
        "body": """
Breaks total running time into Z0–Z5 zones anchored to your Lactate Threshold HR (`LTHR`):

- **Ideal Endurance / Ultra Mix**: **>=80% Low Intensity (Z0–Z2)** base, **<10% Gray Zone (Z3)**, reserving high stress for targeted Z4 threshold or weekend climbs.
- Excess Z3 time accumulates moderate fatigue without maximizing mitochondrial or threshold gains.
""".strip(),
    },
    "gap_comparison": {
        "title": "Goal 3A: Actual Pace vs. Minetti Grade Adjusted Pace (GAP)",
        "body": """
Converts uphill/downhill metabolic cost into equivalent flat running pace using **Minetti's energy cost curve**:

- **Gray 1:1 Line**: Points further **below** the dashed line indicate steeper climbs and larger GAP time savings.
- **Bubble Size**: Total elevation gain (`m`).
- **Bubble Color (Uphill VAM m/h)**: Brighter yellow indicates faster vertical climbing speed per hour.
""".strip(),
    },
    "grade_profile": {
        "title": "Goal 3B: Heart Rate Response Across 5 Slope Bins",
        "body": """
Splits 1Hz telemetry into **Steep Down (`<-10%`) to Steep Up (`>10%`)**:

- Check whether moderate/steep climbs push HR prematurely above `LTHR` (Z4–Z5).
- **50K Strategy**: Switch from jogging to purposeful **Power Hiking** on steep pitches once HR approaches Z4 to preserve glycogen.
""".strip(),
    },
    "trail_fatigue": {
        "title": "Goal 3C: Late-Climb Fatigue & Downhill Eccentric Load",
        "body": """
Monitors late-race trail durability:

- **Uphill Fatigue Drift (%)**: Compares 2nd-half vs. 1st-half climbing efficiency.
- **Downhill Eccentric Load**: Quantifies cumulative quadriceps eccentric stress from steep descents to guide strength prep and post-hike recovery.
""".strip(),
    },
    "fit_1hz": {
        "title": "Single-Activity 1Hz `.fit` Deep Telemetry Inspector",
        "body": """
Aligns every 1-second sensor sample onto distance or elapsed time:

- Drag-zoom any hill, surge, or final segment to pinpoint exactly where HR drifted, cadence dropped, or GCT lengthened.
- Bottom bar chart summarizes exact `%LTHR` time-in-zone distribution for that session.
""".strip(),
    },
    "roadmap": {
        "title": "Periodized Volume & Elevation Roadmap to Race Day",
        "body": """
Weekly mileage & vertical buildup leading into your **Primary A-Race**:

- **Cyan Bars**: Progressive build weeks.
- **Gray Bars**: Scheduled deload weeks (every ~4 weeks), B-Race weeks, or final 2-week taper.
- **Orange Line (Right Axis)**: Weekly elevation gain peaking 3–5 weeks pre-race before tapering to race day.
""".strip(),
    },
}


def get_chart_guides(lang: str = "zh") -> dict[str, dict[str, str]]:
    """Return chart reading guides dictionary for `'zh'` or `'en'`."""
    return CHART_GUIDES_EN if str(lang or "").strip().lower().startswith("en") else CHART_GUIDES

