"""A tiny stand-in for tkinter so the window code can be exercised on a machine without a screen.
It catches typos / wrong names in OUR code; it cannot judge how the real window looks."""
import sys
import types


class TclError(Exception):
    pass


class Widget:
    def __init__(self, *a, **k):
        self._val = ""
        self._items = []
        self.master = a[0] if a else None
        self.kw = dict(k)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def method(*a, **k):
            return Widget()
        return method

    def get(self, *a):
        return self._val if self._val != "" else "All"

    def set(self, v):
        self._val = v

    def insert(self, *a, **k):
        self._val = a[-1] if isinstance(a[-1], str) else self._val
        return "iid"

    def delete(self, *a):
        self._val = ""

    def get_children(self, *a):
        return ()

    def selection(self):
        return ()

    def config(self, **k):
        self.kw.update(k)

    configure = config

    def pack(self, *a, **k): pass
    def grid(self, *a, **k): pass
    def pack_forget(self): pass
    def pack_propagate(self, *a): pass
    def columnconfigure(self, *a, **k): pass

    def after(self, ms, fn=None, *a):
        return "id"

    def winfo_children(self):
        return []


class Var:
    def __init__(self, value=None, **k):
        self.v = value

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class Style:
    def theme_use(self, *a): pass
    def configure(self, *a, **k): pass
    def map(self, *a, **k): pass


def install():
    tk = types.ModuleType("tkinter")
    ttk = types.ModuleType("tkinter.ttk")
    fd = types.ModuleType("tkinter.filedialog")
    mb = types.ModuleType("tkinter.messagebox")
    for n in ("Tk", "Toplevel", "Frame", "Label", "Button", "Text", "Entry"):
        setattr(tk, n, type(n, (Widget,), {}))
    tk.StringVar = tk.BooleanVar = tk.IntVar = Var
    tk.TclError = TclError
    for n in ("Frame", "Label", "Button", "Entry", "Combobox", "Spinbox", "Progressbar", "Treeview", "Checkbutton"):
        setattr(ttk, n, type(n, (Widget,), {}))
    ttk.Style = Style
    for n in ("askopenfilename", "asksaveasfilename"):
        setattr(fd, n, lambda *a, **k: "")
    for n in ("showinfo", "showwarning", "showerror"):
        setattr(mb, n, lambda *a, **k: None)
    mb.askyesno = lambda *a, **k: True
    tk.ttk, tk.filedialog, tk.messagebox = ttk, fd, mb
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.filedialog": fd, "tkinter.messagebox": mb})
    return tk
