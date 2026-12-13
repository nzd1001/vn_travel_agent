"""JWT auth router: register, login, and current-user endpoints (HS256, 30-day expiry)."""
import os
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel

router = APIRouter(prefix="/api/auth")

_SECRET = os.getenv("JWT_SECRET_KEY", "change-me-in-production-32chars-min!")
_ALGORITHM = "HS256"
_TOKEN_EXPIRE_DAYS = 30

_bearer = HTTPBearer(auto_error=False)


# ── JWT helpers ─────────────────────────────────────────────────────────────

def create_jwt(user_id: str) -> str:
    """Issue a signed HS256 JWT for the user with the standard expiry."""
    payload = {
        "sub": user_id,
        "exp": datetime.utcnow() + timedelta(days=_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, _SECRET, algorithm=_ALGORITHM)


def decode_jwt(token: str) -> dict | None:
    """Decode and verify a JWT; None when invalid or expired."""
    try:
        return jwt.decode(token, _SECRET, algorithms=[_ALGORITHM])
    except JWTError:
        return None


# ── Request / response schemas ───────────────────────────────────────────────

class RegisterRequest(BaseModel):
    """Sign-up payload."""

    name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    """Login payload."""

    email: str
    password: str


class AuthResponse(BaseModel):
    """Auth result: bearer token + public user fields."""

    token: str
    user: dict


# ── Routes ───────────────────────────────────────────────────────────────────

@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest):
    """Create a new account and return an auth token."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import create_user, get_user_by_email

    with SessionLocal() as db:
        if get_user_by_email(db, req.email):
            raise HTTPException(status_code=409, detail="Email already registered")
        user = create_user(db, email=req.email, name=req.name, password=req.password)
        token = create_jwt(user.id)
        return AuthResponse(
            token=token,
            user={"id": user.id, "name": user.name, "email": user.email, "avatar_url": user.avatar_url},
        )


@router.post("/login", response_model=AuthResponse)
def login(req: LoginRequest):
    """Authenticate email + password and return an auth token."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import get_user_by_email, verify_password

    with SessionLocal() as db:
        user = get_user_by_email(db, req.email)
        if not user or not verify_password(req.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        token = create_jwt(user.id)
        return AuthResponse(
            token=token,
            user={"id": user.id, "name": user.name, "email": user.email, "avatar_url": user.avatar_url},
        )


@router.get("/me")
def me(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    """Return the authenticated user's profile from the bearer token."""
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_jwt(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")

    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import get_user_by_id

    with SessionLocal() as db:
        user = get_user_by_id(db, payload["sub"])
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        return {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "avatar_url": user.avatar_url,
            "preferences": user.preferences_json or {},
        }
