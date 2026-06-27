import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


def _make_test_db() -> Session:
    """Create an in-memory SQLite DB with plan_jobs table for testing."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE plan_jobs (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                destination TEXT,
                days INTEGER,
                start_date TEXT,
                task_packet_json TEXT,
                preference_packet_json TEXT,
                discovery_result_json TEXT,
                result_json TEXT,
                status TEXT DEFAULT 'pending',
                error TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """))
        conn.commit()
    return Session(engine)


def _insert_job(db: Session, trip_id: str, destination: str = "Hà Nội") -> None:
    db.execute(text("""
        INSERT INTO plan_jobs (id, destination, days, start_date, task_packet_json, status)
        VALUES (:id, :dest, 3, '2026-08-01', :tp, 'pending')
    """), {"id": trip_id, "dest": destination,
           "tp": '{"destination": "Hà Nội", "days": 3, "budget": "medium"}'})
    db.commit()


def test_store_and_load_trip_inputs_initial():
    """store_trip_inputs writes task_packet; load_trip_inputs returns it when no pref set."""
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs, store_trip_inputs

    trip_id = "test-repo-1"
    task_packet = {"destination": "Hà Nội", "days": 3, "budget": "medium"}

    db = _make_test_db()
    _insert_job(db, trip_id)
    store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)
    result = load_trip_inputs(db, trip_id=trip_id)

    assert result == task_packet


def test_mark_trip_resuming_causes_load_to_return_command():
    """mark_trip_resuming sets pref_packet; load_trip_inputs returns Command(resume=...) next call."""
    from langgraph.types import Command
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs, mark_trip_resuming, store_trip_inputs

    trip_id = "test-repo-2"
    task_packet = {"destination": "Đà Nẵng", "days": 2, "budget": "low"}
    pref = {"hotels": [], "activities": [], "attractions": [], "general_notes": "no seafood"}

    db = _make_test_db()
    _insert_job(db, trip_id, destination="Đà Nẵng")
    store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)
    mark_trip_resuming(db, trip_id=trip_id, preference_packet=pref)
    result = load_trip_inputs(db, trip_id=trip_id)

    assert isinstance(result, Command)
    assert result.resume == pref


def test_clear_preference_packet_makes_load_return_task_packet():
    """Consume-once: after clear_preference_packet, load_trip_inputs returns the task_packet again."""
    from langgraph.types import Command
    from ai_travel_agent.db.plan_job_repo import (
        clear_preference_packet, load_trip_inputs, mark_trip_resuming, store_trip_inputs,
    )

    trip_id = "test-repo-3"
    task_packet = {"destination": "Hội An", "days": 2, "budget": "medium"}
    pref = {"hotels": [], "activities": [], "attractions": [],
            "general_notes": "", "action": "modify", "modification_request": "cheaper hotels"}

    db = _make_test_db()
    _insert_job(db, trip_id, destination="Hội An")
    store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)
    mark_trip_resuming(db, trip_id=trip_id, preference_packet=pref)
    assert isinstance(load_trip_inputs(db, trip_id=trip_id), Command)

    clear_preference_packet(db, trip_id=trip_id)
    result = load_trip_inputs(db, trip_id=trip_id)
    assert result == task_packet


def test_load_trip_inputs_raises_for_unknown_trip():
    """load_trip_inputs raises ValueError if trip not found."""
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs

    db = _make_test_db()
    with pytest.raises(ValueError, match="not found"):
        load_trip_inputs(db, trip_id="nonexistent-trip-id")
