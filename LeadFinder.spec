# PyInstaller build recipe for LeadFinder.exe  (used automatically by GitHub Actions - you never run this)
import os

icon = "assets/LeadFinder.ico" if os.path.exists("assets/LeadFinder.ico") else None

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[("apps_script/Code.gs", "apps_script")],
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "numpy", "pandas", "matplotlib", "PIL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LeadFinder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # no black terminal window
    disable_windowed_traceback=False,
    icon=icon,
    runtime_tmpdir=None,
)
