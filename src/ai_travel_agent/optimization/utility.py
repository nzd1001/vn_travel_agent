"""Deterministic, intent-conditioned utility scoring for POIs and restaurants.

No embeddings, no API calls — pure functions over card metadata so the OP-TW
objective is reproducible and unit-testable.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class UtilityWeights:
    rating: float
    pref: float
    must_have: float


INTENT_WEIGHTS: dict[str, UtilityWeights] = {
    "food":    UtilityWeights(rating=6.0, pref=30.0, must_have=60.0),
    "nature":  UtilityWeights(rating=8.0, pref=24.0, must_have=60.0),
    "culture": UtilityWeights(rating=8.0, pref=24.0, must_have=60.0),
    "beach":   UtilityWeights(rating=8.0, pref=24.0, must_have=60.0),
    "mixed":   UtilityWeights(rating=8.0, pref=20.0, must_have=60.0),
}

# HITL reaction → additive boost (rejected handled upstream by exclusion).
_HITL_BOOST = {"interested": 15.0, None: 0.0}

_MEAL_POLICY = {
    "food":    {"min_lunch": 1, "min_dinner": 1, "extra_food_stops": 2},
    "nature":  {"min_lunch": 1, "min_dinner": 1, "extra_food_stops": 0},
    "culture": {"min_lunch": 1, "min_dinner": 1, "extra_food_stops": 0},
    "beach":   {"min_lunch": 1, "min_dinner": 1, "extra_food_stops": 0},
    "mixed":   {"min_lunch": 1, "min_dinner": 1, "extra_food_stops": 0},
}


def _norm(text: str) -> str:
    nfd = unicodedata.normalize("NFD", str(text))
    stripped = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").casefold().strip()


def _weights(intent: str) -> UtilityWeights:
    return INTENT_WEIGHTS.get(intent, INTENT_WEIGHTS["mixed"])


def tag_overlap(tags: list[str], interests: list[str]) -> float:
    """Fraction of card tags that match any interest token (diacritic-insensitive)."""
    if not tags or not interests:
        return 0.0
    tset = {_norm(t) for t in tags if str(t).strip()}
    iset = {_norm(i) for i in interests if str(i).strip()}
    if not tset or not iset:
        return 0.0
    hits = sum(1 for t in tset if any(t in i or i in t for i in iset))
    return hits / len(tset)


def poi_utility(card: dict, interests: list[str], intent: str,
                hitl_preference: str | None) -> float:
    w = _weights(intent)
    rating = card.get("rating")
    rating_norm = (float(rating) / 5.0) if rating else 0.5  # unknown → neutral
    pref = tag_overlap(card.get("tags") or [], interests or [])
    score = w.rating * rating_norm + w.pref * pref
    if hitl_preference == "must_have" or card.get("is_must_have"):
        score += w.must_have
    else:
        score += _HITL_BOOST.get(hitl_preference, 0.0)
    return max(0.0, score)


def restaurant_utility(card: dict, must_try_dishes: list[str], intent: str) -> float:
    rating = card.get("rating")
    rating_norm = (float(rating) / 5.0) if rating else 0.5
    text_tags = [t for t in ((card.get("tags") or []) + [card.get("cuisine", "")]) if t]
    match = tag_overlap(text_tags, must_try_dishes or [])
    base = 8.0 * rating_norm + 20.0 * match
    if intent == "food":
        base *= 1.5
    return max(0.0, base)


def meal_policy(intent: str) -> dict:
    return dict(_MEAL_POLICY.get(intent, _MEAL_POLICY["mixed"]))
