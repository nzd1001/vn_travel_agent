# test/test_tripadvisor_tool_unit.py
import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("TRIPADVISOR_API_KEY", "test-key")

import sys
sys.path.insert(0, "src")

from unittest.mock import patch
from ai_travel_agent.tools.tripadvisor_tool import TripAdvisorSearchTool, _strip_diacritics


def test_strip_diacritics_removes_vietnamese_marks():
    assert _strip_diacritics("Hải Phòng") == "Hai Phong"
    assert _strip_diacritics("Hà Nội") == "Ha Noi"
    assert _strip_diacritics("Đà Nẵng") == "Da Nang"
    assert _strip_diacritics("Hội An") == "Hoi An"
    assert _strip_diacritics("Đường") == "Duong"


def test_tripadvisor_search_sends_stripped_address():
    """address param sent to API must have diacritics removed."""
    tool = TripAdvisorSearchTool()
    captured = {}

    def fake_get_json(path, params, timeout=20):
        captured["params"] = params
        return {"data": []}

    with patch(
        "ai_travel_agent.tools.tripadvisor_tool.TripAdvisorApiClient.get_json",
        side_effect=fake_get_json,
    ):
        tool._run(
            search_query="Bánh đa cua Hải Phòng",
            category="attractions",
            address="Hải Phòng, Việt Nam",
        )

    assert captured["params"]["address"] == "Hai Phong, Viet Nam"


def test_tripadvisor_search_none_address_stays_none():
    """address=None must not be transformed to an empty string."""
    tool = TripAdvisorSearchTool()
    captured = {}

    def fake_get_json(path, params, timeout=20):
        captured["params"] = params
        return {"data": []}

    with patch(
        "ai_travel_agent.tools.tripadvisor_tool.TripAdvisorApiClient.get_json",
        side_effect=fake_get_json,
    ):
        tool._run(search_query="attractions")

    assert captured["params"].get("address") is None
