import json

from lead_finder import pins
from lead_finder.engine import LeadEngine, dedupe_keys
from lead_finder.models import Candidate
from lead_finder.providers import ProviderError
from lead_finder.sheets import SheetsClient, SheetsError, valid_url


def good(i, pin, kind="wholesale"):
    return Candidate(source="Fake", source_id=f"{pin}-{i}", name=f"Gupta Wholesale {pin}-{i}", hints={kind},
                     raw_categories=[f"shop={kind}"], address=f"{i} Main Rd", phone=f"98{pin}{i:02d}"[:10].ljust(10, "0"),
                     pincode=pin, city="Delhi")


def junk(i, pin):
    return Candidate(source="Fake", source_id=f"junk-{pin}-{i}", name=f"Clinic {i}", pincode=pin, address="x")


class FakeProvider:
    def __init__(self, data):
        self.data, self.calls = data, []

    def search(self, pin, label=""):
        self.calls.append(pin)
        v = self.data.get(pin, [])
        if isinstance(v, Exception):
            raise v
        return list(v)


def seed_pins(db, pinlist, city="Delhi"):
    for p in pinlist:
        db.execute("INSERT INTO pins(pincode,office,district,state) VALUES(?,?,?,?)", (p, f"Office {p}", city, "Delhi"))


def test_daily_limit_resume_and_duplicates(db, settings):
    seed_pins(db, ["110001", "110002", "110003"])
    settings["daily_limit"] = 5
    data = {"110001": [good(i, "110001") for i in range(3)] + [junk(1, "110001")],
            "110002": [good(i, "110002") for i in range(4)],
            "110003": [good(i, "110003") for i in range(2)]}
    prov = FakeProvider(data)
    eng = LeadEngine(db, settings, prov)
    s = eng.run("city", "Delhi")
    assert s.status == "limit" and s.qualified == 5
    assert db.daily_get()["qualified"] == 5
    assert prov.calls == ["110001", "110002"]
    assert db.progress_get("city:delhi")["pin_index"] == 1          # stays on PIN 110002 (not finished)
    # running again the same day does nothing
    assert eng.run("city", "Delhi").status == "limit" and prov.calls == ["110001", "110002"]
    # "tomorrow": new day counters, resumes at 110002, skips the already-saved ones
    db.execute("UPDATE daily SET day='2000-01-01'")
    s2 = LeadEngine(db, settings, prov).run("city", "Delhi")
    assert prov.calls[2:] == ["110002", "110003"]
    assert s2.duplicates == 2 and s2.qualified == 4 and s2.status == "finished"
    assert db.lead_counts()["verified"] == 9      # 3+4+2, never twice
    assert db.progress_get("city:delhi")["pin_index"] == 3


def test_quality_over_quantity_fewer_than_limit_is_fine(db, settings):
    seed_pins(db, ["110001"])
    prov = FakeProvider({"110001": [good(1, "110001"), junk(1, "110001"), junk(2, "110001")]})
    s = LeadEngine(db, settings, prov).run("pin", "110001")
    assert s.qualified == 1 and db.daily_get()["qualified"] == 1 and s.status == "finished"


def test_duplicate_detection_across_listings_of_same_business(db, settings):
    a = good(1, "110001")
    b = Candidate(source="Other", source_id="zzz", name=a.name, hints={"wholesale"}, address="other", phone=a.phone, pincode="110001")
    c = Candidate(source="Other", source_id="yyy", name="GUPTA  wholesale 110001-1", hints={"wholesale"}, address="o", pincode="110001")
    seed_pins(db, ["110001"])
    s = LeadEngine(db, settings, FakeProvider({"110001": [a, b, c]})).run("pin", "110001")
    assert s.qualified == 1 and s.duplicates == 2


def test_stop_keeps_position_and_restart_option(db, settings):
    seed_pins(db, ["110001", "110002", "110003"])
    prov = FakeProvider({p: [good(1, p)] for p in ["110001", "110002", "110003"]})
    eng = LeadEngine(db, settings, prov)
    eng.emit = lambda kind, **kw: eng.stop() if kind == "pin" and kw["index"] == 1 else None
    s = eng.run("city", "Delhi")
    assert s.status == "stopped"
    assert db.progress_get("city:delhi")["pin_index"] == 1
    s = LeadEngine(db, settings, prov).run("city", "Delhi")
    assert prov.calls.count("110001") == 1 and s.status == "finished"
    assert LeadEngine(db, settings, prov).run("city", "Delhi").message.startswith("This search is already finished")
    assert LeadEngine(db, settings, prov).run("city", "Delhi", restart=True).status == "finished"


