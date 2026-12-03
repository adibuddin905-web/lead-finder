"""Google Sheets connection through the user's own Google Apps Script web app.

The secret is sent in the request body (never in the address) and the script rejects calls without it.
"""
from urllib.parse import urlparse

from .http import HttpClient, HttpError

COLUMNS = ["Business Name", "Business Category", "Verification Status", "Verification Evidence",
           "Phone Number", "Address", "Website", "Google Maps Link", "City", "PIN Code", "Lead Source", "Date Found"]

SECTION_TITLES = {"verified": "Verified Leads", "kirana": "Kirana & Retail", "review": "Needs Review"}


class SheetsError(Exception):
    pass


def lead_to_payload(lead: dict) -> dict:
    status = "Needs review" if lead["section"] == "review" else "Verified with evidence"
    return {
        "section": lead["section"],
        "Business Name": lead["name"], "Business Category": lead["category"], "Verification Status": status,
        "Verification Evidence": lead["evidence"], "Phone Number": lead["phone"], "Address": lead["address"],
        "Website": lead["website"], "Google Maps Link": lead["maps_link"], "City": lead["city"],
        "PIN Code": lead["pincode"], "Lead Source": lead["source"], "Date Found": lead["found_date"],
    }


def valid_url(url: str) -> bool:
    p = urlparse((url or "").strip())
    return p.scheme == "https" and p.hostname == "script.google.com" and "/macros/s/" in p.path


class SheetsClient:
    def __init__(self, http: HttpClient, url: str, secret: str):
        self.http, self.url, self.secret = http, (url or "").strip(), secret or ""

    def _call(self, payload):
        if not valid_url(self.url):
            raise SheetsError("The Web App URL looks wrong. It must start with https://script.google.com/macros/s/ "
                              "and end with /exec.")
        if not self.secret:
            raise SheetsError("The Secret is empty. Type the same secret you set in the Apps Script.")
        payload = dict(payload, secret=self.secret)
        try:
            data = self.http.post_json(self.url, payload)
        except HttpError as e:
            if "not data" in str(e):
                raise SheetsError("Google answered with a web page instead of data. In Apps Script choose "
                                  "Deploy > Manage deployments > Who has access = Anyone, then use the /exec URL.")
            raise SheetsError(f"Could not connect to Google Sheets: {e}")
        if not isinstance(data, dict) or not data.get("ok"):
            msg = (data or {}).get("error", "unknown error") if isinstance(data, dict) else "unexpected answer"
            if msg == "unauthorized":
                raise SheetsError("The secret does not match the one saved in the Apps Script.")
            raise SheetsError(f"Google Sheets said: {msg}")
        return data

    def ping(self) -> dict:
        return self._call({"action": "ping"})

    def append(self, leads: list) -> dict:
        return self._call({"action": "append", "leads": [lead_to_payload(l) for l in leads]})
