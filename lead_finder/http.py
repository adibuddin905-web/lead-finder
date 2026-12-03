"""Small HTTP helper (standard library only): rate limiting, retries, friendly errors.

`transport` can be replaced in tests so no real network is needed.
"""
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .appinfo import USER_AGENT


class HttpError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _default_transport(method, url, headers, data, timeout):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() if hasattr(e, "read") else b""


class HttpClient:
    # minimum seconds between two requests to the same host (be polite to free services)
    HOST_GAP = {"nominatim.openstreetmap.org": 1.1, "overpass-api.de": 2.0, "overpass.kumi.systems": 2.0, "api.postalpincode.in": 0.5}

    def __init__(self, transport=None, sleep=time.sleep, retries=3, timeout=30):
        self.transport = transport or _default_transport
        self.sleep = sleep
        self.retries = retries
        self.timeout = timeout
        self._last = {}
        self._lock = threading.Lock()

    def _throttle(self, url):
        host = urlparse(url).hostname or ""
        gap = self.HOST_GAP.get(host, 0)
        if not gap:
            return
        with self._lock:
            wait = self._last.get(host, 0) + gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self._last[host] = time.monotonic()

    def request(self, method, url, headers=None, data=None, timeout=None):
        h = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        h.update(headers or {})
        last = None
        for attempt in range(self.retries):
            self._throttle(url)
            try:
                status, rh, body = self.transport(method, url, h, data, timeout or self.timeout)
            except Exception as e:  # network down, DNS, TLS, timeout
                last = HttpError(f"Could not reach {urlparse(url).hostname}: {e}")
            else:
                if status in (429, 500, 502, 503, 504):
                    last = HttpError(f"{urlparse(url).hostname} is busy or unavailable (HTTP {status}).", status)
                    retry_after = rh.get("Retry-After") if isinstance(rh, dict) else None
                    if retry_after and str(retry_after).isdigit():
                        self.sleep(min(int(retry_after), 60))
                elif status >= 400:
                    raise HttpError(f"{urlparse(url).hostname} answered HTTP {status}.", status)
                else:
                    return status, rh, body
            if attempt < self.retries - 1:
                self.sleep(2 * (attempt + 1))
        raise last or HttpError("Request failed")

    def get_bytes(self, url, headers=None, timeout=None):
        return self.request("GET", url, headers, None, timeout)[2]

    def get_text(self, url, headers=None, timeout=None, max_bytes=300_000):
        return self.get_bytes(url, headers, timeout)[:max_bytes].decode("utf-8", errors="replace")

    def get_json(self, url, headers=None):
        h = {"Accept": "application/json"}
        h.update(headers or {})
        return self._json(self.get_bytes(url, h), url)

    def post_json(self, url, payload, headers=None):
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        h.update(headers or {})
        _, _, body = self.request("POST", url, h, json.dumps(payload).encode("utf-8"))
        return self._json(body, url)

    def post_form(self, url, fields: dict, headers=None, timeout=None):
        from urllib.parse import urlencode
        h = {"Content-Type": "application/x-www-form-urlencoded"}
        h.update(headers or {})
        _, _, body = self.request("POST", url, h, urlencode(fields).encode("utf-8"), timeout)
        return self._json(body, url)

    @staticmethod
    def _json(body, url):
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError:
            raise HttpError(f"{urlparse(url).hostname} returned something that is not data (not JSON).")
