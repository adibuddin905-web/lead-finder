import json

import pytest

from lead_finder.http import HttpClient, HttpError
from lead_finder.providers import ProviderError
from lead_finder.providers.gplaces import GooglePlacesProvider, hints_from_google
from lead_finder.providers.osm import OSMProvider, hints_from_tags
from lead_finder.website import SiteReader, domain_of, html_to_text


def test_http_retries_then_succeeds_and_backs_off():
    seq = [(503, {}, b""), (429, {"Retry-After": "2"}, b""), (200, {}, b'{"a":1}')]
    sleeps = []
    h = HttpClient(transport=lambda *a: seq.pop(0), sleep=sleeps.append)
    assert h.get_json("https://example.com/x") == {"a": 1} and len(sleeps) >= 2


def test_http_gives_friendly_errors():
    h = HttpClient(transport=lambda *a: (403, {}, b""), sleep=lambda s: None)
    with pytest.raises(HttpError, match="HTTP 403") as e:
        h.get_json("https://example.com")
    assert e.value.status == 403

    def boom(*a):
        raise OSError("no internet")
    with pytest.raises(HttpError, match="Could not reach"):
        HttpClient(transport=boom, sleep=lambda s: None).get_json("https://example.com")
    with pytest.raises(HttpError, match="not JSON"):
        HttpClient(transport=lambda *a: (200, {}, b"<html>"), sleep=lambda s: None).get_json("https://example.com")


def test_osm_tag_mapping():
    assert "wholesale" in hints_from_tags({"shop": "wholesale"})[0]
    assert "kirana" in hints_from_tags({"shop": "convenience"})[0]
    assert "manufacturer" in hints_from_tags({"craft": "grinder"})[0]
    assert hints_from_tags({"shop": "clothes"})[0] == set()


def test_osm_provider_end_to_end_with_mock(db):
    db.execute("INSERT INTO pins(pincode,office,district,state) VALUES('110006','Sadar','Central Delhi','Delhi')")
    calls = []

    def transport(method, url, headers, data, timeout):
        calls.append(url)
        if "nominatim" in url:
            assert "postalcode=110006" in url and "countrycodes=in" in url
            return 200, {}, b'[{"lat":"28.65","lon":"77.22"}]'
        assert "overpass" in url and b"around" in data
        els = [{"type": "node", "id": 1, "lat": 28.65, "lon": 77.22, "tags": {"name": "Gupta Spices", "shop": "wholesale", "phone": "+91 98111 11111", "addr:street": "Khari Baoli"}},
               {"type": "way", "id": 2, "center": {"lat": 28.6, "lon": 77.2}, "tags": {"shop": "convenience"}},   # no name -> skipped
               {"type": "node", "id": 3, "lat": 28.6, "lon": 77.2, "tags": {"name": "Mehta Kirana", "shop": "convenience"}}]
        return 200, {}, json.dumps({"elements": els}).encode()
    prov = OSMProvider(HttpClient(transport=transport, sleep=lambda s: None), db, 3000)
    res = prov.search("110006", "Delhi")
    assert [c.name for c in res] == ["Gupta Spices", "Mehta Kirana"]
    assert res[0].phone.startswith("+91") and "wholesale" in res[0].hints and "google.com/maps" in res[0].maps_link
    assert db.one("SELECT lat FROM pins WHERE pincode='110006'")["lat"] == 28.65      # geocode remembered
    prov.search("110006")
    assert sum("nominatim" in c for c in calls) == 1


def test_osm_network_failure_becomes_provider_error(db):
    def boom(*a):
        raise OSError("down")
    prov = OSMProvider(HttpClient(transport=boom, sleep=lambda s: None, retries=1), db)
    with pytest.raises(ProviderError):
        prov.search("110006")


def test_google_places_mapping_and_errors():
    h, raw = hints_from_google(["wholesaler", "store"], "Wholesaler")
    assert "wholesale" in h
    assert "kirana" in hints_from_google(["grocery_store"], "Grocery store")[0]
    assert "manufacturer" in hints_from_google([], "Food manufacturer")[0]
    seen = {}

    def transport(method, url, headers, data, timeout):
        seen["key"] = headers.get("X-Goog-Api-Key")
        seen["mask"] = headers.get("X-Goog-FieldMask")
        body = {"places": [{"id": "p1", "displayName": {"text": "Jain Wholesale Mart"}, "types": ["wholesaler"],
                            "primaryTypeDisplayName": {"text": "Wholesaler"}, "formattedAddress": "Delhi 110006",
                            "nationalPhoneNumber": "098111 11111", "googleMapsUri": "https://maps.google.com/?cid=1",
                            "addressComponents": [{"types": ["postal_code"], "longText": "110006"}, {"types": ["locality"], "longText": "Delhi"}]}]}
        return 200, {}, json.dumps(body).encode()
    prov = GooglePlacesProvider(HttpClient(transport=transport, sleep=lambda s: None), "KEY123")
    res = prov.search("110006")
    assert len(res) == 1 and res[0].city == "Delhi" and seen["key"] == "KEY123" and "places.websiteUri" in seen["mask"]
    with pytest.raises(ProviderError, match="missing"):
        GooglePlacesProvider(HttpClient(), "").search("110006")
    bad = GooglePlacesProvider(HttpClient(transport=lambda *a: (403, {}, b""), sleep=lambda s: None), "k")
    with pytest.raises(ProviderError, match="rejected"):
        bad.search("110006")


def test_website_reader_honours_robots_and_extracts_text():
    pages = {"https://ok.example/robots.txt": (404, b""), "https://ok.example": (200, b"<html><title>Gupta</title><script>x()</script><body>Spice wholesale supplier</body></html>"),
             "https://blocked.example/robots.txt": (200, b"User-agent: *\nDisallow: /"), "https://blocked.example": (200, b"secret page")}

    def transport(method, url, headers, data, timeout):
        s, b = pages.get(url, (404, b""))
        return s, {}, b
    r = SiteReader(HttpClient(transport=transport, sleep=lambda s: None))
    assert "spice wholesale supplier" in r.text("ok.example").lower() and "x()" not in r.text("ok.example")
    assert r.text("blocked.example") == ""
    assert r.text("") == "" and domain_of("https://www.Foo.com/a") == "foo.com"
