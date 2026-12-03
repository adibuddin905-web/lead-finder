import hashlib
import json
import os
import stat
import subprocess
import sys
import time

import pytest

from lead_finder import appinfo, paths, updater
from lead_finder.http import HttpClient, HttpError


def fake_exe(path, version, selftest_ok=True, report_version=None):
    """A tiny stand-in program that behaves like LeadFinder.exe for --selftest and for a normal start."""
    result = json.dumps({"ok": selftest_ok, "version": report_version or version, "error": "boom" if not selftest_ok else ""})
    path.write_text(f"""#!/bin/sh
# version={version}
if [ "$1" = "--selftest" ]; then
  echo '{result}' > "$3"
  exit {0 if selftest_ok else 1}
fi
echo started-{version} >> "$(dirname "$0")/started.log"
""")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture()
def env(home, tmp_path):
    if sys.platform.startswith("win"):
        pytest.skip("uses shell-script stand-ins; the real Windows swap is tested by tools/ci_updater_test.py in the build")
    inst = tmp_path / "install"
    inst.mkdir()
    old = fake_exe(inst / "LeadFinder.exe", "1.0.1")
    new = fake_exe(tmp_path / "LeadFinder-1.0.2.exe", "1.0.2")
    # user data that must survive every update
    (paths.data_dir() / "settings.json").write_text('{"daily_limit": 77}')
    return inst, old, new


def starter(log):
    return lambda exe: log.append(open(exe).read().split("version=")[1].split()[0])


def test_successful_update_swaps_backs_up_and_restarts(env):
    inst, old, new = env
    old_text, started = old.read_text(), []
    r = updater.apply_update(old, new, 999999, "1.0.2", start=starter(started), log=lambda m: None)
    assert r["ok"] and not r["rolled_back"]
    assert "version=1.0.2" in old.read_text()                                  # new program in place
    backups = list(paths.backups_dir().glob("LeadFinder-*.exe.bak"))
    assert len(backups) == 1 and backups[0].read_text() == old_text            # old one safely backed up
    assert started == ["1.0.2"]
    assert not new.exists()                                                    # downloaded copy cleaned up
    assert json.loads((paths.data_dir() / "settings.json").read_text())["daily_limit"] == 77   # user data untouched
    assert updater.read_update_result()["ok"] is True and updater.read_update_result() is None
    assert not (inst / "LeadFinder.exe.new").exists()


def test_failed_selftest_rolls_back_to_old_version(env):
    inst, old, new = env
    fake_exe(new, "1.0.2", selftest_ok=False)
    old_text, started = old.read_text(), []
    r = updater.apply_update(old, new, 999999, "1.0.2", start=starter(started), log=lambda m: None)
    assert not r["ok"] and r["rolled_back"] and "boom" in r["error"]
    assert old.read_text() == old_text                                         # exactly the old program again
    assert started == ["1.0.1"]                                                # and it was restarted
    assert updater.read_update_result()["rolled_back"] is True


def test_wrong_version_reported_by_new_program_rolls_back(env):
    inst, old, new = env
    fake_exe(new, "1.0.2", report_version="9.9.9")
    r = updater.apply_update(old, new, 999999, "1.0.2", start=lambda e: None, log=lambda m: None)
    assert not r["ok"] and r["rolled_back"] and "9.9.9" in r["error"]
    assert "version=1.0.1" in old.read_text()


def test_missing_update_file_changes_nothing(env):
    inst, old, new = env
    new.unlink()
    before = old.read_text()
    r = updater.apply_update(old, new, 999999, "1.0.2", start=lambda e: None, log=lambda m: None)
    assert not r["ok"] and old.read_text() == before


