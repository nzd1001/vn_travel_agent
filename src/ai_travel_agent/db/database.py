import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Anchor DB path to the project root (two levels above this file: db/ → api or db/ → src/...)
_PROJECT_ROOT = Path(__file__).resolve().parents[3]  # …/src/ai_travel_agent/db/database.py → project root
_DEFAULT_DB = f"sqlite:///{_PROJECT_ROOT / 'data' / 'travel_agent.db'}"

_DB_URL = os.getenv("DATABASE_URL", _DEFAULT_DB)

engine = create_engine(_DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from ai_travel_agent.db import models  # noqa: F401 — registers models with Base
    from sqlalchemy import inspect as sa_inspect

    db_path = Path(_DB_URL.replace("sqlite:///", ""))
    db_path.parent.mkdir(parents=True, exist_ok=True)

    inspector = sa_inspect(engine)
    if inspector.has_table("users"):
        existing_cols = {c["name"] for c in inspector.get_columns("users")}
        expected_cols = {"id", "email", "name", "password_hash", "avatar_url", "preferences_json", "created_at", "updated_at"}
        if not expected_cols.issubset(existing_cols):
            Base.metadata.drop_all(engine)

    Base.metadata.create_all(engine)
