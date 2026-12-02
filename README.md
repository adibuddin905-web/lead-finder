# Lead Finder

A Windows program that finds **genuine** spice / grocery / FMCG wholesalers, distributors and kirana stores, checks each
one, and saves the good ones to your Google Sheet. Double-click `LeadFinder.exe` — no Python, no commands.

Repository: https://github.com/adibuddin905-web/lead-finder

---------------------------------------------------------------------------------------------------

## What it does

| Page | What you get |
|---|---|
| **Dashboard** | Today's count, totals, Google Sheets status, PIN directory status, version |
| **Find Leads** | Search by city, district, state or PIN code. Works PIN by PIN, remembers where it stopped, daily limit (default 50), Start / Stop, live progress |
| **Facebook Groups** | Your own list of groups (typed, pasted or CSV). Turn groups on/off, daily batch (default 15, allowed 10–20), remembers the last group, starts again at the beginning, "open selected once" |
| **Google Sheets** | Web App URL + secret, **Test Google Sheet** button, connection status, automatic saving, retry if Google is unreachable |
| **Settings** | Limits, data source, names to exclude, business types to save, **Update App** button |
| **Update App** | Checks the newest release, shows what's new, asks you, downloads, verifies, backs up, replaces, restarts, rolls back on failure |
| **Activity Logs** | What the app did. Phone numbers and e-mails are hidden automatically |

### How a business is verified (never "just because of a keyword")
Every business gets exactly one label: `VERIFIED WHOLESALER`, `VERIFIED DISTRIBUTOR`, `KIRANA / RETAIL STORE`,
`GROCERY WHOLESALER`, `FMCG DISTRIBUTOR`, `MANUFACTURER / BRAND`, or `UNCERTAIN - NEEDS REVIEW`.

