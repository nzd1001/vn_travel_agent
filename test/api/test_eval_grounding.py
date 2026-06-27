import math

import pytest

from ai_travel_agent.api import eval_grounding as eg


@pytest.fixture(autouse=True)
def clear_cache():
    eg._verification_cache.clear()
    yield
    eg._verification_cache.clear()


def _serp_result(title, lat=None, lng=None):
    rec = {"title": title}
    if lat is not None:
        rec["gps_coordinates"] = {"latitude": lat, "longitude": lng}
    return rec


def _itinerary(activities_per_day):
    """activities_per_day: list of lists of activity dicts."""
    return {
        "days": [
            {"sections": [{"label": "s", "activities": acts}]}
            for acts in activities_per_day
        ]
    }


# ── name matching ─────────────────────────────────────────────────────────────

def test_name_match_exact():
    assert eg._name_match_score("Chùa Cầu", "Chùa Cầu") == 1.0


def test_name_match_diacritics_insensitive():
    assert eg._name_match_score("Chua Cau", "Chùa Cầu") == 1.0


def test_name_match_substring():
    assert eg._name_match_score("Chùa Cầu", "Chùa Cầu Hội An (Japanese Bridge)") == 1.0


def test_name_match_unrelated_low():
    assert eg._name_match_score("Bãi biển Mỹ Khê", "Nhà thờ Đức Bà") < eg.NAME_MATCH_THRESHOLD


def test_name_match_empty():
    assert eg._name_match_score("", "anything") == 0.0


def test_name_match_core_tokens_cross_type_words():
    # Same core name, different generic type words (en vs vi)
    assert eg._name_match_score("My Khe Beach", "Bãi biển Mỹ Khê") >= eg.NAME_MATCH_THRESHOLD
    assert eg._name_match_score("Han Market", "Chợ Hàn") >= eg.NAME_MATCH_THRESHOLD


def test_name_match_all_generic_falls_back_to_full():
    # "Chùa Cầu" is entirely generic tokens — must not collapse to empty core
    assert eg._name_match_score("Chùa Cầu", "Chùa Cầu") == 1.0
    assert eg._name_match_score("Chùa Cầu", "Nhà thờ Lớn") < eg.NAME_MATCH_THRESHOLD


def test_detect_hl():
    assert eg._detect_hl("Bãi biển Mỹ Khê") == "vi"
    assert eg._detect_hl("Marble Mountains") == "en"
    assert eg._detect_hl("My Khe Beach") == "en"


def test_verify_place_passes_language_matched_hl(monkeypatch):
    seen = {}

    def fake_search(n, d, hl=None):
        seen[n] = hl
        return None

    monkeypatch.setattr(eg, "serpapi_maps_search", fake_search)
    eg.verify_place("Marble Mountains", "Đà Nẵng")
    eg.verify_place("Ngũ Hành Sơn", "Đà Nẵng")
    assert seen == {"Marble Mountains": "en", "Ngũ Hành Sơn": "vi"}


# ── haversine ─────────────────────────────────────────────────────────────────

def test_haversine_zero_distance():
    assert eg.haversine_km(16.06, 108.22, 16.06, 108.22) == 0.0


def test_haversine_known_distance():
    # Hanoi -> Da Nang ≈ 630 km
    d = eg.haversine_km(21.0285, 105.8542, 16.0544, 108.2022)
    assert 600 < d < 660


# ── verify_place + cache ─────────────────────────────────────────────────────

def test_verify_place_match(monkeypatch):
    monkeypatch.setattr(
        eg, "serpapi_maps_search", lambda n, d, hl=None: _serp_result("Chùa Cầu Hội An")
    )
    assert eg.verify_place("Chùa Cầu", "Hội An") is not None


def test_verify_place_mismatch(monkeypatch):
    monkeypatch.setattr(
        eg, "serpapi_maps_search", lambda n, d, hl=None: _serp_result("Totally Different Place")
    )
    assert eg.verify_place("Chùa Cầu", "Hội An") is None


def test_verify_place_no_result(monkeypatch):
    monkeypatch.setattr(eg, "serpapi_maps_search", lambda n, d, hl=None: None)
    assert eg.verify_place("Fictional Pagoda", "Hội An") is None


