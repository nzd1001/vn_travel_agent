import io
import json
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
from ai_travel_agent.api.models import ChatRequest, ChatResponse, ModifyPlanRequest, PlanRequest
from ai_travel_agent.api.trip_store import trip_store
from ai_travel_agent.db.database import init_db
from ai_travel_agent.db.user_repo import get_user_by_id

load_dotenv()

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


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}



@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(
    req: ChatRequest,
    user_id: str | None = Depends(get_optional_user),
) -> ChatResponse:
    from ai_travel_agent.api.chat_agent import chat
    from ai_travel_agent.api.preferences import format_user_profile
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import create_session, save_message

    session_id = req.session_id
    user_profile: str | None = None

    with SessionLocal() as db:
        if user_id:
            if not session_id:
                sess = create_session(db, user_id=user_id)
                session_id = sess.id
            if req.messages and req.messages[-1].role == "user":
                save_message(db, session_id=session_id, role="user", content=req.messages[-1].content)

            user = get_user_by_id(db, user_id)
            if user and user.preferences_json:
                user_profile = format_user_profile(user.name, user.preferences_json)

    response = chat(req.messages, req.itinerary, user_profile=user_profile)

    if user_id and session_id:
        with SessionLocal() as db:
            save_message(db, session_id=session_id, role="assistant", content=response.message)

    response.session_id = session_id
    return response


def _get_language(info) -> str:
    return getattr(info, "language", "vi") or "vi"


def _get_currency(info) -> str:
    return "VND" if _get_language(info) == "vi" else "USD"


def _format_preferences(info) -> str:
    lang = _get_language(info)
    currency = _get_currency(info)
    parts = [
        f"Language: {lang}",
        f"Currency: {currency}",
        f"Budget: {info.budget}",
    ]
    if info.people:
        parts.append(f"Number of travelers: {info.people}")
    if info.interests:
        parts.append(f"Interests: {info.interests}")
    if info.accommodation:
        parts.append(f"Accommodation preference: {info.accommodation}")
    if info.special_requests:
        parts.append(f"Special requests: {info.special_requests}")
    return "\n".join(parts)


def itinerary_json_to_markdown(data: dict) -> str:
    lines = [f"# Travel Itinerary: {data.get('destination', '')}", ""]
    acc = data.get("accommodation")
    if acc:
        lines += ["## Accommodation", f"**Hotel Name**: {acc.get('name', '')}"]
        if acc.get("address"):     lines.append(f"**Location**: {acc['address']}")
        if acc.get("price"):       lines.append(f"**Nightly Rate**: {acc['price']}")
        if acc.get("total"):       lines.append(f"**Total for stay**: {acc['total']}")
        if acc.get("description"): lines.append(f"**Why Chosen**: {acc['description']}")
        lines.append("")
    for day in data.get("days", []):
        lines.append(f"### Day {day['number']}: {day.get('date', '')} — {day.get('theme', '')}")
        if day.get("weather"):
            lines.append(f"**Weather Note**: {day['weather']}")
        lines.append("")
        for sec in day.get("sections", []):
            st = sec.get("section_time", "")
            lines.append(f"#### {sec.get('label', '')} ({st})" if st else f"#### {sec.get('label', '')}")
            for act in sec.get("activities", []):
                t, n = act.get("time", ""), act.get("name", "")
                lines.append(f"- **{t} - {n}**" if t else f"- **{n}**")
                if act.get("description"): lines.append(f"  - **Description**: {act['description']}")
                if act.get("address"):     lines.append(f"  - **Address**: {act['address']}")
                if act.get("cost"):        lines.append(f"  - **Estimated Cost**: {act['cost']}")
                if act.get("travel"):      lines.append(f"  - **Travel**: {act['travel']}")
            lines.append("")
        if day.get("total_cost"):
            lines.append(f"**Daily Total**: {day['total_cost']}")
        lines.append("")
    cs = data.get("cost_summary")
    if cs:
        lines.append("## Cost Summary")
        if cs.get("accommodation_total"): lines.append(f"- Accommodation: {cs['accommodation_total']}")
        for i, dt in enumerate(cs.get("daily_totals", []), 1):
            lines.append(f"- Day {i}: {dt}")
        if cs.get("grand_total"): lines.append(f"- **Grand Total**: {cs['grand_total']}")
        if cs.get("budget"):      lines.append(f"- Budget: {cs['budget']}")
        if cs.get("notes"):       lines.append(f"- {cs['notes']}")
    return "\n".join(lines)


