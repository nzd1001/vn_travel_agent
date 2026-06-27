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
    base = u.poi_utility(card, interests=["history"], intent="culture", hitl_preference=None)
    must = u.poi_utility(card, interests=["history"], intent="culture", hitl_preference="must_have")
    assert must > base + 40

def test_poi_utility_interested_boosts_over_neutral():
    card = {"rating": 4.0, "tags": ["coffee"]}
    neutral = u.poi_utility(card, ["coffee"], "mixed", None)
    interested = u.poi_utility(card, ["coffee"], "mixed", "interested")
    assert interested > neutral

def test_poi_utility_intent_weights_food_prefers_match():
    food_card = {"rating": 4.0, "tags": ["street_food"]}
    sight_card = {"rating": 4.0, "tags": ["museum"]}
    f = u.poi_utility(food_card, ["street_food"], "food", None)
    s = u.poi_utility(sight_card, ["street_food"], "food", None)
    assert f > s

def test_poi_utility_handles_missing_rating():
    card = {"tags": ["x"]}
    assert u.poi_utility(card, ["x"], "mixed", None) >= 0.0

def test_meal_policy_food_intent_has_extra_stops():
    assert u.meal_policy("food")["extra_food_stops"] >= 1
    assert u.meal_policy("culture")["extra_food_stops"] == 0
    assert u.meal_policy("mixed")["min_lunch"] == 1
