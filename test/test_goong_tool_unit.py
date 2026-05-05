# test/test_goong_tool_unit.py
import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")

import sys
sys.path.insert(0, "src")

from unittest.mock import patch
from ai_travel_agent.tools.goong_tool import GoongGeocodeTool


MOCK_GEOCODE_RESPONSE = {
    "status": "OK",
    "results": [
        {
            "formatted_address": "Nha Tho Lon, Hoan Kiem, Ha Noi, Viet Nam",
            "geometry": {"location": {"lat": 21.0285, "lng": 105.8481}},
            "place_id": "abc123",
            "compound": {
                "district": "Hoan Kiem",
                "commune": "Hang Trong",
                "province": "Ha Noi",
            },
        }
    ],
}


def test_geocode_output_includes_province():
    tool = GoongGeocodeTool()

    with patch(
        "ai_travel_agent.tools.goong_tool.GoongApiClient.get_json",
        return_value=MOCK_GEOCODE_RESPONSE,
    ):
        result = tool._run(address="Nha Tho Lon, Ha Noi, Viet Nam")

    assert "Province: Ha Noi" in result, f"Expected 'Province: Ha Noi' in output, got:\n{result}"
    assert "District: Hoan Kiem" in result, f"Expected 'District: Hoan Kiem' in output"


def test_geocode_output_includes_province_missing_compound():
    """When compound is absent, Province should show N/A rather than crash."""
    tool = GoongGeocodeTool()
    response_no_compound = {
        "status": "OK",
        "results": [
            {
                "formatted_address": "Some Place, Viet Nam",
                "geometry": {"location": {"lat": 10.0, "lng": 106.0}},
                "place_id": "xyz",
            }
        ],
    }

    with patch(
        "ai_travel_agent.tools.goong_tool.GoongApiClient.get_json",
        return_value=response_no_compound,
    ):
        result = tool._run(address="Some Place")

    assert "Province: N/A" in result
