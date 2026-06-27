import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from dotenv import load_dotenv

load_dotenv()

_DB_URL = os.getenv("DATABASE_URL")
if not _DB_URL:
    raise RuntimeError("DATABASE_URL environment variable not set")

# Supabase/Postgres engine — no SQLite args needed.
# pool_pre_ping replaces a connection found dead at checkout; pool_recycle proactively
# retires connections before Supabase's idle timeout closes them; TCP keepalives keep
# otherwise-idle sockets from being reaped server-side.
engine = create_engine(
    _DB_URL,
    pool_pre_ping=True,       # detect stale connections at checkout
    pool_recycle=1800,        # recycle connections older than 30 min
    pool_size=5,
    max_overflow=10,
    connect_args={
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    },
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
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS attractions (
                id              TEXT PRIMARY KEY,
                destination     TEXT NOT NULL,
                name            TEXT NOT NULL,
                name_en         TEXT,
                description     TEXT,
                lat             DOUBLE PRECISION,
                lng             DOUBLE PRECISION,
                photo_url       TEXT,
                google_maps_url TEXT,
                time_restriction TEXT DEFAULT 'Day',
                rating          NUMERIC,
                price           TEXT,
                area            TEXT,
                duration_hours  NUMERIC,
                tags            TEXT[] DEFAULT '{}',
                source          TEXT,
                created_at      TIMESTAMPTZ DEFAULT NOW(),
                updated_at      TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE (destination, name)
            )
        """))
        conn.execute(text("""
            ALTER TABLE attractions ADD COLUMN IF NOT EXISTS name_en TEXT
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_attractions_tags ON attractions USING GIN (tags)
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_attractions_dest ON attractions (destination)
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS cuisines (
                id          TEXT PRIMARY KEY,
                destination TEXT NOT NULL,
                name        TEXT NOT NULL,
                description TEXT,
                tags        TEXT[] DEFAULT '{}',
                source      TEXT,
                created_at  TIMESTAMPTZ DEFAULT NOW(),
                updated_at  TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE (destination, name)
            )
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_cuisines_tags ON cuisines USING GIN (tags)
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_cuisines_dest ON cuisines (destination)
        """))
        conn.commit()