def test_replace_failure_midway_rolls_back(env, monkeypatch):
    inst, old, new = env
    before = old.read_text()
    real = updater._replace_with_retry
    calls = {"n": 0}

    def flaky(src, dst, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:               # the swap itself fails (e.g. antivirus lock)
            raise OSError("file is locked")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(updater, "_replace_with_retry", flaky)
    r = updater.apply_update(old, new, 999999, "1.0.2", start=lambda e: None, log=lambda m: None)
    assert not r["ok"] and r["rolled_back"] and old.read_text() == before


def test_helper_waits_for_old_app_to_close(env):
    inst, old, new = env
    p = subprocess.Popen(["sleep", "1.2"])
    t = time.time()
    r = updater.apply_update(old, new, p.pid, "1.0.2", start=lambda e: None, log=lambda m: None)
    p.wait()
    assert r["ok"] and time.time() - t >= 1.0


def test_old_app_never_closing_aborts_safely(env):
    inst, old, new = env
    p = subprocess.Popen(["sleep", "5"])
    before = old.read_text()
    r = updater.apply_update(old, new, p.pid, "1.0.2", wait_seconds=1, start=lambda e: None, log=lambda m: None)
    p.kill()
    assert not r["ok"] and old.read_text() == before


def test_only_three_backups_kept(env):
    inst, old, new = env
    for i in range(5):
        (paths.backups_dir() / f"LeadFinder-2020010{i}-000000.exe.bak").write_text("x")
        os.utime(paths.backups_dir() / f"LeadFinder-2020010{i}-000000.exe.bak", (i + 1, i + 1))
    updater.apply_update(old, new, 999999, "1.0.2", start=lambda e: None, log=lambda m: None)
    assert len(list(paths.backups_dir().glob("*.bak"))) == 3


# ---------- version comparison ----------
def test_versions():
    assert updater.is_newer("1.0.10", "1.0.9") and updater.is_newer("v2.0.0", "1.9.99")
    assert not updater.is_newer("1.0.9", "1.0.9") and not updater.is_newer("1.0.8", "1.0.9")
    assert updater.is_newer("0.0.1", "0.0.0-dev")
    with pytest.raises(ValueError):
        updater.parse_version("latest")


# ---------- GitHub release check + checksum-verified download ----------
EXE_BODY = b"MZ" + b"fake-exe-bytes" * 5000


def release(tag="v1.0.2", **over):
    d = {"tag_name": tag, "draft": False, "prerelease": False, "body": "What's new: faster",
         "assets": [{"name": appinfo.EXE_NAME, "browser_download_url": "https://x/LeadFinder.exe", "size": len(EXE_BODY)},
                    {"name": appinfo.CHECKSUM_NAME, "browser_download_url": "https://x/LeadFinder.exe.sha256", "size": 90}]}
    d.update(over)
    return d


def http_for(rel, body=EXE_BODY, sha=None):
    sha = sha or hashlib.sha256(EXE_BODY).hexdigest()

    def transport(method, url, headers, data, timeout):
        if url == appinfo.LATEST_RELEASE_API:
            if rel is None:
                return 404, {}, b""
            return 200, {}, json.dumps(rel).encode()
        if url.endswith(".sha256"):
            return 200, {}, f"{sha}  LeadFinder.exe\n".encode()
        if url.endswith("LeadFinder.exe"):
            return 200, {}, body
        return 404, {}, b""
    return HttpClient(transport=transport, sleep=lambda s: None)


def test_check_latest_and_download_verified(home):
    info = updater.check_latest(http_for(release()))
    assert info.version == "1.0.2" and updater.is_newer(info.version, "1.0.1") and "faster" in info.notes
    progress = []
    path = updater.download(http_for(release()), info, progress=lambda d, t: progress.append(d))
    assert path.read_bytes() == EXE_BODY and progress[-1] == len(EXE_BODY)
    assert not list(path.parent.glob("*.part"))


def test_corrupted_download_is_rejected(home):
    http = http_for(release(), body=EXE_BODY[:-10] + b"CORRUPTED!")
    info = updater.check_latest(http)
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.download(http, info)
    assert not list(paths.updates_dir().glob("*"))                 # nothing left behind


def test_github_digest_mismatch_cancels(home):
    rel = release()
    rel["assets"][0]["digest"] = "sha256:" + "0" * 64
    http = http_for(rel)
    with pytest.raises(updater.UpdateError, match="GitHub"):
        updater.download(http, updater.check_latest(http))


def test_release_problems_are_explained(home):
    with pytest.raises(updater.UpdateError, match="No release"):
        updater.check_latest(http_for(None))
    with pytest.raises(updater.UpdateError, match="stable"):
        updater.check_latest(http_for(release(prerelease=True)))
    r = release()
    r["assets"].pop()
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.check_latest(http_for(r))
    with pytest.raises(updater.UpdateError, match="version"):
        updater.check_latest(http_for(release(tag="nightly")))


def test_helper_refuses_when_not_packaged(home, tmp_path):
    with pytest.raises(updater.UpdateError, match="installed"):
        updater.launch_helper(tmp_path / "x.exe", "1.0.2")


def test_full_helper_process_end_to_end(env, tmp_path):
    """Runs main.py --apply-update as a real separate process, like the packaged helper does."""
    inst, old, new = env
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = subprocess.run([sys.executable, os.path.join(root, "main.py"), "--apply-update", "--target", str(old),
                           "--new", str(new), "--pid", "999999", "--version", "1.0.2", "--home", str(paths.data_dir())],
                          env={**os.environ, "LEADFINDER_HOME": str(paths.data_dir())}, timeout=60).returncode
    assert code == 0 and "version=1.0.2" in old.read_text()
    for _ in range(50):                                            # new program was started
        if (inst / "started.log").exists():
            break
        time.sleep(0.1)
    assert "started-1.0.2" in (inst / "started.log").read_text()


def test_selftest_command_writes_result(tmp_path):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = tmp_path / "r.json"
    rc = subprocess.run([sys.executable, os.path.join(root, "main.py"), "--selftest", "--out", str(out)], timeout=60).returncode
    data = json.loads(out.read_text())
    assert rc == 0 and data["ok"] and data["version"] == appinfo.VERSION
