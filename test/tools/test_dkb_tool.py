# test/tools/test_dkb_tool.py
import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")

import sys
sys.path.insert(0, "src")

import json
from unittest.mock import MagicMock, patch

from ai_travel_agent.tools.dkb_tool import (
    DestinationAttractionsSearchTool,
    DestinationCuisineSearchTool,
)


def _mock_session(rows):
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = rows
    return db


def test_attractions_search_returns_results():
    rows = [
        ("Phố cổ Hội An", "Hoi An Ancient Town", "A historic trading port.", 15.8801, 108.338,
         "https://photo/1.jpg", "https://maps/1", "Day", 4.6, "Free", "Old Town", 2.0,
         ["heritage_site", "cultural"]),
    ]
    tool = DestinationAttractionsSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", return_value=_mock_session(rows)):
        result = json.loads(tool._run(destination="Hoi An", tags=["cultural"]))

    assert result["results"][0]["name"] == "Phố cổ Hội An"
    assert result["results"][0]["name_en"] == "Hoi An Ancient Town"
    assert result["results"][0]["lat"] == 15.8801
    assert result["results"][0]["tags"] == ["heritage_site", "cultural"]
    assert result["results"][0]["rating"] == 4.6


def test_attractions_search_empty_returns_note():
    tool = DestinationAttractionsSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", return_value=_mock_session([])):
        result = json.loads(tool._run(destination="Hoi An"))

    assert result["results"] == []
    assert "note" in result


def test_attractions_search_db_error_returns_error_field():
    tool = DestinationAttractionsSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", side_effect=RuntimeError("db down")):
        result = json.loads(tool._run(destination="Hoi An"))

    assert result["results"] == []
    assert "error" in result


def test_cuisine_search_returns_results():
    rows = [
        ("Cao Lau", "A Hoi An noodle dish with pork and greens.", ["noodle", "local_specialty"]),
    ]
    tool = DestinationCuisineSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", return_value=_mock_session(rows)):
        result = json.loads(tool._run(destination="Hoi An", tags=["noodle"]))

    assert result["results"][0]["name"] == "Cao Lau"
    assert result["results"][0]["tags"] == ["noodle", "local_specialty"]


def test_cuisine_search_empty_returns_note():
    tool = DestinationCuisineSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", return_value=_mock_session([])):
        result = json.loads(tool._run(destination="Hoi An"))

    assert result["results"] == []
    assert "note" in result


def test_cuisine_search_db_error_returns_error_field():
    tool = DestinationCuisineSearchTool()
    with patch("ai_travel_agent.tools.dkb_tool.SessionLocal", side_effect=RuntimeError("db down")):
        result = json.loads(tool._run(destination="Hoi An"))

    assert result["results"] == []
    assert "error" in result
