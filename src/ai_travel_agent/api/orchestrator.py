"""TravelOrchestrator — owns the full agentic trip-planning lifecycle.

Flow:
  start()  →  [thread] _run_discovery()  →  DB: hitl_wait
                                          ↓
  submit_preferences()  →  [thread] _run_planning()  →  DB: complete
"""

import json
import re
import threading
import uuid
from pathlib import Path

from ai_travel_agent.api.orchestrator_models import (
    DiscoveryResult,
    FlightCard,
    HitlCard,
    PreferencePacket,
    RestaurantCard,
    TaskPacket,
)
from ai_travel_agent.db.database import SessionLocal
from ai_travel_agent.db.agent_trace_repo import extract_trace_from_output, get_traces_for_job, write_trace
from ai_travel_agent.db.plan_job_repo import (
    create_job,
    get_job,
    set_discovery_result,
    set_error,
    set_preference_packet,
    set_result,
    update_result_itinerary,
    update_status,
)


def _extract_json(text: str) -> str:
    """Strip markdown fences and return the first JSON object/array found."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    # Collapse double-brace LLM artefact {{ ... }} → { ... }
    text = re.sub(r"\{\{", "{", text)
    text = re.sub(r"\}\}", "}", text)
    # Find first { or [
    for start_char in ('{', '['):
        idx = text.find(start_char)
        if idx != -1:
            return text[idx:]
    return text


class TravelOrchestrator:
    """
    Owns the full trip-planning lifecycle: discovery → HITL → targeted planning.

    All state lives in Postgres plan_jobs table — no in-memory store.
    """

    # ── PUBLIC API ──────────────────────────────────────────────────────────

    def start(self, task_packet: TaskPacket, user_id: str | None = None, session_id: str | None = None) -> str:
        """Create a new plan job and kick off discovery in a background thread."""
        trip_id = str(uuid.uuid4())
        # Inject session_id into stored task_packet so _run_planning can retrieve it
        tp_dict = task_packet.model_dump()
        if session_id:
            tp_dict["_session_id"] = session_id
        with SessionLocal() as db:
            create_job(
                db,
                trip_id=trip_id,
                user_id=user_id,
                destination=task_packet.destination,
                days=task_packet.days,
                start_date=task_packet.start_date,
                task_packet=tp_dict,
            )

        thread = threading.Thread(
            target=self._run_discovery,
            args=(trip_id, task_packet, user_id),
            daemon=True,
        )
        thread.start()
        return trip_id

    def submit_preferences(self, trip_id: str, packet: PreferencePacket) -> None:
        """Accept user HITL verdicts and kick off targeted planning."""
        with SessionLocal() as db:
            job = get_job(db, trip_id)
            if not job:
                raise ValueError(f"Job {trip_id} not found")
            if job["status"] != "hitl_wait":
                raise ValueError(f"Job {trip_id} is in status '{job['status']}', expected 'hitl_wait'")
            set_preference_packet(db, trip_id=trip_id, preference_packet=packet.model_dump())

        thread = threading.Thread(
            target=self._run_planning,
            args=(trip_id,),
            daemon=True,
        )
        thread.start()

    def get_job(self, trip_id: str) -> dict | None:
        with SessionLocal() as db:
            return get_job(db, trip_id)

    def update_result_after_modification(
        self, trip_id: str, itinerary_json: dict, itinerary_md: str
    ) -> None:
        with SessionLocal() as db:
            update_result_itinerary(
                db, trip_id=trip_id, itinerary_json=itinerary_json, itinerary_md=itinerary_md
            )

    # ── DISCOVERY PHASE ─────────────────────────────────────────────────────

    def get_traces(self, trip_id: str) -> list[dict]:
        with SessionLocal() as db:
            return get_traces_for_job(db, trip_id)

    def _run_discovery(self, trip_id: str, task_packet: TaskPacket, user_id: str | None = None) -> None:
        with SessionLocal() as db:
            update_status(db, trip_id=trip_id, status="research_r1")

        try:
            # Check DKB cache for destination context
            dkb_context: dict | None = None
            try:
                from ai_travel_agent.db.dkb_store import DKBStore
                store = DKBStore()
                ctx = store.get_destination_context(task_packet.destination)
                if ctx:
                    dkb_context = ctx
                    print(f"[DKB] hit for '{task_packet.destination}': categories={list(ctx.keys())}", flush=True)
                else:
                    print(f"[DKB] miss for '{task_packet.destination}' (no cached data)", flush=True)
            except Exception as e:
                print(f"[DKB] error: {e}", flush=True)

            # Build final profile = base trip prefs + resolved inferred profile
            user_resolved_profile: str | None = None
            try:
                parts = []
                if task_packet.people:
                    parts.append(f"Travelers: {task_packet.people}")
                if task_packet.interests:
                    parts.append(f"Interests: {task_packet.interests}")
                if task_packet.accommodation:
                    parts.append(f"Accommodation preference: {task_packet.accommodation}")
                if task_packet.special_requests:
                    parts.append(f"Special requests: {task_packet.special_requests}")
                if user_id:
                    resolved_str = _load_resolved_profile_str(user_id)
                    if resolved_str:
                        parts.append(resolved_str)
                if parts:
                    user_resolved_profile = "\n".join(parts)
            except Exception:
                pass

            from ai_travel_agent.crew import AiTravelAgent
            agent = AiTravelAgent()
            needs_flight = bool(task_packet.origin_city)
            disc_crew = agent.discovery_crew(
                destination=task_packet.destination,
                days=task_packet.days,
                start_date=task_packet.start_date,
                budget=task_packet.budget,
                language=task_packet.language,
                dkb_context=dkb_context,
                job_id=trip_id,
                user_profile=user_resolved_profile,
                needs_flight=needs_flight,
                origin_city=task_packet.origin_city,
            )
            result = disc_crew.kickoff(inputs={
                "destination": task_packet.destination,
                "days": str(task_packet.days),
                "start_date": task_packet.start_date,
                "preferences": task_packet.budget,
                "language": task_packet.language,
                "currency": "VND" if task_packet.language == "vi" else "USD",
            })

            # Write agent traces from discovery crew
            _write_crew_traces(trip_id, disc_crew)

            discovery = self._parse_discovery_result(str(result), task_packet.destination)

            # Defense: if synthesizer failed to parse flight JSON, inject directly from task output.
            flight_task = getattr(disc_crew, '_flight_task', None)
            if flight_task and getattr(flight_task, 'output', None) and not discovery.flights:
                raw = (getattr(flight_task.output, 'raw', '') or '').strip()
                if raw and 'NO FLIGHT NEEDED' not in raw and 'NO_FLIGHTS_FOUND' not in raw:
                    try:
                        flight_data = json.loads(_extract_json(raw))
                        if isinstance(flight_data, dict):
                            discovery.flights = [
                                self._coerce_flight(f, f"f{i}")
                                for i, f in enumerate(flight_data.get("flights", []), 1)
                            ]
                            discovery.flight_recommendation = flight_data.get("recommendation", "")
                    except Exception:
                        pass

            with SessionLocal() as db:
                set_discovery_result(db, trip_id=trip_id, discovery_result=discovery.model_dump())

            # Write-back to DKB cache
            _write_discovery_to_dkb(task_packet.destination, discovery)

        except Exception as exc:
            with SessionLocal() as db:
                set_error(db, trip_id=trip_id, error=str(exc))

    def _parse_discovery_result(self, raw: str, destination: str) -> DiscoveryResult:
        """Parse crew output into DiscoveryResult. Fallback to empty lists on bad JSON."""
        try:
            cleaned = _extract_json(raw)
            data = json.loads(cleaned)
            if isinstance(data, dict) and "hotels" in data:
                hotels = [self._coerce_card(c, "hotel", f"h{i}") for i, c in enumerate(data.get("hotels", []), 1)]
                activities = [self._coerce_card(c, "activity", f"a{i}") for i, c in enumerate(data.get("activities", []), 1)]
                attractions = [self._coerce_card(c, "attraction", f"t{i}") for i, c in enumerate(data.get("attractions", []), 1)]
                restaurants = [self._coerce_restaurant(c, f"res{i}") for i, c in enumerate(data.get("restaurants", []), 1)]
                flights = [self._coerce_flight(c, f"f{i}") for i, c in enumerate(data.get("flights", []), 1)]
                activities = self._enrich_missing_urls(activities, destination)
                attractions = self._enrich_missing_urls(attractions, destination)
                restaurants = self._enrich_restaurant_urls(restaurants, destination)
                return DiscoveryResult(
                    destination=data.get("destination", destination),
                    hotels=hotels,
                    activities=activities,
                    attractions=attractions,
                    restaurants=restaurants,
                    flights=flights,
                    flight_recommendation=data.get("flight_recommendation", ""),
                )
        except Exception:
            pass
        # Fallback — return empty discovery so HITL can still proceed
        return DiscoveryResult(destination=destination)

    def _enrich_missing_urls(self, cards: list, destination: str) -> list:
        """For activities/attractions lacking a TripAdvisor URL, fetch photo + maps link from SerpAPI."""
        from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
        for card in cards:
            if card.url:
                continue  # TripAdvisor URL present — skip
            result = serpapi_maps_search(card.name, destination)
            if result:
                card.photo_url = result.get("thumbnail")
                place_id = result.get("place_id")
                if place_id:
                    card.google_maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
        return cards

    _ALLOWED_URL_DOMAINS = {"tripadvisor.com", "tripadvisor.vn", "google.com"}

    def _validate_place_url(self, url: str | None) -> str | None:
        """Accept only TripAdvisor or Google Maps URLs. Reject blogs/travel sites."""
        if not url:
            return None
        try:
            from urllib.parse import urlparse
            domain = urlparse(url).netloc.lower().lstrip("www.")
            if any(domain.endswith(d) for d in self._ALLOWED_URL_DOMAINS):
                return url
        except Exception:
            pass
        return None

    def _validate_photo_url(self, url: str | None) -> str | None:
        """Accept only known-public photo CDN URLs. Rejects lh5/AF1Qip (requires auth)."""
        if not url:
            return None
        if "lh3.googleusercontent.com/gps-cs-s/" in url:
            return url
        if "serpapi.com/images/" in url:
            return url
        if "media-cdn.tripadvisor.com" in url or "dynamic-media-cdn.tripadvisor.com" in url:
            return url
        return None

    def _coerce_card(self, item: dict, card_type: str, fallback_id: str) -> HitlCard:
        return HitlCard(
            id=str(item.get("id", fallback_id)),
            type=card_type,
            name=str(item.get("name", "Unknown")),
            description=str(item.get("description", "")),
            price=item.get("price"),
            rating=item.get("rating"),
            area=item.get("area"),
            tags=item.get("tags", []),
            duration_hours=item.get("duration_hours"),
            season_note=item.get("season_note"),
            url=self._validate_place_url(item.get("url")),
        )

    def _coerce_restaurant(self, item: dict, fallback_id: str) -> RestaurantCard:
        raw_url = item.get("url") or item.get("google_maps_url") or ""
        return RestaurantCard(
            id=str(item.get("id", fallback_id)),
            meal_slot=str(item.get("meal_slot", "")),
            name=str(item.get("name", "Unknown")),
            cuisine=str(item.get("cuisine", "")),
            must_try_dish=str(item.get("must_try_dish", "")),
            price_range=str(item.get("price_range", "")),
            area=str(item.get("area", "")),
            url=str(raw_url),
            photo_url=self._validate_photo_url(item.get("photo_url")),
            google_maps_url=self._validate_place_url(item.get("google_maps_url") or raw_url or None),
        )

    def _inject_restaurant_media(self, itinerary_json: dict, discovery_result: dict) -> dict:
        """Inject photo_url + google_maps_url from RestaurantCards into matching itinerary activities."""
        restaurants = discovery_result.get("restaurants", [])
        if not restaurants:
            return itinerary_json
        # Build lookup: lowercased name → restaurant dict
        lookup = {r["name"].lower(): r for r in restaurants if r.get("name")}
        for day in itinerary_json.get("days", []):
            for section in day.get("sections", []):
                for activity in section.get("activities", []):
                    act_name = activity.get("name", "").lower()
                    if not act_name:
                        continue
                    match = None
                    # Exact or substring match
                    if act_name in lookup:
                        match = lookup[act_name]
                    else:
                        for rest_name, rest in lookup.items():
                            if act_name in rest_name or rest_name in act_name:
                                match = rest
                                break
                    if match:
                        if match.get("photo_url") and not activity.get("photo_url"):
                            activity["photo_url"] = match["photo_url"]
                        if match.get("google_maps_url"):
                            activity["google_maps_url"] = match["google_maps_url"]
                            # Overwrite hallucinated/CID url with verified place_id URL
                            activity["url"] = match["google_maps_url"]
        return itinerary_json

    def _enrich_restaurant_urls(self, restaurants: list, destination: str) -> list:
        """Fetch SerpAPI data for restaurants missing valid photo_url or place_id google_maps_url."""
        import logging
        _log = logging.getLogger(__name__)
        from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
        for card in restaurants:
            has_valid_photo = bool(card.photo_url)
            has_place_id_url = card.google_maps_url and "place_id" in card.google_maps_url
            if has_valid_photo and has_place_id_url:
                continue
            result = serpapi_maps_search(card.name, destination)
            if not result:
                _log.warning("[enrich_restaurant] no SerpAPI result for %r — CID/photo not fixed", card.name)
                continue
            if not has_valid_photo:
                card.photo_url = self._validate_photo_url(result.get("thumbnail"))
            if not has_place_id_url:
                place_id = result.get("place_id")
                if place_id:
                    card.google_maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                    card.url = card.google_maps_url
        return restaurants

    def _coerce_flight(self, item: dict, fallback_id: str) -> FlightCard:
        return FlightCard(
            id=str(item.get("id", fallback_id)),
            direction=str(item.get("direction", "outbound")),
            airline=str(item.get("airline", "")),
            flight_number=str(item.get("flight_number", "")),
            origin_city=str(item.get("origin_city", "")),
            origin_time=str(item.get("origin_time", "")),
            destination_city=str(item.get("destination_city", "")),
            destination_time=str(item.get("destination_time", "")),
            duration=str(item.get("duration", "")),
            stops=int(item.get("stops", 0)),
            price=str(item.get("price", "")),
            logo_url=str(item.get("logo_url", "")),
            booking_url=str(item.get("booking_url", "")),
        )

    # ── PLANNING PHASE ──────────────────────────────────────────────────────

    def _run_planning(self, trip_id: str) -> None:
        with SessionLocal() as db:
            job = get_job(db, trip_id)

        if not job:
            return

        try:
            task_packet_data = job["task_packet"] or {}
            pref_data = job["preference_packet"] or {}
            task_packet = TaskPacket(**task_packet_data)
            pref_packet = PreferencePacket(**pref_data)

            # Build enriched preferences string
            base_prefs = _format_base_preferences(task_packet)
            pref_str = f"{base_prefs}\n\n{pref_packet.to_prompt_str()}"

            # Prepend resolved inferred profile if available
            user_id = job.get("user_id")
            if user_id:
                try:
                    resolved_str = _load_resolved_profile_str(user_id)
                    if resolved_str:
                        pref_str = f"## Returning Traveler Profile\n{resolved_str}\n\n{pref_str}"
                except Exception:
                    pass

            language = task_packet.language
            currency = "VND" if language == "vi" else "USD"

            from ai_travel_agent.crew import AiTravelAgent

            # Load discovery result JSON for targeted crew synthesis task
            disc_result_raw = job.get("discovery_result") or {}
            discovery_json = json.dumps(disc_result_raw, ensure_ascii=False)

            targeted = AiTravelAgent().targeted_crew(
                discovery_json=discovery_json,
                pref_str=pref_str,
                job_id=trip_id,
            )
            targeted.kickoff(inputs={
                "destination": task_packet.destination,
                "days": str(task_packet.days),
                "start_date": task_packet.start_date,
                "preferences": pref_str,
                "language": language,
                "currency": currency,
            })

            # Write agent traces from targeted crew
            _write_crew_traces(trip_id, targeted)

            json_path = Path("exports/travel_itinerary.json")
            itinerary_json = json.loads(json_path.read_text(encoding="utf-8"))
            itinerary_json = self._inject_restaurant_media(itinerary_json, disc_result_raw)
            json_path.write_text(json.dumps(itinerary_json, ensure_ascii=False, indent=2), encoding="utf-8")

            from ai_travel_agent.api.server import itinerary_json_to_markdown
            itinerary_md = itinerary_json_to_markdown(itinerary_json)
            Path("exports/travel_itinerary.md").write_text(itinerary_md, encoding="utf-8")

            cal_path = Path("exports/calendar_events.txt")
            calendar_events = cal_path.read_text(encoding="utf-8") if cal_path.exists() else ""

            ics_files = sorted(Path("exports").glob("*.ics"), key=lambda p: p.stat().st_mtime)
            ics_filename = ics_files[-1].name if ics_files else ""

            result = {
                "itinerary_json": itinerary_json,
                "itinerary": itinerary_md,
                "calendar_events": calendar_events,
                "ics_filename": ics_filename,
            }

            with SessionLocal() as db:
                set_result(db, trip_id=trip_id, result=result)

            # Extract and save user preferences post-plan
            if user_id:
                try:
                    _extract_and_save_prefs(user_id, task_packet, pref_str)
                except Exception:
                    pass
                try:
                    _save_trip_memory(
                        user_id=user_id,
                        trip_id=trip_id,
                        task_packet=task_packet,
                        itinerary_json=itinerary_json,
                        itinerary_md=itinerary_md,
                        preference_packet=pref_packet,
                        discovery_result=disc_result_raw,
                        session_id=task_packet_data.get("_session_id"),
                    )
                except Exception:
                    pass
                try:
                    _refresh_inferred_preferences(user_id, trip_id, task_packet.special_requests or "")
                except Exception:
                    pass

        except Exception as exc:
            with SessionLocal() as db:
                set_error(db, trip_id=trip_id, error=str(exc))


# ── HELPERS ─────────────────────────────────────────────────────────────────

def _write_crew_traces(trip_id: str, crew) -> None:
    """Extract and persist AgentTrace for each task that has output."""
    try:
        from ai_travel_agent.db.database import SessionLocal

        for task in getattr(crew, "tasks", []):
            output = getattr(task, "output", None)
            if output is None:
                continue
            raw = str(output)
            agent_obj = getattr(task, "agent", None)
            agent_name = getattr(agent_obj, "role", "unknown") if agent_obj else "unknown"
            trace = extract_trace_from_output(raw)
            with SessionLocal() as db:
                write_trace(
                    db,
                    job_id=trip_id,
                    agent_name=agent_name,
                    **trace,
                )
    except Exception:
        pass  # traces are non-critical


def _format_base_preferences(tp: TaskPacket) -> str:
    lang = tp.language
    currency = "VND" if lang == "vi" else "USD"
    parts = [f"Language: {lang}", f"Currency: {currency}", f"Budget: {tp.budget}"]
    if tp.people:
        parts.append(f"Number of travelers: {tp.people}")
    if tp.interests:
        parts.append(f"Interests: {tp.interests}")
    if tp.accommodation:
        parts.append(f"Accommodation preference: {tp.accommodation}")
    if tp.special_requests:
        parts.append(f"Special requests: {tp.special_requests}")
    return "\n".join(parts)


def _extract_and_save_prefs(user_id: str, task_packet: TaskPacket, pref_str: str) -> None:
    from ai_travel_agent.api.preferences import extract_preferences_from_trip
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import get_recent_messages, update_preferences

    with SessionLocal() as db:
        past = get_recent_messages(db, user_id=user_id, limit=30)
        prefs = extract_preferences_from_trip(
            messages=past,
            destination=task_packet.destination,
            budget=task_packet.budget,
            days=task_packet.days,
            interests=pref_str,
        )
        if prefs:
            update_preferences(db, user_id=user_id, prefs=prefs)


def _save_trip_memory(
    *,
    user_id: str,
    trip_id: str,
    task_packet: TaskPacket,
    itinerary_json: dict,
    itinerary_md: str,
    preference_packet: PreferencePacket,
    discovery_result: dict | None = None,
    session_id: str | None = None,
) -> None:
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_memory import UserMemoryStore

    memory = UserMemoryStore()
    with SessionLocal() as db:
        memory.save_trip(
            db,
            user_id=user_id,
            trip_id=trip_id,
            destination=task_packet.destination,
            days=task_packet.days,
            start_date=task_packet.start_date,
            budget=task_packet.budget,
            itinerary_json=itinerary_json,
            itinerary_md=itinerary_md,
            session_id=session_id,
        )
        memory.save_place_interactions(
            db,
            user_id=user_id,
            trip_id=trip_id,
            destination=task_packet.destination,
            preference_packet=preference_packet.model_dump(),
            discovery_result=discovery_result,
        )


def _write_discovery_to_dkb(destination: str, discovery: "DiscoveryResult") -> None:
    """Write discovery results back to DKB so future trips skip API calls."""
    try:
        from ai_travel_agent.db.dkb_store import DKBStore
        store = DKBStore()

        if discovery.hotels:
            store.write(
                destination=destination,
                category="hotels",
                content={"hotels": [h.model_dump() for h in discovery.hotels]},
                source="booking_crew",
                ttl_days=30,
            )
        if discovery.activities:
            store.write(
                destination=destination,
                category="activities",
                content={"activities": [a.model_dump() for a in discovery.activities]},
                source="tripadvisor_crew",
                ttl_days=60,
            )
        if discovery.attractions:
            store.write(
                destination=destination,
                category="attractions",
                content={"attractions": [a.model_dump() for a in discovery.attractions]},
                source="tripadvisor_crew",
                ttl_days=60,
            )
        if discovery.restaurants:
            store.write(
                destination=destination,
                category="cuisine",
                content={"restaurants": [r.model_dump() for r in discovery.restaurants]},
                source="restaurant_crew",
                ttl_days=90,
            )
    except Exception:
        pass  # DKB write-back is non-critical


def _refresh_inferred_preferences(user_id: str, trip_id: str, special_requests: str = "") -> None:
    """Load this trip's place_interactions and rebuild inferred_profile."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_memory import UserMemoryStore
    from sqlalchemy import text

    with SessionLocal() as db:
        rows = db.execute(
            text("""
                SELECT place_name, place_type, destination, reaction, notes,
                       place_attributes
                FROM place_interactions
                WHERE trip_id = :tid AND user_id = :uid
            """),
            {"tid": trip_id, "uid": user_id},
        ).fetchall()
        interactions = [
            {
                "place_name": r[0],
                "place_type": r[1],
                "destination": r[2],
                "reaction": r[3],
                "notes": r[4],
                "place_attributes": dict(r[5]) if r[5] else None,
            }
            for r in rows
        ]
        if interactions:
            UserMemoryStore().refresh_inferred_preferences(db, user_id, interactions, special_requests=special_requests)


