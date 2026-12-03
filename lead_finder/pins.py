"""India PIN code directory: import from CSV, optional online lookup, and search-scope resolution."""
import csv
import re

PIN_RE = re.compile(r"^\d{6}$")

_HEADER_ALIASES = {
    "pincode": ("pincode", "pin", "pin code", "pin_code", "postalcode", "postal code", "zip"),
    "office": ("officename", "office name", "office", "post office", "postoffice", "name", "area", "locality"),
    "district": ("districtname", "district name", "district", "districts"),
    "state": ("statename", "state name", "state", "circlename"),
    "lat": ("latitude", "lat"),
    "lon": ("longitude", "lon", "lng", "long"),
}


def _map_headers(fieldnames):
    norm = {(f or "").strip().lower(): f for f in fieldnames or []}
    mapping = {}
    for key, aliases in _HEADER_ALIASES.items():
        for a in aliases:
            if a in norm:
                mapping[key] = norm[a]
                break
    return mapping


def _float(v):
    try:
        f = float(str(v).strip())
        return f if f == f and abs(f) > 0.0001 else None
    except (TypeError, ValueError):
        return None


def import_csv(db, path) -> dict:
    """Import a PIN directory CSV (e.g. the India Post file from data.gov.in). Returns counts."""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        m = _map_headers(reader.fieldnames)
        if "pincode" not in m:
            raise ValueError("This file has no PIN code column. Expected a column named 'pincode' (or 'PIN').")
        rows, bad = [], 0
        for r in reader:
            pin = re.sub(r"\D", "", str(r.get(m["pincode"], "")))
            if not PIN_RE.match(pin):
                bad += 1
                continue
            rows.append((pin,
                         (r.get(m.get("office", ""), "") or "").strip().title(),
                         (r.get(m.get("district", ""), "") or "").strip().title(),
                         (r.get(m.get("state", ""), "") or "").strip().title(),
                         _float(r.get(m.get("lat", ""))), _float(r.get(m.get("lon", "")))))
    with db.lock:
        before = db.one("SELECT COUNT(*) c FROM pins")["c"]
        db.conn.executemany(
            "INSERT INTO pins(pincode,office,district,state,lat,lon) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(pincode,office) DO UPDATE SET district=excluded.district, state=excluded.state, "
            "lat=COALESCE(excluded.lat,lat), lon=COALESCE(excluded.lon,lon)", rows)
        db.conn.commit()
    after = db.one("SELECT COUNT(*) c FROM pins")["c"]
    return {"read": len(rows), "added": after - before, "skipped": bad, "total": after}


def lookup_online(db, http, query: str) -> int:
    """Add PIN codes for a place name or a PIN using the free public India Post API (postalpincode.in)."""
    q = query.strip()
    if not q:
        return 0
    path = "pincode" if PIN_RE.match(q) else "postoffice"
    from urllib.parse import quote
    data = http.get_json(f"https://api.postalpincode.in/{path}/{quote(q)}")
    added = 0
    for block in data if isinstance(data, list) else []:
        if block.get("Status") != "Success":
            continue
        for po in block.get("PostOffice") or []:
            pin = str(po.get("Pincode", "")).strip()
            if not PIN_RE.match(pin):
                continue
            cur = db.execute(
                "INSERT OR IGNORE INTO pins(pincode,office,district,state) VALUES(?,?,?,?)",
                (pin, str(po.get("Name", "")).title(), str(po.get("District", "")).title(),
                 str(po.get("State", "")).title()))
            added += cur.rowcount
    return added


def count(db) -> dict:
    r = db.one("SELECT COUNT(*) n, COUNT(DISTINCT pincode) p, COUNT(DISTINCT district) d FROM pins")
    return {"offices": r["n"], "pins": r["p"], "districts": r["d"]}


def resolve_scope(db, scope_type: str, value: str):
    """Return the ordered list of 6-digit PIN codes to search for a city / district / state / PIN."""
    v = value.strip()
    if not v:
        return []
    if scope_type == "pin":
        pin = re.sub(r"\D", "", v)
        return [pin] if PIN_RE.match(pin) else []
    col = {"city": None, "district": "district", "state": "state"}[scope_type]
    if col:
        rows = db.query(f"SELECT DISTINCT pincode FROM pins WHERE {col}=? COLLATE NOCASE ORDER BY pincode", (v,))
    else:  # city: match a post office/locality name OR a district of that name
        rows = db.query(
            "SELECT DISTINCT pincode FROM pins WHERE office=? COLLATE NOCASE OR district=? COLLATE NOCASE "
            "OR office LIKE ? COLLATE NOCASE ORDER BY pincode", (v, v, v + " %"))
    return [r["pincode"] for r in rows]


def location_of(db, pincode):
    r = db.one("SELECT lat, lon FROM pins WHERE pincode=? AND lat IS NOT NULL LIMIT 1", (pincode,))
    return (r["lat"], r["lon"]) if r else None


def label_of(db, pincode) -> str:
    r = db.one("SELECT office, district, state FROM pins WHERE pincode=? LIMIT 1", (pincode,))
    if not r:
        return ""
    return r["district"] or r["office"] or r["state"]