* **Verified** needs a real category from the data source **plus** supporting wording (in the name or on the business's *own* website)
  **plus** a public address or contact. A name like "Spice Wholesaler" alone is never enough.
* **Brands and manufacturers** (including your own TongueBite / Big Master, which are excluded by name) are rejected and are never put in the
  distributor list — unless there is independent distribution evidence, and even then they only go to the review list.
* **Unclear** results go to a separate **Needs Review** tab, never into the verified list.
* **Duplicates** are caught across listings (same source ID, same name + PIN, same phone, same website, same map spot).
* **Quality before quantity:** if only 12 genuine businesses exist, 12 are saved. Nothing is padded to reach 50.
* A missing website is *not* treated as fake. Nothing is invented — blank means "not publicly listed".

Google Sheet columns: Business Name, Business Category, Verification Status, Verification Evidence, Phone Number (only if public),
Address, Website, Google Maps Link, City, PIN Code, Lead Source, Date Found. Three tabs keep things separate:
**Verified Leads**, **Kirana & Retail**, **Needs Review**.

### Where the business data comes from (all permitted sources)
* **OpenStreetMap** (default, free, no key): Nominatim + Overpass, rate-limited to polite speeds.
* **Google Places API** (optional): Google's official API with *your own* API key. Switch in Settings.
* The business's **own public website** home page (respects `robots.txt`) to confirm what it does.
* PIN codes: the India Post directory CSV from data.gov.in (load once), plus an optional online lookup (postalpincode.in).

**Not used on purpose:** scraping Google Maps pages, IndiaMART, JustDial, or Facebook. These sites forbid automated collection.
The Facebook page only manages *your list* of groups and opens them in *your* browser. It never logs in, scrapes posts/comments, or collects member data.

---------------------------------------------------------------------------------------------------

## For you: the whole workflow (from zero)

You never run Python, CMD, PowerShell or BAT files. GitHub builds the program for you.

### A. One-time: put the project on GitHub
1. Open **https://github.com/adibuddin905-web/lead-finder** and sign in.
2. Click **Add file → Upload files**.
3. Unzip `lead-finder-source.zip` on your PC first (right-click → *Extract All*). Open the extracted `lead-finder` folder.
4. Select **everything inside** that folder (Ctrl + A) and drag it into the GitHub page. The folders `.github`, `lead_finder`, `apps_script`, `tests`, `tools`, `assets` must go too.
   (If your PC hides the `.github` folder, turn on *View → Show → Hidden items* in File Explorer.)
5. Scroll down and click the green **Commit changes** button.
6. Click the **Actions** tab. A yellow circle means "building". Wait about 5–10 minutes until it turns into a **green tick**.

### B. Download and open the app
1. Open the repository page → on the right side click **Releases** → click the top release (e.g. *Lead Finder 1.0.5*).
2. Under **Assets**, click **LeadFinder.exe**. It saves into your **Downloads** folder.
3. Create a folder `C:\LeadFinder` and move `LeadFinder.exe` there.
4. Right-click `LeadFinder.exe` → **Send to → Desktop (create shortcut)**.
5. Double-click the shortcut. If Windows shows a blue *"Windows protected your PC"* box, click **More info → Run anyway**
   (this appears because the program is new and not paid-for-signed; it is safe).

### C. One-time: connect Google Sheets
Open **Google Sheets** inside the app and follow the 5 numbered steps shown there (copy the script, paste it into Apps Script, set the SECRET, deploy, paste the URL).
Then click **Test Google Sheet**. You should see *Connected*.

### D. Update later
1. Change the code on GitHub and click **Commit changes** (Actions builds the new version automatically; wait for the green tick).
2. Open Lead Finder → **Settings → Update App** → **Check for updates** → **Install update** → **Yes**.
3. The app closes, updates itself and re-opens. Your settings, leads and PIN list are kept. If anything goes wrong it puts the old version back automatically.

---------------------------------------------------------------------------------------------------

## How the automatic build works
`.github/workflows/build.yml` runs on a Windows machine at GitHub whenever code is committed to `main`:

1. Works out the version: `VERSION` file (`1.0`) + number of commits → `1.0.37`.
2. Runs all automatic tests (Python, and the Apps Script rules with Node).
3. Builds `LeadFinder.exe` with PyInstaller (`LeadFinder.spec`).
4. **Starts the real EXE** and builds its window (smoke test).
5. **Runs a real update and a real failed-update rollback** with the built EXE.
6. Writes `LeadFinder.exe.sha256`.
7. Only if every step passed: creates a **draft** release, uploads both files, downloads them again to verify, then makes it the **latest** release.

A broken build stops at step 2–5 and is **never published**, so *Update App* never sees it. Logs of every run are on the Actions tab (and kept as downloadable artifacts).
To change the big version (1.0 → 2.0), edit the one line in `VERSION`.

## How the updater works (and why it is not "replace app.py")
A running Windows program cannot overwrite itself, so a separate helper does the swap:

1. The app asks GitHub for the latest **stable** release, compares versions, shows the new version, **asks you**.
2. Downloads `LeadFinder.exe` + `LeadFinder.exe.sha256`, **verifies the SHA-256** (also against GitHub's own record when available). A damaged file is deleted.
3. Copies itself to `%APPDATA%\LeadFinder\updater\LeadFinderUpdater.exe` and starts it with `--apply-update`, then closes.
4. The helper waits for the app to close → **backs up** the old EXE (`%APPDATA%\LeadFinder\backups`, last 3 kept) → replaces it → runs the new EXE in `--selftest` mode.
5. Self-test passes → new version starts. **Anything fails → old file is restored and started** (rollback), and the app tells you why.

## Where your data lives (never touched by updates)
`%APPDATA%\LeadFinder\` — type that into the File Explorer address bar to open it.

* `leadfinder.db` — PIN directory, lead history, progress, daily counts, Facebook groups
* `settings.json` — non-secret settings
* `secrets.bin` — Web App URL, secret, API keys, **encrypted with Windows DPAPI** (only your Windows user can read it)
* `logs\app.log`, `backups\`, `updates\`

No secret is in the EXE or the repository. The Apps Script keeps its secret in *Script Properties* (not in code), refuses any call without it,
compares it in constant time, limits request size, writes cells as plain text (no formula injection), and never logs lead data.

## Project layout
```
main.py                      program entry (window, --selftest, --apply-update)
lead_finder/                 the program: gui, engine, classify, providers, sheets, groups, updater, db ...
apps_script/Code.gs          Google Apps Script receiver (also bundled inside the EXE for the "Copy" button)
LeadFinder.spec              EXE build recipe       .github/workflows/build.yml   automatic build + release
tests/  tools/               automatic tests and build checks
```

## Honest status of testing
See `TEST_REPORT.md` for what was actually run and what still needs real Windows testing.

## Troubleshooting
* **Actions shows a red cross:** open the failed run, open the red step, copy the last 30 lines and send them to Claude.
* **"Google answered with a web page":** in Apps Script choose *Deploy → Manage deployments → Edit → Who has access: Anyone*, deploy again, use the `/exec` URL.
* **"PIN directory is empty":** *Find Leads → Load PIN directory file*, or just search a 6-digit PIN.
* **Nothing found for a PIN:** OpenStreetMap has fewer shops than Google in some areas. Try a larger radius in Settings, or use the Google Places option.
