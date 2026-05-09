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
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from ai_travel_agent.api.models import ChatRequest, ChatResponse, ModifyPlanRequest, PlanRequest
from ai_travel_agent.api.itinerary_utils import extract_day_section
from ai_travel_agent.api.trip_store import trip_store

load_dotenv()

#from ai_travel_agent.tracing import setup_tracing
#setup_tracing()

app = FastAPI(title="AI Travel Agent API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3001"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(req: ChatRequest) -> ChatResponse:
    from ai_travel_agent.api.chat_agent import chat
    return chat(req.messages, req.itinerary)


def _format_preferences(info) -> str:
    parts = [f"Budget: {info.budget}"]
    if info.people:
        parts.append(f"Number of travelers: {info.people}")
    if info.interests:
        parts.append(f"Interests: {info.interests}")
    if info.accommodation:
        parts.append(f"Accommodation preference: {info.accommodation}")
    if info.special_requests:
        parts.append(f"Special requests: {info.special_requests}")
    return "\n".join(parts)


def _run_planning(trip_id: str, destination: str, days: int, start_date: str, preferences: str) -> None:
    from ai_travel_agent.crew import AiTravelAgent
    trip_store.set_running(trip_id)
    try:
        AiTravelAgent().crew().kickoff(inputs={
            "destination": destination,
            "days": str(days),
            "start_date": start_date,
            "preferences": preferences,
        })
        itinerary = Path("exports/travel_itinerary.md").read_text(encoding="utf-8")
        calendar_events = Path("exports/calendar_events.txt").read_text(encoding="utf-8")
        ics_files = sorted(Path("exports").glob("*.ics"), key=lambda p: p.stat().st_mtime)
        ics_filename = ics_files[-1].name if ics_files else ""
        trip_store.set_result(trip_id, {
            "itinerary": itinerary,
            "calendar_events": calendar_events,
            "ics_filename": ics_filename,
        })
    except Exception as exc:
        trip_store.set_error(trip_id, str(exc))


def _run_modification(
    trip_id: str,
    modify_id: str,
    current_itinerary: str,
    modification: dict,
    section_start: int,
    section_end: int,
) -> None:
    from ai_travel_agent.crew import AiTravelAgent
    trip_store.set_modification_running(modify_id)
    try:
        result = AiTravelAgent().modification_crew(modification).kickoff(inputs=modification)
        updated_section = str(result)
        if modification.get("day"):
            updated_itinerary = (
                current_itinerary[:section_start]
                + updated_section
                + current_itinerary[section_end:]
            )
        else:
            updated_itinerary = updated_section
        trip_store.set_modification_result(modify_id, updated_itinerary)
        trip_store.update_itinerary(trip_id, updated_itinerary)
    except Exception as exc:
        trip_store.set_modification_error(modify_id, str(exc))


@app.post("/api/plan/start")
def start_planning(req: PlanRequest) -> dict:
    info = req.trip_info
    trip_store.add_job(req.trip_id, info.destination, str(info.days), info.start_date, _format_preferences(info))
    thread = threading.Thread(
        target=_run_planning,
        args=(req.trip_id, info.destination, info.days, info.start_date, _format_preferences(info)),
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


@app.get("/api/plan/{trip_id}/download/zip")
def download_zip(trip_id: str):
    job = trip_store.get_job(trip_id)
    if not job or job.status != "complete" or not job.result:
        raise HTTPException(status_code=404, detail="Plan not ready")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for filename in ("travel_itinerary.md", "calendar_events.txt"):
            p = Path("exports") / filename
            if p.exists():
                zf.write(p, filename)
        ics_name = job.result.get("ics_filename", "")
        if ics_name:
            p = Path("exports") / ics_name
            if p.exists():
                zf.write(p, ics_name)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="travel_package.zip"'},
    )


@app.post("/api/plan/{trip_id}/modify")
def start_modification(trip_id: str, req: ModifyPlanRequest) -> dict:
    job = trip_store.get_job(trip_id)
    if not job or job.status != "complete":
        raise HTTPException(status_code=404, detail="Plan not found or not complete")

    mod = req.modification
    if mod.day:
        section, start, end = extract_day_section(req.current_itinerary, mod.day)
    else:
        section = req.current_itinerary
        start, end = 0, len(req.current_itinerary)

    modification_inputs = {
        "what": mod.what,
        "details": mod.details,
        "day": str(mod.day) if mod.day else "",
        "trip_context": req.trip_context or "",
        "current_section": section,
        # Agent template variables from agents.yaml
        "destination": job.destination,
        "days": job.days,
        "start_date": job.start_date,
        "preferences": job.preferences,
    }

    modify_id = f"{trip_id}_mod_{uuid.uuid4().hex[:8]}"
    trip_store.add_modification(modify_id, trip_id)

    thread = threading.Thread(
        target=_run_modification,
        args=(trip_id, modify_id, req.current_itinerary, modification_inputs, start, end),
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
            if mod and mod.status == "complete" and mod.updated_itinerary:
                yield f"data: {json.dumps({'type': 'complete', 'itinerary': mod.updated_itinerary})}\n\n"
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
