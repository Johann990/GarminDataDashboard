🌐 [繁體中文](START_HERE.md) | **English**

# 📖 Garmin Running Analytics — Zero-Effort Daily Guide

Once initial setup is done, you **never need to open a code editor, open a terminal, or memorize commands**. Just keep these 3 actions in mind:

---

## 1️⃣ First-Time Setup (Double-Click Once)

1. Verify you completed `.env` setup and initial `scripts/auth_login.py` verification from `README.en.md`.
2. Double-click **`setup_auto_sync.bat`** in the project folder to automatically:
   - Create the desktop shortcut **"Garmin 運動分析"** (use this anytime to explore detailed desktop charts).
   - Schedule Windows to silently sync Garmin data, recompute your training plan, and push to mobile every morning at **07:30** (if your PC was off, it catches up automatically on next boot).

---

## 2️⃣ Daily Workout Check, Progress & Charts

- **On Your Phone (Fastest):** Open your saved **Google Apps Script (GAS) bookmark**.
  - Top cards show **Today's Readiness** and **Today's Workout**, opening directly to **"🎯 Races & Plan"** with weekly mileage/elevation completion, cross-training load share, and highlighted today row.
  - Tap **`🌐 EN / 繁中`** in the top-right header anytime to switch display language.
- **On Your PC (Full Interactive Analysis):** Double-click **"Garmin 運動分析"** on your desktop.
  - Switch **`🌐 語言 / Language`** in the sidebar between **繁體中文** and **English** (or set `APP_LANGUAGE=en` in `.env` / save via the profile button).
  - After finishing a workout, click the single blue sidebar button **"🔄 Run Full Update (Sync + Plan + Push Mobile)"**, and click **`❓`** next to any chart for plain-English interpretation notes.

---

## 3️⃣ Updating Races, Schedule Conflicts, or Expired Logins

- **Edit Races / Priority / Schedule Conflicts:**
  Open the desktop app → switch to **Tab 3 ("🎯 Races & Coach Plan")** →
  - Adjust **`A Primary / B Secondary / C Tune-up`** races and goal notes under `✏️ Add / Edit / Delete Races`;
  - Pick busy/unavailable weekdays for this week to automatically shift workouts, or swap two days / adjust fixed weekly availability;
  - Click **"💾 Save Race Calendar & Plan Settings"** to persist to `data/user_profile.json` and update scheduled mobile pushes.
- **If Garmin OAuth Token Expires:**
  Double-click **`relogin_garmin.bat`** in the project folder and enter your Garmin 2FA code once.
