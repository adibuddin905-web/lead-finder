"""`LeadFinder.exe --selftest --out result.json` : quick health check used by the updater and by the build."""
import json
import os
import sys
import tempfile
import traceback


def run(out_path=None, gui=False) -> int:
    result = {"ok": False, "version": "", "error": ""}
    try:
        from . import appinfo
        result["version"] = appinfo.VERSION
        home = tempfile.mkdtemp(prefix="lf-selftest-")      # never touches the user's real data
        os.environ["LEADFINDER_HOME"] = home
        from . import classify, config, db, engine, groups, pins, secure, sheets, updater  # noqa: F401
        d = db.Database()
        s = secure.SecretStore()
        s.set("x", "y")
        assert s.get("x") == "y"
        d.kv_set("a", "1")
        assert d.kv_get("a") == "1"
        d.close()
        if gui:
            import tkinter as tk
            from . import gui as gui_mod
            root = tk.Tk()
            gui_mod.App(root)
            root.update()
            root.destroy()
        result["ok"] = True
    except Exception:
        result["error"] = traceback.format_exc()[-1500:]
    if out_path:
        try:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(result, f)
        except OSError:
            pass
    return 0 if result["ok"] else 1


def main(argv) -> int:
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    return run(out, gui="--gui" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
