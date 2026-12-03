"""Build check 1: the packaged EXE starts, builds its whole window, and reports the right version."""
import json
import os
import subprocess
import sys
import tempfile

exe, version = sys.argv[1], sys.argv[2]
assert os.path.getsize(exe) > 5_000_000, "EXE is suspiciously small"
out = os.path.join(tempfile.mkdtemp(), "selftest.json")
r = subprocess.run([exe, "--selftest", "--gui", "--out", out], timeout=300)
data = json.load(open(out))
print("self-test result:", data)
assert r.returncode == 0 and data["ok"], f"self-test failed: {data.get('error')}"
assert data["version"] == version, f"EXE reports version {data['version']}, expected {version}"
print("OK: packaged EXE starts, builds its window and reports version", version)
