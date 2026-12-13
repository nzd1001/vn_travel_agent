from ai_travel_agent.graph.nodes.planners import _build_planner_task


def _state():
    return {
        "task_packet": {"destination": "Huế", "days": 1, "language": "vi", "start_date": "2026-08-01",
                        "budget": "Backpacker", "people": 1, "travel_with": "solo"},
        "preference_packet": {"hotels": [], "activities": [], "attractions": []},
        "hotel_lat": 16.46, "hotel_lng": 107.59, "hotel_name": "H",
        "route_backbone": {"Day_1": [
            {"name": "H", "type": "depot", "arrival_clock": "09:00", "lat": 16.46, "lng": 107.59},
            {"name": "Lunch1", "type": "lunch", "arrival_clock": "12:00", "lat": 16.47, "lng": 107.60},
        ]},
        "evening_pool": [],
        "discovery_result": {},
        "planner_context": {},
    }


def test_planner_prompt_is_binding():
    task = _build_planner_task(_state()).lower()
    assert "do not add" in task
    assert "do not reorder" in task
    assert "do not search" in task  # no restaurant search
