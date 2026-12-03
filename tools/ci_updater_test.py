"""Build check 2: the REAL packaged EXE can update itself and can roll back, on real Windows.

Scenario A: swap in a good new program  -> must succeed, keep a backup, user data untouched.
Scenario B: swap in a broken program    -> must roll back to the exact original file.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

exe, version = sys.argv[1], sys.argv[2]


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_helper(target, new, home):
    env = dict(os.environ, LEADFINDER_NO_RESTART="1", PYINSTALLER_RESET_ENVIRONMENT="1")
    r = subprocess.run([exe, "--apply-update", "--target", target, "--new", new, "--pid", "0",
                        "--version", version, "--home", home], env=env, timeout=600)
    result = json.load(open(os.path.join(home, "update_result.json")))
    return r.returncode, result


tmp = tempfile.mkdtemp()
original_hash = sha(exe)

# ---- A: good update
home = os.path.join(tmp, "homeA"); os.makedirs(home)
open(os.path.join(home, "settings.json"), "w").write('{"daily_limit": 77}')
inst = os.path.join(tmp, "instA"); os.makedirs(inst)
target = os.path.join(inst, "LeadFinder.exe"); shutil.copy2(exe, target)
new = os.path.join(tmp, "new.exe"); shutil.copy2(exe, new)
code, res = run_helper(target, new, home)
print("A:", code, res)
assert code == 0 and res["ok"] and not res["rolled_back"], res
assert sha(target) == original_hash
backups = os.listdir(os.path.join(home, "backups"))
assert len(backups) == 1, backups
assert json.load(open(os.path.join(home, "settings.json")))["daily_limit"] == 77, "user data was touched!"
assert not os.path.exists(new), "downloaded file not cleaned up"

# ---- B: broken update must roll back
home = os.path.join(tmp, "homeB"); os.makedirs(home)
inst = os.path.join(tmp, "instB"); os.makedirs(inst)
target = os.path.join(inst, "LeadFinder.exe"); shutil.copy2(exe, target)
broken = os.path.join(tmp, "broken.exe"); open(broken, "wb").write(b"MZ this is not a real program" * 100)
code, res = run_helper(target, broken, home)
print("B:", code, res)
assert code == 1 and not res["ok"] and res["rolled_back"], res
assert sha(target) == original_hash, "rollback did not restore the original file"
assert not os.path.exists(target + ".new")
print("OK: real-EXE update and rollback both work")
