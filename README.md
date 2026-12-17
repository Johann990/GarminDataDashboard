🌐 **繁體中文** | [English](README.en.md)

# Garmin Connect 運動數據量化分析與自適應備賽系統

一個專為路跑、越野跑（Trail Running）與登山健行者打造的**本機優先（Local-First）運動數據分析與自適應教練儀表板**。透過 Python 增量下載與解析 Garmin 原始 `.fit` 二進位檔（1Hz 時間序列）與每日健康指標，提供超越原廠 App 限制的深度量化診斷、自適應課表，以及可選擇同步至 Google Sheets / Google Apps Script（GAS）的手機端行動速覽。

---

## 介面預覽（Demo）

> 以下圖片皆由 [`scripts/generate_demo_images.py`](scripts/generate_demo_images.py) 使用 **100% 合成去識別化數據** 生成，未包含任何真實訓練紀錄或 GPS 軌跡。

### 1. 訓練負荷與 EWMA ACWR 監控（Goal 1）
![EWMA ACWR 訓練負荷監控](docs/images/demo_load_acwr.png)

### 2. 有氧效率 EF(GAP)、心率漂移與 `%LTHR` 強度極化（Goal 2）
![EF 與心率漂移趨勢](docs/images/demo_economy_ef.png)

### 3. 越野跑與登山健行 — Minetti GAP、爬升耗時與坡度心率反應（Goal 3）
![越野與健行指標分析](docs/images/demo_trail_gap.png)

### 4. 自適應教練課表 × 手機 GAS 速覽 Web App `v2.5.0`
![雙軌儀表板與手機版預覽](docs/images/demo_coach_mobile.png)

---

## 核心功能與分析架構

1. **訓練負荷與恢復監控（Goal 1）**
   - 以 EWMA（7 日急性 / 28 日慢性）補算完整年度急慢性訓練負荷比（ACWR），彌補 Garmin API 僅保留短期原生 ACWR 的限制。
   - 整合夜間 HRV、靜息心率（RHR）7 日基線偏離、睡眠分數與晨起準備度，產出白話恢復燈號（🟢 綠 / 🟡 黃 / 🔴 紅）。
2. **跑姿與有氧效率診斷（Goal 2）**
   - 解析 `.fit` 每秒（1Hz）紀錄，計算坡度調整有氧效率 **EF(GAP)**、後半段 **心率漂移（Cardiac Drift）**，並追蹤步頻（SPM）、觸地時間（GCT）、垂直振幅（VO）與疲勞退化。
   - 支援 **Jack Daniels `%LTHR` 五區間** 設定與 80/20 強度極化比例檢核。
3. **越野跑與登山健行模型（Goal 3）**
   - 套用 **Minetti 坡度能量代價公式** 換算等效平路配速（GAP）與等效平路距離，並拆算各坡度區間（陡下～陡上）心率反應。
   - 提供一般跑者一看就懂的白話指標：路線爬升密度（`m/km` 硬度分級）、**每爬升 `+1,000 m` 預估耗時**（越野跑／登山健行分開統計）、↑↓上下坡均心率對比、下坡離心負荷等級與後段爬坡耐力。
4. **多賽事管理與自適應教練課表（Coach Planner）**
   - 支援 **A 主目標 / B 次目標 / C 測試賽** 排序分色行事曆、B/C 賽 A/B/C 三級配速與分段策略。
   - 首屏置頂 **今日行動卡**、**本週實際執行進度（跑量／爬升／跑步 vs 交叉負荷拆解）**、**衝突日自動挪移＋手動兩日對調**，以及完賽後自動觸發的 **賽事專屬復盤卡**。

---

## 雙軌呈現架構與隱私保護設計

```text
Garmin Connect API ──(增量下載, 僅一次/日)──▶ data/raw/ (.json / .fit，嚴格隔離不進 Git)
                                                │
                                          [純離線解析與建模]
                                                ▼
                                     data/processed/*.parquet
                                       │                │
                    ┌──────────────────┘                └──────────────────┐
                    ▼                                                      ▼
        Track A：本機 Streamlit Lab                         Track B：Google Sheets + GAS 手機版
     (完整 1Hz 互動圖表、點選 ❓ 圖表說明、                  (去識別化摘要 + 今日行動卡 + 課表 + 早報，
       賽事與時間衝突管理，完全離線運行)                      不含任何 GPS 經緯度，電腦關機手機也能看)
```

### 隱私與資安隔離原則
- `.env`（帳號密碼與 GAS Webhook 密鑰）、`.garmin_tokens/`（OAuth Token）、`data/raw/`、`data/processed/`、`data/user_profile.json`、`reports/` 均已在 [`.gitignore`](.gitignore) 嚴格排除，確保敏感憑證與個人 GPS 軌跡不會外洩至 GitHub。
- Track B（`src/export/gas_sync.py`）與靜態 HTML 報表採**白名單去識別化欄位輸出**，全程不含 `lat_deg` / `lon_deg` GPS 經緯度。

---

## 快速開始（5 分鐘安裝）

### 1. 建立 Python 虛擬環境與安裝套件（Windows PowerShell）

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2. 設定個人環境變數

```powershell
Copy-Item .env.example .env
```

編輯 `.env`，填入 `GARMIN_EMAIL`、`GARMIN_PASSWORD`，以及選用的個人 `ATHLETE_LTHR_BPM` / `ATHLETE_MAX_HR_BPM` / `ATHLETE_RESTING_HR_BPM` / `APP_LANGUAGE`（介面語言可在側邊欄切換 `繁體中文 / English`，賽事與目標也可直接在 App 編輯並存於 `data/user_profile.json`）。

