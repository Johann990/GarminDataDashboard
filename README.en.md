🌐 [繁體中文](README.md) | **English**

# Garmin Connect Quantitative Analytics & Adaptive Race Coaching Dashboard

A **local-first sports data analytics and adaptive coaching dashboard** built for road runners, trail runners, and mountain hikers. Using Python to incrementally download and decode raw Garmin `.fit` binary files (1Hz time-series) alongside daily wellness metrics, it delivers quantitative diagnostics beyond Garmin Connect's built-in app, an adaptive multi-race planner, and an optional Google Sheets / Google Apps Script (GAS) mobile companion web app.

---

## Interface Previews (Demo)

> All preview screenshots below are generated from [`scripts/generate_demo_images.py`](scripts/generate_demo_images.py) using **100% synthetic de-identified data**—zero real training logs or GPS tracks are included.

### 1. Training Load & EWMA ACWR Monitoring (Goal 1)
![EWMA ACWR Training Load Monitoring](docs/images/demo_load_acwr.png)

### 2. Aerobic Efficiency EF(GAP), Cardiac Drift & `%LTHR` Polarization (Goal 2)
![EF and Cardiac Drift Trends](docs/images/demo_economy_ef.png)

### 3. Trail Running & Hiking — Minetti GAP, Climb Time & Slope HR Response (Goal 3)
![Trail Running and Hiking Analytics](docs/images/demo_trail_gap.png)

### 4. Adaptive Coach Planner × Mobile GAS Web App `v2.5.0`
![Dual-Track Dashboard and Mobile Companion Preview](docs/images/demo_coach_mobile.png)

---

## Core Capabilities & Analytical Architecture

1. **Training Load & Recovery Monitoring (Goal 1)**
   - Computes full-year exponentially weighted moving average **EWMA ACWR (7-day acute / 28-day chronic)** to overcome Garmin API's short retention window for native ACWR.
   - Integrates overnight HRV, 7-day resting heart rate (RHR) baseline deviation, sleep score, and morning training readiness into a clear traffic-light readiness verdict (🟢 Green / 🟡 Amber / 🔴 Red).
2. **Running Economy & Aerobic Efficiency Diagnostics (Goal 2)**
   - Parses 1Hz `.fit` records to compute grade-adjusted aerobic efficiency **EF(GAP)** and second-half **Cardiac Drift (%)**, tracking cadence (SPM), ground contact time (GCT), vertical oscillation (VO), and late-run mechanical fade.
   - Supports **Jack Daniels `%LTHR` 5-zone** configuration and 80/20 polarization checks.
3. **Trail Running & Hiking Model (Goal 3)**
   - Applies the **Minetti energy cost of gradient equation** to calculate Grade Adjusted Pace (GAP), equivalent flat distance, and heart-rate response across slope bins (steep downhill to steep uphill).
   - Surfaces runner-friendly trail metrics: route climb density (`m/km` difficulty tier), **estimated time per `+1,000 m` climb** (tracked separately for running vs. hiking), ↑Uphill vs. ↓Downhill average HR comparison, eccentric quad impact rating, and late-climb stamina.
4. **Multi-Race Calendar & Adaptive Coach Planner**
   - Supports **A Primary / B Secondary / C Tune-up** chronological color-coded race scheduling plus A/B/C goal pacing tiers and split execution cues for B/C races.
   - Features a top-pinned **Today Action Card**, **Weekly Execution Progress (km / elevation / running vs. cross-training load split)**, **conflict-day rescheduling + 2-day manual swap**, and an automatic **Latest Race Auto-Review** card triggered post-race.

---

## Dual-Track Architecture & Privacy Design

```text
Garmin Connect API ──(Incremental fetch, 1x/day)──▶ data/raw/ (.json / .fit, excluded from Git)
                                                       │
                                           [Pure Offline Parsing & Modeling]
                                                       ▼
                                            data/processed/*.parquet
                                              │                  │
                           ┌──────────────────┘                  └──────────────────┐
                           ▼                                                        ▼
               Track A: Local Streamlit Lab                          Track B: Google Sheets + GAS Web App
          (Full 1Hz interactive charts, ❓ chart guides,              (De-identified summaries + Today Card +
           bilingual Traditional Chinese / English UI,                7-day plan + daily briefing, zero GPS coords,
           race & conflict scheduling, runs 100% offline)             accessible on mobile even when PC is off)
```

### Privacy & Security Isolation
- `.env` (credentials and GAS webhook secrets), `.garmin_tokens/` (OAuth cache), `data/raw/`, `data/processed/`, `data/user_profile.json`, and `reports/` are strictly excluded via [`.gitignore`](.gitignore) so credentials and personal GPS tracks never leak to GitHub.
- Track B (`src/export/gas_sync.py`) and static HTML reports export **strictly allowlisted, de-identified metrics** with zero `lat_deg` / `lon_deg` GPS coordinates.

---

## Quick Start (5-Minute Setup)

### 1. Create Python Virtual Environment & Install Dependencies (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Edit `.env` to enter `GARMIN_EMAIL`, `GARMIN_PASSWORD`, and optional physiology/UI defaults (`ATHLETE_LTHR_BPM`, `ATHLETE_MAX_HR_BPM`, `ATHLETE_RESTING_HR_BPM`, `APP_LANGUAGE=en`). You can switch between `繁體中文` and `English` live in the sidebar or edit races/profile inside the app (saved to `data/user_profile.json`).