def _run_planning(
    trip_id: str,
    destination: str,
    days: int,
    start_date: str,
    preferences: str,
    language: str = "vi",
    currency: str = "VND",
    user_id: str | None = None,
) -> None:
    from ai_travel_agent.crew import AiTravelAgent
    trip_store.set_running(trip_id)
    try:
        crew_preferences = preferences
        if user_id:
            from ai_travel_agent.api.preferences import format_user_profile
            from ai_travel_agent.db.database import SessionLocal
            try:
                with SessionLocal() as db:
                    user = get_user_by_id(db, user_id)
                    if user and user.preferences_json:
                        profile = format_user_profile(user.name, user.preferences_json)
                        crew_preferences = f"{preferences}\n\nReturning traveler profile: {profile}"
            except Exception:
                pass

        AiTravelAgent().crew().kickoff(inputs={
            "destination": destination,
            "days": str(days),
            "start_date": start_date,
            "preferences": crew_preferences,
            "language": language,
            "currency": currency,
        })
        json_path = Path("exports/travel_itinerary.json")
        itinerary_json = json.loads(json_path.read_text(encoding="utf-8"))
        itinerary_md = itinerary_json_to_markdown(itinerary_json)
        Path("exports/travel_itinerary.md").write_text(itinerary_md, encoding="utf-8")
        cal_path = Path("exports/calendar_events.txt")
        calendar_events = cal_path.read_text(encoding="utf-8") if cal_path.exists() else ""
        ics_files = sorted(Path("exports").glob("*.ics"), key=lambda p: p.stat().st_mtime)
        ics_filename = ics_files[-1].name if ics_files else ""
        trip_store.set_result(trip_id, {
            "itinerary_json": itinerary_json,
            "itinerary": itinerary_md,
            "calendar_events": calendar_events,
            "ics_filename": ics_filename,
        })

        if user_id:
            from ai_travel_agent.api.preferences import extract_preferences_from_trip
            from ai_travel_agent.db.database import SessionLocal
            from ai_travel_agent.db.user_repo import get_recent_messages, update_preferences
            try:
                with SessionLocal() as db:
                    past = get_recent_messages(db, user_id=user_id, limit=30)
                    prefs = extract_preferences_from_trip(
                        messages=past,
                        destination=destination,
                        budget=preferences,
                        days=days,
                        interests=preferences,
                    )
                    if prefs:
                        update_preferences(db, user_id=user_id, prefs=prefs)
            except Exception:
                pass  # preference extraction is non-critical

    except Exception as exc:
        trip_store.set_error(trip_id, str(exc))


def _run_modification(trip_id: str, modify_id: str, modification: dict) -> None:
    from ai_travel_agent.crew import AiTravelAgent
    trip_store.set_modification_running(modify_id)
    try:
        result = AiTravelAgent().modification_crew(modification).kickoff(inputs=modification)
        if hasattr(result, 'pydantic') and result.pydantic:
            updated_json = result.pydantic.model_dump()
        else:
            updated_json = json.loads(str(result))
        updated_md = itinerary_json_to_markdown(updated_json)
        trip_store.set_modification_result(modify_id, updated_json, updated_md)
        trip_store.update_itinerary(trip_id, updated_json, updated_md)
    except Exception as exc:
        trip_store.set_modification_error(modify_id, str(exc))


@app.post("/api/plan/start")
def start_planning(
    req: PlanRequest,
    user_id: str | None = Depends(get_optional_user),
) -> dict:
    info = req.trip_info
    trip_store.add_job(req.trip_id, info.destination, str(info.days), info.start_date, _format_preferences(info))
    thread = threading.Thread(
        target=_run_planning,
        args=(req.trip_id, info.destination, info.days, info.start_date, _format_preferences(info), _get_language(info), _get_currency(info), user_id),
        daemon=True,
    )
    thread.start()
    return {"trip_id": req.trip_id, "status": "started"}


@app.get("/api/plan/{trip_id}/stream")
def stream_planning(trip_id: str):
    def generator() -> Iterator[str]:
        job = trip_store.get_job(trip_id)
        if not job:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Trip not found'})}\n\n"
            return
        yield f"data: {json.dumps({'type': 'status', 'message': f'Planning your trip to {job.destination}...'})}\n\n"
        while True:
            time.sleep(3)
            job = trip_store.get_job(trip_id)
            if job and job.status == "complete" and job.result:
                yield f"data: {json.dumps({'type': 'complete', **job.result})}\n\n"
                return
            if job and job.status == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': job.error})}\n\n"
                return
            yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/plan/{trip_id}/download/pdf")
