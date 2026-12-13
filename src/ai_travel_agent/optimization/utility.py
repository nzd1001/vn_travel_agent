"""Deterministic utility scoring for POIs and restaurants.

No embeddings, no API calls — pure functions over card metadata so the OP-TW
objective is reproducible and unit-testable.

Personalization is applied at the **research/retrieval** stage (the researchers
search for places matching the traveller's interests, must-have requests, and
learned profile) and at **selection** time through the human-in-the-loop verdicts
encoded below. The utility itself therefore scores generic quality (rating) plus
the user's explicit HITL choice; it does not re-weight by free-text interests
(the candidate pool is already interest-shaped upstream).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UtilityWeights:
    """Weights for the additive POI utility: rating term + must-have boost."""

    rating: float
    must_have: float


# Fixed utility weighting. `must_have` dominates the rating term so a HITL
# must-have always outranks any non-must-have discovery extra.
WEIGHTS = UtilityWeights(rating=8.0, must_have=60.0)

# HITL reaction → additive boost (rejected handled upstream by exclusion).
_HITL_BOOST = {"interested": 15.0, None: 0.0}


def poi_utility(card: dict, hitl_preference: str | None) -> float:
    """Score a POI card: normalized rating plus the HITL verdict boost.

    ``must_have`` (verdict or card flag) adds the dominant boost; ``interested``
    adds a small one. Rejected cards never reach here — excluded upstream.
    """
    rating = card.get("rating")
    rating_norm = (float(rating) / 5.0) if rating else 0.5  # unknown → neutral
    score = WEIGHTS.rating * rating_norm
    if hitl_preference == "must_have" or card.get("is_must_have"):
        score += WEIGHTS.must_have
    else:
        score += _HITL_BOOST.get(hitl_preference, 0.0)
    return max(0.0, score)


def restaurant_utility(card: dict) -> float:
    """Score a restaurant card by normalized rating only (no HITL input)."""
    rating = card.get("rating")
    rating_norm = (float(rating) / 5.0) if rating else 0.5
    return max(0.0, 8.0 * rating_norm)


def meal_policy() -> dict:
    """Fixed meal policy: one lunch + one dinner per day."""
    return {"min_lunch": 1, "min_dinner": 1}
