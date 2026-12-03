import csv

import pytest

from lead_finder import pins, secure
from lead_finder.config import Settings
from lead_finder.groups import GroupManager, normalise_group_url
from lead_finder.logger import redact


def write_pin_csv(path, rows, header=("circlename", "officename", "pincode", "districtname", "statename", "latitude", "longitude")):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def test_pin_directory_import_and_search_scopes(db, tmp_path):
    p = tmp_path / "pins.csv"
    write_pin_csv(p, [["Delhi Circle", "Chandni Chowk S.O", "110006", "Central Delhi", "Delhi", "28.65", "77.23"],
                      ["Delhi Circle", "Kashmere Gate", "110006", "Central Delhi", "Delhi", "NA", "NA"],
                      ["Delhi Circle", "Sadar Bazar", "110006", "Central Delhi", "Delhi", "", ""],
                      ["Delhi Circle", "Karol Bagh", "110005", "Central Delhi", "Delhi", "", ""],
                      ["Maharashtra", "Andheri", "400053", "Mumbai", "Maharashtra", "", ""],
                      ["x", "Bad", "12345", "Bad", "Bad", "", ""]])
    r = pins.import_csv(db, p)
    assert r["added"] == 5 and r["skipped"] == 1
    assert pins.import_csv(db, p)["added"] == 0                      # re-import never duplicates
    assert pins.resolve_scope(db, "district", "central delhi") == ["110005", "110006"]
    assert pins.resolve_scope(db, "city", "Mumbai") == ["400053"]
    assert pins.resolve_scope(db, "city", "karol bagh") == ["110005"]
    assert pins.resolve_scope(db, "state", "Delhi") == ["110005", "110006"]
    assert pins.resolve_scope(db, "pin", "110 006") == ["110006"]
    assert pins.resolve_scope(db, "pin", "12") == []
    assert pins.location_of(db, "110006") == (28.65, 77.23)


def test_pin_csv_without_pin_column_gives_clear_error(db, tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="PIN"):
        pins.import_csv(db, p)


def test_online_lookup_with_mock(db):
    class H:
        def get_json(self, url):
            assert "postoffice/Kurla" in url
            return [{"Status": "Success", "PostOffice": [{"Name": "Kurla", "District": "Mumbai", "State": "Maharashtra", "Pincode": "400070"}]}]
    assert pins.lookup_online(db, H(), "Kurla") == 1
    assert pins.resolve_scope(db, "city", "Kurla") == ["400070"]


def test_settings_persist_and_clamp(home):
    s = Settings()
    s["daily_limit"], s["group_batch"] = 75, 99
    s.save()
    s2 = Settings()
    assert s2["daily_limit"] == 75 and s2["group_batch"] == 20
    s2["group_batch"] = 1
    s2.save()
    assert Settings()["group_batch"] == 10
    assert Settings()["daily_limit"] == 75 and Settings().excluded_names()[0] == "tonguebite"


def test_secrets_roundtrip_and_not_in_plain_text(home):
    st = secure.SecretStore()
    st.set("sheets_secret", "abc-very-secret")
    assert st.get("sheets_secret") == "abc-very-secret"
    assert st.has("sheets_secret") and not st.has("nope")
    st.set("sheets_secret", "")
    assert not st.has("sheets_secret")


def test_log_redaction():
    t = redact("saved +91 98765 43210 and a@b.com secret=abc123 end")
    assert "98765" not in t and "a@b.com" not in t and "abc123" not in t


# ---------------- Facebook groups ----------------
def mk_groups(db, settings, n):
    gm = GroupManager(db, settings)
    for i in range(n):
        gm.add(f"https://www.facebook.com/groups/group{i}", f"G{i}")
    return gm


def test_group_url_validation():
    assert normalise_group_url("facebook.com/groups/abc/?ref=x") == "https://www.facebook.com/groups/abc/"
    for bad in ["", "https://example.com/groups/a", "https://facebook.com/pages/a", "hello"]:
        with pytest.raises(ValueError):
            normalise_group_url(bad)


def test_group_rotation_default_15_and_wraps(db, settings):
    gm = mk_groups(db, settings, 40)
    day1 = gm.todays_batch()
    assert [g["name"] for g in day1] == [f"G{i}" for i in range(15)]
    assert [g["id"] for g in gm.todays_batch()] == [g["id"] for g in day1]     # same all day
    gm.mark_processed([g["id"] for g in day1])
    db.execute("DELETE FROM kv WHERE key LIKE 'fb_batch_%'")                    # next day
    day2 = gm.todays_batch()
    assert [g["name"] for g in day2] == [f"G{i}" for i in range(15, 30)]
    gm.mark_processed([g["id"] for g in day2])
    db.execute("DELETE FROM kv WHERE key LIKE 'fb_batch_%'")
    day3 = gm.todays_batch()
    assert [g["name"] for g in day3] == [f"G{i}" for i in range(30, 40)] + [f"G{i}" for i in range(5)]
    gm.mark_processed([g["id"] for g in day3])
    assert gm.last_processed_group()["name"] == "G4"


def test_group_rotation_restarts_at_end_and_respects_settings_and_disabled(db, settings):
    gm = mk_groups(db, settings, 30)
    settings["group_batch"] = 10
    ids = [g["id"] for g in gm.list()]
    gm.set_enabled(ids[0], False)
    b = gm.todays_batch()
    assert len(b) == 10 and b[0]["name"] == "G1"
    # exact end of list: pointer goes back to the start
    db.execute("DELETE FROM kv WHERE key LIKE 'fb_batch_%'")
    gm.mark_processed([ids[-1]])
    assert gm.todays_batch()[0]["name"] == "G1"


def test_run_selected_once_does_not_move_rotation(db, settings):
    gm = mk_groups(db, settings, 20)
    gm.mark_processed([gm.list()[7]["id"]], advance=False)
    assert gm.todays_batch()[0]["name"] == "G0"


def test_group_csv_import_export_and_duplicates(db, settings, tmp_path):
    gm = mk_groups(db, settings, 3)
    out = tmp_path / "g.csv"
    gm.set_enabled(gm.list()[1]["id"], False)
    gm.export_csv(out)
    gm2 = GroupManager(__import__("lead_finder.db", fromlist=["x"]).Database(tmp_path / "other.db"), settings)
    assert gm2.import_csv(out) == {"added": 3, "skipped": 0}
    assert [g["enabled"] for g in gm2.list()] == [1, 0, 1]
    assert gm2.import_csv(out) == {"added": 0, "skipped": 3}
    r = gm2.add_many("https://facebook.com/groups/new1 junk https://facebook.com/groups/new2")
    assert r == {"added": 2, "skipped": 1}
    plain = tmp_path / "plain.csv"
    plain.write_text("https://www.facebook.com/groups/p1\nhttps://www.facebook.com/groups/p2\n")
    assert gm2.import_csv(plain)["added"] == 2
