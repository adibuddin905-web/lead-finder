"""Works out the release version: <VERSION file>.<number of commits>  e.g. 1.0.37 and writes lead_finder/_version.py.

Usage: python tools/compute_version.py <commit_count>
Prints the version. Change the first two numbers by editing the VERSION file (for big changes only).
"""
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
base = (root / "VERSION").read_text().strip()
if not re.fullmatch(r"\d+\.\d+", base):
    sys.exit("VERSION file must look like 1.0")
build = int(sys.argv[1]) if len(sys.argv) > 1 else 0
version = f"{base}.{build}"
(root / "lead_finder" / "_version.py").write_text(f'__version__ = "{version}"\n')
print(version)
