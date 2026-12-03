/**
 * Lead Finder - Google Sheets receiver (Google Apps Script web app)
 *
 * SETUP (once):
 *  1. Paste this whole file into Extensions > Apps Script (replace everything).
 *  2. Project Settings (gear icon) > Script Properties > Add property:  SECRET = (a long password you invent)
 *  3. Deploy > New deployment > Web app > Execute as: Me > Who has access: Anyone > Deploy.
 *  4. Copy the Web app URL (ends with /exec) into Lead Finder > Google Sheets, with the same secret.
 *
 * SECURITY: the secret is NOT in this file. Every request must contain the correct secret, or it is refused
 * and nothing is read or written. Lead data is never written to the script log.
 */
var COLUMNS = ["Business Name", "Business Category", "Verification Status", "Verification Evidence",
  "Phone Number", "Address", "Website", "Google Maps Link", "City", "PIN Code", "Lead Source", "Date Found"];
var TABS = {verified: "Verified Leads", kirana: "Kirana & Retail", review: "Needs Review"};
var MAX_LEADS_PER_CALL = 100;
var MAX_CELL = 1500;

function doGet() {
  return json_({ok: false, error: "This address only accepts data from Lead Finder."});
}

function doPost(e) {
  try {
    var configured = PropertiesService.getScriptProperties().getProperty("SECRET");
    if (!configured) return json_({ok: false, error: "SECRET is not set in Script Properties"});
    if (!e || !e.postData || e.postData.length > 400000) return json_({ok: false, error: "bad request"});
    var body = JSON.parse(e.postData.contents);
    if (!safeEqual_(String(body.secret || ""), configured)) return json_({ok: false, error: "unauthorized"});

    if (body.action === "ping") {
      var ss = SpreadsheetApp.getActiveSpreadsheet();
      return json_({ok: true, sheet: ss.getName(), version: 1});
    }
    if (body.action === "append") return append_(body.leads);
    return json_({ok: false, error: "unknown action"});
  } catch (err) {
    return json_({ok: false, error: "server error: " + String(err.message || err).substring(0, 200)});
  }
}

function append_(leads) {
  if (!Array.isArray(leads) || leads.length === 0) return json_({ok: true, added: 0, duplicates: 0});
  if (leads.length > MAX_LEADS_PER_CALL) return json_({ok: false, error: "too many leads in one call"});
  var lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var seen = loadKeys_(ss);
    var rows = {verified: [], kirana: [], review: []};
    var added = 0, dup = 0;
    leads.forEach(function (l) {
      var section = TABS[l.section] ? l.section : null;
      if (!section) return;
      var keys = keysOf_(l);
      var isDup = keys.some(function (k) { return seen[k]; });
      if (isDup) { dup++; return; }
      keys.forEach(function (k) { seen[k] = true; });
      rows[section].push(COLUMNS.map(function (c) { return clean_(l[c]); }));
      added++;
    });
    Object.keys(rows).forEach(function (section) {
      if (!rows[section].length) return;
      var sh = tab_(ss, TABS[section]);
      // plain-text format so nothing a business typed can ever be run as a formula
      sh.getRange(sh.getLastRow() + 1, 1, rows[section].length, COLUMNS.length)
        .setNumberFormat("@").setValues(rows[section]);
    });
    return json_({ok: true, added: added, duplicates: dup});
  } finally {
    lock.releaseLock();
  }
}

function tab_(ss, name) {
  var sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.getRange(1, 1, 1, COLUMNS.length).setValues([COLUMNS]).setFontWeight("bold").setBackground("#e5e7eb");
    sh.setFrozenRows(1);
  }
  return sh;
}

function loadKeys_(ss) {
  var seen = {};
  Object.keys(TABS).forEach(function (s) {
    var sh = ss.getSheetByName(TABS[s]);
    if (!sh || sh.getLastRow() < 2) return;
    var data = sh.getRange(2, 1, sh.getLastRow() - 1, COLUMNS.length).getValues();
    data.forEach(function (r) {
      keysOf_({"Business Name": r[0], "Phone Number": r[4], "PIN Code": r[9], "Google Maps Link": r[7]})
        .forEach(function (k) { seen[k] = true; });
    });
  });
  return seen;
}

function keysOf_(l) {
  var keys = [];
  var name = String(l["Business Name"] || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  var pin = String(l["PIN Code"] || "").replace(/\D/g, "");
  var phone = String(l["Phone Number"] || "").replace(/\D/g, "").slice(-10);
  var map = String(l["Google Maps Link"] || "");
  if (name) keys.push("n:" + name + ":" + pin);
  if (phone.length === 10) keys.push("p:" + phone);
  if (map && map.indexOf("query=") === -1) keys.push("m:" + map);
  return keys;
}

// Cells are written as plain text (see append_), so formulas can never run. We only limit the length here.
function clean_(v) {
  return String(v === undefined || v === null ? "" : v).substring(0, MAX_CELL);
}

function safeEqual_(a, b) {
  if (a.length !== b.length) return false;
  var diff = 0;
  for (var i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
