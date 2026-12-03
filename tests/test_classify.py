from lead_finder.classify import classify, VERIFIED_WHOLESALER, VERIFIED_DISTRIBUTOR, KIRANA, GROCERY_WHOLESALER, \
    FMCG_DISTRIBUTOR, MANUFACTURER, UNCERTAIN
from lead_finder.config import TARGET_CATEGORIES
from lead_finder.models import Candidate

EXC = ["tonguebite", "big master"]


def C(name, hints=(), **kw):
    return Candidate(source="t", source_id=name, name=name, hints=set(hints), raw_categories=list(kw.pop("raw", [])), **kw)


def test_own_brand_never_saved_even_with_wholesale_words():
    r = classify(C("TongueBite Spice Wholesaler and Distributor", {"wholesale"}, address="x", phone="9811111111"),
                 TARGET_CATEGORIES, EXC, "")
    assert r.category == MANUFACTURER and not r.qualified and r.section == "rejected"


def test_brand_with_wholesale_words_in_name_only_is_not_verified():
    r = classify(C("Royal Masala Foods Wholesale Supplier", set(), address="x", phone="9811111111"), TARGET_CATEGORIES, EXC, "")
    assert not r.qualified and r.section == "review"


def test_category_alone_is_not_enough():
    r = classify(C("Ram Lal & Sons", {"wholesale"}, address="Chandni Chowk"), TARGET_CATEGORIES, EXC, "")
    assert not r.qualified and r.category == UNCERTAIN and r.section == "review"


def test_wholesaler_verified_with_category_plus_name_plus_address():
    r = classify(C("Gupta Spice Wholesalers", {"wholesale"}, address="Khari Baoli", raw=["shop=wholesale"]), TARGET_CATEGORIES, EXC, "")
    assert r.qualified and r.category == VERIFIED_WHOLESALER and r.section == "verified"
    assert "shop=wholesale" in r.evidence


def test_distributor_and_fmcg_and_grocery_variants():
    assert classify(C("Jain Distributors", {"wholesale"}, phone="9811111111"), TARGET_CATEGORIES, EXC, "").category == VERIFIED_DISTRIBUTOR
    assert classify(C("Shree FMCG Distributors", {"wholesale"}, phone="9811111111"), TARGET_CATEGORIES, EXC, "").category == FMCG_DISTRIBUTOR
    assert classify(C("Mohan Grocery Wholesale", {"wholesale", "kirana"}, phone="9811111111"), TARGET_CATEGORIES, EXC, "").category == GROCERY_WHOLESALER


def test_website_text_can_provide_the_second_signal():
    c = C("Agarwal Traders", {"wholesale"}, address="Delhi", website="agarwal.example")
    assert not classify(c, TARGET_CATEGORIES, EXC, "").qualified
    assert classify(c, TARGET_CATEGORIES, EXC, "we are a spice wholesale supplier to retailers").qualified


def test_manufacturer_by_category_or_website_is_rejected_not_listed():
    r = classify(C("Sunrise Foods Pvt Ltd", {"manufacturer"}, address="x"), TARGET_CATEGORIES, EXC, "")
    assert r.category == MANUFACTURER and r.section == "rejected"
    r = classify(C("Spice Valley", {"wholesale"}, address="x", website="s.example"), TARGET_CATEGORIES, EXC,
                 "we are a leading manufacturer of masala. our own brand. add to cart")
    assert r.category == MANUFACTURER and not r.qualified


def test_manufacturer_with_independent_distribution_evidence_goes_to_review_only():
    r = classify(C("Spice Valley", {"wholesale"}, address="x", website="s.example"), TARGET_CATEGORIES, EXC,
                 "we manufacture masala. we are also authorised distributor of multiple brands")
    assert r.section == "review" and not r.qualified


def test_kirana_needs_a_location_and_no_wholesale_claims():
    assert classify(C("Verma General Store", {"kirana"}, address="Lane 4"), TARGET_CATEGORIES, EXC, "").category == KIRANA
    assert classify(C("Verma General Store", {"kirana"}), TARGET_CATEGORIES, EXC, "").section == "review"


def test_irrelevant_results_are_dropped_and_missing_website_is_not_penalised():
    r = classify(C("City Dental Clinic", set(), address="x"), TARGET_CATEGORIES, EXC, "")
    assert r.section == "rejected" and not r.qualified
    ok = classify(C("Gupta Wholesale Mart", {"wholesale"}, address="x"), TARGET_CATEGORIES, EXC, "")
    assert ok.qualified          # no website, still fine


def test_category_switched_off_in_settings():
    r = classify(C("Verma General Store", {"kirana"}, address="x"), [c for c in TARGET_CATEGORIES if c != KIRANA], EXC, "")
    assert not r.qualified and r.section == "rejected"


def test_closed_business_not_saved():
    r = classify(C("Gupta Wholesale", {"wholesale"}, address="x", permanently_closed=True), TARGET_CATEGORIES, EXC, "")
    assert not r.qualified
