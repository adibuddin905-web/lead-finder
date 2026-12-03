"""Facebook group LIST management and daily rotation.

This only manages a list the user provides (typed, pasted or imported from CSV). It never logs in to Facebook,
never scrapes, and never collects member data. "Processing" a group means opening its page in the user's own
browser so the user can look at it themselves.
"""
import csv
import re
from urllib.parse import urlparse

from .db import Database, today

_GROUP_RE = re.compile(r"^/groups/([^/?#]+)")


def normalise_group_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        raise ValueError("Please enter a group link.")
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    p = urlparse(u)
    host = (p.hostname or "").lower()
    if not (host == "facebook.com" or host.endswith(".facebook.com") or host == "fb.com"):
        raise ValueError("That is not a Facebook link.")
    m = _GROUP_RE.match(p.path)
    if not m:
        raise ValueError("That is not a Facebook GROUP link (it should look like facebook.com/groups/...).")
    return f"https://www.facebook.com/groups/{m.group(1)}/"


class GroupManager:
    def __init__(self, db: Database, settings):
        self.db, self.settings = db, settings

    # ---- list management ----
    def add(self, url, name="", enabled=True) -> int:
        clean = normalise_group_url(url)
        if self.db.one("SELECT 1 FROM fb_groups WHERE url=?", (clean,)):
            raise ValueError("This group is already in the list.")
        pos = (self.db.one("SELECT COALESCE(MAX(position),0)+1 p FROM fb_groups")["p"])
        cur = self.db.execute("INSERT INTO fb_groups(name,url,enabled,position) VALUES(?,?,?,?)",
                              (name.strip() or clean.rstrip("/").rsplit("/", 1)[-1], clean, 1 if enabled else 0, pos))
        return cur.lastrowid

    def add_many(self, text: str) -> dict:
        added = skipped = 0
        for line in re.split(r"[\r\n,; ]+", text or ""):
            if not line.strip():
                continue
            try:
                self.add(line)
                added += 1
            except ValueError:
                skipped += 1
        return {"added": added, "skipped": skipped}

    def list(self):
        return [dict(r) for r in self.db.query("SELECT * FROM fb_groups ORDER BY position, id")]

    def set_enabled(self, group_id, enabled):
        self.db.execute("UPDATE fb_groups SET enabled=? WHERE id=?", (1 if enabled else 0, group_id))

    def rename(self, group_id, name):
        self.db.execute("UPDATE fb_groups SET name=? WHERE id=?", (name.strip(), group_id))

    def delete(self, group_id):
        self.db.execute("DELETE FROM fb_groups WHERE id=?", (group_id,))

    def import_csv(self, path) -> dict:
        added = skipped = 0
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        if not rows:
            return {"added": 0, "skipped": 0}
        header = [h.strip().lower() for h in rows[0]]
        has_header = any(h in ("url", "link", "group url", "group link", "name", "group name") for h in header)
        body = rows[1:] if has_header else rows

        def col(names):
            for n in names:
                if n in header:
                    return header.index(n)
            return None
        ui = col(["url", "link", "group url", "group link"]) if has_header else None
        ni = col(["name", "group name"]) if has_header else None
        ei = col(["enabled", "active"]) if has_header else None
        for r in body:
            if not r:
                continue
            url = r[ui] if ui is not None and ui < len(r) else next((c for c in r if "facebook.com" in c or "fb.com" in c), "")
            name = r[ni] if ni is not None and ni < len(r) else ""
            en = True
            if ei is not None and ei < len(r):
                en = r[ei].strip().lower() not in ("0", "no", "false", "off", "n")
            try:
                self.add(url, name, en)
                added += 1
            except ValueError:
                skipped += 1
        return {"added": added, "skipped": skipped}

    def export_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["name", "url", "enabled"])
            for g in self.list():
                w.writerow([g["name"], g["url"], "yes" if g["enabled"] else "no"])

    # ---- daily rotation ----
    def _batch_size(self):
        return max(10, min(int(self.settings["group_batch"]), 20))

    def todays_batch(self):
        """The groups for today. Stays the same for the whole day until marked processed."""
        enabled = [g for g in self.list() if g["enabled"]]
        if not enabled:
            return []
        cached = self.db.kv_get("fb_batch_" + today())
        if cached:
            ids = [int(x) for x in cached.split(",") if x]
            by_id = {g["id"]: g for g in enabled}
            batch = [by_id[i] for i in ids if i in by_id]
            if batch:
                return batch
        last_pos = int(self.db.kv_get("fb_last_position", "0"))
        after = [g for g in enabled if g["position"] > last_pos]
        ordered = after + [g for g in enabled if g["position"] <= last_pos]   # wraps to the beginning
        batch = ordered[: min(self._batch_size(), len(ordered))]
        self.db.kv_set("fb_batch_" + today(), ",".join(str(g["id"]) for g in batch))
        return batch

    def mark_processed(self, group_ids, advance=True):
        """Record that groups were visited. Only the daily batch moves the rotation forward."""
        groups = {g["id"]: g for g in self.list()}
        if group_ids and group_ids[-1] in groups:
            self.db.kv_set("fb_last_group_id", group_ids[-1])
        last = 0
        for gid in group_ids:
            if gid in groups:
                self.db.execute("UPDATE fb_groups SET last_processed=? WHERE id=?", (today(), gid))
                last = max(last, groups[gid]["position"]) if advance else last
        if advance and group_ids:
            enabled = [g for g in groups.values() if g["enabled"]]
            max_pos = max((g["position"] for g in enabled), default=0)
            # batch wrapped around the end? then the pointer is the position of the last batch member
            batch_last = groups[group_ids[-1]]["position"] if group_ids[-1] in groups else last
            self.db.kv_set("fb_last_position", 0 if batch_last >= max_pos else batch_last)

    def last_processed_group(self):
        gid = self.db.kv_get("fb_last_group_id")
        r = self.db.one("SELECT * FROM fb_groups WHERE id=?", (int(gid),)) if gid else None
        return dict(r) if r else None