### 3. 初次登入 Garmin（處理 MFA / 2FA 驗證）

```powershell
.\.venv\Scripts\python.exe scripts/auth_login.py
```

依畫面提示輸入一次兩步驟驗證碼後，Token 會自動快取於 `.garmin_tokens/`，日後排程與一鍵同步皆可免手動登入。

### 4. 執行完整資料抓取與建模管線

```powershell
# 自動接續最新日期增量抓取、解析 .fit、計算指標與課表、生成靜態報表
.\.venv\Scripts\python.exe scripts/run_pipeline.py

# 僅離線重算（不發 API 請求）
.\.venv\Scripts\python.exe scripts/run_pipeline.py --skip-fetch
```

### 5. 啟動互動式分析 App（Track A）

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

或雙擊 Windows 一鍵小工具 **`launch_app.bat`**。

---

## Windows 零記憶日常小工具與手機版（Track B）

- **`setup_auto_sync.bat`**（只需雙擊一次）：
  - 自動註冊 Windows 工作排程 `GarminDataPipeline`，每天 `07:30` 在背景執行 `--non-interactive --push-gas`（支援開機補跑 `StartWhenAvailable`）。
  - 自動於桌面建立 **`Garmin 運動分析.lnk`** 捷徑。
- **`relogin_garmin.bat`**：若未來 OAuth Token 過期，雙擊即可重跑 `scripts/auth_login.py --reset`。
- **`START_HERE.md`**：給日常使用者看的 1 頁極簡速查卡（[English version](START_HERE.en.md)）。
- **Google Sheets / Apps Script（Track B，`v2.5.0`）**：支援右上角 `🌐 EN / 繁中` 即時切換，詳細 5 步驟部署教學請見 [`gas/SETUP_GUIDE.md`](gas/SETUP_GUIDE.md)（[English guide](gas/SETUP_GUIDE.en.md)）。

---

## CLI 腳本一覽

| 腳本路徑 | 用途 |
| :--- | :--- |
| `scripts/auth_login.py` | 首次／重設 Garmin Connect 登入與 MFA Token 快取 |
| `scripts/run_pipeline.py` | 整合增量抓取 → `.fit` 解析 → 指標 → 課表 → HTML → GAS 推送的單一排程入口 |
| `scripts/fetch_activities.py` | 單獨執行活動 JSON 與原始 `.fit` 增量下載 |
| `scripts/fetch_daily.py` | 單獨執行每日 HRV、RHR、睡眠、訓練負荷 JSON 下載 |
| `scripts/build_processed.py` | 離線解析 `data/raw/` 為 `data/processed/*.parquet` |
| `scripts/run_metrics.py` | 離線計算 ACWR、跑步經濟性與 Minetti GAP 模型 |
| `scripts/run_coach.py` | 離線產出長期趨勢診斷、多賽事配速估算與未來 7 日自適應課表 |
| `scripts/build_dashboard.py` | 生成離線可開啟的獨立靜態網頁 `reports/dashboard.html` |
| `scripts/sync_to_gas.py` | 匯出 9 份無 GPS CSV 並推送至 Google Apps Script Web App |

---

## 目錄結構

```text
GarminDataDashboard/
├── app.py                     # Track A：Streamlit 互動式運動量化分析 App
├── docs/
│   └── images/                # README 用去識別化合成 Demo 預覽圖（可由 generate_demo_images.py 重建）
├── gas/                       # Track B：Google Apps Script 後端、手機端 Web App 與部署指南
│   ├── Code.gs
│   ├── Index.html
│   └── SETUP_GUIDE.md
├── scripts/                   # 各階段獨立 CLI 與一鍵自動排程管線
├── src/
│   ├── config.py              # 設定載入與非機密 data/user_profile.json 持久化
│   ├── i18n.py                # 繁體中文 / English 雙語詞庫與轉換輔助
│   ├── pipeline.py            # 端到端管線編排（含 Rate Limit 與非互動保護）
│   ├── fetch/                 # Garmin Connect API 增量下載與速率控制
│   ├── parsers/               # .fit 1Hz 二進位解碼與每日健康 JSON 解析
│   ├── metrics/               # EWMA ACWR、跑步經濟性、Minetti GAP 運算
│   ├── coach/                 # 趨勢診斷、多賽事／衝突課表、今日卡／週進度／賽後復盤
│   ├── export/                # Track B 無 GPS 摘要匯出與 GAS Webhook 推送
│   └── viz/                   # Plotly 互動圖表、圖表 ❓ 說明庫與靜態 HTML 建置
├── tests/                     # 離線單元測試集（Mock API 與合成生理時間序列）
├── launch_app.bat             # Windows 一鍵啟動 App
├── setup_auto_sync.bat        # Windows 一鍵設定每日 07:30 排程與桌面捷徑
├── relogin_garmin.bat         # Windows 一鍵重設 MFA 登入 Token
├── START_HERE.md              # 零記憶日常使用 3 步驟說明
├── .env.example               # 環境變數範本（複製為 .env 填入個人設定）
├── .gitignore                 # 排除 .env、Token、raw/.fit、processed 與個人 profile
└── requirements.txt           # Python 套件清單
```

---

## 執行離線單元測試

```powershell
.\.venv\Scripts\pytest.exe -v
```