def test_provider_failure_keeps_position(db, settings):
    seed_pins(db, ["110001", "110002"])
    prov = FakeProvider({"110001": [good(1, "110001")], "110002": ProviderError("network down")})
    s = LeadEngine(db, settings, prov).run("city", "Delhi")
    assert s.status == "error" and "network down" in s.message
    assert db.progress_get("city:delhi")["pin_index"] == 1


def test_no_pins_message(db, settings):
    s = LeadEngine(db, settings, FakeProvider({})).run("city", "Nowhere")
    assert s.status == "nothing" and "PIN" in s.message


def test_manufacturers_and_own_brand_never_listed_but_remembered(db, settings):
    seed_pins(db, ["110001"])
    own = Candidate(source="F", source_id="1", name="TongueBite Spice Wholesaler and Distributor", hints={"wholesale"}, address="x", pincode="110001")
    mfg = Candidate(source="F", source_id="2", name="ABC Foods", hints={"manufacturer"}, address="x", pincode="110001")
    s = LeadEngine(db, settings, FakeProvider({"110001": [own, mfg, good(1, "110001")]})).run("pin", "110001")
    assert s.qualified == 1 and s.rejected == 2
    assert db.lead_counts()["verified"] == 1 and db.lead_counts()["rejected"] == 2
    assert all(l["category"] != "MANUFACTURER / BRAND" for l in db.recent_leads())


# ---- Google Sheets saving (mock Apps Script endpoint) ----
class FakeHttp:
    def __init__(self, fn):
        self.fn, self.sent = fn, []

    def post_json(self, url, payload, headers=None):
        self.sent.append(payload)
        return self.fn(payload)


URL = "https://script.google.com/macros/s/AKfycbxyz/exec"


def test_sheets_auto_save_retry_and_secret_not_in_url(db, settings):
    seed_pins(db, ["110001"])
    state = {"fail": True}

    def endpoint(p):
        if state["fail"]:
            return {"ok": False, "error": "unauthorized"}
        return {"ok": True, "added": len(p["leads"]), "duplicates": 0}
    http = FakeHttp(endpoint)
    client = SheetsClient(http, URL, "s3cret")
    prov = FakeProvider({"110001": [good(1, "110001"), good(2, "110001")]})
    errors = []
    eng = LeadEngine(db, settings, prov, client, emit=lambda k, **kw: errors.append(kw) if k == "sheets_error" else None)
    eng.run("pin", "110001")
    assert errors and "secret" in errors[0]["message"].lower()
    assert db.lead_counts()["pending"] == 2                       # kept, not lost
    state["fail"] = False
    assert eng.flush_to_sheets() == "sent 2" and db.lead_counts()["pending"] == 0
    sent = http.sent[-1]
    assert sent["secret"] == "s3cret" and sent["action"] == "append"
    assert set(sent["leads"][0]) >= {"Business Name", "Business Category", "Verification Status", "Verification Evidence",
                                     "Phone Number", "Address", "Website", "Google Maps Link", "City", "PIN Code",
                                     "Lead Source", "Date Found", "section"}


def test_sheets_client_validation_and_messages():
    assert valid_url(URL) and not valid_url("http://script.google.com/macros/s/x/exec")
    assert not valid_url("https://evil.example/macros/s/x/exec")
    http = FakeHttp(lambda p: {"ok": True, "sheet": "S"})
    import pytest
    with pytest.raises(SheetsError, match="URL"):
        SheetsClient(http, "nonsense", "x").ping()
    with pytest.raises(SheetsError, match="Secret"):
        SheetsClient(http, URL, "").ping()
    assert SheetsClient(http, URL, "x").ping()["ok"]
    from lead_finder.http import HttpError

    class Bad:
        def post_json(self, *a, **k):
            raise HttpError("script.google.com returned something that is not data (not JSON).")
    with pytest.raises(SheetsError, match="Anyone"):
        SheetsClient(Bad(), URL, "x").ping()
