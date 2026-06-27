import pytest
from ai_travel_agent.optimization import utility as u


def test_tag_overlap_basic():
    assert u.tag_overlap(["beach", "seafood"], ["seafood", "nightlife"]) == pytest.approx(0.5)


def test_tag_overlap_empty():
    assert u.tag_overlap([], ["x"]) == 0.0
    assert u.tag_overlap(["x"], []) == 0.0


def test_tag_overlap_diacritics_insensitive():
    assert u.tag_overlap(["Bãi Biển"], ["bai bien"]) == pytest.approx(1.0)


def test_poi_utility_must_have_dominates():
    card = {"rating": 3.0, "tags": []}
    base = u.poi_utility(card, interests=["history"], hitl_preference=None)
    must = u.poi_utility(card, interests=["history"], hitl_preference="must_have")
    assert must > base + 40


def test_poi_utility_interested_boosts_over_neutral():
    card = {"rating": 4.0, "tags": ["coffee"]}
    neutral = u.poi_utility(card, ["coffee"], None)
    interested = u.poi_utility(card, ["coffee"], "interested")
    assert interested > neutral


def test_poi_utility_pref_match_raises_score():
    matched = u.poi_utility({"rating": 4.0, "tags": ["street_food"]}, ["street_food"], None)
    unmatched = u.poi_utility({"rating": 4.0, "tags": ["museum"]}, ["street_food"], None)
    assert matched > unmatched


def test_poi_utility_handles_missing_rating():
    card = {"tags": ["x"]}
    assert u.poi_utility(card, ["x"], None) >= 0.0


def test_restaurant_utility_dish_match_raises():
    hi = u.restaurant_utility({"rating": 4.0, "cuisine": "bun bo", "tags": []}, ["bun bo"])
    lo = u.restaurant_utility({"rating": 4.0, "cuisine": "pizza", "tags": []}, ["bun bo"])
    assert hi > lo


def test_meal_policy_fixed():
    assert u.meal_policy() == {"min_lunch": 1, "min_dinner": 1}
