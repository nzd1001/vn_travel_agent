import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")
os.environ.setdefault("OPENWEATHER_KEY", "test-key")
os.environ.setdefault("TRIPADVISOR_API_KEY", "test-key")

import sys
sys.path.insert(0, "src")

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from ai_travel_agent.api.server import app
    return TestClient(app)


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_chat_missing_body_returns_422(client):
    resp = client.post("/api/chat", json={})
    assert resp.status_code == 422


def test_plan_start_unknown_trip(client, monkeypatch):
    import threading
    started = []

    class FakeThread:
        def __init__(self, **kw):
            pass
        def start(self):
            started.append(True)

    monkeypatch.setattr(threading, "Thread", FakeThread)
    resp = client.post("/api/plan/start", json={
        "trip_id": "t-001",
        "trip_info": {
            "destination": "Hanoi",
            "days": 2,
            "start_date": "2026-05-01",
            "budget": "500 USD"
        }
    })
    assert resp.status_code == 200
    assert resp.json()["trip_id"] == "t-001"
    assert started  # thread was started
