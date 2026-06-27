from ai_travel_agent.optimization.optw import solve_travel_itinerary


def _state():
    return {
        "hotel_info": {"name": "H", "lat": 16.06, "lng": 108.22},
        "raw_attractions": [
            {"id": "a", "name": "A", "lat": 16.07, "lng": 108.23, "duration_mins": 90, "utility": 50.0},
        ],
        "meal_candidates": {
            "lunch": [{"id": "l1", "name": "Lunch1", "lat": 16.071, "lng": 108.231,
                       "utility": 30.0, "duration_mins": 60, "cuisine": "local"}],
            "dinner": [{"id": "d1", "name": "Dinner1", "lat": 16.062, "lng": 108.221,
                        "utility": 40.0, "duration_mins": 75, "cuisine": "local"}],
        },
        "meal_policy": {"min_lunch": 1, "min_dinner": 1},
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "final_day_departure": {"hour": 21, "minute": 0, "friction_buffer_mins": 0},
        "total_days": 1,
    }


def _stops(result):
    return result["backbone"]["Day_1"]


def test_one_lunch_one_dinner_placed():
    result = solve_travel_itinerary(_state())
    types = [s.get("type") for s in _stops(result)]
    assert types.count("lunch") == 1
    assert types.count("dinner") == 1


def test_meal_windows_respected():
    result = solve_travel_itinerary(_state())
    for s in _stops(result):
        h, m = map(int, s["arrival_clock"].split(":"))
        mins = h * 60 + m
        if s.get("type") == "lunch":
            assert 11 * 60 <= mins <= 13 * 60 + 30
        if s.get("type") == "dinner":
            assert 18 * 60 <= mins <= 20 * 60 + 30


def test_dinner_after_lunch():
    result = solve_travel_itinerary(_state())
    order = [s.get("type") for s in _stops(result)]
    assert order.index("lunch") < order.index("dinner")


def test_late_day1_arrival_skips_lunch_gracefully():
    # Flight arrives 14:00 — past the 11:00–13:30 lunch window. Soft meals must
    # SKIP day-1 lunch (not go infeasible); dinner still placed.
    st = _state()
    st["day_1_arrival"] = {"hour": 14, "minute": 0, "friction_buffer_mins": 0}
    result = solve_travel_itinerary(st)
    assert result["status"] == "SUCCESS"
    types = [s.get("type") for s in _stops(result)]
    assert types.count("lunch") == 0   # no lunch fits → skipped, not infeasible
    assert types.count("dinner") == 1  # dinner window still reachable


def test_days_nights_final_day_early_checkout_feasible():
    # Final day has an early-checkout cutoff (noon) — a days_nights trip where the
    # last day ends well before the dinner window (18:00-20:30). Per-day End-cumul
    # dinner anchoring must NOT be applied to the final day in this case, or the
    # solver's domain becomes empty ([660,720] ∩ [0,150]) and the whole solve fails.
    st = _state()
    st["total_days"] = 2
    st["final_day_departure"] = {"hour": 12, "minute": 0, "friction_buffer_mins": 30}
    result = solve_travel_itinerary(st)
    assert result["status"] == "SUCCESS"
    # Day 1 (non-final, full day) should still get its meals normally.
    day1 = [s.get("type") for s in result["backbone"]["Day_1"]]
    assert day1.count("lunch") == 1
    assert day1.count("dinner") == 1
    # Day 2 (final, early checkout at noon) cannot reach the dinner window —
    # it must be skipped, not force infeasibility.
    day2 = [s.get("type") for s in result["backbone"]["Day_2"]]
    assert day2.count("dinner") == 0


def test_multiday_meals_pinned_to_correct_day_no_cross_leakage():
    st = _state()
    st["total_days"] = 2
    st["final_day_departure"] = {"hour": 21, "minute": 0, "friction_buffer_mins": 0}
    result = solve_travel_itinerary(st)
    assert result["status"] == "SUCCESS"
    day1 = [s.get("type") for s in result["backbone"]["Day_1"]]
    day2 = [s.get("type") for s in result["backbone"]["Day_2"]]
    # Each day gets its own lunch + dinner — no cross-day leakage / starvation
    assert day1.count("lunch") == 1 and day1.count("dinner") == 1
    assert day2.count("lunch") == 1 and day2.count("dinner") == 1
