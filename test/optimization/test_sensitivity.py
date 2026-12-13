from scripts.optw_sensitivity import sweep_budget


def _state():
    return {
        "hotel_info": {"name": "H", "lat": 16.06, "lng": 108.22},
        "raw_attractions": [
            {"id": str(i), "name": f"A{i}", "lat": 16.06 + i * 0.01, "lng": 108.22,
             "duration_mins": 90, "utility": 10.0 * (i + 1)} for i in range(6)
        ],
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "total_days": 1,
    }


def test_utility_monotonic_nondecreasing_in_budget():
    rows = sweep_budget(_state(), [1, 3, 6, 9])
    utils = [r["total_utility"] for r in rows]
    assert utils == sorted(utils)
    assert rows[-1]["total_utility"] >= rows[0]["total_utility"]
