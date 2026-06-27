"""CRUD layer for agent_traces table."""

import json
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session


def _now() -> datetime:
    return datetime.now(timezone.utc)


def write_trace(
    db: Session,
    *,
    job_id: str,
    agent_name: str,
    options_considered: list,
    filtered_out: list,
    selected: list,
    reasoning: str,
    confidence: float = 0.8,
) -> None:
    db.execute(
        text("""
            INSERT INTO agent_traces
                (id, job_id, agent_name, options_considered, filtered_out, selected, reasoning, confidence, created_at)
            VALUES
                (:id, :job_id, :agent, CAST(:opt AS jsonb), CAST(:filt AS jsonb),
                 CAST(:sel AS jsonb), :reasoning, :conf, :now)
        """),
        {
            "id": str(uuid.uuid4()),
            "job_id": job_id,
            "agent": agent_name,
            "opt": json.dumps(options_considered, ensure_ascii=False),
            "filt": json.dumps(filtered_out, ensure_ascii=False),
            "sel": json.dumps(selected, ensure_ascii=False),
            "reasoning": reasoning[:2000],
            "conf": confidence,
            "now": _now(),
        },
    )
    db.commit()


def get_traces_for_job(db: Session, job_id: str) -> list[dict]:
    rows = db.execute(
        text("""
            SELECT agent_name, options_considered, filtered_out, selected,
                   reasoning, confidence, created_at
            FROM agent_traces
            WHERE job_id = :job_id
            ORDER BY created_at
        """),
        {"job_id": job_id},
    ).fetchall()
    return [
        {
            "agent": r[0],
            "options_considered": r[1] or [],
            "filtered_out": r[2] or [],
            "selected": r[3] or [],
            "reasoning": r[4],
            "confidence": r[5],
            "created_at": str(r[6]),
        }
        for r in rows
    ]


def extract_trace_from_output(raw_output: str) -> dict:
    """Best-effort extraction of trace fields from agent text output.

    Looks for a ---TRACE--- JSON block first; falls back to heuristics.
    """
    # Try structured TRACE block
    trace_match = re.search(r"---TRACE---\s*(\{.*?\})\s*(?:---|$)", raw_output, re.DOTALL)
    if trace_match:
        try:
            data = json.loads(trace_match.group(1))
            return {
                "options_considered": data.get("options_considered", []),
                "filtered_out": data.get("filtered_out", []),
                "selected": data.get("selected", []),
                "reasoning": data.get("reasoning", ""),
                "confidence": float(data.get("confidence", 0.8)),
            }
        except (json.JSONDecodeError, ValueError):
            pass

    # Heuristic: extract bullet-list items as options_considered
    bullets = re.findall(r"^[-•*]\s+(.+)$", raw_output, re.MULTILINE)
    options = [b.strip() for b in bullets[:10]]

    return {
        "options_considered": options,
        "filtered_out": [],
        "selected": [],
        "reasoning": raw_output[:500],
        "confidence": 0.75,
    }
