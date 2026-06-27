import io
import json
import logging
import logging.config
import os
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Iterator

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse

from ai_travel_agent.api.auth import router as auth_router
from ai_travel_agent.api.deps import get_optional_user
from ai_travel_agent.api.itinerary_utils import itinerary_json_to_markdown
from ai_travel_agent.api.models import ChatRequest, ChatResponse, ModifyPlanRequest
from ai_travel_agent.api.orchestrator_models import PreferencePacket
from ai_travel_agent.api.trip_store import trip_store
from ai_travel_agent.db.database import init_db

load_dotenv()

_log_dir = Path("logs")
_log_dir.mkdir(exist_ok=True)
_log_file = _log_dir / f"{__import__('datetime').datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.log"

logging.config.dictConfig({
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
            "stream": "ext://sys.stdout",
        },
        "file": {
            "class": "logging.FileHandler",
            "formatter": "default",
            "filename": str(_log_file),
            "encoding": "utf-8",
        },
    },
    "loggers": {
        "ai_travel_agent": {
            "handlers": ["console", "file"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
})

#from ai_travel_agent.tracing import setup_tracing
#setup_tracing()

init_db()

app = FastAPI(title="AI Travel Agent API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3001"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)

# LangGraph graph singleton — initialized in startup event
travel_graph = None
_lg_cp_cm = None   # context manager kept open for checkpointer connection lifetime


@app.on_event("startup")
async def _startup():
    global travel_graph, _lg_cp_cm
    from ai_travel_agent.graph.graphs import build_travel_graph
    db_url = os.getenv("DATABASE_URL", "")
    if "postgres" in db_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        _lg_cp_cm = AsyncPostgresSaver.from_conn_string(db_url)
        cp = await _lg_cp_cm.__aenter__()
        await cp.setup()
    else:
        import aiosqlite as _aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        conn = await _aiosqlite.connect("data/lg_checkpoints.db")
        cp = AsyncSqliteSaver(conn)
    travel_graph = build_travel_graph().compile(checkpointer=cp)


@app.on_event("shutdown")
async def _shutdown():
    global _lg_cp_cm
    if _lg_cp_cm is not None:
        try:
            await _lg_cp_cm.__aexit__(None, None, None)
        except Exception:
            pass


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}



