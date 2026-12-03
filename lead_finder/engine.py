"""The lead search workflow: PIN by PIN, verify, de-duplicate, respect the daily limit, save, resume."""
import re
import threading
from dataclasses import dataclass

from . import classify, logger, pins
from .db import Database, today
from .providers import ProviderError
from .sheets import SheetsError
from .website import domain_of

log = logger.get


def _digits(s):
    d = re.sub(r"\D", "", s or "")
    return d[-10:] if len(d) >= 10 else ""


def _name_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def dedupe_keys(c):
    keys = [f"src:{c.source}:{c.source_id}" if c.source_id else "", f"name:{_name_key(c.name)}:{c.pincode}"]
    if c.maps_link and "query=" not in c.maps_link:
        keys.append(f"map:{c.maps_link}")
    ph = _digits(c.phone)
    if ph:
        keys.append(f"ph:{ph}")
    dom = domain_of(c.website)
    if dom:
        keys.append(f"web:{dom}:{_name_key(c.name)[:6]}")
    if c.lat and c.lon:
        keys.append(f"geo:{_name_key(c.name)}:{round(c.lat, 4)}:{round(c.lon, 4)}")
    return keys


@dataclass
class RunSummary:
    status: str = "idle"       # finished / limit / stopped / error / nothing
    message: str = ""
    pins_done: int = 0
    pins_total: int = 0
    qualified: int = 0
    review: int = 0
    duplicates: int = 0
    rejected: int = 0


class LeadEngine:
    def __init__(self, db: Database, settings, provider, sheets=None, site_reader=None, emit=None):
        self.db, self.settings, self.provider = db, settings, provider
        self.sheets, self.site_reader = sheets, site_reader
        self.emit = emit or (lambda kind, **kw: None)
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    @staticmethod
    def scope_key(scope_type, value):
        return f"{scope_type}:{value.strip().lower()}"

    # ---- sending to Google Sheets (auto-save, retried automatically) ----
    def flush_to_sheets(self) -> str:
        if not self.sheets:
            return "not configured"
        sent = 0
        try:
            while True:
                batch = self.db.pending_leads(25)
                if not batch:
                    break
                self.sheets.append(batch)
                self.db.mark_sent([b["id"] for b in batch])
                sent += len(batch)
        except SheetsError as e:
            log().warning("Google Sheets save failed: %s", e)
            self.emit("sheets_error", message=str(e))
            return f"error: {e}"
        if sent:
            log().info("Sent %d lead(s) to Google Sheets", sent)
        return f"sent {sent}"

    def _site_text(self, c):
        if not (self.settings.get("check_websites") and c.website and self.site_reader):
            return ""
        if not (c.hints & {"wholesale", "distributor", "kirana", "spice_shop", "supermarket", "manufacturer"}) \
                and not classify._WH_STRICT.search(c.name):
            return ""
        return self.site_reader.text(c.website)

    def run(self, scope_type, value, restart=False) -> RunSummary:
        self.stop_event.clear()
        s = RunSummary()
        limit = int(self.settings["daily_limit"])
        review_limit = int(self.settings["review_limit"])
        targets = self.settings["target_categories"]
        excluded = self.settings.excluded_names()

        pin_list = pins.resolve_scope(self.db, scope_type, value)
        if not pin_list:
            s.status, s.message = "nothing", ("No PIN codes found for that search. Load the PIN code directory first "
                                              "(Find Leads > Load PIN directory), or type a 6-digit PIN code.")
            return s
        key = self.scope_key(scope_type, value)
        prog = self.db.progress_get(key)
        start = 0 if restart else prog["pin_index"]
        if start >= len(pin_list):
            s.status, s.pins_done, s.pins_total = "finished", len(pin_list), len(pin_list)
            s.message = "This search is already finished. Tick 'Start again from the beginning' to repeat it."
            return s
        s.pins_total = len(pin_list)
        day = self.db.daily_get()
        if day["qualified"] >= limit:
            s.status, s.pins_done = "limit", start
            s.message = f"Today's limit of {limit} leads is already reached. Your position is saved."
            return s
        log().info("Search started: %s, %d PIN code(s), resuming at %d", scope_type, len(pin_list), start + 1)
        self.emit("start", total=len(pin_list), index=start)

        i = start
        consecutive_errors = 0
        while i < len(pin_list):
            if self.stop_event.is_set():
                s.status, s.message = "stopped", "Stopped. Your position is saved."
                break
            if self.db.daily_get()["qualified"] >= limit:
                self.db.progress_set(key, i, len(pin_list))
                s.status, s.pins_done = "limit", i
                s.message = f"Daily limit of {limit} leads reached. Tomorrow the search continues from PIN {pin_list[i]}."
                break
            pin = pin_list[i]
            self.emit("pin", index=i, total=len(pin_list), pin=pin, qualified_today=self.db.daily_get()["qualified"])
            try:
                cands = self.provider.search(pin, pins.label_of(self.db, pin))
                consecutive_errors = 0
            except ProviderError as e:
                consecutive_errors += 1
                log().warning("PIN %s failed: %s", pin, e)
                self.emit("error", message=str(e))
                if consecutive_errors >= 2:
                    s.status, s.message = "error", f"Stopped because the data source keeps failing: {e}"
                    break
                continue  # retry same PIN once
            limit_hit = False
            for c in cands:
                if self.stop_event.is_set():
                    break
                self.db.daily_add(scanned=1)
                keys = dedupe_keys(c)
                if self.db.key_exists(keys):
                    s.duplicates += 1
                    continue
                res = classify.classify(c, targets, excluded, self._site_text(c))
                if res.qualified and self.db.daily_get()["qualified"] >= limit:
                    limit_hit = True
                    break
                if res.section == "review" and self.db.daily_get()["review"] >= review_limit:
                    continue
                lead = {"name": c.name, "category": res.category, "section": res.section,
                        "status": "qualified" if res.qualified else res.section, "evidence": res.evidence,
                        "phone": c.phone, "address": c.address, "website": c.website, "maps_link": c.maps_link,
                        "city": c.city or pins.label_of(self.db, pin), "pincode": c.pincode or pin,
                        "source": c.source, "found_date": today()}
                self.db.add_lead(lead, keys)
                if res.qualified:
                    s.qualified += 1
                    self.db.daily_add(qualified=1)
                elif res.section == "review":
                    s.review += 1
                    self.db.daily_add(review=1)
                else:
                    s.rejected += 1
                self.emit("lead", qualified=res.qualified, section=res.section)
            self.flush_to_sheets()
            if limit_hit:
                # keep the same PIN: its remaining businesses are picked up tomorrow (duplicates are skipped)
                self.db.progress_set(key, i, len(pin_list))
                s.status, s.pins_done = "limit", i
                s.message = f"Daily limit of {limit} leads reached. Tomorrow the search continues from PIN {pin}."
                break
            if self.stop_event.is_set():
                self.db.progress_set(key, i, len(pin_list))
                s.status, s.pins_done, s.message = "stopped", i, "Stopped. Your position is saved."
                break
            i += 1
            self.db.progress_set(key, i, len(pin_list))
            s.pins_done = i
        else:
            s.status = "finished"
            s.message = "All PIN codes in this search are done."
        if s.status == "idle":
            s.status = "finished"
        if s.status in ("error", "stopped") and not s.pins_done:
            s.pins_done = i
        log().info("Search ended (%s): +%d qualified, +%d review, %d duplicates skipped",
                   s.status, s.qualified, s.review, s.duplicates)
        self.emit("end", summary=s)
        return s
