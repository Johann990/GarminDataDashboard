/**
 * Track B: Google Apps Script Webhook, Mobile Web App & Daily Briefing
 * Version: v2.4.0 (2026-12-17)
 * Bind this script to a Google Sheet (Extensions -> Apps Script).
 * Set Script Property `SYNC_SECRET` before deploying as Web App.
 */

const GAS_CODE_VERSION = 'v2.4.0';
const GAS_UPDATED_AT = '2026-12-17';

const SHEET_NAMES = {
  KPI: 'KPI_Overview',
  DAILY: 'Daily_Summary',
  ECONOMY: 'Running_Economy',
  TRAIL: 'Trail_GAP',
  INSIGHTS: 'Coach_Insights',
  PLAN: 'Weekly_Plan',
  RACES: 'Race_Calendar',
  REMINDERS: 'Coach_Reminders',
  PACING: 'Race_Pacing',
  BRIEF: 'Daily_Brief',
};

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return jsonResponse({ ok: false, error: 'Missing request body' });
    }
    const payload = JSON.parse(e.postData.contents);
    const expectedSecret = PropertiesService.getScriptProperties().getProperty('SYNC_SECRET');
    if (!expectedSecret) {
      return jsonResponse({ ok: false, error: 'Script Property SYNC_SECRET is not configured' });
    }
    if (!payload.secret || payload.secret !== expectedSecret) {
      return jsonResponse({ ok: false, error: 'Unauthorized: invalid secret' });
    }

    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const updatedCounts = {};

    // 1. Update KPI_Overview sheet
    if (Array.isArray(payload.kpis)) {
      const kpiHeaders = ['title', 'value', 'sub', 'tone'];
      const kpiRows = payload.kpis.map((k) => [k.title || '', k.value || '', k.sub || '', k.tone || 'neutral']);
      writeSheetTable_(ss, SHEET_NAMES.KPI, kpiHeaders, kpiRows);
      updatedCounts[SHEET_NAMES.KPI] = kpiRows.length;
    }

    // 2. Update summary tables (Daily_Summary, Running_Economy, Trail_GAP)
    const sheets = payload.sheets || {};
    Object.keys(sheets).forEach((sheetName) => {
      const table = sheets[sheetName] || {};
      const headers = Array.isArray(table.headers) ? table.headers : [];
      const rows = Array.isArray(table.rows) ? table.rows : [];
      if (headers.length > 0) {
        writeSheetTable_(ss, sheetName, headers, rows);
        updatedCounts[sheetName] = rows.length;
      }
    });

    // Save sync timestamp in script properties
    const meta = payload.meta || {};
    PropertiesService.getScriptProperties().setProperty(
      'LAST_SYNC_AT',
      meta.generated_at || new Date().toISOString()
    );

    return jsonResponse({
      ok: true,
      code_version: GAS_CODE_VERSION,
      updated: updatedCounts,
      synced_at: meta.generated_at || new Date().toISOString(),
    });
  } catch (err) {
    return jsonResponse({ ok: false, error: String(err) });
  }
}

function doGet() {
  return HtmlService.createTemplateFromFile('Index')
    .evaluate()
    .setTitle('Garmin 運動量化速覽')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1, maximum-scale=1')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

function getDashboardData() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const lastSync = PropertiesService.getScriptProperties().getProperty('LAST_SYNC_AT') || '尚未同步';

  const kpis = readSheetObjects_(ss, SHEET_NAMES.KPI, 10);
  const daily = readSheetObjects_(ss, SHEET_NAMES.DAILY, 60);
  const economy = readSheetObjects_(ss, SHEET_NAMES.ECONOMY, 30);
  const trail = readSheetObjects_(ss, SHEET_NAMES.TRAIL, 120);
  const insights = readSheetObjects_(ss, SHEET_NAMES.INSIGHTS, 20);
  const plan = readSheetObjects_(ss, SHEET_NAMES.PLAN, 14);
  const races = readSheetObjects_(ss, SHEET_NAMES.RACES, 30);
  const reminders = readSheetObjects_(ss, SHEET_NAMES.REMINDERS, 10);
  const pacing = readSheetObjects_(ss, SHEET_NAMES.PACING, 20);
  const brief = readSheetObjects_(ss, SHEET_NAMES.BRIEF, 60);

  return {
    codeVersion: GAS_CODE_VERSION,
    codeUpdatedAt: GAS_UPDATED_AT,
    lastSync,
    kpis,
    daily,
    economy,
    trail,
    insights,
    plan,
    races,
    reminders,
    pacing,
    brief,
  };
}

