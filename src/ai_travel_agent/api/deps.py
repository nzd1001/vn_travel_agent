from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ai_travel_agent.api.auth import decode_jwt
from ai_travel_agent.db.database import SessionLocal

_bearer = HTTPBearer(auto_error=False)


def get_db():
    """FastAPI dependency: yield a request-scoped DB session."""
    with SessionLocal() as db:
        yield db


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """FastAPI dependency: require a valid bearer token; return the user ID."""
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = decode_jwt(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return payload["sub"]  # user_id string


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str | None:
    """FastAPI dependency: return the user ID when a valid token is present, else None."""
    if not credentials:
        return None
    payload = decode_jwt(credentials.credentials)
    return payload["sub"] if payload else None
