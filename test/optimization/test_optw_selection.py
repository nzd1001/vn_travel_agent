from ai_travel_agent.optimization.optw import solve_travel_itinerary


def _state(attractions, days=1, horizon_hours=2):
    return {
        "hotel_info": {"name": "H", "lat": 16.06, "lng": 108.22},
        "raw_attractions": attractions,
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "final_day_departure": {"hour": 9 + horizon_hours, "minute": 0, "friction_buffer_mins": 0},
        "total_days": days,
    }


def _names(result):
    out = []
    for stops in result["backbone"].values():
        out += [s["name"] for s in stops if s.get("type") not in ("depot", "hotel_return")]
    return out


def test_high_utility_kept_low_dropped_under_time_pressure():
    attractions = [
        {"id": "hi", "name": "HighU", "lat": 16.061, "lng": 108.221, "duration_mins": 90, "utility": 90.0},
        {"id": "lo", "name": "LowU", "lat": 16.20, "lng": 108.40, "duration_mins": 90, "utility": 5.0},
    ]
    result = solve_travel_itinerary(_state(attractions, horizon_hours=2))
    names = _names(result)
    assert "HighU" in names
    assert "LowU" not in names
    assert result["diagnostics"]["total_utility"] >= 90.0


def test_mandatory_never_dropped():
    # Deliberately low utility (would normally be dropped — penalty < transit
    # cost, see test_high_utility_kept_low_dropped_under_time_pressure) but
    # marked mandatory: no disjunction is created for it, so the solver must
    # visit it regardless of the prize-collecting trade-off.
    attractions = [
        {"id": "m", "name": "Must", "lat": 16.20, "lng": 108.40, "duration_mins": 90,
         "utility": 0.001, "mandatory": True},
    ]
    result = solve_travel_itinerary(_state(attractions, horizon_hours=12))
    assert "Must" in _names(result)
    assert "Must" not in result["diagnostics"]["dropped"]
