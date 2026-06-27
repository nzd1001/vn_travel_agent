import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from ai_travel_agent.db.database import Base
from ai_travel_agent.db.models import User, ChatSession, ChatMessage


@pytest.fixture
def engine():
    e = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(e)
    yield e
    Base.metadata.drop_all(e)


def test_create_user(engine):
    with Session(engine) as s:
        user = User(google_id="g123", email="a@b.com", name="Alice", avatar_url="")
        s.add(user)
        s.commit()
        s.refresh(user)
    assert user.id is not None
    assert user.preferences_json == {}


def test_chat_session_and_messages(engine):
    with Session(engine) as s:
        user = User(google_id="g456", email="b@b.com", name="Bob", avatar_url="")
        s.add(user)
        s.flush()
        session = ChatSession(user_id=user.id)
        s.add(session)
        s.flush()
        msg = ChatMessage(session_id=session.id, role="user", content="Hello")
        s.add(msg)
        s.commit()
        s.refresh(msg)
    assert msg.id is not None
