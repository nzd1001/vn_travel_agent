"""Grounding (factuality) metrics for itinerary evaluation.

Verifies that the places an itinerary names actually exist (via SerpAPI Google
Maps), that the coordinates it claims are close to the real ones, and that the
travel times it states are physically plausible. Deterministic except for the
SerpAPI lookups, which are cached in-process so repeated benchmark runs do not
re-spend quota on the same (name, destination) pair.
"""

import math
import re
import unicodedata
from difflib import SequenceMatcher
from statistics import median

from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search

# Fuzzy-match threshold between itinerary activity name and SerpAPI result title
NAME_MATCH_THRESHOLD = 0.6
# Fallback urban travel speed, same assumption as travel_times_node's haversine fallback
FALLBACK_SPEED_KMH = 25.0
# A claimed travel time counts as realistic if within this factor of the estimate…
REALISM_FACTOR = 2.0
# …or within this absolute slack (short hops are noisy)
REALISM_ABS_SLACK_MIN = 10.0

# (normalized name, normalized destination) -> SerpAPI local_result dict or None
_verification_cache: dict[tuple[str, str], dict | None] = {}


def _strip_diacritics(text: str) -> str:
    """Remove Vietnamese diacritics and fold đ/Đ to d/D for ASCII comparison."""
    normalized = unicodedata.normalize("NFD", text)
    stripped = "".join(c for c in normalized if unicodedata.category(c) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D")


def _normalize(text: str) -> str:
    """Lowercase, diacritic-strip, and trim text for fuzzy name matching."""
    return _strip_diacritics(str(text)).casefold().strip()


# Generic place-type words (vi + en) stripped before core-name comparison so
# "My Khe Beach" matches "Bãi biển Mỹ Khê" despite different type words.
_GENERIC_TOKENS = {
    # vi
    "nha", "hang", "quan", "tiem", "cho", "bai", "bien", "cau", "chua", "den",
    "bao", "tang", "khach", "san", "cong", "vien", "nui", "doi", "ho", "song",
    "pho", "duong", "lang", "co",
    # en
    "the", "a", "an", "of", "restaurant", "cafe", "coffee", "beach", "market",
    "bridge", "pagoda", "temple", "museum", "hotel", "resort", "park",
    "mountain", "mountains", "hill", "hills", "lake", "river", "street",
    "village", "old", "town", "ancient",
}


def _core_tokens(norm: str) -> list[str]:
    """Drop generic place-type words, keeping the distinctive name tokens."""
    toks = [t for t in re.split(r"\W+", norm) if t]
    core = [t for t in toks if t not in _GENERIC_TOKENS]
    return core or toks  # all-generic names ("Chùa Cầu") keep full token list


def _name_match_score(a: str, b: str) -> float:
    """Return a 0–1 similarity score between two place names (diacritic-insensitive)."""
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    score = SequenceMatcher(None, na, nb).ratio()
    ca, cb = " ".join(_core_tokens(na)), " ".join(_core_tokens(nb))
    if ca and cb:
        if ca in cb or cb in ca:
            return 1.0
        score = max(score, SequenceMatcher(None, ca, cb).ratio())
    return score


def _detect_hl(text: str) -> str:
    """Vietnamese diacritics in the name → query in vi, else en — so SerpAPI
    returns the place title in the same language as the itinerary's name."""
    return "vi" if _strip_diacritics(text) != text else "en"


def verify_place(name: str, destination: str) -> dict | None:
    """Look up a place on Google Maps and return its SerpAPI record if the
    top result's title fuzzy-matches the requested name. None = unverified."""
    key = (_normalize(name), _normalize(destination))
    if key in _verification_cache:
        return _verification_cache[key]

    result = serpapi_maps_search(name, destination, hl=_detect_hl(name))
    verified = None
    if result is not None:
        title = result.get("title", "")
        if _name_match_score(name, title) >= NAME_MATCH_THRESHOLD:
            verified = result

    _verification_cache[key] = verified
    return verified


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres between two GPS points."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _parse_claimed_minutes(activity: dict) -> float | None:
    travel_str = activity.get("travel") or activity.get("transit_note") or ""
    m = re.search(r"(\d+)\s*(?:phút|min)", str(travel_str), re.IGNORECASE)
    return float(m.group(1)) if m else None


def _iter_day_activities(itinerary_json: dict):
    """Yield per-day lists of activities in itinerary order."""
    for day in itinerary_json.get("days", []):
        acts = [
            act
            for section in day.get("sections", [])
            for act in section.get("activities", [])
        ]
        yield acts


def compute_grounding_metrics(itinerary_json: dict, destination: str) -> dict:
    """Compute place verification rate, coordinate error, and travel-time realism.

    Returns:
        place_verification_rate: fraction of named activities found on Google Maps
        median_coord_error_km: median haversine error between claimed and real
            coords (None if no activity had both claimed and verified coords)
        travel_time_realism_pct: fraction of claimed travel times within
            REALISM_FACTOR× (or REALISM_ABS_SLACK_MIN) of a haversine estimate
            (None if no claimed travel times were checkable)
        n_places_checked: number of activities submitted for verification
    """
    all_acts = [act for acts in _iter_day_activities(itinerary_json) for act in acts]
    named_acts = [a for a in all_acts if str(a.get("name", "")).strip()]

    verified_count = 0
    coord_errors: list[float] = []

    for act in named_acts:
        record = verify_place(act["name"], destination)
        if record is None:
            continue
        verified_count += 1

        gps = record.get("gps_coordinates") or {}
        real_lat, real_lng = gps.get("latitude"), gps.get("longitude")
        claimed_lat, claimed_lng = act.get("lat"), act.get("lng")
        if None not in (real_lat, real_lng, claimed_lat, claimed_lng):
            coord_errors.append(
                haversine_km(claimed_lat, claimed_lng, real_lat, real_lng)
            )

    realistic = 0
    checked_legs = 0
    for acts in _iter_day_activities(itinerary_json):
        for prev, curr in zip(acts, acts[1:]):
            claimed = _parse_claimed_minutes(curr)
            if claimed is None:
                continue
            if None in (prev.get("lat"), prev.get("lng"), curr.get("lat"), curr.get("lng")):
                continue
            dist = haversine_km(prev["lat"], prev["lng"], curr["lat"], curr["lng"])
            estimate = dist / FALLBACK_SPEED_KMH * 60.0
            checked_legs += 1
            lo = estimate / REALISM_FACTOR - REALISM_ABS_SLACK_MIN
            hi = estimate * REALISM_FACTOR + REALISM_ABS_SLACK_MIN
            if lo <= claimed <= hi:
                realistic += 1

    return {
        "place_verification_rate": (
            verified_count / len(named_acts) if named_acts else 0.0
        ),
        "median_coord_error_km": median(coord_errors) if coord_errors else None,
        "travel_time_realism_pct": (
            realistic / checked_legs if checked_legs else None
        ),
        "n_places_checked": len(named_acts),
    }
