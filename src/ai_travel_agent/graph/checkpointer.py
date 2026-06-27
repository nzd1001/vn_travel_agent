# src/ai_travel_agent/graph/checkpointer.py
import os


async def get_checkpointer(db_url: str | None = None):
    """Return an async checkpointer.

    Uses AsyncPostgresSaver if DATABASE_URL contains 'postgres', else AsyncSqliteSaver.
    The checkpointer manages LangGraph checkpoint tables separately from app tables.
    """
    url = db_url or os.getenv("DATABASE_URL", "")

    if "postgres" in url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        cp = AsyncPostgresSaver.from_conn_string(url)
        await cp.setup()  # creates langgraph_checkpoints + langgraph_writes tables
        return cp

    # AsyncSqliteSaver.from_conn_string is an async context manager (not a coroutine),
    # so we open the connection directly and instantiate the saver.
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    # Strip 'sqlite:///' prefix if present (aiosqlite expects a file path)
    sqlite_path = url.replace("sqlite:///", "") if url.startswith("sqlite:///") else "data/lg_checkpoints.db"
    conn = await aiosqlite.connect(sqlite_path)
    cp = AsyncSqliteSaver(conn)
    return cp
