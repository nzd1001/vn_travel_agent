import bcrypt
from sqlalchemy.orm import Session

from ai_travel_agent.db.models import ChatMessage, ChatSession, User


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_user(db: Session, *, email: str, name: str, password: str) -> User:
    user = User(email=email, name=name, password_hash=hash_password(password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter_by(email=email).first()


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.query(User).filter_by(id=user_id).first()


def create_session(db: Session, *, user_id: str) -> ChatSession:
    session = ChatSession(user_id=user_id)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def save_message(db: Session, *, session_id: str, role: str, content: str) -> ChatMessage:
    msg = ChatMessage(session_id=session_id, role=role, content=content)
    db.add(msg)
    db.commit()
    return msg


def get_recent_messages(db: Session, *, user_id: str, limit: int = 50) -> list[dict]:
    """Return last `limit` messages across all sessions for a user, oldest first."""
    rows = (
        db.query(ChatMessage)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .filter(ChatSession.user_id == user_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


def update_preferences(db: Session, *, user_id: str, prefs: dict) -> None:
    user = db.query(User).filter_by(id=user_id).first()
    if user:
        existing = dict(user.preferences_json or {})
        existing.update(prefs)
        user.preferences_json = existing
        db.commit()


def upsert_inferred_profile(db: Session, *, user_id: str, profile: dict) -> None:
    """Upsert inferred_profile into user_preferences table (raw SQL, Supabase)."""
    import json as _json
    import uuid as _uuid
    from sqlalchemy import text
    db.execute(
        text("""
            INSERT INTO user_preferences (id, user_id, inferred_profile, last_extracted_at)
            VALUES (:id, :uid, CAST(:profile AS jsonb), now())
            ON CONFLICT (user_id)
            DO UPDATE SET
                inferred_profile = CAST(:profile AS jsonb),
                last_extracted_at = now()
        """),
        {"id": str(_uuid.uuid4()), "uid": user_id, "profile": _json.dumps(profile, ensure_ascii=False)},
    )
    db.commit()


def get_inferred_profile(db: Session, *, user_id: str) -> dict:
    """Read inferred_profile from user_preferences. Returns {} if not found."""
    from sqlalchemy import text
    row = db.execute(
        text("SELECT inferred_profile FROM user_preferences WHERE user_id = :uid LIMIT 1"),
        {"uid": user_id},
    ).fetchone()
    if row and row[0]:
        return dict(row[0])
    return {}
