"""CRUD layer for plan_jobs table."""

import json
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session


def _now() -> datetime:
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
    db.execute(
        text("UPDATE plan_jobs SET status = :status, updated_at = :now WHERE id = :id"),
        {"status": status, "id": trip_id, "now": _now()},
    )
    db.commit()


def set_discovery_result(db: Session, *, trip_id: str, discovery_result: dict) -> None:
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
