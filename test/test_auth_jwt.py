import os
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-32-chars-minimum!!")

from ai_travel_agent.api.auth import create_jwt, decode_jwt


def test_roundtrip():
    token = create_jwt(user_id="user-123")
    payload = decode_jwt(token)
    assert payload["sub"] == "user-123"


def test_invalid_token_returns_none():
    result = decode_jwt("not.a.valid.token")
    assert result is None
