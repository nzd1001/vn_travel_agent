"""Initialise OpenLit tracing (exports to Langfuse via OTEL) for the CrewAI pipeline.

Call setup_tracing() once at process start, after load_dotenv().
If Langfuse keys are absent the function is a no-op so the app still runs.
"""
import os

_initialized = False


def setup_tracing() -> None:
    global _initialized
    if _initialized:
        return

    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()

    if not (public_key and secret_key):
        return

    try:
        import openlit
        openlit.init(
            # agno instrumentor has an async-generator bug; not used in this project
            disabled_instrumentors=["agno"],
            # metrics exporter not configured — suppress histogram errors
            disable_metrics=True,
        )
        _initialized = True
    except Exception as exc:
        print(f"Warning: Langfuse/OpenLit init failed — tracing disabled. ({exc})")
