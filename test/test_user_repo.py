import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from ai_travel_agent.db.database import Base
from ai_travel_agent.db import models  # noqa — register models with Base
from ai_travel_agent.db.user_repo import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    create_session,
    save_message,
    get_recent_messages,
    update_preferences,
    verify_password,
)


@pytest.fixture
def db():
    e = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(e)
    with Session(e) as s:
        yield s


def test_create_and_retrieve_user(db):
    user = create_user(db, email="a@b.com", name="Alice", password="secret123")
    assert user.id is not None
    found = get_user_by_email(db, "a@b.com")
    assert found.id == user.id


def test_duplicate_email_raises(db):
    create_user(db, email="b@b.com", name="Bob", password="pass")
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        create_user(db, email="b@b.com", name="Bob2", password="pass")


def test_password_verification(db):
    user = create_user(db, email="c@b.com", name="Carol", password="mypassword")
    assert verify_password("mypassword", user.password_hash)
    assert not verify_password("wrongpassword", user.password_hash)


def test_save_and_retrieve_messages(db):
    user = create_user(db, email="d@b.com", name="Dave", password="pass")
    session = create_session(db, user_id=user.id)
    save_message(db, session_id=session.id, role="user", content="Hi")
    save_message(db, session_id=session.id, role="assistant", content="Hello")
    msgs = get_recent_messages(db, user_id=user.id, limit=20)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"


def test_update_preferences(db):
    user = create_user(db, email="e@b.com", name="Eve", password="pass")
    update_preferences(db, user_id=user.id, prefs={"travel_style": "budget"})
    refreshed = get_user_by_id(db, user.id)
    assert refreshed.preferences_json["travel_style"] == "budget"
