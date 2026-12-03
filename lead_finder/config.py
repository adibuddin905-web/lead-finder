"""Non-secret user settings, saved as settings.json in the user's data folder."""
import json
import os

from . import paths

TARGET_CATEGORIES = [
    "VERIFIED WHOLESALER", "VERIFIED DISTRIBUTOR", "KIRANA / RETAIL STORE",
    "GROCERY WHOLESALER", "FMCG DISTRIBUTOR",
]

DEFAULTS = {
    "daily_limit": 50,
    "review_limit": 100,
    "provider": "osm",                 # "osm" (free, no key) or "google" (needs API key)
    "search_radius_m": 4000,
    "check_websites": True,
    "target_categories": list(TARGET_CATEGORIES),
    "excluded_names": "tonguebite, tongue bite, big master",
    "group_batch": 15,                 # allowed 10-20
    "last_search": {"type": "city", "value": ""},
    "contact_hint": "",
}


class Settings:
    def __init__(self, path=None):
        self.path = path or paths.config_path()
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                self.data.update(saved)
        except (FileNotFoundError, ValueError):
            pass
        self._clamp()

    def _clamp(self):
        d = self.data
        d["daily_limit"] = max(1, min(int(d.get("daily_limit", 50) or 50), 1000))
        d["group_batch"] = max(10, min(int(d.get("group_batch", 15) or 15), 20))
        d["review_limit"] = max(0, min(int(d.get("review_limit", 100) or 0), 1000))
        d["search_radius_m"] = max(500, min(int(d.get("search_radius_m", 4000) or 4000), 15000))
        if d.get("provider") not in ("osm", "google"):
            d["provider"] = "osm"
        d["target_categories"] = [c for c in d.get("target_categories", []) if c in TARGET_CATEGORIES]

    def save(self):
        self._clamp()
        tmp = str(self.path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, self.path)

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v

    def get(self, k, default=None):
        return self.data.get(k, default)

    def excluded_names(self):
        return [n.strip().lower() for n in str(self.data.get("excluded_names", "")).split(",") if n.strip()]
