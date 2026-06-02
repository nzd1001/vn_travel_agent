"""
Unit tests for compute_daily_travel_times().
Mocks GoongApiClient.get_json — no real API calls.
"""

import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")

import json
from unittest.mock import MagicMock, patch

from ai_travel_agent.api.orchestrator import compute_daily_travel_times

HOTEL = (21.0245, 105.8412)

# Minimal itinerary with 1 day, 3 sections that have coords
SAMPLE_ITINERARY = {
    "days": [
        {
            "number": 1,
            "date": "2025-01-01",
            "sections": [
                {
                    "label": "Morning",
                    "activities": [
                        {"name": "Văn Miếu", "lat": 21.0285, "lng": 105.8355, "travel": ""},
                    ],
                },
                {
                    "label": "Lunch",
                    "activities": [
                        {"name": "Quán Phở Hà Nội", "lat": 21.0300, "lng": 105.8400, "travel": ""},
                    ],
                },
                {
                    "label": "Afternoon",
                    "activities": [
                        {"name": "Hồ Hoàn Kiếm", "lat": 21.0285, "lng": 105.8524, "travel": ""},
                    ],
                },
            ],
        }
    ]
}

def _make_matrix_response(durations_texts: list[str], distances_texts: list[str]) -> dict:
    """Build a fake Goong distance matrix response for N sequential pairs."""
    rows = []
    for i, (dur, dist) in enumerate(zip(durations_texts, distances_texts)):
        elements = [{"status": "ZERO_RESULTS", "distance": {}, "duration": {}} for _ in range(len(durations_texts))]
        elements[i] = {"status": "OK", "distance": {"text": dist}, "duration": {"text": dur}}
        rows.append({"elements": elements})
    return {"rows": rows}