@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(
    req: ChatRequest,
    user_id: str | None = Depends(get_optional_user),
) -> ChatResponse:
    from ai_travel_agent.api.chat_agent import chat
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_memory import UserMemoryStore
    from ai_travel_agent.db.user_repo import create_session, save_message

    import logging
    _log = logging.getLogger(__name__)

    session_id = req.session_id
    user_profile: str | None = None
    messages = list(req.messages)
    memory = UserMemoryStore()

    # Session bookkeeping + profile loading are best-effort: a dropped DB connection
    # (Supabase idle-timeout) must degrade to "answer without history", never a 500.
    try:
        with SessionLocal() as db:
            if user_id:
                if not session_id:
                    sess = create_session(db, user_id=user_id)
                    session_id = sess.id

                # Resume session: if frontend sends empty messages, load from DB
                if not messages and session_id:
                    db_msgs = memory.get_session_messages(db, session_id)
                    messages = [type(req.messages[0])(role=m["role"], content=m["content"]) for m in db_msgs] if db_msgs else messages

                if messages and messages[-1].role == "user":
                    save_message(db, session_id=session_id, role="user", content=messages[-1].content)

                # Base profile (name + past trips) + Mem0-recalled learned preferences
                ctx = memory.get_user_context(db, user_id)
                user_profile = memory.format_context_for_prompt(ctx)
                try:
                    from ai_travel_agent.memory.mem0_store import recall_profile_text
                    learned = recall_profile_text(user_id)
                    if learned:
                        user_profile = (user_profile or "") + f"\n\nLearned travel preferences:\n{learned}"
                except Exception:
                    pass

                # Load agent traces for post-plan explainability
                if req.trip_id:
                    try:
                        from ai_travel_agent.db.agent_trace_repo import get_traces_for_job
                        traces = get_traces_for_job(db, req.trip_id)
                        if traces:
                            trace_lines = []
                            for t in traces:
                                agent = t.get("agent") or t.get("agent_name", "agent")
                                reasoning = t.get("reasoning") or ""
                                selected = t.get("selected")
                                if reasoning or selected:
                                    trace_lines.append(f"- {agent}: {reasoning or str(selected)[:120]}")
                            if trace_lines:
                                traces_str = "\n".join(trace_lines)
                                user_profile = (user_profile or "") + f"\n\n## Agent Research Notes\n{traces_str}"
                    except Exception:
                        pass
    except Exception as exc:
        _log.warning("chat_endpoint DB/profile load failed, continuing without history: %s", exc)

    from ai_travel_agent.api.models import Message as MsgModel
    msg_objs = [MsgModel(role=m.role, content=m.content) if hasattr(m, "role") else MsgModel(**m) for m in messages]
    try:
        response = chat(msg_objs, req.itinerary, user_profile=user_profile)
    except Exception as exc:
        # Transient LLM/upstream failures should not surface as a raw 500 toast.
        _log.warning("chat() failed: %s", exc)
        return ChatResponse(
            message="Xin lỗi, mình gặp sự cố tạm thời khi xử lý. Bạn thử gửi lại tin nhắn nhé.",
            session_id=session_id,
        )

    if user_id and session_id:
        try:
            with SessionLocal() as db:
                save_message(db, session_id=session_id, role="assistant", content=response.message)
        except Exception as exc:
            _log.warning("chat_endpoint assistant save_message failed: %s", exc)

    # When user confirms trip ready, capture the conversation (incl. preference corrections) into Mem0
    if response.ready_to_plan and user_id:
        import threading
        recent_msgs = [{"role": m.role, "content": m.content} for m in msg_objs]

        def _remember():
            try:
                from ai_travel_agent.memory.mem0_store import remember_conversation
                remember_conversation(user_id, recent_msgs)
            except Exception:
                pass

        threading.Thread(target=_remember, daemon=True).start()

    response.session_id = session_id
    return response


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    """
    Return messages and last known trip state for a session.
    Frontend calls on mount to restore state after page reload.
    """
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_memory import UserMemoryStore

    memory = UserMemoryStore()
    with SessionLocal() as db:
        messages = memory.get_session_messages(db, session_id)

    # Look up most recent completed job for this user (trip_id stored in localStorage on frontend)
    # Return messages; trip state fetched separately via /api/orchestrate/{trip_id}/stream or job lookup
    return {"session_id": session_id, "messages": messages}


@app.get("/api/orchestrate/{trip_id}/modify/{modify_id}/stream")
def orchestrate_stream_modification(trip_id: str, modify_id: str):
    """SSE stream for orchestrated modification — delegates to trip_store polling."""
    def generator() -> Iterator[str]:
        mod = trip_store.get_modification(modify_id)
        if not mod:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Modification not found'})}\n\n"
            return
        if mod.trip_id != trip_id:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Modification does not belong to this trip'})}\n\n"
            return
        yield f"data: {json.dumps({'type': 'status', 'message': 'Updating your itinerary...'})}\n\n"
        while True:
            time.sleep(3)
            mod = trip_store.get_modification(modify_id)
            if mod and mod.status == "complete" and mod.updated_itinerary_json:
                yield f"data: {json.dumps({'type': 'complete', 'itinerary_json': mod.updated_itinerary_json, 'itinerary': mod.updated_itinerary})}\n\n"
                return
            if mod and mod.status == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': mod.error})}\n\n"
                return
            yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── MODIFICATION ENDPOINT (LangGraph-backed) ────────────────────────────────

