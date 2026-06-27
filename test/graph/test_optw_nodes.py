from ai_travel_agent.graph.nodes.planners import _build_optw_candidates


def _state():
    return {
        "task_packet": {"destination": "Đà Nẵng", "days": 1},
        "activity_context": {"interests": ["history", "museum"]},
        "preference_packet": {
            "hotels": [], "attractions": [],
            "activities": [
                {"id": "1", "name": "Museum", "preference": "must_have", "notes": ""},
                {"id": "3", "name": "TrapZone", "preference": "rejected", "notes": ""},
            ],
        },
        "discovery_result": {
            "activities": [
                {"id": "1", "name": "Museum", "lat": 16.07, "lng": 108.22, "rating": 4.5,
                 "tags": ["museum"], "duration_hours": 1.5, "time_restriction": "Day"},
                {"id": "2", "name": "Park", "lat": 16.08, "lng": 108.23, "rating": 4.0,
                 "tags": ["nature"], "duration_hours": 1.0, "time_restriction": "Day"},
                {"id": "3", "name": "TrapZone", "lat": 16.09, "lng": 108.24, "rating": 2.0,
                 "tags": [], "duration_hours": 2.0, "time_restriction": "Day"},
            ],
            "attractions": [],
        },
    }


def test_rejected_excluded_must_have_mandatory():
    cands = _build_optw_candidates(_state())
    names = {c["name"]: c for c in cands}
    assert "TrapZone" not in names
    assert names["Museum"]["mandatory"] is True
    assert names["Park"]["mandatory"] is False
    assert names["Museum"]["utility"] > names["Park"]["utility"]

def test_full_pool_included_not_just_accepted():
    cands = _build_optw_candidates(_state())
    assert any(c["name"] == "Park" for c in cands)  # no HITL reaction, still a candidate