class TestComputeDailyTravelTimes:

    def test_injects_travel_into_activities(self):
        """Happy path: 3 activities get travel times from hotel."""
        import copy
        itin = copy.deepcopy(SAMPLE_ITINERARY)

        mock_response = _make_matrix_response(
            durations_texts=["8 mins", "5 mins", "12 mins"],
            distances_texts=["2.1 km", "1.3 km", "3.4 km"],
        )

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value=mock_response):
            result = compute_daily_travel_times(itin, *HOTEL)

        activities = [a for s in result["days"][0]["sections"] for a in s["activities"]]
        assert activities[0]["travel"] == "8 mins (2.1 km)"
        assert activities[1]["travel"] == "5 mins (1.3 km)"
        assert activities[2]["travel"] == "12 mins (3.4 km)"

    def test_skips_activity_missing_coords(self):
        """Activity with no lat/lng excluded from chain — others still get times."""
        import copy
        itin = copy.deepcopy(SAMPLE_ITINERARY)
        itin["days"][0]["sections"][1]["activities"][0]["lat"] = None
        itin["days"][0]["sections"][1]["activities"][0]["lng"] = None

        # Only 2 pairs now: hotel→morning, morning→afternoon
        mock_response = _make_matrix_response(
            durations_texts=["8 mins", "12 mins"],
            distances_texts=["2.1 km", "3.4 km"],
        )

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value=mock_response):
            result = compute_daily_travel_times(itin, *HOTEL)

        sections = {s["label"]: s["activities"][0] for s in result["days"][0]["sections"]}
        assert sections["Morning"]["travel"] == "8 mins (2.1 km)"
        assert sections["Lunch"]["travel"] == ""           # no coords — untouched
        assert sections["Afternoon"]["travel"] == "12 mins (3.4 km)"

    def test_api_failure_leaves_travel_unchanged(self):
        """Goong API error → no crash, travel fields unchanged."""
        import copy
        itin = copy.deepcopy(SAMPLE_ITINERARY)
        original_travels = [
            a["travel"]
            for s in itin["days"][0]["sections"]
            for a in s["activities"]
        ]

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json",
                   side_effect=RuntimeError("Goong API HTTP 429")):
            result = compute_daily_travel_times(itin, *HOTEL)

        activities = [a for s in result["days"][0]["sections"] for a in s["activities"]]
        for act, orig in zip(activities, original_travels):
            assert act["travel"] == orig, f"Travel changed on API error for '{act['name']}'"

    def test_zero_results_element_skipped(self):
        """Element with status != OK → activity travel not overwritten."""
        import copy
        itin = copy.deepcopy(SAMPLE_ITINERARY)

        # First pair fails, second OK, third OK
        rows = [
            {"elements": [
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
            ]},
            {"elements": [
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
                {"status": "OK", "distance": {"text": "1.3 km"}, "duration": {"text": "5 mins"}},
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
            ]},
            {"elements": [
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
                {"status": "ZERO_RESULTS", "distance": {}, "duration": {}},
                {"status": "OK", "distance": {"text": "3.4 km"}, "duration": {"text": "12 mins"}},
            ]},
        ]

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value={"rows": rows}):
            result = compute_daily_travel_times(itin, *HOTEL)

        activities = [a for s in result["days"][0]["sections"] for a in s["activities"]]
        assert activities[0]["travel"] == ""              # ZERO_RESULTS → untouched
        assert activities[1]["travel"] == "5 mins (1.3 km)"
        assert activities[2]["travel"] == "12 mins (3.4 km)"

    def test_section_order_respected(self):
        """Sections processed in Morning→Lunch→Afternoon→Dinner→Evening order."""
        import copy

        # Shuffle section order in input — should still process in logical order
        itin = {
            "days": [{
                "number": 1,
                "sections": [
                    {"label": "Dinner",    "activities": [{"name": "Dinner Rest", "lat": 21.020, "lng": 105.840, "travel": ""}]},
                    {"label": "Morning",   "activities": [{"name": "Morning Act", "lat": 21.030, "lng": 105.836, "travel": ""}]},
                    {"label": "Afternoon", "activities": [{"name": "Afternoon Act", "lat": 21.028, "lng": 105.852, "travel": ""}]},
                    {"label": "Lunch",     "activities": [{"name": "Lunch Rest", "lat": 21.031, "lng": 105.840, "travel": ""}]},
                ],
            }]
        }

        # 4 pairs: hotel→morning, morning→lunch, lunch→afternoon, afternoon→dinner
        mock_response = _make_matrix_response(
            durations_texts=["10 mins", "3 mins", "8 mins", "6 mins"],
            distances_texts=["2.5 km", "0.8 km", "2.0 km", "1.5 km"],
        )

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value=mock_response):
            result = compute_daily_travel_times(itin, *HOTEL)

        by_name = {
            a["name"]: a["travel"]
            for s in result["days"][0]["sections"]
            for a in s["activities"]
        }
        assert by_name["Morning Act"]   == "10 mins (2.5 km)"
        assert by_name["Lunch Rest"]    == "3 mins (0.8 km)"
        assert by_name["Afternoon Act"] == "8 mins (2.0 km)"
        assert by_name["Dinner Rest"]   == "6 mins (1.5 km)"

    def test_single_day_no_activities_with_coords_skipped(self):
        """Day where all activities lack coords → no API call, no crash."""
        itin = {
            "days": [{
                "number": 1,
                "sections": [
                    {"label": "Morning", "activities": [{"name": "No Coord Act", "lat": None, "lng": None, "travel": ""}]},
                ],
            }]
        }

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json") as mock_api:
            result = compute_daily_travel_times(itin, *HOTEL)
            mock_api.assert_not_called()

    def test_multi_day_each_day_gets_own_call(self):
        """Multi-day itinerary: one API call per day."""
        import copy
        itin = {
            "days": [
                {
                    "number": i,
                    "sections": [
                        {"label": "Morning",   "activities": [{"name": f"Act {i}a", "lat": 21.02 + i*0.01, "lng": 105.84, "travel": ""}]},
                        {"label": "Afternoon", "activities": [{"name": f"Act {i}b", "lat": 21.03 + i*0.01, "lng": 105.85, "travel": ""}]},
                    ],
                }
                for i in range(1, 4)
            ]
        }

        mock_response = _make_matrix_response(["5 mins", "8 mins"], ["1 km", "2 km"])

        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value=mock_response) as mock_api:
            result = compute_daily_travel_times(itin, *HOTEL)
            assert mock_api.call_count == 3  # one per day

    def test_dur_only_when_no_distance_text(self):
        """If distance text missing, travel = duration only (no parentheses)."""
        import copy
        itin = copy.deepcopy(SAMPLE_ITINERARY)
        itin["days"][0]["sections"] = [
            {"label": "Morning", "activities": [{"name": "Act", "lat": 21.03, "lng": 105.84, "travel": ""}]},
        ]

        rows = [{"elements": [{"status": "OK", "distance": {}, "duration": {"text": "7 mins"}}]}]
        with patch("ai_travel_agent.tools.goong_tool.GoongApiClient.get_json", return_value={"rows": rows}):
            result = compute_daily_travel_times(itin, *HOTEL)

        act = result["days"][0]["sections"][0]["activities"][0]
        assert act["travel"] == "7 mins"  # no "()" suffix when no distance