@app.post("/api/orchestrate/{trip_id}/modify")
def orchestrate_modify(trip_id: str, req: ModifyPlanRequest) -> dict:
    """Modification mini-graph; job state lives in plan_jobs DB."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import get_job as _get_plan_job
    with SessionLocal() as db:
        job = _get_plan_job(db, trip_id)
    if not job or job["status"] != "complete":
        raise HTTPException(status_code=404, detail="Plan not found or not complete")

    task_packet = job.get("task_packet") or {}
    lang = task_packet.get("language", "vi")
    currency = "VND" if lang == "vi" else "USD"

    modification_inputs = {
        "what": req.modification.what,
        "details": req.modification.details,
        "day": str(req.modification.day) if req.modification.day else "",
        "trip_context": req.trip_context or "",
        "current_itinerary_json": req.current_itinerary_json,
        "destination": job["destination"],
        "days": str(job["days"]),
        "start_date": job["start_date"] or "",
        "preferences": task_packet.get("budget", ""),
        "language": lang,
        "currency": currency,
    }

    modify_id = f"{trip_id}_mod_{uuid.uuid4().hex[:8]}"
    trip_store.add_modification(modify_id, trip_id)

    modification_state = {
        "modification": {
            "what": req.modification.what,
            "details": req.modification.details,
            "day": str(req.modification.day) if req.modification.day else "",
            "trip_context": req.trip_context or "",
            "current_itinerary_json": req.current_itinerary_json,
        },
        "research_result": "",
        "updated_itinerary_json": {},
    }

    def _run_mod() -> None:
        import asyncio as _asyncio
        from langgraph.checkpoint.memory import MemorySaver
        from ai_travel_agent.graph.graphs import build_modification_graph
        trip_store.set_modification_running(modify_id)
        try:
            cp = MemorySaver()
            graph = build_modification_graph().compile(checkpointer=cp)
            config = {"configurable": {"thread_id": modify_id}}
            result = _asyncio.run(graph.ainvoke(modification_state, config=config))
            updated_json = result.get("updated_itinerary_json", {})
            if not updated_json:
                raise RuntimeError("Modification graph returned no updated itinerary")
            updated_md = itinerary_json_to_markdown(updated_json)
            trip_store.set_modification_result(modify_id, updated_json, updated_md)
            _lg_save_result(trip_id, updated_json, updated_md)
        except Exception as exc:
            trip_store.set_modification_error(modify_id, str(exc))

    threading.Thread(target=_run_mod, daemon=True).start()
    return {"modify_id": modify_id, "status": "started"}


# ── LANGGRAPH ENDPOINTS ──────────────────────────────────────────────────────

from typing import Optional as _Optional
from pydantic import BaseModel as _BaseModel


class LangGraphStartRequest(_BaseModel):
    """Flat trip-details request for /api/langgraph/start. Mirrors TripInfo + session_id."""
    destination: str
    days: int
    start_date: str
    budget: str
    people: _Optional[int] = None
    travel_with: _Optional[str] = None
    interests: _Optional[str] = None
    accommodation: _Optional[str] = None
    special_requests: _Optional[str] = None
    language: str = "vi"
    origin_city: _Optional[str] = None
    transport: _Optional[str] = None   # preferred transport mode (flight | car | bus | train | taxi | motorbike)
    session_id: _Optional[str] = None


async def _lg_store_trip_inputs(trip_id: str, task_packet: dict, user_id: str | None) -> None:
    """Create plan_jobs row + store initial task_packet."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import create_job, store_trip_inputs
    with SessionLocal() as db:
        try:
            create_job(
                db,
                trip_id=trip_id,
                user_id=user_id,
                destination=task_packet.get("destination", ""),
                days=task_packet.get("days", 0),
                start_date=task_packet.get("start_date", ""),
                task_packet=task_packet,
            )
        except Exception:
            pass  # row may already exist
        store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)


async def _lg_mark_trip_resuming(trip_id: str, preference_packet: dict) -> None:
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import mark_trip_resuming
    with SessionLocal() as db:
        mark_trip_resuming(db, trip_id=trip_id, preference_packet=preference_packet)


