from ai_travel_agent.optimization import solve_travel_itinerary
from ai_travel_agent.optimization.optw import solve_travel_itinerary as direct


def _state():
    return {
        "hotel_info": {"name": "Hotel", "lat": 16.06, "lng": 108.22},
        "raw_attractions": [
            {"id": "a", "name": "A", "lat": 16.07, "lng": 108.23, "duration_mins": 90},
            {"id": "b", "name": "B", "lat": 16.05, "lng": 108.21, "duration_mins": 90},
        ],
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "final_day_departure": {"hour": 17, "minute": 0, "friction_buffer_mins": 0},
        "total_days": 1,
    }


def test_reexport_and_solve():
    assert solve_travel_itinerary is direct
    result = solve_travel_itinerary(_state())
    assert result["status"] == "SUCCESS"
    assert "Day_1" in result["backbone"]