def test_verify_place_caches(monkeypatch):
    calls = []

    def fake_search(n, d, hl=None):
        calls.append(n)
        return _serp_result("Chùa Cầu")

    monkeypatch.setattr(eg, "serpapi_maps_search", fake_search)
    eg.verify_place("Chùa Cầu", "Hội An")
    eg.verify_place("Chùa Cầu", "Hội An")
    eg.verify_place("chua cau", "hoi an")  # normalized to same key
    assert len(calls) == 1


def test_verify_place_caches_negative(monkeypatch):
    calls = []

    def fake_search(n, d, hl=None):
        calls.append(n)
        return None

    monkeypatch.setattr(eg, "serpapi_maps_search", fake_search)
    eg.verify_place("Nowhere", "Hội An")
    eg.verify_place("Nowhere", "Hội An")
    assert len(calls) == 1


# ── compute_grounding_metrics ─────────────────────────────────────────────────

def test_empty_itinerary():
    m = eg.compute_grounding_metrics({"days": []}, "Hội An")
    assert m == {
        "place_verification_rate": 0.0,
        "median_coord_error_km": None,
        "travel_time_realism_pct": None,
        "n_places_checked": 0,
    }


def test_verification_rate_and_coord_error(monkeypatch):
    real = {"Chùa Cầu": (15.8771, 108.3260)}

    def fake_search(n, d, hl=None):
        if n in real:
            return _serp_result(n, *real[n])
        return None

    monkeypatch.setattr(eg, "serpapi_maps_search", fake_search)

    itin = _itinerary([[
        {"name": "Chùa Cầu", "lat": 15.8771, "lng": 108.3260},
        {"name": "Hallucinated Temple", "lat": 15.0, "lng": 108.0},
    ]])
    m = eg.compute_grounding_metrics(itin, "Hội An")
    assert m["place_verification_rate"] == 0.5
    assert m["n_places_checked"] == 2
    assert m["median_coord_error_km"] == pytest.approx(0.0, abs=1e-6)


def test_coord_error_detects_hallucinated_coords(monkeypatch):
    # Real place but itinerary puts it ~100km away
    monkeypatch.setattr(
        eg, "serpapi_maps_search",
        lambda n, d, hl=None: _serp_result("Chùa Cầu", 15.8771, 108.3260),
    )
    itin = _itinerary([[{"name": "Chùa Cầu", "lat": 16.7771, "lng": 108.3260}]])
    m = eg.compute_grounding_metrics(itin, "Hội An")
    assert m["median_coord_error_km"] == pytest.approx(100.0, rel=0.05)


def test_travel_realism_realistic_leg(monkeypatch):
    monkeypatch.setattr(eg, "serpapi_maps_search", lambda n, d, hl=None: None)
    # ~5 km apart -> estimate ~12 min at 25 km/h; claimed 15 min is realistic
    itin = _itinerary([[
        {"name": "A", "lat": 16.06, "lng": 108.22},
        {"name": "B", "lat": 16.10, "lng": 108.24, "transit_note": "~15 phút lái xe (5 km)"},
    ]])
    m = eg.compute_grounding_metrics(itin, "Đà Nẵng")
    assert m["travel_time_realism_pct"] == 1.0


def test_travel_realism_unrealistic_leg(monkeypatch):
    monkeypatch.setattr(eg, "serpapi_maps_search", lambda n, d, hl=None: None)
    # ~630 km apart but claims 10 minutes
    itin = _itinerary([[
        {"name": "A", "lat": 21.0285, "lng": 105.8542},
        {"name": "B", "lat": 16.0544, "lng": 108.2022, "transit_note": "10 phút"},
    ]])
    m = eg.compute_grounding_metrics(itin, "Đà Nẵng")
    assert m["travel_time_realism_pct"] == 0.0


def test_travel_realism_none_when_no_legs(monkeypatch):
    monkeypatch.setattr(eg, "serpapi_maps_search", lambda n, d, hl=None: None)
    itin = _itinerary([[{"name": "A"}, {"name": "B"}]])  # no coords, no transit notes
    m = eg.compute_grounding_metrics(itin, "Đà Nẵng")
    assert m["travel_time_realism_pct"] is None


def test_unnamed_activities_skipped(monkeypatch):
    monkeypatch.setattr(eg, "serpapi_maps_search", lambda n, d, hl=None: _serp_result("X"))
    itin = _itinerary([[{"name": ""}, {"name": "   "}]])
    m = eg.compute_grounding_metrics(itin, "Huế")
    assert m["n_places_checked"] == 0
    assert m["place_verification_rate"] == 0.0
