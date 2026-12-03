"""Reads the public home page of a business's OWN website (politely) so claims can be checked."""
import re
import urllib.robotparser
from urllib.parse import urlparse

from .appinfo import USER_AGENT
from .http import HttpError

_TAGS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_ALLTAGS = re.compile(r"<[^>]+>")


def normalise_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    if not p.hostname or "." not in p.hostname:
        return ""
    return url


def domain_of(url: str) -> str:
    u = normalise_url(url)
    h = (urlparse(u).hostname or "").lower() if u else ""
    return h[4:] if h.startswith("www.") else h


def html_to_text(html: str) -> str:
    meta = " ".join(re.findall(r'<meta[^>]+(?:description|og:title|og:description)[^>]+content="([^"]*)"', html, re.I))
    title = " ".join(re.findall(r"<title[^>]*>(.*?)</title>", html, re.I | re.S))
    body = _ALLTAGS.sub(" ", _TAGS.sub(" ", html))
    return re.sub(r"\s+", " ", f"{title} {meta} {body}")[:60_000]


class SiteReader:
    def __init__(self, http):
        self.http = http
        self.cache = {}

    def _allowed(self, url):
        p = urlparse(url)
        try:
            robots = self.http.get_text(f"{p.scheme}://{p.netloc}/robots.txt", timeout=8, max_bytes=50_000)
        except HttpError as e:
            return e.status == 404  # no robots.txt = no restrictions; any other error = skip the site
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(robots.splitlines())
        return rp.can_fetch(USER_AGENT, url)

    def text(self, website: str) -> str:
        url = normalise_url(website)
        if not url:
            return ""
        d = domain_of(url)
        if d in self.cache:
            return self.cache[d]
        out = ""
        try:
            if self._allowed(url):
                out = html_to_text(self.http.get_text(url, timeout=10))
        except Exception:
            out = ""
        self.cache[d] = out
        return out