### 3. Initial Garmin Login (MFA / 2FA Verification)

```powershell
.\.venv\Scripts\python.exe scripts/auth_login.py
```

Enter your two-factor verification code once; OAuth tokens are cached under `.garmin_tokens/` so future scheduled runs and one-click syncs require no manual login.

### 4. Run the Full Ingestion & Modeling Pipeline

```powershell
# Incrementally fetch new data, decode .fit files, compute metrics & coaching plan, and build HTML report
.\.venv\Scripts\python.exe scripts/run_pipeline.py

# Offline recalculation only (no Garmin API requests)
.\.venv\Scripts\python.exe scripts/run_pipeline.py --skip-fetch
```

### 5. Launch the Interactive Dashboard (Track A)

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

Or simply double-click **`launch_app.bat`** on Windows.

---

## Windows Zero-Effort Daily Tools & Mobile App (Track B)

- **`setup_auto_sync.bat`** (double-click once):
  - Registers a Windows Task Scheduler job `GarminDataPipeline` running daily at `07:30` with `--non-interactive --push-gas` (`StartWhenAvailable` enabled).
  - Creates a desktop shortcut **`Garmin 運動分析.lnk`**.
- **`relogin_garmin.bat`**: Double-click to re-run `scripts/auth_login.py --reset` if your Garmin OAuth token ever expires.
- **`START_HERE.en.md`**: 1-page zero-memorization daily quick reference ([繁體中文版](START_HERE.md)).
- **Google Sheets / Apps Script (Track B, `v2.5.0`)**: Includes an instant `🌐 EN / 繁中` header toggle; see the 5-step deployment guide in [`gas/SETUP_GUIDE.en.md`](gas/SETUP_GUIDE.en.md) ([中文指南](gas/SETUP_GUIDE.md)).

---

## CLI Scripts Reference

| Script Path | Purpose |
| :--- | :--- |
| `scripts/auth_login.py` | Initial/reset Garmin Connect authentication and MFA token caching |
| `scripts/run_pipeline.py` | Unified pipeline entry: incremental fetch → `.fit` decode → metrics → coach → HTML → GAS sync |
| `scripts/fetch_activities.py` | Incrementally fetch activity JSON summaries and raw `.fit` files |
| `scripts/fetch_daily.py` | Fetch daily HRV, resting HR, sleep, and training load JSON summaries |
| `scripts/build_processed.py` | Decode local `data/raw/` into `data/processed/*.parquet` offline |
| `scripts/run_metrics.py` | Compute EWMA ACWR, running economy, and Minetti GAP metrics offline |
| `scripts/run_coach.py` | Generate long-term diagnostics, multi-race pacing tiers, and 7-day adaptive plan |
| `scripts/build_dashboard.py` | Build standalone offline static HTML report at `reports/dashboard.html` |
| `scripts/sync_to_gas.py` | Export GPS-free CSV sheets and push to Google Apps Script Web App |

---

## Project Structure

```text
GarminDataDashboard/
├── app.py                     # Track A: Bilingual Streamlit quantitative analytics dashboard
├── docs/
│   └── images/                # Synthetic de-identified demo screenshots (rebuilt via generate_demo_images.py)
├── gas/                       # Track B: Google Apps Script backend, mobile Web App & setup guide
│   ├── Code.gs
│   ├── Index.html
│   ├── SETUP_GUIDE.md
│   └── SETUP_GUIDE.en.md
├── scripts/                   # Standalone CLI scripts & unified scheduler entry
├── src/
│   ├── config.py              # Settings loader & non-secret data/user_profile.json persistence
│   ├── i18n.py                # Bilingual Traditional Chinese / English dictionary & helpers
│   ├── pipeline.py            # End-to-end pipeline orchestration with rate-limit & non-interactive guards
│   ├── fetch/                 # Garmin Connect API incremental downloader & pacing
│   ├── parsers/               # 1Hz .fit binary parser & daily wellness JSON parser
│   ├── metrics/               # EWMA ACWR, running economy & Minetti GAP models
│   ├── coach/                 # Diagnostics, multi-race/conflict planner, Today Card & race auto-review
│   ├── export/                # Track B GPS-free summary builder & GAS webhook client
│   └── viz/                   # Plotly interactive charts, bilingual ❓ chart guides & static HTML builder
├── tests/                     # Offline unit test suite (mock APIs & synthetic time-series)
├── launch_app.bat             # Windows one-click Streamlit launcher
├── setup_auto_sync.bat        # Windows one-click 07:30 scheduler & desktop shortcut installer
├── relogin_garmin.bat         # Windows one-click MFA token reset helper
├── START_HERE.md              # Daily 3-step cheat sheet (Traditional Chinese)
├── START_HERE.en.md           # Daily 3-step cheat sheet (English)
├── .env.example               # Environment variable template (copy to .env)
├── .gitignore                 # Excludes .env, tokens, raw/.fit, processed data & user profile
└── requirements.txt           # Python dependency list
```

---

## Running Offline Unit Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
