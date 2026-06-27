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


