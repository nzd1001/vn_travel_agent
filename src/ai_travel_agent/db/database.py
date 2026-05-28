import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from dotenv import load_dotenv

load_dotenv()

_DB_URL = os.getenv("DATABASE_URL")
if not _DB_URL:
    raise RuntimeError("DATABASE_URL environment variable not set")

# Supabase/Postgres engine — no SQLite args needed
engine = create_engine(
    _DB_URL,
    pool_pre_ping=True,       # detect stale connections
    pool_size=5,
    max_overflow=10,
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from ai_travel_agent.db import models  # noqa: F401 — registers models with Base
    Base.metadata.create_all(engine)
    _create_memory_tables()


def _create_memory_tables() -> None:
    """Create user memory tables not managed by ORM."""
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS trips (
                id          TEXT PRIMARY KEY,
                user_id     TEXT,
                destination TEXT NOT NULL,
                days        INTEGER,
                start_date  TEXT,
                budget      TEXT,
                itinerary_json  JSONB,
                itinerary_md    TEXT,
                created_at  TIMESTAMPTZ DEFAULT NOW()
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS trip_embeddings (
                id          TEXT PRIMARY KEY,
                trip_id     TEXT REFERENCES trips(id) ON DELETE CASCADE,
                user_id     TEXT,
                text_chunk  TEXT NOT NULL,
                embedding   VECTOR(1536),
                created_at  TIMESTAMPTZ DEFAULT NOW()
            )
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_trip_embeddings_user
                ON trip_embeddings (user_id)
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS place_interactions (
                id          TEXT PRIMARY KEY,
                user_id     TEXT NOT NULL,
                trip_id     TEXT,
                destination TEXT,
                place_name  TEXT NOT NULL,
                place_type  TEXT,
                reaction    TEXT NOT NULL,
                notes       TEXT,
                created_at  TIMESTAMPTZ DEFAULT NOW()
            )
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_place_interactions_user
                ON place_interactions (user_id)
        """))
        conn.commit()
