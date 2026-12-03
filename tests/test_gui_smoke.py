"""Builds every page of the window with a stand-in toolkit and pushes events through it."""
import importlib
import sys
import time

import pytest

from tests import fake_tk


@pytest.fixture()
def app(home, monkeypatch):
    saved = {k: sys.modules.get(k) for k in ("tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox")}
    tk = fake_tk.install()
    sys.modules.pop("lead_finder.gui", None)
    gui = importlib.import_module("lead_finder.gui")
    a = gui.App(tk.Tk())
    yield gui, a
    a.db.close()
    sys.modules.pop("lead_finder.gui", None)
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


def test_every_page_builds_and_refreshes(app):
    gui, a = app
    for name in gui.NAV:
        a.show(name)
    assert set(a.pages) == set(gui.NAV)


def test_settings_save_round_trip(app):
    gui, a = app
    a.show("Settings")
    a.pages["Settings"].save()
    assert a.settings["daily_limit"] == 50 and a.settings["group_batch"] == 15


def test_search_runs_in_background_and_updates_ui(app, monkeypatch):
    gui, a = app
    from lead_finder import pins
    a.db.execute("INSERT INTO pins(pincode,office,district,state) VALUES('110001','x','Delhi','Delhi')")
    from lead_finder.models import Candidate

    class P:
        def search(self, pin, label=""):
            return [Candidate(source="F", source_id="1", name="Gupta Wholesale", hints={"wholesale"}, address="a", pincode=pin)]
    monkeypatch.setattr(gui, "OSMProvider", lambda *x, **k: P())
    a.start_search("city", "Delhi", False)
    for _ in range(100):
        a.poll_once = None
        try:
            while True:
                a.handle(a.q.get(timeout=0.05))
        except Exception:
            pass
        if not a.engine_running:
            break
    assert not a.engine_running and a.db.lead_counts()["verified"] == 1


def test_update_events_flow(app):
    gui, a = app
    from lead_finder.updater import ReleaseInfo
    a.handle(("update_found", ReleaseInfo("v9.9.9", "9.9.9", "notes", "u", "s")))
    assert a.update_hint.startswith("(update 9.9.9")
    a.handle(("update_progress", 5_000_000, 20_000_000))
    a.handle(("update_error", "no internet"))
    a.handle(("sheets_state", "Connected", True))
    assert a.sheets_state == "Connected"
