"""Mem0-backed user profiling layer.

Replaces the old three-tier tag preference system. Mem0 auto-extracts natural-language
preference memories from conversation + HITL reactions, manages dedup/update/contradiction
internally, and serves semantic recall at query time. Self-hosted on the existing Supabase
pgvector instance (reuses DATABASE_URL).

Every helper degrades gracefully: if Mem0 is unavailable (import error, no Postgres, runtime
failure) the helpers log and no-op — they never raise into a request or graph path.
"""

import logging
import os
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_INFERENCE_MODEL = "gpt-4o-mini"
_EMBED_MODEL = "text-embedding-3-small"
_EMBED_DIMS = 1536
_COLLECTION = "mem0_memories"

# Cache the singleton; False sentinel means "tried and failed, don't retry".
_memory = None

# Substrings that indicate a dropped/stale pgvector connection (Supabase pooler closes
# idle connections). On these we discard the cached Memory so the next call rebuilds it.
_CONN_LOST_MARKERS = ("connection is lost", "connection is closed", "connection already closed",
                      "server closed the connection", "ssl connection has been closed",
                      "consuming input failed", "terminating connection")


def _is_conn_lost(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in _CONN_LOST_MARKERS)


def _reset_memory() -> None:
    """Drop the cached Memory so the next get_memory() rebuilds a fresh connection."""
    global _memory
    _memory = None


# libpq keepalive params keep mem0's pooled connections from being reaped by Supabase
# during idle gaps. mem0's PGVectorConfig has no keepalive fields, so they're passed via
# the connection_string (which overrides the individual params) where libpq honors them.
_KEEPALIVE_QS = "keepalives=1&keepalives_idle=30&keepalives_interval=10&keepalives_count=5"


def _parse_pg(url: str) -> dict | None:
    """Parse a postgres DATABASE_URL into pgvector connection kwargs. None if not postgres."""
    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgres"):
        return None
    conn_str = url + ("&" if "?" in url else "?") + _KEEPALIVE_QS
    return {
        "user": parsed.username or "postgres",
        "password": parsed.password or "",
        "host": parsed.hostname or "localhost",
        "port": str(parsed.port or 5432),
        "dbname": (parsed.path or "/postgres").lstrip("/") or "postgres",
        # Overrides the individual params above; carries TCP keepalives via libpq.
        "connection_string": conn_str,
    }


def get_memory():
    """Lazily build and cache the Mem0 Memory instance. Returns None if unavailable."""
    global _memory
    if _memory is not None:
        return _memory or None  # False → None

    db_url = os.getenv("MEM0_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
    pg = _parse_pg(db_url)
    if not pg:
        log.warning("Mem0 disabled: DATABASE_URL is not a postgres URL (pgvector required)")
        _memory = False
        return None

    try:
        from mem0 import Memory

        config = {
            "llm": {"provider": "openai", "config": {"model": _INFERENCE_MODEL}},
            "embedder": {
                "provider": "openai",
                "config": {"model": _EMBED_MODEL, "embedding_dims": _EMBED_DIMS},
            },
            "vector_store": {
                "provider": "pgvector",
                "config": {
                    "collection_name": _COLLECTION,
                    "embedding_model_dims": _EMBED_DIMS,
                    **pg,
                },
            },
        }
        _memory = Memory.from_config(config)
        log.info("Mem0 initialized (pgvector collection=%s)", _COLLECTION)
        return _memory
    except Exception as exc:
        log.warning("Mem0 init failed, personalization disabled: %s", exc)
        _memory = False
        return None


# ── WRITE ─────────────────────────────────────────────────────────────────────

def remember_conversation(user_id: str | None, messages: list[dict]) -> None:
    """Extract and store preference memories from a chat conversation."""
    mem = get_memory()
    if not mem or not user_id or not messages:
        return
    try:
        clean = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        if clean:
            mem.add(clean, user_id=user_id)
    except Exception as exc:
        if _is_conn_lost(exc):
            _reset_memory()
        log.warning("remember_conversation failed: %s", exc)


def remember_hitl(
    user_id: str | None,
    destination: str,
    preference_packet: dict | None,
    discovery_result: dict | None = None,
) -> None:
    """Convert HITL card reactions into NL preference statements and store them."""
    mem = get_memory()
    if not mem or not user_id or not preference_packet:
        return

    # Build card lookup for richer descriptions.
    card_lookup: dict[str, dict] = {}
    if discovery_result:
        for field in ("hotels", "activities", "attractions"):
            for card in discovery_result.get(field) or []:
                cid = str(card.get("id", ""))
                if cid:
                    card_lookup[cid] = card

    verb = {
        "must_have": "Loved",
        "interested": "Was interested in",
        "rejected": "Rejected",
    }
    statements: list[str] = []
    for field in ("hotels", "activities", "attractions"):
        for entry in preference_packet.get(field) or []:
            name = entry.get("name") or entry.get("id")
            reaction = entry.get("preference")
            if not name or reaction not in verb:
                continue
            card = card_lookup.get(str(entry.get("id", ""))) or {}
            desc = card.get("description") or ""
            note = entry.get("notes") or ""
            line = f"{verb[reaction]} {name}"
            if desc:
                line += f" ({desc[:80]})"
            line += f" in {destination}."
            if note:
                line += f" Note: {note}"
            statements.append(line)

    if not statements:
        return
    try:
        text = "Travel preferences observed from chosen and rejected places:\n" + "\n".join(statements)
        # infer=True lets Mem0 distill these into durable preference facts.
        mem.add(
            [{"role": "user", "content": text}],
            user_id=user_id,
            metadata={"destination": destination, "source": "hitl"},
        )
    except Exception as exc:
        if _is_conn_lost(exc):
            _reset_memory()
        log.warning("remember_hitl failed: %s", exc)


# ── READ ──────────────────────────────────────────────────────────────────────

def _result_list(raw) -> list[dict]:
    """Normalize Mem0 search/get_all return into a list of memory dicts."""
    if isinstance(raw, dict):
        return raw.get("results", []) or []
    if isinstance(raw, list):
        return raw
    return []


def recall(user_id: str | None, query: str, limit: int = 8) -> list[str]:
    """Semantic search of a user's memories. Returns memory strings (most relevant first).

    On a dropped pgvector connection, rebuilds the Memory once and retries — Supabase's
    pooler closes idle connections, which would otherwise leave the singleton permanently
    broken until a server restart.
    """
    if not user_id:
        return []
    for attempt in range(2):
        mem = get_memory()
        if not mem:
            return []
        try:
            raw = mem.search(query, filters={"user_id": user_id}, top_k=limit)
            return [m.get("memory", "") for m in _result_list(raw) if m.get("memory")]
        except Exception as exc:
            if attempt == 0 and _is_conn_lost(exc):
                log.info("recall: stale mem0 connection, rebuilding and retrying")
                _reset_memory()
                continue
            log.warning("recall failed: %s", exc)
            return []
    return []


def recall_profile_text(user_id: str | None, destination: str | None = None) -> str | None:
    """Build a compact preference block for prompt injection. None if no memories."""
    if not user_id:
        return None
    query = "travel preferences, likes, dislikes, accommodation, food, pace, activities"
    if destination:
        query += f" for a trip to {destination}"
    memories = recall(user_id, query, limit=10)
    if not memories:
        return None
    return "\n".join(f"- {m}" for m in memories)
