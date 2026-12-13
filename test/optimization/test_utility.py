import pytest
from ai_travel_agent.optimization import utility as u


def test_poi_utility_must_have_dominates():
    card = {"rating": 3.0}
    base = u.poi_utility(card, hitl_preference=None)
    must = u.poi_utility(card, hitl_preference="must_have")
    assert must > base + 40  # must_have boost (+60) dominates the rating term


def test_poi_utility_interested_boosts_over_neutral():
    card = {"rating": 4.0}
    neutral = u.poi_utility(card, None)
    interested = u.poi_utility(card, "interested")
    assert interested > neutral


def test_poi_utility_rating_orders_neutral_places():
    hi = u.poi_utility({"rating": 5.0}, None)
    lo = u.poi_utility({"rating": 2.0}, None)
    assert hi > lo


def test_poi_utility_is_must_have_flag_boosts():
    flagged = u.poi_utility({"rating": 3.0, "is_must_have": True}, None)
    plain = u.poi_utility({"rating": 3.0}, None)
    assert flagged > plain + 40


def test_poi_utility_handles_missing_rating():
    assert u.poi_utility({}, None) >= 0.0  # unknown rating → neutral, no crash


def test_restaurant_utility_orders_by_rating():
    hi = u.restaurant_utility({"rating": 5.0})
    lo = u.restaurant_utility({"rating": 2.0})
    assert hi > lo


def test_restaurant_utility_handles_missing_rating():
    assert u.restaurant_utility({}) >= 0.0


def test_meal_policy_fixed():
    assert u.meal_policy() == {"min_lunch": 1, "min_dinner": 1}
