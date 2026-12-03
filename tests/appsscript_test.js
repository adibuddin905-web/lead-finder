// Runs apps_script/Code.gs against a small fake of Google's SpreadsheetApp, to check auth + duplicates.
const fs = require("fs"), assert = require("assert");
let code = fs.readFileSync(__dirname + "/../apps_script/Code.gs", "utf8");
const sheetsStore = {};
function mkSheet(name) {
  const s = {name, rows: [], frozen: 0,
    getLastRow() { return this.rows.length; },
    getRange(r, c, n, m) {
      const self = this;
      return {setValues(v) { v.forEach((row, i) => { self.rows[r - 1 + i] = row; }); return this; },
        getValues() { return self.rows.slice(r - 1, r - 1 + n); },
        setFontWeight() { return this; }, setBackground() { return this; }, setNumberFormat(f) { self.fmt = f; return this; }};
    }, setFrozenRows() {}};
  return s;
}
const ss = {getName: () => "Test Sheet", getSheetByName: n => sheetsStore[n] || null,
  insertSheet(n) { sheetsStore[n] = mkSheet(n); return sheetsStore[n]; }};
const ctx = {
  SpreadsheetApp: {getActiveSpreadsheet: () => ss},
  PropertiesService: {getScriptProperties: () => ({getProperty: () => "topsecret-123"})},
  LockService: {getScriptLock: () => ({waitLock() {}, releaseLock() {}})},
  ContentService: {MimeType: {JSON: "json"}, createTextOutput: t => ({text: t, setMimeType() { return this; }})},
};
const fn = new Function(...Object.keys(ctx), code + "; return {doPost, doGet};");
const app = fn(...Object.values(ctx));
const call = (o) => JSON.parse(app.doPost({postData: {contents: JSON.stringify(o), length: 100}}).text);
const lead = (n, ph, sec) => ({section: sec || "verified", "Business Name": n, "Business Category": "VERIFIED WHOLESALER",
  "Verification Status": "x", "Verification Evidence": "y", "Phone Number": ph, "Address": "a", "Website": "", "Google Maps Link": "",
  "City": "Delhi", "PIN Code": "110006", "Lead Source": "t", "Date Found": "2026-12-02"});

assert.deepStrictEqual(call({action: "ping", secret: "wrong"}), {ok: false, error: "unauthorized"});
assert.deepStrictEqual(call({action: "ping"}), {ok: false, error: "unauthorized"});
assert.strictEqual(call({action: "append", secret: "topsecret-123", leads: [lead("A")]}).ok, true);
assert.strictEqual(call({action: "ping", secret: "topsecret-123"}).ok, true);
let r = call({action: "append", secret: "topsecret-123", leads: [lead("Sharma Traders", "+91 98765 43210"), lead("Gupta Stores", "", "kirana"), lead("Odd One", "", "review")]});
assert.deepStrictEqual([r.added, r.duplicates], [3, 0]);
// same business again (different spelling of name + same phone) -> duplicate
r = call({action: "append", secret: "topsecret-123", leads: [lead("SHARMA  traders", "09876543210"), lead("Brand New", "9811111111")]});
assert.deepStrictEqual([r.added, r.duplicates], [1, 1]);
// duplicate inside one request
r = call({action: "append", secret: "topsecret-123", leads: [lead("Twin", "9822222222"), lead("Twin", "9822222222")]});
assert.deepStrictEqual([r.added, r.duplicates], [1, 1]);
assert.ok(sheetsStore["Verified Leads"] && sheetsStore["Kirana & Retail"] && sheetsStore["Needs Review"]);
assert.strictEqual(sheetsStore["Verified Leads"].rows[0][0], "Business Name");
assert.strictEqual(sheetsStore["Needs Review"].rows.length, 2);       // header + 1
assert.strictEqual(sheetsStore["Verified Leads"].fmt, "@");
assert.strictEqual(call({action: "append", secret: "topsecret-123", leads: new Array(101).fill(lead("x"))}).ok, false);
assert.strictEqual(JSON.parse(app.doGet().text).ok, false);
console.log("Apps Script tests passed");
