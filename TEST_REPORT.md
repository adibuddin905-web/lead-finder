# Test report — Lead Finder (honest status)

Run on 2 December 2026 in a Linux workspace with mock data. **No Windows machine, no real GitHub build and no real internet services were available**, so the items under "Still needs real-world confirmation" have NOT been tested.

## Actually run and passing here (59 Python tests + 1 Apps Script test file)

| Area | What was checked (with mock data) |
|---|---|
| Business verification | Own brand (TongueBite "Spice Wholesaler and Distributor") never saved; name-only wholesale words never verified; category alone not enough; category + wording + address = verified; distributor / FMCG / grocery wholesaler / kirana labels; manufacturer by category or website rejected; manufacturer with independent distribution wording → review only; irrelevant results dropped; missing website not penalised; closed business skipped; categories switched off in Settings |
| Lead search workflow | PIN-by-PIN search; **daily limit** stops at the limit; **resume** continues the same PIN next day; already-saved businesses skipped (**duplicate detection** across source ID, name+PIN, phone); fewer genuine results than the limit is fine (no padding); Stop keeps position; "start again" option; provider failure keeps position; no-PIN message |
| PIN directory | CSV import with flexible column names, bad rows skipped, re-import never duplicates; city / district / state / PIN scopes; online lookup (mocked) |
| Google Sheets | Secret sent in the body (not URL); failed save keeps leads pending and retries; URL/secret validation messages; "page instead of data" message; all 12 columns; Apps Script (run in Node with a fake Sheets): wrong/missing secret refused, 3 separate tabs, duplicates across requests and inside one request, 100-lead cap, plain-text cells |
| Facebook groups | URL validation; add / paste many / CSV import & export; enable/disable; default batch 15; settings range 10–20; same batch all day; wraps at the end of the list and restarts; last processed group remembered; "run selected once" does not move the rotation |
| Settings & secrets | Settings persist and are clamped; secrets round-trip (fallback encryption on Linux) |
| Logs | Phone numbers, e-mails and secrets are masked |
| Updater | Version comparison; latest *stable* release only; missing asset / pre-release / bad tag explained; **checksum verified**, corrupted download rejected and deleted; GitHub's own digest cross-check; **successful swap** with backup, restart and user data untouched; **rollback** when the self-test fails, when the new program reports the wrong version, when the swap fails midway; waits for the old app to close; aborts safely if it never closes; keeps 3 backups; real separate-process run of `--apply-update`; `--selftest` command |
| Window code | Every page builds, refreshes and handles search/update events **using a stand-in for the window toolkit** (catches typos and wrong names; cannot judge appearance) |
| Data sources | OpenStreetMap and Google Places responses parsed (mocked), API key header, rate-limit/retry behaviour, robots.txt respected for business websites |

## Still needs real-world confirmation (NOT tested yet)

1. **The EXE has not been built.** PyInstaller could not be installed here. GitHub Actions builds it on Windows; the workflow runs the checks below on the real EXE and refuses to publish if any fails:
   `ci_smoke.py` (EXE starts, builds its full window with real Tk, reports its version) and `ci_updater_test.py` (real update + real rollback with the built EXE). Until the first green run, treat the EXE as unbuilt.
2. **The real window's look and feel** (Tkinter) has not been seen on screen.
3. **Windows encryption (DPAPI)** for secrets is only exercised by the Windows test run on GitHub.
4. **Real Google Sheet:** the Apps Script logic is tested with a fake Sheets, but deployment on your Google account has not been tried.
5. **Live OpenStreetMap / Google Places / postalpincode.in / website queries** — only mocked. Result quality and coverage for real PIN codes is unknown until you try it.
6. **GitHub Release publishing and the in-app "Update App" against a real release** — the first release will exist only after the first successful Actions run; updating needs two releases (first install, then a newer one).
7. Windows SmartScreen may warn about the unsigned EXE (click *More info → Run anyway*).
