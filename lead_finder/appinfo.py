"""Fixed application facts (no secrets here)."""
from ._version import __version__

APP_NAME = "Lead Finder"
EXE_NAME = "LeadFinder.exe"
CHECKSUM_NAME = "LeadFinder.exe.sha256"
GITHUB_OWNER = "adibuddin905-web"
GITHUB_REPO = "lead-finder"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
USER_AGENT = f"LeadFinder/{__version__} (+https://github.com/{GITHUB_OWNER}/{GITHUB_REPO})"
VERSION = __version__
