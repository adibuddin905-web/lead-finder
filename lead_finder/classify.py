"""Business verification and classification (spec section 13).

Rules in plain words:
* A business is NEVER marked verified from its name / SEO words alone.
* VERIFIED needs: (1) a real category from the data source (e.g. "Wholesaler"),
  (2) wording in the name or on its own website that supports wholesale/distribution,
  (3) a public address/location or public contact.
* Brands / manufacturers are rejected unless they also show independent distribution evidence;
  then they go to the review list, never to the verified list.
* Anything unclear goes to "UNCERTAIN - NEEDS REVIEW". Irrelevant results are dropped.
"""
import re
from dataclasses import dataclass

VERIFIED_WHOLESALER = "VERIFIED WHOLESALER"
VERIFIED_DISTRIBUTOR = "VERIFIED DISTRIBUTOR"
KIRANA = "KIRANA / RETAIL STORE"
GROCERY_WHOLESALER = "GROCERY WHOLESALER"
FMCG_DISTRIBUTOR = "FMCG DISTRIBUTOR"
MANUFACTURER = "MANUFACTURER / BRAND"
UNCERTAIN = "UNCERTAIN - NEEDS REVIEW"

SECTION = {VERIFIED_WHOLESALER: "verified", VERIFIED_DISTRIBUTOR: "verified", GROCERY_WHOLESALER: "verified",
           FMCG_DISTRIBUTOR: "verified", KIRANA: "kirana", UNCERTAIN: "review", MANUFACTURER: "rejected"}

_WH = re.compile(r"\b(wholesal\w*|distribut\w*|stockist\w*|bulk|trader\w*|traders|dealer\w*|suppl(?:y|ier)\w*)\b", re.I)
_WH_STRICT = re.compile(r"\b(wholesal\w*|distribut\w*|stockist\w*|bulk (?:supply|supplier|orders?|buyers?))\b", re.I)
_DIST = re.compile(r"\b(distribut\w*|stockist\w*|c\s*&\s*f\s*a|super stockist)\b", re.I)
_FMCG = re.compile(r"\bfmcg\b", re.I)
_GROCERY = re.compile(r"\b(grocer\w*|kirana|provision\w*|general store|kiryana|ration)\b", re.I)
_MFG_WEB = re.compile(
    r"(we (?:are|is) (?:a |an )?(?:leading )?manufactur\w*|manufacturer(?:s)? (?:of|and exporter)|our (?:own )?brand|"
    r"our (?:products|range) (?:are|is) (?:available|sold)|we manufacture|manufacturing unit|add to cart|shop now|"
    r"buy online|our factory|processing unit)", re.I)
_THIRD_PARTY_DIST = re.compile(
    r"(authori[sz]ed (?:distributor|stockist)|distributor (?:of|for)|stockist (?:of|for)|dealers? (?:of|in) (?:all|various|multiple)|"
    r"all (?:major )?brands|multiple brands|various brands|leading brands)", re.I)
_BRAND_NAME = re.compile(r"\b(foods?|masala|spices?|pvt|private|ltd|limited|industries|mills|exports?)\b", re.I)


@dataclass
class Result:
    category: str
    section: str          # verified / kirana / review / rejected
    evidence: str
    qualified: bool       # counts toward the daily limit and goes to the main lists


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def is_excluded_name(name, excluded):
    n = _norm(name)
    return any(x and x in n for x in excluded)


def classify(c, target_categories, excluded_names, site_text="") -> Result:
    name = _norm(c.name)
    text = _norm(site_text)
    ev = []

    if is_excluded_name(c.name, excluded_names):
        return Result(MANUFACTURER, "rejected", "Matches an excluded name (your own brand / company).", False)
    if c.permanently_closed:
        return Result(UNCERTAIN, "rejected", "Listed as closed.", False)

    hints = set(c.hints)
    cat_txt = ", ".join(c.raw_categories[:3])
    strong_wh = "wholesale" in hints or "distributor" in hints
    name_wh = bool(_WH_STRICT.search(name))
    name_wh_weak = bool(_WH.search(name))
    web_wh = bool(text and _WH_STRICT.search(text))
    web_mfg = bool(text and _MFG_WEB.search(text))
    web_3p = bool(text and _THIRD_PARTY_DIST.search(text))
    has_loc = bool(c.address or (c.lat and c.lon) or c.maps_link)
    has_contact = bool(c.phone or c.website)

    if "wholesale" in hints:
        ev.append(f"Source category: {cat_txt or 'wholesale'}")
    elif cat_txt:
        ev.append(f"Source category: {cat_txt}")
    if name_wh:
        ev.append("Name mentions wholesale/distribution (supporting signal only)")
    if web_wh:
        ev.append("Own website mentions wholesale/distribution")
    if c.website:
        ev.append("Official website listed")
    if c.address:
        ev.append("Public address listed")
    if c.phone:
        ev.append("Public phone listed")

    # ---- manufacturers / brands ----
    mfg = "manufacturer" in hints or web_mfg
    if mfg:
        if strong_wh and web_3p:
            ev.append("Shows manufacturer wording AND independent distribution wording - check by hand")
            return Result(UNCERTAIN, "review", "; ".join(ev), False)
        why = "Source lists it as a manufacturer" if "manufacturer" in hints else "Website describes it as a manufacturer/brand"
        return Result(MANUFACTURER, "rejected", why + "; no independent distribution evidence.", False)

    # ---- wholesale / distribution ----
    if strong_wh:
        if (name_wh or web_wh) and (has_loc or has_contact):
            if _FMCG.search(name) or _FMCG.search(text):
                cat = FMCG_DISTRIBUTOR
            elif "distributor" in hints or _DIST.search(name) or (text and _DIST.search(text)):
                cat = VERIFIED_DISTRIBUTOR
            elif "kirana" in hints or _GROCERY.search(name) or (text and _GROCERY.search(text)):
                cat = GROCERY_WHOLESALER
            else:
                cat = VERIFIED_WHOLESALER
            if cat not in target_categories:
                return Result(cat, "rejected", "Category switched off in Settings.", False)
            return Result(cat, SECTION[cat], "; ".join(ev), True)
        ev.append("Only one kind of evidence (category) - needs a human check")
        return Result(UNCERTAIN, "review", "; ".join(ev), False)

    # ---- kirana / retail ----
    if hints & {"kirana", "supermarket", "spice_shop"} and not (name_wh or web_wh):
        if has_loc:
            if KIRANA not in target_categories:
                return Result(KIRANA, "rejected", "Category switched off in Settings.", False)
            return Result(KIRANA, "kirana", "; ".join(ev), True)
        return Result(UNCERTAIN, "review", "; ".join(ev + ["No public address"]), False)

    # ---- name/website sounds relevant but the source category gives no support ----
    if name_wh or web_wh or (name_wh_weak and (_BRAND_NAME.search(name) or hints)):
        if _BRAND_NAME.search(name) and not (c.address or c.phone):
            return Result(UNCERTAIN, "review", "; ".join(ev + ["Name looks like a brand; no category evidence"]), False)
        return Result(UNCERTAIN, "review", "; ".join(ev + ["Wording only, no category evidence"]), False)

    return Result(UNCERTAIN, "rejected", "Not relevant (no wholesale / grocery evidence).", False)
