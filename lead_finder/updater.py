"""In-app updater for the packaged Windows program.

Why it is built this way: Windows will not let a running .exe replace itself. So the update is done by a
SEPARATE helper process:

  1. The app finds the newest *stable* GitHub Release, downloads LeadFinder.exe + its .sha256 file,
     and checks the SHA-256 checksum.
  2. The app copies itself to  %APPDATA%\\LeadFinder\\updater\\LeadFinderUpdater.exe  and starts that copy
     with  --apply-update ... , then quits.
  3. The helper waits for the app to close, BACKS UP the old LeadFinder.exe, puts the new one in its place,
     runs the new one in self-test mode, and only then starts it.
  4. If anything fails, the helper puts the backup back (ROLLBACK) and starts the old version again.
  5. The result is written to update_result.json and shown by the app on the next start.

User data (settings, database, secrets) lives in %APPDATA%\\LeadFinder and is never touched.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import appinfo, paths
from .http import HttpClient, HttpError


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------- versions
def parse_version(v: str):
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", v or "")
    if not m:
        raise ValueError(f"Not a version number: {v!r}")
    return tuple(int(x) for x in m.groups())


def is_newer(latest: str, current: str) -> bool:
    try:
        cur = parse_version(current)
    except ValueError:      # development build "0.0.0-dev"
        return True
    return parse_version(latest) > cur


@dataclass
class ReleaseInfo:
    tag: str
    version: str
    notes: str
    exe_url: str
    sha_url: str
    size: int = 0
    api_digest: str = ""


def check_latest(http: HttpClient, api_url=None) -> ReleaseInfo:
    """Look up the latest STABLE release (GitHub's 'latest' endpoint ignores drafts and pre-releases)."""
    try:
        data = http.get_json(api_url or appinfo.LATEST_RELEASE_API, {"Accept": "application/vnd.github+json"})
    except HttpError as e:
        if e.status == 404:
            raise UpdateError("No release has been published yet.")
        raise UpdateError(f"Could not check for updates: {e}")
    if data.get("draft") or data.get("prerelease"):
        raise UpdateError("The newest release is not a stable release yet.")
    assets = {a.get("name"): a for a in data.get("assets", [])}
    exe, sha = assets.get(appinfo.EXE_NAME), assets.get(appinfo.CHECKSUM_NAME)
    if not exe or not sha:
        raise UpdateError("The newest release is missing LeadFinder.exe or its checksum file, so it was not used.")
    try:
        parse_version(data.get("tag_name", ""))
    except ValueError:
        raise UpdateError("The newest release has an unreadable version number.")
    return ReleaseInfo(tag=data["tag_name"], version=data["tag_name"].lstrip("v"), notes=data.get("body") or "",
                       exe_url=exe["browser_download_url"], sha_url=sha["browser_download_url"],
                       size=int(exe.get("size") or 0), api_digest=(exe.get("digest") or ""))


# ---------------------------------------------------------------- download + verify
def sha256_of(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_checksum_file(text: str) -> str:
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text or "")
    if not m:
        raise UpdateError("The checksum file is not valid.")
    return m.group(1).lower()


def download(http: HttpClient, info: ReleaseInfo, dest_dir=None, progress=None) -> Path:
    """Download the new EXE and verify its checksum. Returns the verified file path."""
    dest_dir = Path(dest_dir or paths.updates_dir())
    dest_dir.mkdir(parents=True, exist_ok=True)
    part = dest_dir / (appinfo.EXE_NAME + ".part")
    final = dest_dir / f"LeadFinder-{info.version}.exe"
    try:
        expected = parse_checksum_file(http.get_text(info.sha_url, timeout=30))
    except HttpError as e:
        raise UpdateError(f"Could not download the checksum file: {e}")
    if info.api_digest.startswith("sha256:") and info.api_digest[7:].lower() != expected:
        raise UpdateError("The checksum file does not match GitHub's own record. The update was cancelled.")
    h = hashlib.sha256()
    try:
        status, _, body = http.request("GET", info.exe_url, timeout=600)   # followed redirects handled by urllib
    except HttpError as e:
        raise UpdateError(f"Download failed: {e}")
    total = len(body)
    with open(part, "wb") as f:
        for i in range(0, total, 1 << 20):
            chunk = body[i:i + (1 << 20)]
            f.write(chunk)
            h.update(chunk)
            if progress:
                progress(min(total, i + len(chunk)), total)
    if h.hexdigest() != expected:
        part.unlink(missing_ok=True)
        raise UpdateError("The downloaded file is damaged (checksum mismatch). Nothing was changed.")
    if total < 1_000_000 and not os.environ.get("LEADFINDER_TEST"):
        part.unlink(missing_ok=True)
        raise UpdateError("The downloaded file is too small to be the program. Nothing was changed.")
    os.replace(part, final)
    return final


# ---------------------------------------------------------------- start the helper
def _fresh_env():
    """PyInstaller one-file programs must start the next copy as a brand-new, independent process."""
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def launch_helper(new_exe: Path, expected_version: str) -> None:
    """Copy this program to a helper location and start it to perform the swap. The caller must then exit."""
    if not is_frozen():
        raise UpdateError("Updates only work in the installed LeadFinder.exe, not when running from source.")
    target = Path(sys.executable)
    helper_dir = paths.sub("updater")
    helper = helper_dir / "LeadFinderUpdater.exe"
    shutil.copy2(target, helper)
    args = [str(helper), "--apply-update", "--target", str(target), "--new", str(new_exe),
            "--pid", str(os.getpid()), "--version", expected_version, "--home", str(paths.data_dir())]
    flags = 0
    if sys.platform.startswith("win"):
        flags = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    subprocess.Popen(args, close_fds=True, creationflags=flags, cwd=str(helper_dir), env=_fresh_env())


# ---------------------------------------------------------------- the helper itself
def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32  # type: ignore[attr-defined]
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = wintypes.DWORD()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259                # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        # a zombie counts as gone
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split(")")[-1].split()[0] == "Z":
                    return False
        except OSError:
            pass
        return True
    except OSError:
        return False


def _replace_with_retry(src, dst, tries=40, delay=0.5):
    last = None
    for _ in range(tries):
        try:
            os.replace(src, dst)
            return
        except OSError as e:     # antivirus or Windows may hold the file for a moment
            last = e
            time.sleep(delay)
    raise OSError(f"Could not replace the program file: {last}")


def run_selftest(exe, expected_version, timeout=120) -> tuple:
    out = Path(str(exe) + ".selftest.json")
    out.unlink(missing_ok=True)
    try:
        r = subprocess.run([str(exe), "--selftest", "--out", str(out)], timeout=timeout, env=_fresh_env(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError) as e:
        return False, f"self-test could not run: {e}"
    try:
        data = json.loads(out.read_text("utf-8"))
    except (OSError, ValueError):
        return False, f"self-test produced no result (exit code {r.returncode})"
    finally:
        out.unlink(missing_ok=True)
    if r.returncode != 0 or not data.get("ok"):
        return False, f"self-test failed: {data.get('error', 'unknown')}"
    if expected_version and data.get("version") != expected_version:
        return False, f"new program reports version {data.get('version')}, expected {expected_version}"
    return True, "ok"


def _start_detached(exe):
    if os.environ.get("LEADFINDER_NO_RESTART"):      # used only by the automatic build tests
        return
    flags = 0x00000008 if sys.platform.startswith("win") else 0
    kw = {"creationflags": flags} if sys.platform.startswith("win") else {"start_new_session": True}
    subprocess.Popen([str(exe)], close_fds=True, cwd=str(Path(exe).parent), env=_fresh_env(), **kw)


def apply_update(target, new_exe, pid, expected_version, home=None, wait_seconds=90,
                 selftest=run_selftest, start=_start_detached, log=print) -> dict:
    """Swap the program file safely. Returns the result dict (also written to update_result.json)."""
    if home:
        os.environ["LEADFINDER_HOME"] = str(home)
    target, new_exe = Path(target), Path(new_exe)
    result = {"ok": False, "version": expected_version, "rolled_back": False, "error": "", "time": time.time()}
    backup = None
    try:
        deadline = time.time() + wait_seconds
        while _pid_alive(int(pid)) and time.time() < deadline:
            time.sleep(0.3)
        if _pid_alive(int(pid)):
            raise UpdateError("The old program did not close in time.")
        if not new_exe.exists():
            raise UpdateError("The downloaded update file is missing.")
        # 1. backup
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = paths.backups_dir() / f"LeadFinder-{stamp}.exe.bak"
        shutil.copy2(target, backup)
        log(f"backup -> {backup}")
        # 2. replace (copy next to target first so the final step is one atomic rename)
        staged = target.with_name(target.name + ".new")
        shutil.copy2(new_exe, staged)
        _replace_with_retry(staged, target)
        # 3. test the new program before starting it for real
        ok, why = selftest(target, expected_version)
        if not ok:
            raise UpdateError(why)
        result["ok"] = True
    except Exception as e:  # ANY failure -> roll back
        result["error"] = str(e)
        log(f"update failed: {e}")
        if backup and backup.exists():
            try:
                _replace_with_retry_copy(backup, target)
                result["rolled_back"] = True
                log("rolled back to the previous version")
            except Exception as e2:
                result["error"] += f" | rollback problem: {e2}"
        try:
            target.with_name(target.name + ".new").unlink(missing_ok=True)
        except OSError:
            pass
    paths.update_result_path().write_text(json.dumps(result), "utf-8")
    if result["ok"]:
        _prune_backups()
        new_exe.unlink(missing_ok=True)
    try:
        if result["ok"] or result["rolled_back"]:
            start(target)
    except Exception as e:
        log(f"could not restart: {e}")
    return result


def _replace_with_retry_copy(backup, target):
    tmp = target.with_name(target.name + ".restore")
    shutil.copy2(backup, tmp)
    _replace_with_retry(tmp, target)


def _prune_backups(keep=3):
    files = sorted(paths.backups_dir().glob("LeadFinder-*.exe.bak"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files[keep:]:
        f.unlink(missing_ok=True)


def read_update_result(clear=True):
    p = paths.update_result_path()
    try:
        data = json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if clear:
        p.unlink(missing_ok=True)
    return data