def _lg_save_result(trip_id: str, itinerary_json: dict, itinerary_md: str) -> None:
    """Persist completed itinerary to plan_jobs so download endpoints can access it."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import set_result
    try:
        with SessionLocal() as db:
            set_result(db, trip_id=trip_id, result={
                "itinerary_json": itinerary_json,
                "itinerary": itinerary_md,
            })
    except Exception:
        pass  # non-critical — downloads fall back to checkpointer state


@app.post("/api/langgraph/start")
async def lg_start(
    request: LangGraphStartRequest,
    user=Depends(get_optional_user),
):
    """Create a new plan job. Graph runs when /stream is connected."""
    trip_id = str(uuid.uuid4())
    task_packet = request.model_dump()
    # Store session_id inside task_packet so finalize_node can link trip to chat session
    if request.session_id:
        task_packet["_session_id"] = request.session_id
    user_id = str(user) if user else None
    await _lg_store_trip_inputs(trip_id, task_packet, user_id)
    return {"trip_id": trip_id}


@app.post("/api/langgraph/{trip_id}/preferences")
async def lg_preferences(trip_id: str, packet: PreferencePacket):
    """Store user HITL preferences. Frontend reconnects to /stream to resume graph."""
    await _lg_mark_trip_resuming(trip_id, packet.model_dump())
    return {"status": "ok"}


_PLAN_NODES = {
    "context_extractor",
    "hotel_researcher", "activity_researcher",
    "transport_researcher", "synthesizer", "hitl_checkpoint",
    "hitl_modification_router",
    "geocode_hotel", "route_optimizer", "restaurant", "travel_times", "planner", "finalize",
}


@app.get("/api/langgraph/{trip_id}/stream")
async def lg_stream(trip_id: str):
    """Stream LangGraph execution events via SSE.

    First call: starts graph from initial inputs (discovery phase).
    Second call (after preferences submitted): resumes from interrupt (planning phase).
    """
    from langgraph.types import Command
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import clear_preference_packet, get_job, load_trip_inputs

    with SessionLocal() as db:
        raw = load_trip_inputs(db, trip_id=trip_id)
        job = get_job(db, trip_id)
        if isinstance(raw, Command):
            # Consume-once: a reconnect must never replay this packet — after a
            # modify request the graph re-interrupts, and replaying the stale
            # Command would trigger re-research in a loop.
            clear_preference_packet(db, trip_id=trip_id)

    config = {"configurable": {"thread_id": trip_id}}

    if isinstance(raw, Command):
        # Resume from interrupt — pass Command directly; LangGraph loads checkpoint state
        inputs = raw
    else:
        snapshot = await travel_graph.aget_state(config)
        pending_interrupts = [t for t in (snapshot.tasks or []) if t.interrupts]
        if pending_interrupts:
            # Reconnect while paused at HITL (any round) — re-emit the checkpoint
            # instead of restarting discovery from scratch.
            interrupt_val = pending_interrupts[0].interrupts[0].value

            async def replay():
                yield f"data: {json.dumps({'type': 'hitl_checkpoint', 'discovery_result': interrupt_val})}\n\n"

            return StreamingResponse(
                replay(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        elif snapshot.next:
            # Disconnected mid-run — resume the in-flight run in place
            inputs = None
        else:
            # Phase 1: first run — build full TravelState initial dict
            task_packet = raw  # flat fields: {destination, days, ...}
            inputs = {
                "task_packet":        task_packet,
                "user_id":            job.get("user_id") if job else None,
                "trip_id":            trip_id,
                "hotel_context":      "",
                "activity_context":   "",
                "restaurant_context": "",
                "transport_context":  "",
                "planner_context":    "",
                "hotel_result":       "",
                "activity_result":    "",
                "transport_result":   "",
                "hitl_round":           0,
                "modification_targets": [],
                "modification_feedback": {},
                "previous_options":     {},
            }

    async def generate():
        import asyncio as _asyncio
        queue: _asyncio.Queue = _asyncio.Queue()

        async def _drain():
            try:
                async for event in travel_graph.astream_events(inputs, config=config, version="v2"):
                    await queue.put(event)
            finally:
                await queue.put(None)  # sentinel

        drain_task = _asyncio.create_task(_drain())
        try:
            while True:
                try:
                    event = await _asyncio.wait_for(queue.get(), timeout=15.0)
                except _asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
                    continue
                if event is None:
                    break
                evt = event.get("event", "")
                name = event.get("name", "")
                if evt == "on_chain_start" and name in _PLAN_NODES:
                    yield f"data: {json.dumps({'type': 'status', 'node': name})}\n\n"
                elif evt == "on_tool_start":
                    yield f"data: {json.dumps({'type': 'tool_call', 'tool': name})}\n\n"

            # Propagate exception from drain_task if graph failed
            if drain_task.done() and not drain_task.cancelled():
                exc = drain_task.exception()
                if exc:
                    import traceback as _tb
                    import logging as _log
                    _log.getLogger(__name__).error(
                        "Graph execution failed:\n%s",
                        "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
                    )
                    raise exc

            # Stream ended cleanly — determine why
            state = await travel_graph.aget_state(config)
            tasks_with_interrupts = [t for t in (state.tasks or []) if t.interrupts]
            if tasks_with_interrupts:
                # Graph paused at interrupt() — HITL checkpoint
                interrupt_val = tasks_with_interrupts[0].interrupts[0].value
                yield f"data: {json.dumps({'type': 'hitl_checkpoint', 'discovery_result': interrupt_val})}\n\n"
            elif state.next:
                # Graph has remaining nodes but no interrupt — unexpected state
                yield f"data: {json.dumps({'type': 'error', 'error': f'Graph stalled at: {list(state.next)}'})}\n\n"
            else:
                result_json = state.values.get("itinerary_json", {})
                result_md   = state.values.get("itinerary_md", "")
                _lg_save_result(trip_id, result_json, result_md)
                yield f"data: {json.dumps({'type': 'complete', 'itinerary_json': result_json, 'itinerary': result_md})}\n\n"
        except Exception as exc:
            import traceback as _tb, logging as _log
            _log.getLogger(__name__).error(
                "SSE stream error:\n%s",
                "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
            )
            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)})}\n\n"
        finally:
            drain_task.cancel()

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _lg_get_itinerary(trip_id: str) -> tuple[dict, str]:
    """Return (itinerary_json, itinerary_md) for a LangGraph trip.

    Reads from plan_jobs result_json first (saved when graph completes),
    then falls back to checkpointer state.
    """
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import get_job
    with SessionLocal() as db:
        job = get_job(db, trip_id)
    if job and job.get("result"):
        result = job["result"]
        return result.get("itinerary_json", {}), result.get("itinerary", "")
    return {}, ""


@app.get("/api/langgraph/{trip_id}/download/zip")
def lg_download_zip(trip_id: str):
    itinerary_json, itinerary_md = _lg_get_itinerary(trip_id)
    if not itinerary_json:
        raise HTTPException(status_code=404, detail="Plan not ready — generate a trip first")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if itinerary_md:
            zf.writestr("travel_itinerary.md", itinerary_md.encode("utf-8"))
        zf.writestr(
            "travel_itinerary.json",
            json.dumps(itinerary_json, ensure_ascii=False, indent=2).encode("utf-8"),
        )
    buf.seek(0)
    return Response(
        content=buf.read(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="travel_package.zip"'},
    )


@app.get("/api/langgraph/{trip_id}/download/pdf")
def lg_download_pdf(trip_id: str):
    itinerary_json, _ = _lg_get_itinerary(trip_id)
    if not itinerary_json:
        raise HTTPException(status_code=404, detail="Plan not ready — generate a trip first")
    try:
        from ai_travel_agent.api.pdf_generator import generate_pdf
        pdf_bytes = generate_pdf(itinerary_json)
        dest = itinerary_json.get("destination", "trip")
        ascii_dest = str(dest).encode("ascii", errors="ignore").decode("ascii").replace(" ", "_") or "trip"
        return Response(
            content=bytes(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="itinerary_{ascii_dest}.pdf"'},
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF error: {exc}")


# ── PHOTO CACHE ──────────────────────────────────────────────────────────────

_photo_cache: dict[str, str | None] = {}


@app.get("/api/photos")
def get_place_photo(q: str) -> dict:
    """Return a Google Maps photo URL for a place name via SerpAPI. Cached in-process."""
    if q in _photo_cache:
        return {"url": _photo_cache[q]}
    try:
        from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
        result = serpapi_maps_search(q, destination="")
        url = result.get("thumbnail") if result else None
        _photo_cache[q] = url
        return {"url": url}
    except Exception:
        _photo_cache[q] = None
        return {"url": None}


def main() -> None:
    uvicorn.run("ai_travel_agent.api.server:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
