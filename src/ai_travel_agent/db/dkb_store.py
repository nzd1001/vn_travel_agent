"""Destination Knowledge Base — structured + semantic read/write layer."""

import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ai_travel_agent.db.database import SessionLocal
from ai_travel_agent.db.dkb_constants import SEMANTIC_SCORE_THRESHOLD, TTL_BY_CATEGORY


def _ascii(s: str) -> str:
    """Normalize to ASCII so 'Hà Nội' matches stored 'Ha Noi'."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


def _embed(text_content: str) -> list[float] | None:
    """Generate embedding via OpenAI. Returns None if unavailable."""
    try:
        import os
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.embeddings.create(
            model="text-embedding-ada-002",
            input=text_content,
        )
        return response.data[0].embedding
    except Exception:
        return None


class DKBStore:
    """
    Cache-aside store for destination knowledge.

    Lookup order: structured DB → semantic vector → None (caller hits API).
    Write-back: upsert structured row + embed text chunk into pgvector.
    """

    def __init__(self, db: Session | None = None):
        self._external_db = db  # if provided, use it; else open own session

    def _session(self):
        if self._external_db:
            return self._external_db, False
        return SessionLocal(), True

    # ── READ ────────────────────────────────────────────────────────────────

    def lookup(self, destination: str, category: str) -> dict[str, Any] | None:
        """Exact structured lookup. Returns content_json or None if missing/stale."""
        db, owned = self._session()
        try:
            row = db.execute(
                text("""
                    SELECT content_json FROM destination_knowledge
                    WHERE destination = :dest
                    AND category = :cat
                    AND expires_at > :now
                """),
                {"dest": _ascii(destination), "cat": category, "now": _now()},
            ).fetchone()
            return dict(row[0]) if row else None
        finally:
            if owned:
                db.close()

    def semantic_search(
        self,
        destination: str,
        query: str,
        limit: int = 5,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Vector similarity search over destination_embeddings.
        Returns list of {text_chunk, score, category} above threshold.
        """
        embedding = _embed(query)
        if not embedding:
            return []

        db, owned = self._session()
        try:
            cat_filter = "AND category = :cat" if category else ""
            rows = db.execute(
                text(f"""
                    SELECT text_chunk, category,
                           1 - (embedding <=> :vec::vector) AS score
                    FROM destination_embeddings
                    WHERE destination = :dest
                    AND (expires_at IS NULL OR expires_at > :now)
                    {cat_filter}
                    ORDER BY score DESC
                    LIMIT :limit
                """),
                {
                    "vec": str(embedding),
                    "dest": _ascii(destination),
                    "now": _now(),
                    "cat": category,
                    "limit": limit,
                },
            ).fetchall()

            return [
                {"text_chunk": r[0], "category": r[1], "score": float(r[2])}
                for r in rows
                if float(r[2]) >= SEMANTIC_SCORE_THRESHOLD
            ]
        finally:
            if owned:
                db.close()

    def get_destination_context(self, destination: str) -> dict[str, Any]:
        """
        Pre-fetch all non-stale structured knowledge for a destination.
        Normalizes to ASCII so 'Hà Nội' matches stored 'Ha Noi'.
        """
        db, owned = self._session()
        try:
            rows = db.execute(
                text("""
                    SELECT category, content_json FROM destination_knowledge
                    WHERE destination = :dest
                    AND expires_at > :now
                """),
                {"dest": _ascii(destination), "now": _now()},
            ).fetchall()
            return {r[0]: r[1] for r in rows}
        finally:
            if owned:
                db.close()

    # ── WRITE ───────────────────────────────────────────────────────────────

    def write(
        self,
        destination: str,
        category: str,
        content: dict[str, Any],
        source: str,
        ttl_days: int | None = None,
    ) -> None:
        """
        Upsert structured row + embed summary text into pgvector.
        ttl_days defaults to TTL_BY_CATEGORY[category].
        """
        ttl = ttl_days or TTL_BY_CATEGORY.get(category, 90)
        expires_at = _now() + timedelta(days=ttl)

        db, owned = self._session()
        try:
            db.execute(
                text("""
                    INSERT INTO destination_knowledge
                        (id, destination, category, content_json, source, expires_at, created_at, updated_at)
                    VALUES
                        (:id, :dest, :cat, CAST(:content AS jsonb), :source, :expires_at, :now, :now)
                    ON CONFLICT (destination, category) DO UPDATE SET
                        content_json = EXCLUDED.content_json,
                        source       = EXCLUDED.source,
                        expires_at   = EXCLUDED.expires_at,
                        updated_at   = EXCLUDED.updated_at,
                        fetch_count  = destination_knowledge.fetch_count + 1
                """),
                {
                    "id": _uuid(),
                    "dest": _ascii(destination),
                    "cat": category,
                    "content": __import__("json").dumps(content, ensure_ascii=False),
                    "source": source,
                    "expires_at": expires_at,
                    "now": _now(),
                },
            )
            db.commit()

            # Embed and store text representation
            text_repr = _build_text_repr(destination, category, content)
            embedding = _embed(text_repr)
            if embedding:
                db.execute(
                    text("""
                        INSERT INTO destination_embeddings
                            (id, destination, category, text_chunk, embedding, source, expires_at, created_at)
                        VALUES
                            (:id, :dest, :cat, :chunk, CAST(:vec AS vector), :source, :expires_at, :now)
                    """),
                    {
                        "id": _uuid(),
                        "dest": _ascii(destination),
                        "cat": category,
                        "chunk": text_repr,
                        "vec": str(embedding),
                        "source": source,
                        "expires_at": expires_at,
                        "now": _now(),
                    },
                )
                db.commit()
        finally:
            if owned:
                db.close()

    def is_fresh(self, destination: str, category: str) -> bool:
        """Check if fresh entry exists without returning content."""
        return self.lookup(destination, category) is not None


# ── HELPERS ─────────────────────────────────────────────────────────────────

def _build_text_repr(destination: str, category: str, content: dict) -> str:
    """Build human-readable text chunk for embedding."""
    import json
    return f"{destination} {category}: {json.dumps(content, ensure_ascii=False)[:1000]}"
