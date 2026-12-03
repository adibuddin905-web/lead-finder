"""The Lead Finder window (Tkinter - ships with Python, so nothing extra to install)."""
import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import appinfo, config, db as dbmod, engine as engine_mod, groups, logger, paths, pins, secure, sheets, updater
from .classify import SECTION
from .config import TARGET_CATEGORIES
from .http import HttpClient, HttpError
from .providers.gplaces import GooglePlacesProvider
from .providers.osm import OSMProvider
from .website import SiteReader

BG, SIDEBAR, SIDEBAR_HI = "#f3f4f6", "#1f2937", "#374151"
ACCENT, GOOD, WARN, BAD = "#2563eb", "#16a34a", "#d97706", "#dc2626"
FONT = ("Segoe UI", 10)
NAV = ["Dashboard", "Find Leads", "Facebook Groups", "Google Sheets", "Settings", "Update App", "Activity Logs"]


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


class Page(ttk.Frame):
    def __init__(self, app):
        super().__init__(app.content, style="Page.TFrame", padding=20)
        self.app = app

    def title(self, text, sub=""):
        ttk.Label(self, text=text, style="H1.TLabel").pack(anchor="w")
        if sub:
            ttk.Label(self, text=sub, style="Sub.TLabel", wraplength=800, justify="left").pack(anchor="w", pady=(0, 12))

    def refresh(self):
        pass


class DashboardPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Dashboard", "Today at a glance.")
        row = ttk.Frame(self, style="Page.TFrame")
        row.pack(fill="x")
        self.vars = {}
        for i, (key, label) in enumerate([("today", "Leads saved today"), ("verified", "Verified wholesalers / distributors"),
                                          ("kirana", "Kirana / retail"), ("review", "Needs review"),
                                          ("pending", "Waiting to reach Google Sheets")]):
            card = ttk.Frame(row, style="Card.TFrame", padding=14)
            card.grid(row=0, column=i, padx=(0, 10), sticky="nsew")
            row.columnconfigure(i, weight=1)
            v = tk.StringVar(value="-")
            self.vars[key] = v
            ttk.Label(card, textvariable=v, style="Big.TLabel").pack(anchor="w")
            ttk.Label(card, text=label, style="Card.TLabel", wraplength=150).pack(anchor="w")
        info = ttk.Frame(self, style="Card.TFrame", padding=14)
        info.pack(fill="x", pady=14)
        self.status = tk.StringVar()
        ttk.Label(info, textvariable=self.status, style="Card.TLabel", justify="left").pack(anchor="w")
        ttk.Button(self, text="Find leads now", style="Accent.TButton",
                   command=lambda: app.show("Find Leads")).pack(anchor="w")

    def refresh(self):
        a = self.app
        c, d = a.db.lead_counts(), a.db.daily_get()
        self.vars["today"].set(f"{d['qualified']} / {a.settings['daily_limit']}")
        self.vars["verified"].set(str(c["verified"]))
        self.vars["kirana"].set(str(c["kirana"]))
        self.vars["review"].set(str(c["review"]))
        self.vars["pending"].set(str(c["pending"]))
        pc = pins.count(a.db)
        self.status.set(
            f"PIN directory: {pc['pins']:,} PIN codes loaded\n"
            f"Google Sheets: {a.sheets_state}\n"
            f"Version: {appinfo.VERSION}   {a.update_hint}")


class FindLeadsPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Find Leads", "Type a city, district, state or PIN code. Lead Finder works PIN code by PIN code, "
                                 "checks every business, and saves only real ones. Quality comes before quantity.")
        box = ttk.Frame(self, style="Card.TFrame", padding=14)
        box.pack(fill="x")
        ttk.Label(box, text="Search by", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.kind = ttk.Combobox(box, values=["City", "District", "PIN code", "State"], state="readonly", width=12)
        self.kind.set("City")
        self.kind.grid(row=1, column=0, padx=(0, 8), sticky="w")
        self.value = ttk.Entry(box, width=32)
        self.value.grid(row=1, column=1, padx=(0, 8))
        self.restart = tk.BooleanVar(value=False)
        ttk.Checkbutton(box, text="Start again from the beginning", variable=self.restart).grid(row=1, column=2, padx=8)
        self.start_btn = ttk.Button(box, text="Start", style="Accent.TButton", command=self.start)
        self.start_btn.grid(row=1, column=3, padx=4)
        self.stop_btn = ttk.Button(box, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.grid(row=1, column=4, padx=4)

        pinbox = ttk.Frame(self, style="Card.TFrame", padding=14)
        pinbox.pack(fill="x", pady=10)
        self.pin_info = tk.StringVar()
        ttk.Label(pinbox, textvariable=self.pin_info, style="Card.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Button(pinbox, text="Load PIN directory file (CSV)...", command=self.load_pins).grid(row=1, column=0, pady=6, sticky="w")
        ttk.Button(pinbox, text="Look up this place/PIN online", command=self.lookup_online).grid(row=1, column=1, padx=8)
        ttk.Label(pinbox, text="Tip: download the India Post 'All India Pincode Directory' CSV from data.gov.in, then load it here once.",
                  style="Sub.TLabel", wraplength=700).grid(row=2, column=0, columnspan=3, sticky="w")

        prog = ttk.Frame(self, style="Page.TFrame")
        prog.pack(fill="x")
        self.msg = tk.StringVar(value="Ready.")
        ttk.Label(prog, textvariable=self.msg, style="Sub.TLabel").pack(anchor="w")
        self.bar = ttk.Progressbar(prog, mode="determinate")
        self.bar.pack(fill="x", pady=(2, 2))
        self.daybar_label = tk.StringVar()
        ttk.Label(prog, textvariable=self.daybar_label, style="Sub.TLabel").pack(anchor="w")
        self.daybar = ttk.Progressbar(prog, mode="determinate")
        self.daybar.pack(fill="x", pady=(2, 8))

        fr = ttk.Frame(self, style="Page.TFrame")
        fr.pack(fill="x")
        ttk.Label(fr, text="Show:", style="Sub.TLabel").pack(side="left")
        self.filter = ttk.Combobox(fr, values=["All", "Verified", "Kirana / retail", "Needs review"], state="readonly", width=16)
        self.filter.set("All")
        self.filter.pack(side="left", padx=6)
        self.filter.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        cols = ("name", "category", "status", "city", "pin")
        self.table = ttk.Treeview(self, columns=cols, show="headings", height=10)
        for c, w, t in (("name", 260, "Business"), ("category", 170, "Category"), ("status", 110, "Status"),
                        ("city", 140, "City"), ("pin", 80, "PIN")):
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="w")
        self.table.pack(fill="both", expand=True, pady=6)
        self.table.tag_configure("review", foreground=WARN)
        last = app.settings.get("last_search") or {}
        self.value.insert(0, last.get("value", ""))
        self.kind.set({"city": "City", "district": "District", "pin": "PIN code", "state": "State"}.get(last.get("type"), "City"))

    def _scope(self):
        return {"City": "city", "District": "district", "PIN code": "pin", "State": "state"}[self.kind.get()]

    def start(self):
        value = self.value.get().strip()
        if not value:
            messagebox.showwarning("Lead Finder", "Please type a city, district, state or PIN code first.")
            return
        self.app.settings["last_search"] = {"type": self._scope(), "value": value}
        self.app.settings.save()
        self.app.start_search(self._scope(), value, self.restart.get())

    def stop(self):
        self.app.stop_search()
        self.msg.set("Stopping... finishing the current business.")

    def set_running(self, running):
        self.start_btn.config(state="disabled" if running else "normal")
        self.stop_btn.config(state="normal" if running else "disabled")

    def load_pins(self):
        path = filedialog.askopenfilename(title="Choose the PIN code directory CSV",
                                          filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            r = pins.import_csv(self.app.db, path)
        except Exception as e:
            messagebox.showerror("Lead Finder", f"Could not load that file.\n\n{e}")
            return
        messagebox.showinfo("Lead Finder", f"Done. {r['added']:,} new post offices added "
                                           f"({r['total']:,} in total, {r['skipped']} unreadable rows skipped).")
        self.refresh()

    def lookup_online(self):
        q = self.value.get().strip()
        if not q:
            messagebox.showwarning("Lead Finder", "Type a place name or PIN code in the box first.")
            return
        try:
            n = pins.lookup_online(self.app.db, self.app.http, q)
        except Exception as e:
            messagebox.showerror("Lead Finder", f"Online lookup failed.\n\n{e}")
            return
        messagebox.showinfo("Lead Finder", f"Added {n} PIN code entries for '{q}'." if n else
                            f"Nothing new found for '{q}'.")
        self.refresh()

    def refresh(self):
        pc = pins.count(self.app.db)
        self.pin_info.set(f"PIN directory: {pc['pins']:,} PIN codes, {pc['districts']:,} districts loaded." if pc["pins"]
                          else "PIN directory is empty. Load the CSV below, or search by a single 6-digit PIN code.")
        d = self.app.db.daily_get()
        lim = int(self.app.settings["daily_limit"])
        self.daybar.config(maximum=lim, value=min(d["qualified"], lim))
        self.daybar_label.set(f"Today: {d['qualified']} of {lim} leads saved")
        sec = {"All": ("verified", "kirana", "review"), "Verified": ("verified",), "Kirana / retail": ("kirana",),
               "Needs review": ("review",)}[self.filter.get()]
        self.table.delete(*self.table.get_children())
        for r in self.app.db.recent_leads(300, sec):
            st = "Needs review" if r["section"] == "review" else "Verified"
            self.table.insert("", "end", values=(r["name"], r["category"], st, r["city"], r["pincode"]),
                              tags=("review",) if r["section"] == "review" else ())

    def on_event(self, kind, kw):
        if kind == "start":
            self.bar.config(maximum=max(kw["total"], 1), value=kw["index"])
        elif kind == "pin":
            self.bar.config(maximum=max(kw["total"], 1), value=kw["index"])
            self.msg.set(f"Searching PIN {kw['pin']}  ({kw['index'] + 1} of {kw['total']})")
            self.refresh()
        elif kind == "lead":
            self.refresh()


class FacebookPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Facebook Groups", "Your own list of groups. Lead Finder never logs in to Facebook and never collects "
                                      "member information - it only keeps your list and opens the day's groups in your browser.")
        bar = ttk.Frame(self, style="Page.TFrame")
        bar.pack(fill="x")
        for text, cmd in (("Add group link", self.add_one), ("Paste many links", self.add_many),
                          ("Import CSV", self.import_csv), ("Export CSV", self.export_csv),
                          ("Turn on / off", self.toggle), ("Remove", self.remove)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 6), pady=(0, 6))
        cols = ("on", "name", "url", "last")
        self.table = ttk.Treeview(self, columns=cols, show="headings", height=11, selectmode="extended")
        for c, w, t in (("on", 50, "On"), ("name", 240, "Group name"), ("url", 380, "Link"), ("last", 110, "Last opened")):
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="w")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", self.rename)
        box = ttk.Frame(self, style="Card.TFrame", padding=12)
        box.pack(fill="x", pady=10)
        self.info = tk.StringVar()
        ttk.Label(box, textvariable=self.info, style="Card.TLabel", wraplength=800, justify="left").pack(anchor="w")
        btns = ttk.Frame(box, style="Card.TFrame")
        btns.pack(anchor="w", pady=(8, 0))
        ttk.Button(btns, text="Open today's groups", style="Accent.TButton", command=self.open_today).pack(side="left")
        ttk.Button(btns, text="Open selected groups once", command=self.open_selected).pack(side="left", padx=8)
        ttk.Label(box, text="'Open selected once' does not change the daily rotation. Double-click a name to rename it.",
                  style="Sub.TLabel").pack(anchor="w", pady=(6, 0))

    @property
    def gm(self):
        return self.app.groups

    def selected_ids(self):
        return [int(i) for i in self.table.selection()]

    def refresh(self):
        self.table.delete(*self.table.get_children())
        for g in self.gm.list():
            self.table.insert("", "end", iid=str(g["id"]),
                              values=("Yes" if g["enabled"] else "No", g["name"], g["url"], g["last_processed"] or ""))
        batch = self.gm.todays_batch()
        last = self.gm.last_processed_group()
        self.info.set(f"Today's batch: {len(batch)} group(s) (daily size {self.app.settings['group_batch']}, set in Settings 10-20).   "
                      f"Last opened group: {last['name'] if last else 'none yet'}.")

    def _ask(self, title, prompt):
        win = tk.Toplevel(self.app.root)
        win.title(title)
        win.transient(self.app.root)
        ttk.Label(win, text=prompt, padding=10, wraplength=420).pack()
        e = ttk.Entry(win, width=60)
        e.pack(padx=10)
        e.focus_set()
        out = {}

        def ok(*_):
            out["v"] = e.get()
            win.destroy()
        ttk.Button(win, text="OK", command=ok).pack(pady=10)
        win.bind("<Return>", ok)
        win.grab_set()
        self.app.root.wait_window(win)
        return out.get("v")

    def add_one(self):
        url = self._ask("Add group", "Paste the Facebook group link (like facebook.com/groups/...):")
        if not url:
            return
        try:
            self.gm.add(url)
        except ValueError as e:
            messagebox.showwarning("Lead Finder", str(e))
        self.refresh()

    def add_many(self):
        text = self._ask("Add many groups", "Paste several group links separated by spaces or commas:")
        if text:
            r = self.gm.add_many(text)
            messagebox.showinfo("Lead Finder", f"Added {r['added']} group(s). {r['skipped']} line(s) skipped.")
            self.refresh()

    def import_csv(self):
        p = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if p:
            try:
                r = self.gm.import_csv(p)
            except Exception as e:
                messagebox.showerror("Lead Finder", f"Could not read that file.\n\n{e}")
                return
            messagebox.showinfo("Lead Finder", f"Added {r['added']} group(s). {r['skipped']} row(s) skipped.")
            self.refresh()

    def export_csv(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="facebook-groups.csv",
                                         filetypes=[("CSV files", "*.csv")])
        if p:
            self.gm.export_csv(p)
            messagebox.showinfo("Lead Finder", "Saved.")

    def toggle(self):
        groups_by_id = {g["id"]: g for g in self.gm.list()}
        for i in self.selected_ids():
            self.gm.set_enabled(i, not groups_by_id[i]["enabled"])
        self.refresh()

    def remove(self):
        ids = self.selected_ids()
        if ids and messagebox.askyesno("Lead Finder", f"Remove {len(ids)} group(s) from your list?"):
            for i in ids:
                self.gm.delete(i)
            self.refresh()

    def rename(self, _e):
        ids = self.selected_ids()
        if len(ids) == 1:
            name = self._ask("Rename group", "New name for this group:")
            if name:
                self.gm.rename(ids[0], name)
                self.refresh()

    def _open(self, groups_list, advance):
        if not groups_list:
            messagebox.showinfo("Lead Finder", "There are no groups to open. Add some links first (and keep them turned on).")
            return
        if not messagebox.askyesno("Lead Finder", f"Open {len(groups_list)} group(s) in your web browser?"):
            return
        for g in groups_list:
            webbrowser.open_new_tab(g["url"])
        self.gm.mark_processed([g["id"] for g in groups_list], advance=advance)
        self.refresh()

    def open_today(self):
        self._open(self.gm.todays_batch(), True)

    def open_selected(self):
        by_id = {g["id"]: g for g in self.gm.list()}
        self._open([by_id[i] for i in self.selected_ids() if i in by_id], False)


class SheetsPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Google Sheets", "Leads are saved to your Google Sheet automatically through your own Google Apps Script. "
                                    "The secret is stored encrypted on this PC only.")
        box = ttk.Frame(self, style="Card.TFrame", padding=14)
        box.pack(fill="x")
        ttk.Label(box, text="Web App URL", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.url = ttk.Entry(box, width=80)
        self.url.grid(row=1, column=0, sticky="w", pady=(0, 8))
        ttk.Label(box, text="Secret", style="Card.TLabel").grid(row=2, column=0, sticky="w")
        self.secret = ttk.Entry(box, width=40, show="*")
        self.secret.grid(row=3, column=0, sticky="w", pady=(0, 8))
        row = ttk.Frame(box, style="Card.TFrame")
        row.grid(row=4, column=0, sticky="w")
        ttk.Button(row, text="Save", command=self.save).pack(side="left")
        ttk.Button(row, text="Test Google Sheet", style="Accent.TButton", command=self.test).pack(side="left", padx=8)
        ttk.Button(row, text="Send waiting leads now", command=self.send_now).pack(side="left")
        self.state_var = tk.StringVar()
        ttk.Label(box, textvariable=self.state_var, style="Card.TLabel", wraplength=800).grid(row=5, column=0, sticky="w", pady=(10, 0))
        help_ = ttk.Frame(self, style="Card.TFrame", padding=14)
        help_.pack(fill="x", pady=10)
        ttk.Label(help_, text="First-time setup (one time only)", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(help_, justify="left", style="Card.TLabel", wraplength=800, text=(
            "1. Click 'Copy Apps Script code' below.\n"
            "2. Open your Google Sheet > Extensions > Apps Script. Delete everything there and paste the code.\n"
            "3. Click the gear (Project Settings) > Script Properties > Add: name SECRET, value = any long password you invent.\n"
            "4. Click Deploy > New deployment > type Web app > Execute as: Me > Who has access: Anyone > Deploy. Allow permissions.\n"
            "5. Copy the Web app URL (ends with /exec) into the box above, type the same secret, click Save, then Test Google Sheet.")).pack(anchor="w", pady=6)
        ttk.Button(help_, text="Copy Apps Script code", command=self.copy_script).pack(anchor="w")

    def refresh(self):
        if not self.url.get():
            self.url.insert(0, self.app.secrets.get("sheets_url"))
        self.state_var.set(self.app.sheets_state)

    def save(self):
        self.app.secrets.set("sheets_url", self.url.get().strip())
        if self.secret.get():
            self.app.secrets.set("sheets_secret", self.secret.get().strip())
            self.secret.delete(0, "end")
        self.app.sheets_state = "Saved. Press 'Test Google Sheet'."
        self.state_var.set(self.app.sheets_state)

    def test(self):
        self.save()
        client = self.app.sheets_client()
        if not client:
            self.state_var.set("Please enter both the Web App URL and the Secret.")
            return
        self.state_var.set("Testing...")

        def work():
            try:
                client.ping()
                self.app.q.put(("sheets_state", "Connected - your Google Sheet is ready.", True))
            except sheets.SheetsError as e:
                self.app.q.put(("sheets_state", f"Not connected: {e}", False))
        threading.Thread(target=work, daemon=True).start()

    def send_now(self):
        def work():
            eng = engine_mod.LeadEngine(self.app.db, self.app.settings, None, self.app.sheets_client())
            r = eng.flush_to_sheets()
            self.app.q.put(("sheets_state", f"Send result: {r}", not r.startswith("error")))
        threading.Thread(target=work, daemon=True).start()

    def copy_script(self):
        try:
            code = open(resource_path(os.path.join("apps_script", "Code.gs")), encoding="utf-8").read()
        except OSError:
            messagebox.showerror("Lead Finder", "The Apps Script file is missing from this program.")
            return
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(code)
        messagebox.showinfo("Lead Finder", "Copied. Now paste it into the Apps Script editor (Ctrl+V).")


class SettingsPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Settings")
        s = app.settings
        box = ttk.Frame(self, style="Card.TFrame", padding=14)
        box.pack(fill="x")
        r = 0

        def label(text):
            nonlocal r
            ttk.Label(box, text=text, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=4, padx=(0, 12))

        label("Daily lead limit")
        self.limit = ttk.Spinbox(box, from_=1, to=1000, width=8)
        self.limit.grid(row=r, column=1, sticky="w")
        r += 1
        label("Facebook groups per day (10-20)")
        self.batch = ttk.Spinbox(box, from_=10, to=20, width=8)
        self.batch.grid(row=r, column=1, sticky="w")
        r += 1
        label("Business data source")
        self.provider = ttk.Combobox(box, values=["OpenStreetMap (free)", "Google Places (needs API key)"], state="readonly", width=32)
        self.provider.grid(row=r, column=1, sticky="w")
        r += 1
        label("Google Places API key")
        self.gkey = ttk.Entry(box, width=40, show="*")
        self.gkey.grid(row=r, column=1, sticky="w")
        r += 1
        label("Search radius around a PIN (metres)")
        self.radius = ttk.Spinbox(box, from_=500, to=15000, increment=500, width=8)
        self.radius.grid(row=r, column=1, sticky="w")
        r += 1
        label("Names to never save (comma separated)")
        self.excl = ttk.Entry(box, width=50)
        self.excl.grid(row=r, column=1, sticky="w")
        r += 1
        self.sites = tk.BooleanVar()
        ttk.Checkbutton(box, text="Read each business's own public website to confirm what it does",
                        variable=self.sites).grid(row=r, column=0, columnspan=2, sticky="w", pady=4)
        r += 1
        label("Save these business types")
        cats = ttk.Frame(box, style="Card.TFrame")
        cats.grid(row=r, column=1, sticky="w")
        self.cat_vars = {}
        for c in TARGET_CATEGORIES:
            v = tk.BooleanVar()
            self.cat_vars[c] = v
            ttk.Checkbutton(cats, text=c.title(), variable=v).pack(anchor="w")
        r += 1
        row = ttk.Frame(box, style="Card.TFrame")
        row.grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Button(row, text="Save settings", style="Accent.TButton", command=self.save).pack(side="left")
        ttk.Button(row, text="Open my data folder", command=lambda: os.startfile(str(paths.data_dir()))
                   if sys.platform.startswith("win") else None).pack(side="left", padx=8)

        up = ttk.Frame(self, style="Card.TFrame", padding=14)
        up.pack(fill="x", pady=12)
        ttk.Label(up, text=f"Lead Finder version {appinfo.VERSION}", style="Card.TLabel").pack(side="left")
        ttk.Button(up, text="Update App", style="Accent.TButton", command=app.go_update).pack(side="right")

    def refresh(self):
        s, a = self.app.settings, self.app
        for w, v in ((self.limit, s["daily_limit"]), (self.batch, s["group_batch"]), (self.radius, s["search_radius_m"])):
            w.delete(0, "end")
            w.insert(0, str(v))
        self.provider.set("Google Places (needs API key)" if s["provider"] == "google" else "OpenStreetMap (free)")
        self.excl.delete(0, "end")
        self.excl.insert(0, s["excluded_names"])
        self.sites.set(bool(s["check_websites"]))
        for c, v in self.cat_vars.items():
            v.set(c in s["target_categories"])

    def save(self):
        s = self.app.settings
        try:
            s["daily_limit"] = int(self.limit.get())
            s["group_batch"] = int(self.batch.get())
            s["search_radius_m"] = int(self.radius.get())
        except ValueError:
            messagebox.showwarning("Lead Finder", "Please type whole numbers in the number boxes.")
            return
        s["provider"] = "google" if self.provider.get().startswith("Google") else "osm"
        s["excluded_names"] = self.excl.get()
        s["check_websites"] = bool(self.sites.get())
        s["target_categories"] = [c for c, v in self.cat_vars.items() if v.get()]
        s.save()
        if self.gkey.get():
            self.app.secrets.set("google_api_key", self.gkey.get().strip())
            self.gkey.delete(0, "end")
        self.refresh()
        messagebox.showinfo("Lead Finder", "Settings saved.")


class UpdatePage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Update App", "Download the newest version from GitHub. Your settings and leads are kept.")
        self.info = None
        box = ttk.Frame(self, style="Card.TFrame", padding=14)
        box.pack(fill="x")
        ttk.Label(box, text=f"You have version {appinfo.VERSION}", style="Card.TLabel").pack(anchor="w")
        self.status = tk.StringVar(value="Press 'Check for updates'.")
        ttk.Label(box, textvariable=self.status, style="Card.TLabel", wraplength=800, justify="left").pack(anchor="w", pady=8)
        self.bar = ttk.Progressbar(box, mode="determinate")
        self.bar.pack(fill="x", pady=4)
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(anchor="w", pady=6)
        self.check_btn = ttk.Button(row, text="Check for updates", style="Accent.TButton", command=self.check)
        self.check_btn.pack(side="left")
        self.install_btn = ttk.Button(row, text="Install update", command=self.install, state="disabled")
        self.install_btn.pack(side="left", padx=8)
        self.notes = tk.Text(self, height=10, wrap="word", state="disabled", relief="flat", bg="white")
        self.notes.pack(fill="both", expand=True, pady=10)

    def check(self):
        self.status.set("Checking GitHub...")
        self.check_btn.config(state="disabled")

        def work():
            try:
                info = updater.check_latest(self.app.http)
                self.app.q.put(("update_found", info))
            except Exception as e:
                self.app.q.put(("update_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def show_result(self, info):
        self.info = info
        self.check_btn.config(state="normal")
        self.notes.config(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", info.notes or "")
        self.notes.config(state="disabled")
        if updater.is_newer(info.version, appinfo.VERSION):
            self.status.set(f"Update available: version {info.version}. Press 'Install update'.")
            self.install_btn.config(state="normal")
            self.app.update_hint = f"(update {info.version} available)"
        else:
            self.status.set("You already have the newest version.")
            self.install_btn.config(state="disabled")

    def show_error(self, msg):
        self.check_btn.config(state="normal")
        self.status.set(msg)

    def install(self):
        info = self.info
        if not info:
            return
        if not messagebox.askyesno("Update Lead Finder", f"Install version {info.version}?\n\nLead Finder will close, update "
                                   "itself and open again. Your data is kept. If anything goes wrong, the old version is restored."):
            return
        if self.app.engine_running:
            messagebox.showinfo("Lead Finder", "Please press Stop on the Find Leads page first, then try again.")
            return
        self.install_btn.config(state="disabled")
        self.check_btn.config(state="disabled")
        self.status.set("Downloading...")

        def work():
            try:
                def prog(done, total):
                    self.app.q.put(("update_progress", done, total))
                path = updater.download(self.app.http, info, progress=prog)
                self.app.q.put(("update_ready", path, info.version))
            except Exception as e:
                self.app.q.put(("update_error", str(e)))
        threading.Thread(target=work, daemon=True).start()


class LogsPage(Page):
    def __init__(self, app):
        super().__init__(app)
        self.title("Activity Logs", "What Lead Finder has been doing. Phone numbers and e-mails are hidden automatically.")
        row = ttk.Frame(self, style="Page.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(row, text="Copy", command=self.copy).pack(side="left", padx=6)
        self.text = tk.Text(self, wrap="none", state="disabled", relief="flat", bg="white", font=("Consolas", 9))
        self.text.pack(fill="both", expand=True, pady=8)
        self.text.tag_configure("WARNING", foreground=WARN)
        self.text.tag_configure("ERROR", foreground=BAD)

    def refresh(self):
        import time as _t
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        for ts, lvl, msg in logger.recent(500):
            self.text.insert("end", f"{_t.strftime('%H:%M:%S', _t.localtime(ts))}  {lvl:<7} {msg}\n", lvl)
        self.text.config(state="disabled")
        self.text.see("end")

    def copy(self):
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.text.get("1.0", "end"))


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{appinfo.APP_NAME}  v{appinfo.VERSION}")
        root.geometry("1120x740")
        root.minsize(980, 640)
        self.log = logger.setup()
        self.db = dbmod.Database()
        self.settings = config.Settings()
        self.secrets = secure.SecretStore()
        self.http = HttpClient()
        self.groups = groups.GroupManager(self.db, self.settings)
        self.q = queue.Queue()
        self.engine = None
        self.engine_running = False
        self.sheets_state = "Not set up yet." if not self.secrets.has("sheets_url") else "Saved. Press 'Test Google Sheet' on the Google Sheets page."
        self.update_hint = ""
        self.current = None
        self._style()
        side = tk.Frame(root, bg=SIDEBAR, width=210)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="Lead Finder", bg=SIDEBAR, fg="white", font=("Segoe UI", 16, "bold"), pady=18).pack()
        self.nav_buttons = {}
        for name in NAV:
            b = tk.Button(side, text=name, anchor="w", padx=20, pady=9, bd=0, relief="flat", bg=SIDEBAR, fg="#e5e7eb",
                          activebackground=SIDEBAR_HI, activeforeground="white", font=("Segoe UI", 11), cursor="hand2",
                          command=lambda n=name: self.show(n))
            b.pack(fill="x")
            self.nav_buttons[name] = b
        tk.Label(side, text=f"v{appinfo.VERSION}", bg=SIDEBAR, fg="#9ca3af").pack(side="bottom", pady=10)
        right = tk.Frame(root, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        self.toast = tk.Label(right, text="", bg=BG, fg=BAD, anchor="w", font=FONT, padx=20)
        self.toast.pack(side="bottom", fill="x")
        self.content = tk.Frame(right, bg=BG)
        self.content.pack(fill="both", expand=True)
        self.pages = {"Dashboard": DashboardPage(self), "Find Leads": FindLeadsPage(self),
                      "Facebook Groups": FacebookPage(self), "Google Sheets": SheetsPage(self),
                      "Settings": SettingsPage(self), "Update App": UpdatePage(self), "Activity Logs": LogsPage(self)}
        self.show("Dashboard")
        root.after(200, self.poll)
        root.after(1500, self.startup_tasks)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Page.TFrame", background=BG)
        st.configure("Card.TFrame", background="white", relief="flat")
        st.configure("H1.TLabel", background=BG, font=("Segoe UI", 20, "bold"), foreground="#111827")
        st.configure("Sub.TLabel", background=BG, font=FONT, foreground="#4b5563")
        st.configure("Card.TLabel", background="white", font=FONT, foreground="#111827")
        st.configure("Big.TLabel", background="white", font=("Segoe UI", 22, "bold"), foreground=ACCENT)
        st.configure("TButton", font=FONT, padding=(12, 6))
        st.configure("Accent.TButton", background=ACCENT, foreground="white", font=("Segoe UI", 10, "bold"), padding=(14, 7))
        st.map("Accent.TButton", background=[("active", "#1d4ed8"), ("disabled", "#93c5fd")])
        st.configure("Treeview", rowheight=26, font=FONT)
        st.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        st.configure("TCheckbutton", background="white", font=FONT)

    # ---------- navigation ----------
    def show(self, name):
        if self.current:
            self.pages[self.current].pack_forget()
        self.current = name
        page = self.pages[name]
        page.pack(fill="both", expand=True)
        page.refresh()
        for n, b in self.nav_buttons.items():
            b.config(bg=ACCENT if n == name else SIDEBAR)

    def notify(self, text, bad=True):
        self.toast.config(text=text, fg=BAD if bad else GOOD)
        self.root.after(9000, lambda: self.toast.config(text=""))

    def go_update(self):
        self.show("Update App")
        self.pages["Update App"].check()

    # ---------- sheets ----------
    def sheets_client(self):
        url, secret = self.secrets.get("sheets_url"), self.secrets.get("sheets_secret")
        return sheets.SheetsClient(self.http, url, secret) if url and secret else None

    # ---------- search ----------
    def start_search(self, scope, value, restart):
        if self.engine_running:
            return
        if self.settings["provider"] == "google":
            key = self.secrets.get("google_api_key")
            if not key:
                messagebox.showwarning("Lead Finder", "Add your Google Places API key in Settings, or switch the data source to OpenStreetMap.")
                return
            provider = GooglePlacesProvider(self.http, key)
        else:
            provider = OSMProvider(self.http, self.db, self.settings["search_radius_m"])
        self.engine = engine_mod.LeadEngine(self.db, self.settings, provider, self.sheets_client(), SiteReader(self.http),
                                            emit=lambda kind, **kw: self.q.put(("engine", kind, kw)))
        self.engine_running = True
        self.pages["Find Leads"].set_running(True)
        self.pages["Find Leads"].msg.set("Starting...")

        def work():
            try:
                s = self.engine.run(scope, value, restart)
            except Exception as e:
                self.log.exception("Search crashed")
                s = engine_mod.RunSummary(status="error", message=f"Unexpected problem: {e}")
            self.q.put(("engine_done", s))
        threading.Thread(target=work, daemon=True).start()

    def stop_search(self):
        if self.engine:
            self.engine.stop()

    # ---------- event loop ----------
    def poll(self):
        try:
            while True:
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def handle(self, ev):
        kind = ev[0]
        fl = self.pages["Find Leads"]
        if kind == "engine":
            _, k, kw = ev
            if k == "error" or k == "sheets_error":
                self.notify(kw["message"])
            fl.on_event(k, kw)
        elif kind == "engine_done":
            s = ev[1]
            self.engine_running = False
            fl.set_running(False)
            fl.msg.set(s.message or f"Finished ({s.status}).")
            fl.refresh()
            if s.status == "error":
                self.notify(s.message)
            else:
                self.notify(f"{s.message}  +{s.qualified} saved, +{s.review} to review, {s.duplicates} duplicates skipped.", bad=False)
            if self.current == "Dashboard":
                self.pages["Dashboard"].refresh()
        elif kind == "sheets_state":
            self.sheets_state = ev[1]
            self.notify(ev[1], bad=not ev[2])
            self.pages["Google Sheets"].state_var.set(ev[1])
        elif kind == "update_found":
            self.pages["Update App"].show_result(ev[1])
            if updater.is_newer(ev[1].version, appinfo.VERSION):
                self.notify(f"Update {ev[1].version} is available (Settings > Update App).", bad=False)
        elif kind == "update_error":
            self.pages["Update App"].show_error(ev[1])
            self.notify(ev[1])
        elif kind == "update_progress":
            _, done, total = ev
            p = self.pages["Update App"]
            p.bar.config(maximum=max(total, 1), value=done)
            p.status.set(f"Downloading... {done // 1024 // 1024} of {max(total, 1) // 1024 // 1024} MB")
        elif kind == "update_ready":
            self.pages["Update App"].status.set("Download checked. Installing - Lead Finder will restart...")
            self.root.update_idletasks()
            try:
                updater.launch_helper(ev[1], ev[2])
            except Exception as e:
                self.pages["Update App"].show_error(str(e))
                self.notify(str(e))
                return
            self.close()

    def startup_tasks(self):
        res = updater.read_update_result()
        if res:
            if res.get("ok"):
                messagebox.showinfo("Lead Finder", f"Updated to version {res.get('version')}. Your data is unchanged.")
            else:
                messagebox.showwarning("Lead Finder", "The last update did not work, so your previous version was restored "
                                       f"automatically. Nothing was lost.\n\nReason: {res.get('error', 'unknown')}")

        def work():
            try:
                self.q.put(("update_found", updater.check_latest(self.http)))
            except Exception:
                pass
        if updater.is_frozen():
            threading.Thread(target=work, daemon=True).start()

    def close(self):
        try:
            self.stop_search()
            self.db.close()
        finally:
            self.root.destroy()


def run():
    root = tk.Tk()
    App(root)
    root.mainloop()
