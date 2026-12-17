🌐 [繁體中文](SETUP_GUIDE.md) | **English**

# Track B Deployment Guide: Google Sheets + Google Apps Script Mobile Dashboard & Daily Briefing

With this hybrid architecture, all 1Hz `.fit` recalculation and GPS coordinates stay **strictly on your local PC**. Only de-identified quantitative summaries (supporting `UI v2.5.0 / Code v2.5.0` with an instant `🌐 EN / 繁中` header toggle) are pushed to Google Sheets so you can view Today's Action Card, weekly progress, training plan, pacing tiers, and trail/hiking stats on your phone even when your PC is off.

---

## 5-Step Quick Deploy (~3 Minutes)

### Step 1: Create a Blank Google Sheet & Open Apps Script
1. Create a new blank Google Sheet in Google Drive (e.g., `Garmin Sports Analytics DB`).
2. Click **Extensions → Apps Script** in the top menu.

### Step 2: Paste Backend Script & Mobile Web App HTML
1. Paste the full contents of `gas/Code.gs` into the default `Code.gs` editor (replacing the placeholder `myFunction`).
2. Click **`+` → HTML** next to Files on the left, name it **`Index`** (exact capitalization required), paste the full contents of `gas/Index.html`, and save (`Ctrl+S`).

### Step 3: Set Security Secret (Script Properties)
1. Click **Project Settings (gear icon)** in the Apps Script left sidebar.
2. Scroll down to **Script Properties → Add script property**:
   - Property: `SYNC_SECRET`
   - Value: Any strong random string (e.g., 24+ random characters)
   - *(Optional)* Add `BRIEFING_EMAIL` if you want daily email briefings sent to a custom address.

### Step 4: Deploy as Web App
1. Click **Deploy → New deployment** in the top right.
2. Select **Web app**:
   - Execute as: **Me**
   - Who has access: **Anyone** *(required for automated Webhook `POST` calls; writes strictly enforce `SYNC_SECRET` verification so unauthorized writes are rejected)*
3. Authorize access and copy the generated **Web app URL** (ending in `/exec`).
   - Open this URL on your phone browser and add it to your Home Screen; the top-right shows version info (`UI v2.5.0 / Code v2.5.0`) and the `🌐 EN / 繁中` toggle button.

### Step 5: Configure Local `.env` & Test Sync
Add these two lines to `.env` in your project root:

```env
GAS_WEBHOOK_URL=https://script.google.com/macros/s/YOUR_DEPLOY_ID/exec
GAS_SYNC_SECRET=your_random_secret_here
```

Run a push test in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts/sync_to_gas.py
```

Upon success, these tabs are populated in your Google Sheet:
`KPI_Overview`, `Daily_Summary`, `Running_Economy`, `Trail_GAP`, `Coach_Insights`, `Weekly_Plan`, `Race_Calendar`, `Coach_Reminders`, `Race_Pacing`, `Daily_Brief`.

For daily automated sync, include `--push-gas` (or use `setup_auto_sync.bat`):

```powershell
.\.venv\Scripts\python.exe scripts/run_pipeline.py --non-interactive --push-gas --log-file logs/pipeline.log
```

---

## Re-Deploying Future Updates (Keep Existing URL & Bookmark)
Whenever `gas/Code.gs` or `gas/Index.html` is updated:
1. Paste the updated contents into Apps Script and save (`Ctrl+S`).
2. Click **Deploy → Manage deployments → ✏️ Edit → Version: New version → Deploy**.
   - **Your Web App URL and `SYNC_SECRET` stay unchanged**, so mobile bookmarks continue working seamlessly.

---

## (Optional) Daily 08:00 Training Briefing Email
1. Go to **Triggers (alarm clock icon)** in Apps Script → **Add Trigger**.
2. Choose function: **`sendDailyBriefing`**.
3. Event source: **Time-driven** → **Day timer** → **8am to 9am**, then Save.
