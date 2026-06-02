"""
Mock tests for OR-Tools ILP schedule optimizer.
No API keys, no network — pure unit tests.
"""

import pytest
from ai_travel_agent.optimization import optimize_daily_schedule

# Hanoi hotel anchor
HOTEL = (21.0245, 105.8412)  # Hoan Kiem area

# Hanoi attractions with realistic coords + time restrictions
HANOI_ATTRACTIONS = [
    {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Morning"},
    {"name": "Lăng Bác", "lat": 21.0368, "lng": 105.8346, "time_restriction": "Morning"},
    {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "time_restriction": "Anytime"},
    {"name": "Phố Cổ Hà Nội", "lat": 21.0340, "lng": 105.8500, "time_restriction": "Morning/Afternoon"},
    {"name": "Chùa Trấn Quốc", "lat": 21.0450, "lng": 105.8360, "time_restriction": "Morning/Afternoon"},
    {"name": "Bảo tàng Dân tộc học", "lat": 21.0375, "lng": 105.8035, "time_restriction": "Anytime"},
    {"name": "Phố Đi Bộ Hồ Gươm", "lat": 21.0285, "lng": 105.8530, "time_restriction": "Evening"},
    {"name": "Chợ Đêm Đồng Xuân", "lat": 21.0397, "lng": 105.8490, "time_restriction": "Evening"},
]


# ---------------------------------------------------------------------------
# Basic happy-path
# ---------------------------------------------------------------------------

class TestHappyPath:
    def test_3day_correct_structure(self):
        result = optimize_daily_schedule(3, HOTEL, HANOI_ATTRACTIONS[:6])
        schedule = result["schedule"]

        assert set(schedule.keys()) == {"Day_1", "Day_2", "Day_3"}
        for day in schedule.values():
            assert "Morning" in day
            assert "Afternoon" in day
            assert "Evening" in day

    def test_evening_node_always_dynamic(self):
        result = optimize_daily_schedule(2, HOTEL, HANOI_ATTRACTIONS[:4])
        for day in result["schedule"].values():
            assert day["Evening"]["status"] == "DYNAMIC_NIGHT_SLOT"
            assert "anchor_coordinates" in day["Evening"]

    def test_search_lunch_here_flags(self):
        result = optimize_daily_schedule(2, HOTEL, HANOI_ATTRACTIONS[:4])
        for day in result["schedule"].values():
            morning = day["Morning"]
            afternoon = day["Afternoon"]
            if "status" not in morning:
                assert morning["search_lunch_here"] is True
            if "status" not in afternoon:
                assert afternoon["search_lunch_here"] is False

    def test_no_duplicate_attractions(self):
        result = optimize_daily_schedule(3, HOTEL, HANOI_ATTRACTIONS[:6])
        seen = []
        for day in result["schedule"].values():
            for slot in ("Morning", "Afternoon"):
                node = day[slot]
                if "status" not in node:
                    assert node["attraction_name"] not in seen, (
                        f"Duplicate: {node['attraction_name']}"
                    )
                    seen.append(node["attraction_name"])

    def test_single_day(self):
        # Use Anytime attractions so both Morning and Afternoon slots can be filled
        result = optimize_daily_schedule(1, HOTEL, HANOI_ATTRACTIONS[2:4])
        assert "Day_1" in result["schedule"]
        assert len(result["schedule"]) == 1


# ---------------------------------------------------------------------------
# Time restriction constraints
# ---------------------------------------------------------------------------

class TestTimeRestrictions:
    def test_morning_only_not_in_afternoon(self):
        """MORNING_ONLY attractions must never appear in Afternoon slot."""
        morning_only = [
            {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Morning"},
            {"name": "Lăng Bác", "lat": 21.0368, "lng": 105.8346, "time_restriction": "Morning"},
        ]
        flexible = [
            {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "time_restriction": "Anytime"},
            {"name": "Phố Cổ", "lat": 21.0340, "lng": 105.8500, "time_restriction": "Anytime"},
        ]
        result = optimize_daily_schedule(2, HOTEL, morning_only + flexible)
        for day in result["schedule"].values():
            afternoon = day["Afternoon"]
            if "status" not in afternoon:
                assert afternoon["attraction_name"] not in ("Văn Miếu", "Lăng Bác"), (
                    "MORNING_ONLY attraction placed in Afternoon"
                )

    def test_afternoon_only_not_in_morning(self):
        """AFTERNOON_ONLY attractions must never appear in Morning slot."""
        afternoon_only = [
            {"name": "Vincom Center", "lat": 21.0270, "lng": 105.8540, "time_restriction": "Afternoon"},
            {"name": "Lotte Tower", "lat": 21.0135, "lng": 105.8170, "time_restriction": "Afternoon"},
        ]
        flexible = [
            {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "time_restriction": "Anytime"},
            {"name": "Phố Cổ", "lat": 21.0340, "lng": 105.8500, "time_restriction": "Anytime"},
        ]
        result = optimize_daily_schedule(2, HOTEL, afternoon_only + flexible)
        for day in result["schedule"].values():
            morning = day["Morning"]
            if "status" not in morning:
                assert morning["attraction_name"] not in ("Vincom Center", "Lotte Tower"), (
                    "AFTERNOON_ONLY attraction placed in Morning"
                )

    def test_evening_only_excluded_from_schedule(self):
        """EVENING_ONLY attractions must not appear in Morning/Afternoon slots."""
        attrs = HANOI_ATTRACTIONS  # includes Phố Đi Bộ + Chợ Đêm (Evening)
        result = optimize_daily_schedule(3, HOTEL, attrs)
        evening_names = {"Phố Đi Bộ Hồ Gươm", "Chợ Đêm Đồng Xuân"}
        for day in result["schedule"].values():
            for slot in ("Morning", "Afternoon"):
                node = day[slot]
                if "status" not in node:
                    assert node["attraction_name"] not in evening_names, (
                        f"Evening attraction '{node['attraction_name']}' in {slot} slot"
                    )

    def test_evening_pool_populated(self):
        """Evening-only attractions land in evening_pool."""
        result = optimize_daily_schedule(3, HOTEL, HANOI_ATTRACTIONS)
        pool_names = {a["name"] for a in result["evening_pool"]}
        assert "Phố Đi Bộ Hồ Gươm" in pool_names
        assert "Chợ Đêm Đồng Xuân" in pool_names


# ---------------------------------------------------------------------------
# Tier-1 slot relaxation
# ---------------------------------------------------------------------------

class TestTier1Relaxation:
    def test_fewer_attractions_than_slots(self):
        """3 attractions for 3 days (need 6 slots) → 3 FREE_TIME slots, no crash."""
        attrs = [
            {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Anytime"},
            {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "time_restriction": "Anytime"},
            {"name": "Phố Cổ", "lat": 21.0340, "lng": 105.8500, "time_restriction": "Anytime"},
        ]
        result = optimize_daily_schedule(3, HOTEL, attrs)
        free_time_count = sum(
            1
            for day in result["schedule"].values()
            for slot in ("Morning", "Afternoon")
            if day[slot].get("status") == "FREE_TIME"
        )
        # 3 attractions fill 3 of 6 slots → 3 FREE_TIME expected
        assert free_time_count == 3, f"Expected 3 FREE_TIME slots, got {free_time_count}"

    def test_free_time_has_anchor_coords(self):
        """FREE_TIME slot carries hotel anchor coordinates. N=1, D=2 → Tier-1 triggers."""
        attrs = [
            {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Anytime"},
        ]
        result = optimize_daily_schedule(2, HOTEL, attrs)
        free_time_nodes = [
            day[slot]
            for day in result["schedule"].values()
            for slot in ("Morning", "Afternoon")
            if day[slot].get("status") == "FREE_TIME"
        ]
        assert len(free_time_nodes) >= 1, "Expected at least 1 FREE_TIME slot"
        for node in free_time_nodes:
            assert "anchor_coordinates" in node
            assert node["anchor_coordinates"] == list(HOTEL)

    def test_no_duplicate_under_relaxation(self):
        """Even with Tier-1, no attraction repeated."""
        attrs = [
            {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Anytime"},
            {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "time_restriction": "Anytime"},
        ]
        result = optimize_daily_schedule(3, HOTEL, attrs)
        seen = []
        for day in result["schedule"].values():
            for slot in ("Morning", "Afternoon"):
                node = day[slot]
                if "status" not in node:
                    assert node["attraction_name"] not in seen
                    seen.append(node["attraction_name"])


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

class TestErrorCases:
    def test_insufficient_raises(self):
        """N < ceil(D/2) raises ValueError (1 attraction for 3 days = 1 < 2)."""
        attrs = [
            {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "time_restriction": "Anytime"},
        ]
        with pytest.raises(ValueError, match="insufficient_attractions"):
            optimize_daily_schedule(3, HOTEL, attrs)

    def test_all_evening_only_raises(self):
        """If all attractions are Evening-only, no ILP candidates → raises ValueError."""
        attrs = [
            {"name": "Phố Đi Bộ", "lat": 21.0285, "lng": 105.8530, "time_restriction": "Evening"},
            {"name": "Chợ Đêm", "lat": 21.0397, "lng": 105.8490, "time_restriction": "Evening"},
        ]
        with pytest.raises(ValueError, match="insufficient_attractions"):
            optimize_daily_schedule(2, HOTEL, attrs)

    def test_empty_attractions_raises(self):
        with pytest.raises(ValueError, match="insufficient_attractions"):
            optimize_daily_schedule(1, HOTEL, [])


# ---------------------------------------------------------------------------
# Objective quality (spatial clustering)
# ---------------------------------------------------------------------------

class TestSpatialOptimality:
    def test_nearby_attractions_grouped(self):
        """
        Solver should prefer grouping geographically close attractions.
        Two clusters: A cluster near hotel, B cluster far from hotel.
        Optimal: fill each day with 1 from each cluster if possible,
        but since objective minimizes distance-to-hotel, nearer ones
        should fill slots before far ones when count is limited.
        """
        near = [
            {"name": "Near_1", "lat": 21.025, "lng": 105.842, "time_restriction": "Anytime"},
            {"name": "Near_2", "lat": 21.026, "lng": 105.841, "time_restriction": "Anytime"},
        ]
        far = [
            {"name": "Far_1", "lat": 21.090, "lng": 105.780, "time_restriction": "Anytime"},
            {"name": "Far_2", "lat": 21.095, "lng": 105.775, "time_restriction": "Anytime"},
        ]
        # 1 day (2 slots), 4 attractions — solver can pick any 2
        result = optimize_daily_schedule(1, HOTEL, near + far)
        chosen = set()
        for slot in ("Morning", "Afternoon"):
            node = result["schedule"]["Day_1"][slot]
            if "status" not in node:
                chosen.add(node["attraction_name"])
        # At least 1 near attraction should be chosen (they minimize distance-to-hotel)
        assert len(chosen & {"Near_1", "Near_2"}) >= 1

    def test_result_contains_photo_fields(self):
        """photo_url and google_maps_url pass through from input."""
        attrs = [
            {
                "name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355,
                "time_restriction": "Anytime",
                "photo_url": "https://lh3.googleusercontent.com/gps-cs-s/fake",
                "google_maps_url": "https://maps.google.com/?q=123",
            },
            {
                "name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524,
                "time_restriction": "Anytime",
                "photo_url": "https://lh3.googleusercontent.com/gps-cs-s/fake2",
                "google_maps_url": "https://maps.google.com/?q=456",
            },
        ]
        result = optimize_daily_schedule(1, HOTEL, attrs)
        morning = result["schedule"]["Day_1"]["Morning"]
        if "status" not in morning:
            assert morning["photo_url"] is not None
            assert morning["google_maps_url"] is not None
