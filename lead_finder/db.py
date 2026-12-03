"""Local SQLite database: PIN directory, lead history, search progress, daily counts, Facebook groups."""
import sqlite3
import threading
from datetime import date

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS pins(
    pincode TEXT NOT NULL, office TEXT NOT NULL DEFAULT '', district TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '', lat REAL, lon REAL,
    PRIMARY KEY(pincode, office));
CREATE INDEX IF NOT EXISTS ix_pins_district ON pins(district COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS ix_pins_office ON pins(office COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS ix_pins_state ON pins(state COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS leads(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, category TEXT, section TEXT, status TEXT, evidence TEXT,
    phone TEXT, address TEXT, website TEXT, maps_link TEXT, city TEXT, pincode TEXT,
    source TEXT, found_date TEXT, sheet_sent INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_leads_pending ON leads(sheet_sent, section);
CREATE TABLE IF NOT EXISTS lead_keys(key TEXT PRIMARY KEY, lead_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS progress(
    scope_key TEXT PRIMARY KEY, pin_index INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
    updated TEXT);
CREATE TABLE IF NOT EXISTS daily(
    day TEXT PRIMARY KEY, qualified INTEGER NOT NULL DEFAULT 0, review INTEGER NOT NULL DEFAULT 0,
    scanned INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS fb_groups(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL DEFAULT '', url TEXT NOT NULL UNIQUE,
    enabled INTEGER NOT NULL DEFAULT 1, position INTEGER NOT NULL DEFAULT 0, last_processed TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
"""


def today() -> str:
    return date.today().isoformat()


class Database:
    def __init__(self, path=None):
        self.path = str(path or paths.db_path())
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        with self.lock:
            self.conn.close()

    def execute(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- key/value ----
    def kv_get(self, key, default=None):
        r = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return r["value"] if r else default

    def kv_set(self, key, value):
        self.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(value)))

    # ---- daily counters ----
    def daily_get(self, day=None):
        day = day or today()
        r = self.one("SELECT qualified, review, scanned FROM daily WHERE day=?", (day,))
        return dict(r) if r else {"qualified": 0, "review": 0, "scanned": 0}

    def daily_add(self, qualified=0, review=0, scanned=0, day=None):
        day = day or today()
        self.execute(
            "INSERT INTO daily(day,qualified,review,scanned) VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
            "qualified=qualified+excluded.qualified, review=review+excluded.review, scanned=scanned+excluded.scanned",
            (day, qualified, review, scanned))

    # ---- progress ----
    def progress_get(self, scope_key):
        r = self.one("SELECT pin_index, total, updated FROM progress WHERE scope_key=?", (scope_key,))
        return dict(r) if r else {"pin_index": 0, "total": 0, "updated": None}

    def progress_set(self, scope_key, pin_index, total):
        self.execute(
            "INSERT INTO progress(scope_key,pin_index,total,updated) VALUES(?,?,?,?) ON CONFLICT(scope_key) "
            "DO UPDATE SET pin_index=excluded.pin_index,total=excluded.total,updated=excluded.updated",
            (scope_key, pin_index, total, today()))

    # ---- leads ----
    def key_exists(self, keys):
        keys = [k for k in keys if k]
        if not keys:
            return False
        q = ",".join("?" * len(keys))
        return self.one(f"SELECT 1 FROM lead_keys WHERE key IN ({q}) LIMIT 1", tuple(keys)) is not None

    def add_lead(self, lead: dict, keys):
        """Insert a lead plus its duplicate-detection keys. Returns the new id."""
        cols = ["name", "category", "section", "status", "evidence", "phone", "address", "website",
                "maps_link", "city", "pincode", "source", "found_date"]
        with self.lock:
            cur = self.conn.execute(
                f"INSERT INTO leads({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                [lead.get(c, "") for c in cols])
            lead_id = cur.lastrowid
            for k in {k for k in keys if k}:
                self.conn.execute("INSERT OR IGNORE INTO lead_keys(key,lead_id) VALUES(?,?)", (k, lead_id))
            self.conn.commit()
        return lead_id

    def pending_leads(self, limit=200):
        return [dict(r) for r in self.query(
            "SELECT * FROM leads WHERE sheet_sent=0 AND section IN ('verified','kirana','review') "
            "ORDER BY id LIMIT ?", (limit,))]

    def mark_sent(self, ids):
        if not ids:
            return
        with self.lock:
            self.conn.executemany("UPDATE leads SET sheet_sent=1 WHERE id=?", [(i,) for i in ids])
            self.conn.commit()

    def lead_counts(self):
        out = {"verified": 0, "kirana": 0, "review": 0, "rejected": 0, "pending": 0}
        for r in self.query("SELECT section, COUNT(*) c FROM leads GROUP BY section"):
            out[r["section"]] = r["c"]
        out["pending"] = self.one(
            "SELECT COUNT(*) c FROM leads WHERE sheet_sent=0 AND section IN ('verified','kirana','review')")["c"]
        return out

    def recent_leads(self, limit=200, sections=("verified", "kirana", "review")):
        q = ",".join("?" * len(sections))
        return [dict(r) for r in self.query(
            f"SELECT * FROM leads WHERE section IN ({q}) ORDER BY id DESC LIMIT ?", (*sections, limit))]
