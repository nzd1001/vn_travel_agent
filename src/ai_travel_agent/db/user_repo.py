"""CRUD helpers for users, chat sessions, and messages."""
import bcrypt
from sqlalchemy.orm import Session

from ai_travel_agent.db.models import ChatMessage, ChatSession, User


def hash_password(plain: str) -> str:
    """Return a bcrypt hash of a plaintext password."""
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """Check a plaintext password against its bcrypt hash."""
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_user(db: Session, *, email: str, name: str, password: str) -> User:
    """Create and persist a new user with a hashed password."""
    user = User(email=email, name=name, password_hash=hash_password(password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def get_user_by_email(db: Session, email: str) -> User | None:
    """Look up a user by email, or None."""
    return db.query(User).filter_by(email=email).first()


def get_user_by_id(db: Session, user_id: str) -> User | None:
    """Look up a user by id, or None."""
    return db.query(User).filter_by(id=user_id).first()


def create_session(db: Session, *, user_id: str) -> ChatSession:
    """Create and persist a new chat session for a user."""
    session = ChatSession(user_id=user_id)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def save_message(db: Session, *, session_id: str, role: str, content: str) -> ChatMessage:
    """Persist a chat message in a session."""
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
    """Merge new key/values into a user's stored preferences JSON."""
    user = db.query(User).filter_by(id=user_id).first()
    if user:
        existing = dict(user.preferences_json or {})
        existing.update(prefs)
        user.preferences_json = existing
        db.commit()
