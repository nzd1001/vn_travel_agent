import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")
os.environ.setdefault("OPENWEATHER_KEY", "test-key")
os.environ.setdefault("TRIPADVISOR_API_KEY", "test-key")

import sys
sys.path.insert(0, "src")

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient


def test_langgraph_start_returns_trip_id():
    """POST /api/langgraph/start returns a trip_id UUID."""
    from ai_travel_agent.api.server import app

    with patch("ai_travel_agent.api.server._lg_store_trip_inputs", new_callable=AsyncMock):
        client = TestClient(app)
        response = client.post("/api/langgraph/start", json={
            "destination": "Hà Nội",
            "days": 3,
            "start_date": "2026-08-01",
            "budget": "medium",
            "people": 2,
            "interests": "history, food",
            "accommodation": "3-star hotel",
            "special_requests": "",
            "language": "vi",
        })

    assert response.status_code == 200
    body = response.json()
    assert "trip_id" in body
    uuid.UUID(body["trip_id"])  # validates it's a UUID


def test_langgraph_preferences_returns_ok():
    """POST /api/langgraph/{trip_id}/preferences stores pref and returns ok."""
    from ai_travel_agent.api.server import app

    with patch("ai_travel_agent.api.server._lg_mark_trip_resuming", new_callable=AsyncMock):
        client = TestClient(app)
        response = client.post("/api/langgraph/test-trip-id/preferences", json={
            "hotels": [{"id": "h1", "name": "Sofitel", "preference": "must_have", "notes": ""}],
            "activities": [],
            "attractions": [],
            "general_notes": "",
        })

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_langgraph_preferences_accepts_modify_action():
    """POST preferences with action=modify + modification_request validates and returns ok."""
    from ai_travel_agent.api.server import app

    with patch("ai_travel_agent.api.server._lg_mark_trip_resuming", new_callable=AsyncMock) as mock_mark:
        client = TestClient(app)
        response = client.post("/api/langgraph/test-trip-id/preferences", json={
            "hotels": [],
            "activities": [],
            "attractions": [],
            "general_notes": "",
            "action": "modify",
            "modification_request": "these hotels are too expensive, find cheaper ones",
        })

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    stored = mock_mark.call_args.args[1]
    assert stored["action"] == "modify"
    assert "cheaper" in stored["modification_request"]


def test_langgraph_preferences_rejects_invalid_action():
    """action outside proceed|modify fails validation."""
    from ai_travel_agent.api.server import app

    client = TestClient(app)
    response = client.post("/api/langgraph/test-trip-id/preferences", json={
        "hotels": [], "activities": [], "attractions": [],
        "general_notes": "", "action": "explode",
    })
    assert response.status_code == 422
