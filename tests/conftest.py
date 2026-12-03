import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["LEADFINDER_TEST"] = "1"


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADFINDER_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture()
def db(home):
    from lead_finder.db import Database
    d = Database()
    yield d
    d.close()


@pytest.fixture()
def settings(home):
    from lead_finder.config import Settings
    return Settings()
