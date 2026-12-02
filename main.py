"""Program entry point. Double-clicking LeadFinder.exe runs this."""
import sys


def _apply_update(argv):
    from lead_finder import logger, updater

    def val(flag):
        return argv[argv.index(flag) + 1]
    log = logger.setup()
    res = updater.apply_update(target=val("--target"), new_exe=val("--new"), pid=int(val("--pid")),
                               expected_version=val("--version"),
                               home=val("--home") if "--home" in argv else None, log=log.info)
    return 0 if res["ok"] else 1


def main():
    argv = sys.argv[1:]
    if "--selftest" in argv:
        from lead_finder import selftest
        return selftest.main(argv)
    if "--apply-update" in argv:
        return _apply_update(argv)
    try:
        from lead_finder import gui
        gui.run()
    except Exception:
        import traceback
        try:
            from lead_finder import logger
            logger.setup().error("Crash: %s", traceback.format_exc())
        except Exception:
            pass
        try:
            import tkinter
            from tkinter import messagebox
            r = tkinter.Tk()
            r.withdraw()
            messagebox.showerror("Lead Finder", "Lead Finder hit a problem and has to close.\n\n"
                                 "Details were saved in the Activity Log file in your LeadFinder data folder.")
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
