"""Google Places API (New) - the permitted, official way to use Google Maps business data.

Needs the user's own API key (Google Cloud, Places API (New) enabled). Stored encrypted.
"""
from ..http import HttpError
from ..models import Candidate
from . import ProviderError

URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.nationalPhoneNumber",
    "places.websiteUri", "places.googleMapsUri", "places.types", "places.primaryType",
    "places.primaryTypeDisplayName", "places.businessStatus", "places.location", "places.addressComponents",
])
QUERIES = ["spice wholesaler", "grocery wholesaler", "kirana store", "FMCG distributor", "food products wholesaler"]


def hints_from_google(types, primary_display: str):
    types = set(types or [])
    disp = (primary_display or "").lower()
    hints, raw = set(), []
    raw.extend(sorted(types))
    if primary_display:
        raw.insert(0, primary_display)
    if "wholesaler" in types or "wholesale" in disp:
        hints.add("wholesale")
    if "distribution" in disp or "distributor" in disp:
        hints.add("distributor")
    if types & {"grocery_store", "convenience_store", "asian_grocery_store", "food_store"} or "kirana" in disp \
            or "grocery" in disp or "provision" in disp:
        hints.add("kirana")
    if "supermarket" in types or "supermarket" in disp or "department store" in disp:
        hints.add("supermarket")
    if "spice" in disp:
        hints.add("spice_shop")
    if "manufacturer" in disp or "factory" in disp or "food_manufacturer" in types or "manufacturer" in types:
        hints.add("manufacturer")
    if "wholesale" in hints and "grocery" in disp:
        hints.add("kirana")
    return hints, raw


def candidate_from_place(p: dict, pincode: str):
    name = ((p.get("displayName") or {}).get("text") or "").strip()
    if not name:
        return None
    hints, raw = hints_from_google(p.get("types"), (p.get("primaryTypeDisplayName") or {}).get("text", ""))
    loc = p.get("location") or {}
    city, pin = "", pincode
    for comp in p.get("addressComponents") or []:
        t = comp.get("types") or []
        if "locality" in t and not city:
            city = comp.get("longText", "")
        if "postal_code" in t:
            pin = comp.get("longText", pin)
    return Candidate(
        source="Google Places", source_id=p.get("id", ""), name=name, hints=hints, raw_categories=raw,
        phone=p.get("nationalPhoneNumber", ""), address=p.get("formattedAddress", ""),
        website=p.get("websiteUri", ""), maps_link=p.get("googleMapsUri", ""), city=city, pincode=pin,
        lat=loc.get("latitude"), lon=loc.get("longitude"),
        permanently_closed=p.get("businessStatus") in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"))


class GooglePlacesProvider:
    name = "Google Places"

    def __init__(self, http, api_key):
        self.http, self.key = http, api_key

    def search(self, pincode, city_hint=""):
        if not self.key:
            raise ProviderError("Google Places API key is missing. Add it in Settings, or switch to OpenStreetMap.")
        seen, out = set(), []
        for q in QUERIES:
            body = {"textQuery": f"{q} in {pincode}, India", "regionCode": "IN", "pageSize": 20}
            try:
                data = self.http.post_json(URL, body, {"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": FIELDS})
            except HttpError as e:
                if e.status in (400, 401, 403):
                    raise ProviderError("Google rejected the API key (check the key and that Places API (New) is enabled).")
                raise ProviderError(str(e))
            for p in data.get("places", []):
                c = candidate_from_place(p, pincode)
                if c and c.source_id not in seen:
                    seen.add(c.source_id)
                    out.append(c)
        return out
