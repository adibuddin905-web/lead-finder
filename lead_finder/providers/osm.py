"""OpenStreetMap data (Nominatim + Overpass). Free, no key, permitted for this use at low request rates."""
from urllib.parse import quote

from ..http import HttpError
from ..models import Candidate
from . import ProviderError

OVERPASS_URLS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
OVERPASS_URL = OVERPASS_URLS[0]
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


def hints_from_tags(tags: dict):
    hints, raw = set(), []
    shop = tags.get("shop", "")
    if shop:
        raw.append(f"shop={shop}")
    if shop == "wholesale":
        hints.add("wholesale")
    elif shop in ("convenience", "grocery", "general", "variety_store"):
        hints.add("kirana")
    elif shop in ("supermarket", "department_store", "mall"):
        hints.add("supermarket")
    elif shop == "spices":
        hints.add("spice_shop")
    elif shop in ("food", "deli", "farm"):
        hints.add("retail_other")
    if tags.get("wholesale"):
        raw.append(f"wholesale={tags['wholesale']}")
        hints.add("wholesale")
    for k in ("craft", "industrial", "man_made", "office"):
        v = tags.get(k)
        if not v:
            continue
        raw.append(f"{k}={v}")
        if k == "craft" or (k == "industrial" and v in ("food_production", "factory")) or \
                (k == "man_made" and v == "works"):
            hints.add("manufacturer")
    if tags.get("trade") == "wholesale" or tags.get("shop:type") == "wholesale":
        hints.add("wholesale")
    return hints, raw


def candidate_from_element(el: dict, pincode: str, default_city: str):
    tags = el.get("tags") or {}
    name = (tags.get("name") or tags.get("name:en") or "").strip()
    if not name:
        return None
    hints, raw = hints_from_tags(tags)
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    parts = [tags.get(k) for k in ("addr:housenumber", "addr:street", "addr:suburb", "addr:city",
                                   "addr:state", "addr:postcode") if tags.get(k)]
    maps = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}" if lat and lon else ""
    return Candidate(
        source="OpenStreetMap", source_id=f"{el.get('type', 'node')}/{el.get('id')}", name=name,
        hints=hints, raw_categories=raw,
        phone=(tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or "").strip(),
        address=", ".join(parts), website=(tags.get("website") or tags.get("contact:website") or "").strip(),
        maps_link=maps, city=tags.get("addr:city") or default_city, pincode=tags.get("addr:postcode") or pincode,
        lat=lat, lon=lon, description=tags.get("description", ""),
        permanently_closed=tags.get("disused:shop") is not None or tags.get("opening_hours") == "off")


class OSMProvider:
    name = "OpenStreetMap"

    def __init__(self, http, db, radius_m=4000):
        self.http, self.db, self.radius = http, db, radius_m

    def _geocode(self, pincode):
        from .. import pins
        loc = pins.location_of(self.db, pincode)
        if loc:
            return loc
        try:
            data = self.http.get_json(f"{NOMINATIM_URL}?postalcode={quote(pincode)}&countrycodes=in&format=json&limit=1")
        except HttpError as e:
            raise ProviderError(str(e))
        if not data:
            return None
        lat, lon = float(data[0]["lat"]), float(data[0]["lon"])
        self.db.execute("UPDATE pins SET lat=?, lon=? WHERE pincode=? AND lat IS NULL", (lat, lon, pincode))
        return lat, lon

    def search(self, pincode, city_hint=""):
        loc = self._geocode(pincode)
        if not loc:
            return []
        lat, lon = loc
        r = int(self.radius)
        around = f"(around:{r},{lat},{lon})"
        q = (f'[out:json][timeout:45];('
             f'nwr["shop"~"^(wholesale|convenience|grocery|general|variety_store|supermarket|spices)$"]{around};'
             f'nwr["wholesale"]{around};'
             f'nwr["name"~"wholesale|distributor|stockist|traders|agencies",i]["shop"]{around};'
             f');out tags center 200;')
        data, last = None, None
        for url in OVERPASS_URLS:          # if the first free server is busy, try the second one
            try:
                data = self.http.post_form(url, {"data": q}, timeout=80)
                break
            except HttpError as e:
                last = e
        if data is None:
            raise ProviderError(f"The free map servers are busy right now ({last}). Try again in a few minutes, "
                                "or lower the search radius in Settings.")
        out = []
        for el in data.get("elements", []):
            c = candidate_from_element(el, pincode, city_hint)
            if c:
                out.append(c)
        return out
