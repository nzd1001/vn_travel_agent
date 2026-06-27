"""Dump Mem0 memories. Usage:
    python scripts/inspect_memories.py                 # list all rows in mem0_memories
    python scripts/inspect_memories.py <user_id>       # Mem0 get_all() for one user
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv()


def dump_raw_table() -> None:
    """Raw SQL dump — works even if Mem0 schema differs. Shows every stored memory."""
    from sqlalchemy import create_engine, text

    url = os.getenv("MEM0_DATABASE_URL") or os.getenv("DATABASE_URL")
    eng = create_engine(url)
    with eng.connect() as conn:
        exists = conn.execute(text(
            "SELECT to_regclass('public.mem0_memories')"
        )).scalar()
        if not exists:
            print("Table mem0_memories does not exist yet (no memories written).")
            return
        rows = conn.execute(text(
            "SELECT * FROM mem0_memories ORDER BY 1 LIMIT 200"
        )).mappings().all()
        print(f"{len(rows)} row(s) in mem0_memories\n")
        for r in rows:
            d = dict(r)
            # payload/metadata column name varies by mem0 version — print whole row compactly
            print({k: v for k, v in d.items() if k != "vector" and k != "embedding"})


def dump_via_mem0(user_id: str) -> None:
    from ai_travel_agent.memory.mem0_store import get_memory

    mem = get_memory()
    if not mem:
        print("Mem0 unavailable (check DATABASE_URL is postgres + OPENAI_API_KEY).")
        return
    raw = mem.get_all(filters={"user_id": user_id})
    results = raw.get("results", raw) if isinstance(raw, dict) else raw
    print(f"{len(results)} memory(ies) for user_id={user_id}\n")
    for m in results:
        print("-", m.get("memory"), " | meta:", m.get("metadata"))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        dump_via_mem0(sys.argv[1])
    else:
        dump_raw_table()