def download_pdf(trip_id: str):
    try:
        job = trip_store.get_job(trip_id)
        itinerary_json = job.result.get("itinerary_json") if (job and job.result) else None
        dest = job.destination if job else "trip"

        # Fallback: server reloads (--reload) wipe the in-memory store.
        # Always serve the last exported file so the button works after reload.
        if not itinerary_json:
            fallback = Path("exports/travel_itinerary.json")
            if fallback.exists():
                itinerary_json = json.loads(fallback.read_text(encoding="utf-8"))
                dest = itinerary_json.get("destination", dest)
            else:
                raise HTTPException(status_code=404, detail="Plan not ready — generate a trip first")

        from ai_travel_agent.api.pdf_generator import generate_pdf
        pdf_bytes = generate_pdf(itinerary_json)
        if not isinstance(pdf_bytes, (bytes, bytearray)):
            raise TypeError(f"generate_pdf returned {type(pdf_bytes)}, expected bytes")

        # HTTP headers must be Latin-1; strip diacritics from the filename
        ascii_dest = str(dest).encode("ascii", errors="ignore").decode("ascii").replace(" ", "_") or "trip"
        return Response(
            content=bytes(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="itinerary_{ascii_dest}.pdf"'},
        )
    except HTTPException:
        raise
    except Exception as exc:
        import traceback as _tb
        _tb.print_exc()
        raise HTTPException(status_code=500, detail=f"PDF error: {exc}")


@app.get("/api/plan/{trip_id}/download/zip")
def download_zip(trip_id: str):
    job = trip_store.get_job(trip_id)
    # Fallback: exports/ files always exist even after server reload
    exports_exist = any((Path("exports") / f).exists() for f in ("travel_itinerary.md", "calendar_events.txt"))
    if (not job or job.status != "complete" or not job.result) and not exports_exist:
        raise HTTPException(status_code=404, detail="Plan not ready")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for filename in ("travel_itinerary.md", "calendar_events.txt"):
            p = Path("exports") / filename
            if p.exists():
                zf.write(p, filename)
        ics_name = job.result.get("ics_filename", "") if (job and job.result) else ""
        if not ics_name:
            ics_files = sorted(Path("exports").glob("*.ics"), key=lambda p: p.stat().st_mtime)
            ics_name = ics_files[-1].name if ics_files else ""
        if ics_name:
            p = Path("exports") / ics_name
            if p.exists():
                zf.write(p, ics_name)
    buf.seek(0)
    return Response(
        content=buf.read(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="travel_package.zip"'},
    )


@app.post("/api/plan/{trip_id}/modify")
def start_modification(trip_id: str, req: ModifyPlanRequest) -> dict:
    job = trip_store.get_job(trip_id)
    if not job or job.status != "complete":
        raise HTTPException(status_code=404, detail="Plan not found or not complete")

    mod = req.modification
    prefs = job.preferences or ""
    lang = "vi"
    for line in prefs.splitlines():
        if line.startswith("Language:"):
            lang = line.split(":", 1)[1].strip()
            break
    currency = "VND" if lang == "vi" else "USD"
    modification_inputs = {
        "what": mod.what,
        "details": mod.details,
        "day": str(mod.day) if mod.day else "",
        "trip_context": req.trip_context or "",
        "current_itinerary_json": req.current_itinerary_json,
        # Agent template variables from agents.yaml
        "destination": job.destination,
        "days": job.days,
        "start_date": job.start_date,
        "preferences": prefs,
        "language": lang,
        "currency": currency,
    }

    modify_id = f"{trip_id}_mod_{uuid.uuid4().hex[:8]}"
    trip_store.add_modification(modify_id, trip_id)

    thread = threading.Thread(
        target=_run_modification,
        args=(trip_id, modify_id, modification_inputs),
        daemon=True,
    )
    thread.start()
    return {"modify_id": modify_id, "status": "started"}


@app.get("/api/plan/{trip_id}/modify/{modify_id}/stream")
def stream_modification(trip_id: str, modify_id: str):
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


_photo_cache: dict[str, str | None] = {}


@app.get("/api/photos")
def get_place_photo(q: str) -> dict:
    """Return a photo URL for a place name via TripAdvisor (search → photos). Cached in-process."""
    if q in _photo_cache:
        return {"url": _photo_cache[q]}
    try:
        from ai_travel_agent.tools.tripadvisor_tool import TripAdvisorApiClient
        client = TripAdvisorApiClient()
        search = client.get_json("location/search", {"searchQuery": q, "language": "en"})
        results = search.get("data", [])
        if not results:
            _photo_cache[q] = None
            return {"url": None}
        location_id = results[0].get("location_id")
        if not location_id:
            _photo_cache[q] = None
            return {"url": None}
        photo_data = client.get_json(f"location/{location_id}/photos", {"language": "en"})
        photos = photo_data.get("data", [])
        if not photos:
            _photo_cache[q] = None
            return {"url": None}
        images = photos[0].get("images", {})
        url = (
            images.get("medium", {}).get("url")
            or images.get("large", {}).get("url")
            or images.get("small", {}).get("url")
        )
        _photo_cache[q] = url or None
        return {"url": url or None}
    except Exception:
        _photo_cache[q] = None
        return {"url": None}


def main() -> None:
    uvicorn.run("ai_travel_agent.api.server:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
