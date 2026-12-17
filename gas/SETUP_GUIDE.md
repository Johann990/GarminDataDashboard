🌐 **繁體中文** | [English](SETUP_GUIDE.en.md)

# Track B 部署指南：Google Sheets ＋ Google Apps Script 手機端速覽與每日早報

透過此混合架構，所有 `.fit` 1Hz 重計算與 GPS 座標都**只留在本機電腦**；僅將去識別化的量化摘要（支援 `UI v2.5.0 / Code v2.5.0` 與右上角 `🌐 EN / 繁中` 切換）推送至 Google Sheets，讓您出門在外（即使電腦關機）也能用手機看今日行動卡、本週執行進度、課表、多賽事配速與越野／健行數據。

---

## 5 步驟快速部署（約 3 分鐘）

### Step 1：建立空白 Google 試算表並開啟 Apps Script
1. 在 Google Drive 新增一份空白 Google 試算表（例如命名為 `Garmin 運動量化資料庫`）。
2. 點選上方選單 **「擴充功能」→「Apps Script」**。

### Step 2：貼入程式碼與手機頁面
1. 將專案內的 `gas/Code.gs` 內容完整貼入預設的 `Code.gs`（覆蓋原本的 `myFunction`）。
2. 在左側「檔案」旁按 **`+` →「HTML」**，命名為 **`Index`**（注意大小寫須完全一致），並將 `gas/Index.html` 內容完整貼入後存檔（`Ctrl+S`）。

### Step 3：設定安全密鑰（Script Properties）
1. 在 Apps Script 左側選單點選 **「專案設定（齒輪圖示）」**。
2. 滑到底部 **「指令碼屬性（Script Properties）」→「新增指令碼屬性」**：
   - 屬性：`SYNC_SECRET`
   - 值：自訂一組高強度隨機字串（例如隨機 24 字元密碼）
   - （選填）若想指定每日早報收件信箱，可再加一筆 `BRIEFING_EMAIL`。

### Step 4：部署為網頁應用程式（Web App）
1. 點選右上角 **「部署」→「新增部署作業」**。
2. 類型選擇 **「網頁應用程式」**：
   - 執行身分：**「我」**
   - 誰可以存取：**「所有人（Anyone）」**（此為 Webhook `POST` 必要設定；寫入端強制驗證 `SYNC_SECRET`，無密鑰無法寫入）
3. 完成授權並記下產生的 **網頁應用程式 URL**（結尾為 `/exec`）。
   - 用手機瀏覽器打開此 URL 並「加入主畫面」，即可當作手機儀表板 App 使用；右上角會顯示版本（例如 `UI v2.5.0 / Code v2.5.0`）與 `🌐 EN / 繁中` 切換按鈕。

### Step 5：將 URL 與密鑰填入本機 `.env` 並測試推送
在專案根目錄 `.env` 加上以下兩行：

```env
GAS_WEBHOOK_URL=https://script.google.com/macros/s/YOUR_DEPLOY_ID/exec
GAS_SYNC_SECRET=your_random_secret_here
```

接著在 PowerShell 執行推送測試：

```powershell
.\.venv\Scripts\python.exe scripts/sync_to_gas.py
```

成功後會將以下工作表寫入您的 Google Sheet：
`KPI_Overview`、`Daily_Summary`、`Running_Economy`、`Trail_GAP`、`Coach_Insights`、`Weekly_Plan`、`Race_Calendar`、`Coach_Reminders`、`Race_Pacing`、`Daily_Brief`。

日常自動排程只要加上 `--push-gas`（或使用 `setup_auto_sync.bat`）即可一次完成同步與雲端更新：

```powershell
.\.venv\Scripts\python.exe scripts/run_pipeline.py --non-interactive --push-gas --log-file logs/pipeline.log
```

---

## 日後更新 GAS 程式碼如何重新部署（保留原網址與書籤）
當專案更新了 `gas/Code.gs` 或 `gas/Index.html` 時：
1. 在 Apps Script 覆蓋貼上最新內容並按存檔（`Ctrl+S`）。
2. 點右上角 **「部署」→「管理部署」→ 點 ✏️ 編輯 → 版本選「新版本」→「部署」**。
   - **Web App 網址與 `SYNC_SECRET` 都不會改變**，手機書籤無須重設。

---

## （選用）設定每天早上 08:00 自動寄送訓練早報
1. 回到 Apps Script 左側選單 **「觸發條件（鬧鐘圖示）」→「新增觸發條件」**。
2. 選擇要執行的函式：**`sendDailyBriefing`**。
3. 活動來源：**時間驅動** → **日計時器** → **上午 8 點至 9 點**，儲存即可。