def _load_resolved_profile_str(user_id: str) -> str | None:
    """Read resolved inferred_profile and format as a prompt string."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.user_repo import get_inferred_profile
    from ai_travel_agent.db.user_memory import _group_resolved_by_category

    with SessionLocal() as db:
        profile = get_inferred_profile(db, user_id=user_id)

    resolved = profile.get("resolved", {})
    if not resolved:
        return None

    lines = []
    by_cat = _group_resolved_by_category(
        resolved.get("positives", []),
        resolved.get("negatives", []),
    )
    for cat, (likes, avoids) in by_cat.items():
        parts = []
        if likes:
            parts.append(f"prefers {', '.join(likes)}")
        if avoids:
            parts.append(f"avoids {', '.join(avoids)}")
        if parts:
            lines.append(f"{cat.capitalize()}: {'; '.join(parts)}.")

    liked_ex = [f"{e['name']} ({e['destination']})" for e in resolved.get("exemplars_liked", [])[:2]]
    disliked_ex = [f"{e['name']} ({e['destination']})" for e in resolved.get("exemplars_disliked", [])[:2]]
    if liked_ex:
        lines.append(f"Enjoyed: {', '.join(liked_ex)}.")
    if disliked_ex:
        lines.append(f"Dislikes: {', '.join(disliked_ex)}.")

    return "\n".join(lines) if lines else None


# Singleton — server imports this
orchestrator = TravelOrchestrator()
