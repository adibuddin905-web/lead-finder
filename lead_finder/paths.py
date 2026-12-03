"""Where user data lives. Always OUTSIDE the program file so updates never touch it."""
import os
import sys
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("LEADFINDER_HOME")
    if override:
        base = Path(override)
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "LeadFinder"
    else:  # only used for development / automated tests
        base = Path.home() / ".local" / "share" / "LeadFinder"
    base.mkdir(parents=True, exist_ok=True)
    return base


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "leadfinder.db"


def config_path() -> Path:
    return data_dir() / "settings.json"


def secrets_path() -> Path:
    return data_dir() / "secrets.bin"


def logs_dir() -> Path:
    return sub("logs")


def updates_dir() -> Path:
    return sub("updates")


def backups_dir() -> Path:
    return sub("backups")


def update_result_path() -> Path:
    return data_dir() / "update_result.json"
