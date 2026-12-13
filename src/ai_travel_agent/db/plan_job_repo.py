"""CRUD layer for plan_jobs table."""

import json
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session


def _now() -> datetime:
    """Current UTC timestamp for row created_at/updated_at."""
    return datetime.now(timezone.utc)


def create_job(
    db: Session,
    *,
    trip_id: str,
    user_id: str | None,
    destination: str,
    days: int,
    start_date: str,
    task_packet: dict,
) -> None:
    """Insert a new pending plan_jobs row for a trip."""
    db.execute(
        text("""
            INSERT INTO plan_jobs
                (id, user_id, destination, days, start_date, task_packet_json, status, created_at, updated_at)
            VALUES
                (:id, :user_id, :dest, :days, :start_date, CAST(:tp AS jsonb), 'pending', :now, :now)
        """),
        {
            "id": trip_id,
            "user_id": user_id,
            "dest": destination,
            "days": days,
            "start_date": start_date,
            "tp": json.dumps(task_packet, ensure_ascii=False),
            "now": _now(),
        },
    )
    db.commit()


def update_status(db: Session, *, trip_id: str, status: str) -> None:
    """Update a job's status column."""
    db.execute(
        text("UPDATE plan_jobs SET status = :status, updated_at = :now WHERE id = :id"),
        {"status": status, "id": trip_id, "now": _now()},
    )
    db.commit()


def set_discovery_result(db: Session, *, trip_id: str, discovery_result: dict) -> None:
    """Store discovery results and move the job to 'hitl_wait'."""
    db.execute(
        text("""
            UPDATE plan_jobs
            SET discovery_result_json = CAST(:dr AS jsonb),
                status = 'hitl_wait',
                updated_at = :now
            WHERE id = :id
        """),
        {"dr": json.dumps(discovery_result, ensure_ascii=False), "id": trip_id, "now": _now()},
    )
    db.commit()


def set_preference_packet(db: Session, *, trip_id: str, preference_packet: dict) -> None:
    """Store the HITL preference packet and move the job to 'planning'."""
    db.execute(
        text("""
            UPDATE plan_jobs
            SET preference_packet_json = CAST(:pp AS jsonb),
                status = 'planning',
                updated_at = :now
            WHERE id = :id
        """),
        {"pp": json.dumps(preference_packet, ensure_ascii=False), "id": trip_id, "now": _now()},
    )
    db.commit()


def set_result(db: Session, *, trip_id: str, result: dict) -> None:
    """Store the final itinerary result and mark the job 'complete'."""
    db.execute(
        text("""
            UPDATE plan_jobs
            SET result_json = CAST(:result AS jsonb),
                status = 'complete',
                updated_at = :now
            WHERE id = :id
        """),
        {"result": json.dumps(result, ensure_ascii=False, default=str), "id": trip_id, "now": _now()},
    )
    db.commit()


def set_error(db: Session, *, trip_id: str, error: str) -> None:
    """Record an error message and mark the job 'error'."""
    db.execute(
        text("""
            UPDATE plan_jobs
            SET error = :error, status = 'error', updated_at = :now
            WHERE id = :id
        """),
        {"error": error, "id": trip_id, "now": _now()},
    )
    db.commit()


def get_job(db: Session, trip_id: str) -> dict | None:
    """Fetch a plan_jobs row as a dict, or None if not found."""
    row = db.execute(
        text("""
            SELECT id, user_id, destination, days, start_date,
                   task_packet_json, preference_packet_json, discovery_result_json,
                   result_json, status, error, created_at, updated_at
            FROM plan_jobs
            WHERE id = :id
        """),
        {"id": trip_id},
    ).fetchone()

    if not row:
        return None

    return {
        "id": row[0],
        "user_id": row[1],
        "destination": row[2],
        "days": row[3],
        "start_date": row[4],
        "task_packet": row[5],
        "preference_packet": row[6],
        "discovery_result": row[7],
        "result": row[8],
        "status": row[9],
        "error": row[10],
        "created_at": str(row[11]),
        "updated_at": str(row[12]),
    }


def update_result_itinerary(db: Session, *, trip_id: str, itinerary_json: dict, itinerary_md: str) -> None:
    """Patch result_json after a modification."""
    row = db.execute(
        text("SELECT result_json FROM plan_jobs WHERE id = :id"),
        {"id": trip_id},
    ).fetchone()
    if not row or not row[0]:
        return
    result = dict(row[0])
    result["itinerary_json"] = itinerary_json
    result["itinerary"] = itinerary_md
    db.execute(
        text("UPDATE plan_jobs SET result_json = CAST(:r AS jsonb), updated_at = :now WHERE id = :id"),
        {"r": json.dumps(result, ensure_ascii=False, default=str), "id": trip_id, "now": _now()},
    )
    db.commit()


def store_trip_inputs(db: Session, *, trip_id: str, task_packet: dict) -> None:
    """Persist initial task_packet for a trip (used by load_trip_inputs on first call)."""
    db.execute(
        text("UPDATE plan_jobs SET task_packet_json = :tp, updated_at = :now WHERE id = :id"),
        {"tp": json.dumps(task_packet, ensure_ascii=False), "id": trip_id, "now": _now()},
    )
    db.commit()


def load_trip_inputs(db: Session, *, trip_id: str):
    """Return initial inputs or Command(resume=...) depending on trip state.

    - If preference_packet_json is NULL/empty → return task_packet dict (graph starts fresh).
    - If preference_packet_json is set → return Command(resume=pref_dict) (graph resumes).
    """
    from langgraph.types import Command

    row = db.execute(
        text("SELECT task_packet_json, preference_packet_json FROM plan_jobs WHERE id = :id"),
        {"id": trip_id},
    ).fetchone()

    if not row:
        raise ValueError(f"Trip {trip_id} not found in plan_jobs")

    raw0 = row[0]
    task_packet = raw0 if isinstance(raw0, dict) else (json.loads(raw0) if raw0 else {})
    pref_json = row[1]

    if pref_json:
        pref_packet = pref_json if isinstance(pref_json, dict) else json.loads(pref_json)
        return Command(resume=pref_packet)

    return task_packet


def clear_preference_packet(db: Session, *, trip_id: str) -> None:
    """Consume-once: NULL out preference_packet_json after it has been passed to the graph.

    Prevents a later stream reconnect from replaying a stale Command(resume=...) —
    critical for multi-round HITL where the graph re-interrupts after a modify request.
    """
    db.execute(
        text("UPDATE plan_jobs SET preference_packet_json = NULL, updated_at = :now WHERE id = :id"),
        {"id": trip_id, "now": _now()},
    )
    db.commit()


def mark_trip_resuming(db: Session, *, trip_id: str, preference_packet: dict) -> None:
    """Store PreferencePacket dict so load_trip_inputs returns Command(resume=...) on next call."""
    db.execute(
        text("""
            UPDATE plan_jobs
            SET preference_packet_json = :pp, status = 'hitl_wait', updated_at = :now
            WHERE id = :id
        """),
        {"pp": json.dumps(preference_packet, ensure_ascii=False), "id": trip_id, "now": _now()},
    )
    db.commit()
