"""Centralized Traditional Chinese (`zh`) and English (`en`) UI localization helpers."""

from __future__ import annotations

from typing import Any

SUPPORTED_LANGUAGES: tuple[str, str] = ("zh", "en")


def normalize_lang(lang: str | None) -> str:
    """Normalize arbitrary language code to `'zh'` or `'en'`."""
    text = str(lang or "").strip().lower()
    if text.startswith("en"):
        return "en"
    return "zh"


STRINGS: dict[str, dict[str, str]] = {
    "page_title": {
        "zh": "Garmin 運動量化分析實驗室",
        "en": "Garmin Sports Analytics Lab",
    },
    "sidebar_header": {
        "zh": "🏃 運動量化控制面板",
        "en": "🏃 Sports Analytics Controls",
    },
    "lang_selector": {
        "zh": "🌐 語言 / Language",
        "en": "🌐 Language / 語言",
    },
    "date_range_label": {
        "zh": "顯示時間範圍",
        "en": "Date Range",
    },
    "preset_90d": {"zh": "90 天", "en": "90 Days"},
    "preset_1y": {"zh": "1 年", "en": "1 Year"},
    "preset_all": {"zh": "全部紀錄", "en": "All History"},
    "preset_custom": {"zh": "自訂", "en": "Custom"},
    "start_date": {"zh": "起始日", "en": "Start Date"},
    "end_date": {"zh": "結束日", "en": "End Date"},
    "activity_filter": {
        "zh": "篩選運動類型（套用於有氧效率 / 越野分析）",
        "en": "Activity Types (Running Economy / Trail GAP)",
    },
    "hr_zones_header": {
        "zh": "Jack Daniels %LTHR 區間",
        "en": "Jack Daniels %LTHR Zones",
    },
    "hr_col_zone": {"zh": "區間", "en": "Zone"},
    "hr_col_bpm": {"zh": "心率 (bpm)", "en": "HR (bpm)"},
    "z0_name": {"zh": "Z0 恢復", "en": "Z0 Recovery"},
    "z1_name": {"zh": "Z1 熱身", "en": "Z1 Warm Up"},
    "z2_name": {"zh": "Z2 輕鬆", "en": "Z2 Easy"},
    "z3_name": {"zh": "Z3 節奏", "en": "Z3 Aerobic"},
    "z4_name": {"zh": "Z4 閾值", "en": "Z4 Threshold"},
    "z5_name": {"zh": "Z5 最大", "en": "Z5 Maximum"},
    "sync_header": {"zh": "資料同步與更新", "en": "Sync & Pipeline Actions"},
    "btn_sync_all": {
        "zh": "🔄 一鍵更新全部（同步＋算課表＋推手機）",
        "en": "🔄 Sync All (Garmin + Coach + Phone)",
    },
    "sync_spinner": {
        "zh": "正在增量同步 Garmin、重算模型與課表，並更新手機摘要...",
        "en": "Syncing Garmin Connect, rebuilding analytics & coach plan...",
    },
    "sync_rate_limit": {
        "zh": "同步中途遭遇 Garmin 頻率限制 (429)，已保留完成檔案並更新本地圖表{gas_note}。",
        "en": "Garmin rate limit (429) hit mid-sync; completed files & local charts updated{gas_note}.",
    },
    "sync_success": {
        "zh": "全部更新完成{gas_note}！耗時 {sec:.1f} 秒。",
        "en": "Sync complete{gas_note} in {sec:.1f}s.",
    },
    "sync_gas_yes": {"zh": "＋已推送手機 Google Sheets", "en": " + pushed to Google Sheets"},
    "sync_gas_no": {"zh": "（未設定 GAS，僅更新本機）", "en": " (GAS not configured; local only)"},
    "sync_auth_err": {
        "zh": "Garmin 登入憑證已過期，請雙擊專案資料夾的 `relogin_garmin.bat` 重新輸入驗證碼。",
        "en": "Garmin OAuth token expired. Run `relogin_garmin.bat` (or `scripts/auth_login.py --reset`).",
    },
    "sync_429_err": {
        "zh": "Garmin API 限流中 (427/429)，請稍候幾分鐘再試。",
        "en": "Garmin API rate-limited (427/429). Please try again in a few minutes.",
    },
    "adv_tools": {"zh": "⚙️ 進階工具", "en": "⚙️ Advanced Tools"},
    "btn_offline_recompute": {"zh": "僅重算本地模型（離線）", "en": "Recompute Local Models (Offline)"},
    "offline_spinner": {"zh": "正在離線解析並更新量化模型...", "en": "Rebuilding local Parquet & analytics models..."},
    "offline_done": {"zh": "本地重算完成（耗時 {sec:.1f} 秒）。", "en": "Local rebuild finished ({sec:.1f}s)."},
    "btn_push_gas": {"zh": "僅推送摘要至 Google Sheets", "en": "Push Summary to Google Sheets"},
    "gas_help_missing": {
        "zh": "需於 .env 設定 GAS_WEBHOOK_URL 與 GAS_SYNC_SECRET",
        "en": "Requires GAS_WEBHOOK_URL & GAS_SYNC_SECRET in .env",
    },
    "gas_help_ok": {"zh": "同步去識別化摘要至雲端試算表", "en": "Push GPS-free summary sheets to Google Sheets"},
    "gas_spinner": {"zh": "正在推送去識別化摘要至 Google Apps Script...", "en": "Pushing de-identified summary to GAS..."},
    "gas_done": {
        "zh": "已推送至 Google Sheets（每日 {rows} 列）。",
        "en": "Pushed to Google Sheets ({rows} daily rows).",
    },
    "cheat_sheet_expander": {"zh": "📖 忘記怎麼用？點這裡", "en": "📖 Quick Guide (Zero-Memory Workflow)"},
    "cheat_sheet_md": {
        "zh": (
            "1. **平時不用開程式**：若已執行過 `setup_auto_sync.bat`，每天早上 **07:30** 會自動同步並推送至手機 Google Sheets。\n"
            "2. **想看詳細圖表**：雙擊桌面捷徑 **「Garmin 運動分析」**，需要手動補抓就按上方 **🔄 一鍵更新全部**。\n"
            "3. **改賽事 / 調整課表**：到 **Tab 3（🎯 賽事管理與自適應課表）** 修改目標、B/C 賽或衝突調整，按 **💾 儲存賽事清單與課表設定** 即可永久套用。\n"
            "4. **若出現登入過期**：雙擊專案內的 `relogin_garmin.bat`，依畫面輸入 Garmin 兩步驟驗證碼即可。"
        ),
        "en": (
            "1. **Hands-off daily sync**: After running `setup_auto_sync.bat` once, Windows syncs & pushes to your phone every day at **07:30**.\n"
            "2. **Deep local analysis**: Double-click the Desktop shortcut, or press **🔄 Sync All** above after a workout.\n"
            "3. **Edit races & conflicts**: Open **Tab 3 (🎯 Races & Coach Plan)**, update A/B/C races or busy dates, and click **💾 Save**.\n"
            "4. **Token expired?** Double-click `relogin_garmin.bat` to enter a fresh MFA code."
        ),
    },
    "main_title": {
        "zh": "Garmin Connect 運動量化分析實驗室",
        "en": "Garmin Connect Sports Analytics Lab",
    },
    "main_caption": {
        "zh": "本機互動式 App（Track A）· 資料源：`data/processed/*.parquet`（全流程不含 GPS 經緯度曝光）",
        "en": "Local Interactive App (Track A) · Source: `data/processed/*.parquet` (strictly GPS-free UI)",
    },
    "today_status_title": {"zh": "今日身體狀態", "en": "Today's Readiness"},
    "today_plan_tag": {"zh": "今日課表", "en": "Today's Workout"},
    "next_plan_tag": {"zh": "最近安排 ({d})", "en": "Next Scheduled ({d})"},
    "today_plan_meta": {
        "zh": "強度 `{zone}`（`{bpm}`）｜參考 GAP `{gap}`",
        "en": "Zone `{zone}` (`{bpm}`) · Target GAP `{gap}`",
    },
    "tab_1": {"zh": "📊 1. 訓練負荷與恢復", "en": "📊 1. Load & Recovery"},
    "tab_2": {"zh": "🏃 2. 跑姿與有氧效率", "en": "🏃 2. Economy & Drift"},
    "tab_3": {"zh": "🎯 3. 賽事管理與自適應課表", "en": "🎯 3. Races & Coach Plan"},
    "tab_4": {"zh": "🔬 4. 單場 .fit 1Hz 深度診斷", "en": "🔬 4. 1Hz .fit Inspector"},
    "tab_5": {"zh": "⛰️ 5. 越野與健行（爬升 / GAP）", "en": "⛰️ 5. Trail & Hiking"},
    "popover_help": {"zh": "點擊查看圖表圖層與指標判讀說明", "en": "Click for plain-language chart reading guide"},
    "recent_load_expander": {
        "zh": "📋 近期每日負荷與恢復明細（最近 30 天）",
        "en": "📋 Recent Daily Load & Recovery Table (Last 30 Days)",
    },
    "download_load_csv": {"zh": "下載當前篩選負荷資料 (CSV)", "en": "Download Filtered Load CSV"},
    "steady_toggle": {
        "zh": "僅統計穩定有氧跑（排除間歇與短距離熱身）",
        "en": "Steady aerobic runs only (exclude intervals & short warmups)",
    },
    "econ_table_expander": {"zh": "📋 跑步場次經濟性明細表", "en": "📋 Running Economy Sessions Table"},
    "coach_header": {
        "zh": "🎯 賽事目標管理 × 近期重點診斷 × 衝突調整課表",
        "en": "🎯 Multi-Race Calendar × Concise Diagnostics × Conflict-Aware Plan",
    },
    "race_cal_header": {
        "zh": "#### 🏆 已安排賽事清單（依日期排序／主次賽事分色）",
        "en": "#### 🏆 Scheduled Races (Date-Sorted & Priority Color-Coded)",
    },
    "sort_asc": {"zh": "日期：由近到遠 ↑", "en": "Date: Soonest ↑"},
    "sort_desc": {"zh": "日期：由遠到近 ↓", "en": "Date: Farthest ↓"},
    "race_edit_expander": {
        "zh": "✏️ 新增 / 修改 / 刪除賽事（編輯後請按下方 💾 儲存）",
        "en": "✏️ Add / Edit / Delete Races (Click 💾 Save below to apply)",
    },
    "race_edit_caption": {
        "zh": "直接點擊儲存格修改，點表格最下方 **＋** 新增賽事，勾選左側即可刪除。**A 主目標**決定週期主線與爬升高峰；**B 次目標**自動排減量與配速；**C 測試賽**採以賽代練。",
        "en": "Click cells to edit, **+** to add a row, or select left checkbox to delete. **A** drives periodization peaks; **B** adds taper/pacing; **C** runs as training race.",
    },
    "race_legend": {
        "zh": "🟡 **暖金底**：A 主目標（週期核心）｜🔵 **青藍底**：B 次目標（賽前減量＋配速階梯）｜🟣 **紫羅蘭底**：C 測試賽（以賽代練）",
        "en": "🟡 **Gold**: A Primary Goal | 🔵 **Cyan**: B Secondary Race | 🟣 **Violet**: C Tune-Up",
    },
    "weekly_plan_header": {
        "zh": "#### 📅 未來 7 日課表與時間衝突調整",
        "en": "#### 📅 Next 7-Day Plan & Schedule Conflict Adjustment",
    },
    "busy_dates_label": {
        "zh": "🗓️ 本週臨時有事／無法練跑的日子（系統將保留當日空檔並自動把跑課挪至本週其他空檔日）",
        "en": "🗓️ Busy / Unavailable Dates This Week (auto-reschedules workouts to open days)",
    },
    "sched_expander": {
        "zh": "⚙️ 調整固定每週作息，或手動對調兩天課表",
        "en": "⚙️ Weekly Availability Preferences & Manual Two-Day Swaps",
    },
    "run_days_slider": {"zh": "每週跑步天數", "en": "Run Days / Week"},
    "long_run_pref": {"zh": "長距離跑偏好日", "en": "Preferred Long-Run Day"},
    "cross_days_label": {"zh": "交叉訓練日（球類／肌力／單車）", "en": "Cross-Training Days"},
    "unavail_days_label": {"zh": "每週固定沒空／休跑日", "en": "Fixed Unavailable Weekdays"},
    "swap_a_label": {"zh": "對調日期 A", "en": "Swap Date A"},
    "swap_b_label": {"zh": "對調日期 B", "en": "Swap Date B"},
    "btn_add_swap": {"zh": "🔀 加入對調", "en": "🔀 Add Swap"},
    "btn_clear_swap": {"zh": "♻️ 清除對調", "en": "♻️ Clear Swaps"},
    "reminders_header": {"zh": "#### ⚡ 近期訓練重點診斷與提醒", "en": "#### ⚡ Concise Training Diagnostics & Reminders"},
    "full_insights_expander": {
        "zh": "🔎 查看完整長期數據依據（多年度詳細趨勢報告）",
        "en": "🔎 Full Longitudinal Diagnostics Report",
    },
    "btn_save_coach": {
        "zh": "💾 儲存賽事清單與課表設定（套用至自動排程與手機 GAS）",
        "en": "💾 Save Races, Schedule & Language (Apply to Scheduler & GAS)",
    },
    "save_spinner": {"zh": "正在寫入設定並重新計算備賽課表...", "en": "Saving profile and rebuilding coach plan..."},
    "download_plan_csv": {"zh": "下載未來 7 日課表 (CSV)", "en": "Download 7-Day Plan CSV"},
    "roadmap_table_expander": {
        "zh": "📋 完整週期化備賽總表（至比賽週）",
        "en": "📋 Full Periodized Roadmap Through Race Week",
    },
    "fit_header": {"zh": "單場 `.fit` 1Hz 秒級深度診斷", "en": "Single-Activity 1Hz `.fit` Deep Inspector"},
    "fit_no_data": {"zh": "尚無具備 `.fit` 的活動資料。", "en": "No activities with `.fit` telemetry found."},
    "fit_year": {"zh": "年份", "en": "Year"},
    "fit_type": {"zh": "活動類型", "en": "Activity Type"},
    "fit_x_axis": {"zh": "X 軸基準", "en": "X-Axis"},
    "fit_smooth": {"zh": "配速平滑視窗 (秒)", "en": "Pace Smoothing (sec)"},
    "all_option": {"zh": "全部", "en": "All"},
    "x_dist": {"zh": "距離 (km)", "en": "Distance (km)"},
    "x_time": {"zh": "時間 (min)", "en": "Time (min)"},
    "fit_select": {"zh": "選擇活動（由新到舊）", "en": "Select Activity (Newest First)"},
    "trail_min_elev": {"zh": "篩選最低總爬升門檻 (m)", "en": "Minimum Elevation Gain (m)"},
    "trail_cat_label": {"zh": "活動分類篩選", "en": "Activity Category"},
    "trail_cat_all": {"zh": "全部", "en": "All"},
    "trail_cat_trail": {"zh": "🏔️ 越野跑", "en": "🏔️ Trail"},
    "trail_cat_hike": {"zh": "🥾 登山健行", "en": "🥾 Hiking"},
    "trail_cat_hilly": {"zh": "🛣️ 丘陵跑", "en": "🛣️ Hilly Run"},
    "trail_table_expander": {
        "zh": "📋 越野與健行場次白話明細表（硬度 / 每+1000m / 上下坡心率 / 離心衝擊）",
        "en": "📋 Trail & Hiking Breakdown (Grade Density / Time per +1000m / HR / Impact)",
    },
}


def t(key: str, lang: str = "zh", **kwargs: Any) -> str:
    """Look up localized string for `key` and format with optional `kwargs`."""
    norm = normalize_lang(lang)
    entry = STRINGS.get(key)
    if entry is None:
        return key
    template = entry.get(norm) or entry.get("zh") or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template