function sendDailyBriefing() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const daily = readSheetObjects_(ss, SHEET_NAMES.DAILY, 1);
  if (!daily.length) {
    Logger.log('No Daily_Summary rows available.');
    return;
  }

  const latest = daily[daily.length - 1];
  const acwr = latest.ewma_acwr !== '' ? Number(latest.ewma_acwr) : null;
  const flag = String(latest.recovery_flag || 'N/A').toUpperCase();
  const hrv = latest.hrv_last_night_avg !== '' ? latest.hrv_last_night_avg : 'N/A';
  const hrvStatus = latest.hrv_status || 'N/A';
  const rhr = latest.resting_hr !== '' ? latest.resting_hr : 'N/A';
  const sleepScore = latest.sleep_score !== '' ? latest.sleep_score : 'N/A';
  const readiness = latest.readiness_score !== '' ? latest.readiness_score : 'N/A';

  let advice = '適合按原計畫進行有氧或節奏訓練。';
  if (flag === 'RED' || (acwr !== null && acwr > 1.5)) {
    advice = '建議完全休息或 Z0/Z1 輕度恢復跑（負荷/疲勞偏高）。';
  } else if (flag === 'YELLOW' || (acwr !== null && acwr > 1.3)) {
    advice = '建議維持 Z1–Z2 輕鬆有氧 30–50 分鐘，暫緩高強度間歇。';
  } else if (acwr !== null && acwr < 0.8) {
    advice = '恢復狀態良好且近期負荷偏低，可安心安排穩定有氧或漸進加量。';
  }

  const subject = `[Garmin 早報 ${latest.date}] 恢復燈號 ${flag}｜ACWR ${acwr !== null ? acwr.toFixed(2) : 'N/A'}｜HRV ${hrv}`;
  const body = [
    `日期：${latest.date}`,
    `恢復燈號：${flag}`,
    `EWMA ACWR：${acwr !== null ? acwr.toFixed(2) : 'N/A'} (${latest.acwr_zone || 'N/A'})`,
    `昨夜 HRV：${hrv} ms (${hrvStatus})`,
    `靜息心率：${rhr} bpm`,
    `睡眠分數：${sleepScore}｜晨起準備度：${readiness}`,
    '',
    `今日訓練建議：${advice}`,
  ].join('\n');

  const recipient =
    PropertiesService.getScriptProperties().getProperty('BRIEFING_EMAIL') ||
    Session.getActiveUser().getEmail();

  // Append today's workout from Weekly_Plan if available
  const planRows = readSheetObjects_(ss, SHEET_NAMES.PLAN, 14);
  const todayStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd');
  const todayPlan = planRows.find((p) => p.date === todayStr) || planRows[0];
  let planBlock = '';
  if (todayPlan) {
    planBlock = [
      '',
      `=== 今日參考課表 (${todayPlan.date} ${todayPlan.weekday || ''}) ===`,
      `課表：${todayPlan.workout_title}`,
      `心率區間：${todayPlan.hr_zone} (${todayPlan.hr_bpm_range})｜參考 GAP：${todayPlan.target_gap_pace}`,
      `自動調節：${todayPlan.auto_reg_status}`,
      `依據：${todayPlan.rationale}`,
    ].join('\n');
  }

  // Append next upcoming race & top reminders if available
  const raceRows = readSheetObjects_(ss, SHEET_NAMES.RACES, 20);
  const upcomingRace = raceRows.find((r) => Number(r.days_to_race) >= 0);
  let raceBlock = '';
  if (upcomingRace) {
    const note = upcomingRace.goal_note ? `（目標：${upcomingRace.goal_note}）` : '';
    raceBlock = `\n=== 近期賽事 ===\n${upcomingRace.priority_label}：${upcomingRace.race_name} (${upcomingRace.race_date}，倒數 ${upcomingRace.days_to_race} 天，${upcomingRace.distance_km} km)${note}`;
  }

  const reminderRows = readSheetObjects_(ss, SHEET_NAMES.REMINDERS, 5);
  let remBlock = '';
  if (reminderRows.length) {
    remBlock = '\n=== 教練重點提醒 ===\n' + reminderRows.slice(0, 3).map((r) => `${r.icon || ''} [${r.tag}] ${r.summary} -> ${r.action}`).join('\n');
  }

  if (recipient) {
    MailApp.sendEmail(recipient, subject, body + (planBlock ? '\n' + planBlock : '') + raceBlock + remBlock);
  }
}

function writeSheetTable_(ss, sheetName, headers, rows) {
  let sheet = ss.getSheetByName(sheetName);
  if (!sheet) {
    sheet = ss.insertSheet(sheetName);
  }
  sheet.clearContents();

  const normalizedRows = (rows || []).map((r) =>
    headers.map((_, idx) => (r[idx] === null || r[idx] === undefined ? '' : r[idx]))
  );
  const allValues = [headers].concat(normalizedRows);
  if (allValues.length > 0 && headers.length > 0) {
    sheet.getRange(1, 1, allValues.length, headers.length).setValues(allValues);
    sheet.setFrozenRows(1);
    sheet
      .getRange(1, 1, 1, headers.length)
      .setBackground('#0f172a')
      .setFontColor('#f8fafc')
      .setFontWeight('bold');
  }
}

function readSheetObjects_(ss, sheetName, tailLimit) {
  const sheet = ss.getSheetByName(sheetName);
  if (!sheet) return [];
  const lastRow = sheet.getLastRow();
  const lastCol = sheet.getLastColumn();
  if (lastRow < 2 || lastCol < 1) return [];

  const headers = sheet.getRange(1, 1, 1, lastCol).getValues()[0];
  const dataRowCount = lastRow - 1;
  const takeCount = tailLimit ? Math.min(tailLimit, dataRowCount) : dataRowCount;
  const startRow = 2 + (dataRowCount - takeCount);
  const values = sheet.getRange(startRow, 1, takeCount, lastCol).getValues();

  return values.map((row) => {
    const obj = {};
    headers.forEach((h, idx) => {
      const val = row[idx];
      if (val instanceof Date) {
        if (val.getFullYear() <= 1900) {
          obj[h] = Utilities.formatDate(val, Session.getScriptTimeZone(), 'H:mm:ss');
        } else {
          obj[h] = Utilities.formatDate(val, Session.getScriptTimeZone(), 'yyyy-MM-dd');
        }
      } else {
        obj[h] = val;
      }
    });
    return obj;
  });
}

function jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
