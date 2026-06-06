# src/ai_travel_agent/graph/nodes/planners.py
import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.api.orchestrator_models import HitlCard, PreferencePacket
from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.optimization import optimize_daily_schedule

log = logging.getLogger(__name__)


# ── Geocode hotel (pure Python) ───────────────────────────────────────────────

def _geocode_hotel(hotel_name: str, destination: str, hotel_area: str | None = None) -> tuple[float, float]:
    """Geocode hotel via Goong. Falls back: name → area → city centroid."""
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    def _try(query: str) -> tuple[float, float] | None:
        try:
            data = GoongApiClient().get_json("/geocode", {"address": query})
            results = data.get("results", [])
            if results:
                loc = results[0]["geometry"]["location"]
                return float(loc["lat"]), float(loc["lng"])
        except Exception as e:
            log.warning("Goong geocode error for '%s': %s", query, e)
        return None

    coords = _try(f"{hotel_name}, {destination}, Việt Nam")
    if coords:
        return coords
    if hotel_area:
        coords = _try(f"{hotel_area}, {destination}, Việt Nam")
        if coords:
            return coords
    coords = _try(f"{destination}, Việt Nam")
    if coords:
        return coords
    raise RuntimeError(f"Cannot geocode hotel '{hotel_name}' in {destination}.")


async def geocode_hotel_node(state: TravelState) -> dict:
    """Resolve chosen hotel name → (lat, lng) via Goong geocoding."""
    pref = PreferencePacket(**state["preference_packet"])
    must_have = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_have[0].name if must_have else state["task_packet"]["destination"]

    chosen_id = must_have[0].id if must_have else None
    hotel_area: str | None = None
    for h in state["discovery_result"].get("hotels", []):
        if h.get("id") == chosen_id or h.get("name") == hotel_name:
            hotel_area = h.get("area") or None
            break

    lat, lng = _geocode_hotel(hotel_name, state["task_packet"]["destination"], hotel_area)
    log.info("Hotel '%s' geocoded → (%.4f, %.4f)", hotel_name, lat, lng)
    return {"hotel_name": hotel_name, "hotel_lat": lat, "hotel_lng": lng}


# ── ILP optimizer (pure Python) ────────────────────────────────────────────────

def _filter_accepted_cards(state: TravelState) -> list[dict]:
    """Return cards accepted (must_have or interested) by the user in HITL."""
    pref = PreferencePacket(**state["preference_packet"])
    accepted_ids = {
        e.id for e in (pref.activities + pref.attractions)
        if e.preference in ("must_have", "interested")
    }
    disc = state["discovery_result"]
    all_cards = [
        HitlCard(**c) if isinstance(c, dict) else c
        for c in (disc.get("activities", []) + disc.get("attractions", []))
    ]
    return [
        {
            "name": c.name,
            "lat": c.lat,
            "lng": c.lng,
            "time_restriction": c.time_restriction or "Anytime",
            "photo_url": c.photo_url,
            "google_maps_url": c.google_maps_url,
            "description": c.description,
            "rating": c.rating,
            "area": c.area,
            "url": c.url,
        }
        for c in all_cards
        if c.id in accepted_ids and c.lat is not None and c.lng is not None
    ]


async def ilp_optimizer_node(state: TravelState) -> dict:
    """Run OR-Tools MIP to assign accepted attractions to (day, slot) pairs."""
    attractions = _filter_accepted_cards(state)
    try:
        result = optimize_daily_schedule(
            num_days=state["task_packet"]["days"],
            hotel_coords=(state["hotel_lat"], state["hotel_lng"]),
            attractions=attractions,
        )
    except ValueError:
        raise ValueError(
            "Not enough attractions selected for the trip length. "
            "Please go back and select more activities or attractions."
        )
    log.info("OR-Tools ILP done: %d days, %d evening_pool items",
             state["task_packet"]["days"], len(result["evening_pool"]))
    return {"ilp_skeleton": result["schedule"], "evening_pool": result["evening_pool"]}


# ── Restaurant node ────────────────────────────────────────────────────────────

def _fmt_list(items: list) -> str:
    return ", ".join(items) if items else "none"


def _build_restaurant_task(state: TravelState) -> str:
    tp = state["task_packet"]
    currency = "VND" if tp.get("language", "vi") == "vi" else "USD"
    skeleton_str = json.dumps(state.get("ilp_skeleton", {}), ensure_ascii=False)
    ctx = state.get("restaurant_context") or {}
    party = f"{tp.get('people') or '?'} people ({tp.get('travel_with') or 'group'})"
    days = tp['days']
    return (
        f"Find restaurants for each of {days} days in {tp['destination']}.\n"
        f"Party: {party}. Start date: {tp['start_date']}.\n"
        f"Hotel: lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f}.\n"
        f"Currency: {currency}.\n\n"
        f"DIETARY RESTRICTIONS: {_fmt_list(ctx.get('dietary_restrictions') or [])}\n"
        f"MUST TRY DISHES: {_fmt_list(ctx.get('must_try_dishes') or [])}\n\n"
        f"Day schedule: {skeleton_str[:1000]}\n"
        "Lunch: search Google Maps near each morning attraction. "
        "Dinner: search Google Maps near the hotel.\n"
        "Follow your PRIORITY ORDER: dietary restrictions first, then must-try dishes, "
        "then signature local dishes, then famous spots.\n"
        "Copy lat, lng, google_maps_url, photo_url VERBATIM from tool output."
    )


async def restaurant_node(state: TravelState) -> dict:
    """Research restaurants for each day, then extract into structured schema."""
    from ai_travel_agent.graph.schemas import RestaurantResearchResult
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("restaurant_researcher")),
        HumanMessage(content=_build_restaurant_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=10)

    # Structured extraction — enforce MealOutput schema per day
    try:
        extract_llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(
            RestaurantResearchResult, method="function_calling"
        )
        structured: RestaurantResearchResult = await extract_llm.ainvoke([
            SystemMessage(content=(
                "Extract restaurant data from the research text into the schema. "
                "Keys must be 'day_1', 'day_2', etc. "
                "Copy lat, lng, google_maps_url, photo_url VERBATIM. Set null if not found."
            )),
            HumanMessage(content=raw),
        ])
        result = structured.model_dump_json()
        log.info("restaurant_node: %d days structured", len(structured.days))
    except Exception as exc:
        log.warning("restaurant structured extraction failed: %s — using raw", exc)
        result = raw
    log.info("restaurant_node done (%d chars)", len(result))
    return {"restaurant_result": result}


# ── Planner node ───────────────────────────────────────────────────────────────

def _build_planner_task(state: TravelState) -> str:
    tp = state["task_packet"]
    language = tp.get("language", "vi")
    currency = "VND" if language == "vi" else "USD"
    pref = PreferencePacket(**state["preference_packet"])
    must_hotels = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_hotels[0].name if must_hotels else tp["destination"]

    skeleton_str = json.dumps(state.get("ilp_skeleton", {}), ensure_ascii=False)
    restaurants_str = state.get("restaurant_result", "{}")
    evening_str = json.dumps(state.get("evening_pool", []), ensure_ascii=False)

    # Build transport section from discovery result
    disc = state.get("discovery_result", {})
    transport_mode = disc.get("transport_mode", "")
    transport_summary = disc.get("transport_summary", "")
    flights = disc.get("flights", [])
    flight_rec = disc.get("flight_recommendation", "")
    transport_section = ""

    if transport_mode == "flight" and flights:
        # Pick outbound leg (first flight with direction=outbound, fallback to first)
        outbound = next(
            (f for f in flights if f.get("direction", "outbound") == "outbound"),
            flights[0],
        )
        arrival_time = outbound.get("destination_time", "")
        depart_time = outbound.get("origin_time", "")
        transport_section = (
            f"TRANSPORT (Flight):\n"
            f"  Airline: {outbound.get('airline', '')} {outbound.get('flight_number', '')}\n"
            f"  Route: {outbound.get('origin_city', '')} → {outbound.get('destination_city', '')}\n"
            f"  Departure: {depart_time}  Arrival: {arrival_time}\n"
            f"  Duration: {outbound.get('duration', '')}  Stops: {outbound.get('stops', 0)}\n"
            f"  Price: {outbound.get('price', '')}\n"
            f"FLIGHT ARRIVAL TIME: {arrival_time}\n"
            f"DAY 1 SCHEDULE RULE:\n"
            f"  arrival before 12:00  → full day (morning + afternoon + evening)\n"
            f"  12:00 – 15:00         → skip morning; start from afternoon\n"
            f"  15:00 – 18:00         → afternoon partial; evening activities only\n"
            f"  after 18:00           → check-in + dinner only; no daytime activities\n"
            f"Apply this rule strictly using FLIGHT ARRIVAL TIME above.\n\n"
        )
    elif transport_mode and transport_mode != "flight":
        transport_section = (
            f"TRANSPORT ({transport_mode.upper()}): {transport_summary}\n"
            f"Adjust Day 1 morning based on estimated road travel time.\n\n"
        )

    party = f"{tp.get('people') or '?'} people ({tp.get('travel_with') or 'group'})"
    pctx = state.get("planner_context") or {}
    planner_context = pctx.get("summary", "")
    pacing = pctx.get("pacing", "moderate")
    special_occasions = pctx.get("special_occasions", "")

    return (
        f"Create a complete {tp['days']}-day itinerary for {tp['destination']}.\n"
        f"Start date: {tp['start_date']}. Language: {language}. Currency: {currency}.\n"
        f"Party: {party}.\n"
        f"PACING: {pacing}\n"
        + (f"SPECIAL OCCASION: {special_occasions}\n" if special_occasions else "")
        + f"\nHOTEL: {hotel_name} (lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f})\n\n"
        + (transport_section if transport_section else "")
        + f"DAY SKELETON (attraction assignments from OR-Tools):\n{skeleton_str[:2000]}\n\n"
        f"RESTAURANTS:\n{restaurants_str[:2000]}\n\n"
        f"EVENING POOL (Night attractions):\n{evening_str[:500]}\n\n"
        "Rules:\n"
        "- Follow the skeleton exactly for Morning/Afternoon slots.\n"
        "- Assign restaurants from the restaurant list to Lunch and Dinner sections.\n"
        "- Fill Evening with items from evening_pool if available.\n"
        f"- All text in {language}. All costs in {currency}.\n"
        "- TRANSPORT: If a TRANSPORT section is present above:\n"
        "  * Write a transport activity block at the very START of Day 1 with airline/mode, times, route.\n"
        "  * For flights: apply the DAY 1 SCHEDULE RULE from FLIGHT ARRIVAL TIME exactly.\n"
        "    Do NOT schedule morning activities if arrival is after 12:00.\n"
        "    Do NOT schedule afternoon activities if arrival is after 15:00.\n"
        "    Only dinner + check-in if arrival is after 18:00.\n"
        "  * For ground transport: estimate arrival time from departure + travel duration;\n"
        "    apply the same schedule logic.\n"
        "- COORDINATES: For every activity, copy lat/lng exactly from its source:\n"
        "    Morning/Afternoon activities: copy coordinates[0] → lat, coordinates[1] → lng from the skeleton slot.\n"
        "    Lunch/Dinner activities: copy lat/lng from the RESTAURANTS data.\n"
        "    Hotel (accommodation): use the HOTEL lat/lng above.\n"
        "    Never leave lat/lng as null if the source has coordinates.\n"
        "- Include url field for every activity (copy from skeleton or use empty string).\n"
        "- Output ONLY valid JSON matching the ItineraryJSON schema. No markdown fences.\n"
        + (f"\nTraveler context and preferences:\n{planner_context}\n" if planner_context else "")
    )


async def planner_node(state: TravelState) -> dict:
    """Generate final ItineraryJSON via structured LLM output with 3-attempt retry."""
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON
    llm = ChatOpenAI(model="gpt-5.1").with_structured_output(ItineraryJSON)
    messages = [
        SystemMessage(content=get_agent_prompt("itinerary_planner")),
        HumanMessage(content=_build_planner_task(state)),
    ]
    for attempt in range(3):
        try:
            result: ItineraryJSON = await llm.ainvoke(messages)
            log.info("planner_node done: %d days", len(result.days))
            return {"itinerary_json": result.model_dump()}
        except Exception as exc:
            log.warning("planner_node attempt %d failed: %s", attempt + 1, exc)
            if attempt < 2:
                messages.append(HumanMessage(
                    content=f"Output failed schema validation: {exc}. Fix and retry. Output ONLY valid JSON."
                ))
    raise RuntimeError("planner_node failed 3 times — cannot generate itinerary")


# ── Finalize node (pure Python) ───────────────────────────────────────────────

# Maps section label (EN or VI) to ILP skeleton slot key
_SECTION_TO_SLOT = {
    "morning": "Morning",
    "afternoon": "Afternoon",
    "buổi sáng": "Morning",
    "buổi chiều": "Afternoon",
}


def _inject_coords_from_skeleton(
    itinerary_json: dict,
    skeleton: dict,
    restaurants_json_str: str,
    hotel_lat: float,
    hotel_lng: float,
) -> dict:
    """Inject lat/lng into itinerary activities.

    Attractions (Morning/Afternoon sections): slot-position lookup from ILP skeleton.
      Day_N + section label → skeleton[Day_N][Morning|Afternoon].coordinates
      No name matching — skeleton coords are authoritative regardless of how planner named the activity.

    Restaurants (Lunch/Dinner sections): name match against restaurant_node JSON.
      Skeleton has no Lunch/Dinner slots, so slot-position can't help here.
    """
    # ── Restaurant name → coords from restaurant_node output ─────────────────
    restaurant_lookup: dict[str, tuple[float, float]] = {}
    try:
        restaurants_data = json.loads(restaurants_json_str)
        for day_meals in restaurants_data.values():
            if not isinstance(day_meals, dict):
                continue
            for meal in day_meals.values():
                if not isinstance(meal, dict):
                    continue
                name = (meal.get("name") or "").strip().lower()
                lat, lng = meal.get("lat"), meal.get("lng")
                if name and lat is not None and lng is not None:
                    restaurant_lookup[name] = (float(lat), float(lng))
    except Exception:
        pass

    def _restaurant_coords(act_name: str) -> tuple[float, float] | None:
        key = act_name.strip().lower()
        if key in restaurant_lookup:
            return restaurant_lookup[key]
        for stored, coords in restaurant_lookup.items():
            if stored in key or key in stored:
                return coords
        return None

    def _skeleton_coords(day_number: int, section_label: str) -> tuple[float, float] | None:
        slot_key = _SECTION_TO_SLOT.get(section_label.strip().lower())
        if not slot_key:
            return None
        slot = skeleton.get(f"Day_{day_number}", {}).get(slot_key, {})
        if not isinstance(slot, dict):
            return None
        if slot.get("status") in ("FREE_TIME", "DYNAMIC_NIGHT_SLOT"):
            return (hotel_lat, hotel_lng)
        coords = slot.get("coordinates")
        if coords and len(coords) == 2:
            return (float(coords[0]), float(coords[1]))
        return None

    injected = 0
    for day in itinerary_json.get("days", []):
        day_num = day.get("number", 0)
        for section in day.get("sections", []):
            label = section.get("label", "")
            slot_key = _SECTION_TO_SLOT.get(label.strip().lower())
            for activity in section.get("activities", []):
                if activity.get("lat") and activity.get("lng"):
                    continue
                if slot_key:
                    # Morning/Afternoon: use skeleton slot coords directly
                    coords = _skeleton_coords(day_num, label)
                else:
                    # Lunch/Dinner/Evening: name-match against restaurant JSON
                    coords = _restaurant_coords(activity.get("name", ""))
                if coords:
                    activity["lat"], activity["lng"] = coords
                    injected += 1

    log.info("_inject_coords: %d activities got lat/lng (restaurants lookup: %d entries)",
             injected, len(restaurant_lookup))
    return itinerary_json


def _inject_restaurant_media(itinerary_json: dict, restaurant_result_str: str) -> dict:
    """Safety net: inject photo_url + google_maps_url from restaurant_node output into
    itinerary activities if the planner left those fields null."""
    try:
        data = json.loads(restaurant_result_str)
    except Exception:
        return itinerary_json

    # Flatten all meal entries into name → record lookup
    lookup: dict[str, dict] = {}
    for day_meals in data.values():
        if not isinstance(day_meals, dict):
            continue
        for meal in day_meals.values():
            if not isinstance(meal, dict):
                continue
            name = (meal.get("name") or "").strip().lower()
            if name:
                lookup[name] = meal

    if not lookup:
        return itinerary_json

    for day in itinerary_json.get("days", []):
        for section in day.get("sections", []):
            for activity in section.get("activities", []):
                act_name = activity.get("name", "").lower()
                if not act_name:
                    continue
                match = lookup.get(act_name) or next(
                    (r for rn, r in lookup.items() if act_name in rn or rn in act_name), None
                )
                if match:
                    if match.get("photo_url") and not activity.get("photo_url"):
                        activity["photo_url"] = match["photo_url"]
                    if match.get("google_maps_url") and not activity.get("google_maps_url"):
                        activity["google_maps_url"] = match["google_maps_url"]
                        activity["url"] = match["google_maps_url"]
    return itinerary_json


def _compute_daily_travel_times(itinerary_json: dict, hotel_lat: float, hotel_lng: float) -> dict:
    """Call Goong Distance Matrix for each day's activity chain and inject travel times."""
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    _SECTION_ORDER = ["Morning", "Lunch", "Afternoon", "Dinner", "Evening",
                      "Buổi sáng", "Buổi trưa", "Buổi chiều", "Buổi tối", "Buổi tối muộn"]

    def _rank(label: str) -> int:
        ll = label.lower()
        for i, s in enumerate(_SECTION_ORDER):
            if s.lower() in ll or ll in s.lower():
                return i
        return 99

    def _fmt(lat: float, lng: float) -> str:
        return f"{lat},{lng}"

    hotel_point = (hotel_lat, hotel_lng)
    client = GoongApiClient()

    for day in itinerary_json.get("days", []):
        sections_sorted = sorted(day.get("sections", []), key=lambda s: _rank(s.get("label", "")))
        chain_points = [hotel_point]
        chain_activities = []
        for section in sections_sorted:
            for act in section.get("activities", []):
                lat, lng = act.get("lat"), act.get("lng")
                if lat is not None and lng is not None:
                    chain_points.append((float(lat), float(lng)))
                    chain_activities.append(act)
                    break
        if len(chain_points) < 2:
            continue
        origins_str = "|".join(_fmt(p[0], p[1]) for p in chain_points[:-1])
        dests_str   = "|".join(_fmt(p[0], p[1]) for p in chain_points[1:])
        try:
            data = client.get_json("/distancematrix", {"origins": origins_str, "destinations": dests_str, "vehicle": "car"}, timeout=20)
            rows = data.get("rows", [])
            for i, act in enumerate(chain_activities):
                if i >= len(rows):
                    break
                elements = rows[i].get("elements", [])
                if i >= len(elements):
                    continue
                el = elements[i]
                if el.get("status") != "OK":
                    continue
                dur = el.get("duration", {}).get("text", "")
                dist = el.get("distance", {}).get("text", "")
                if dur:
                    act["travel"] = f"{dur} ({dist})" if dist else dur
        except Exception as e:
            log.warning("Goong distance matrix failed for day %s: %s", day.get("number"), e)
    return itinerary_json


async def _post_plan_saves(state: TravelState, itinerary: dict, md: str) -> None:
    """Save trip memory + preferences. Inlined from orchestrator._run_planning."""
    user_id = state.get("user_id")
    if not user_id:
        return
    tp = state["task_packet"]

    # Save legacy deduced preferences
    try:
        from ai_travel_agent.api.preferences import extract_preferences_from_trip
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_repo import get_recent_messages, update_preferences
        with SessionLocal() as db:
            past = get_recent_messages(db, user_id=user_id, limit=30)
            prefs = extract_preferences_from_trip(
                messages=past, destination=tp["destination"],
                budget=tp["budget"], days=tp["days"],
                interests=state.get("preference_packet", {}).get("general_notes", ""),
            )
            if prefs:
                update_preferences(db, user_id=user_id, prefs=prefs)
    except Exception:
        pass

    # Save trip memory + HITL place interactions
    try:
        from ai_travel_agent.api.orchestrator_models import PreferencePacket
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_memory import UserMemoryStore
        memory = UserMemoryStore()
        with SessionLocal() as db:
            memory.save_trip(db, user_id=user_id, trip_id=state["trip_id"],
                             destination=tp["destination"], days=tp["days"],
                             start_date=tp["start_date"], budget=tp["budget"],
                             itinerary_json=itinerary, itinerary_md=md,
                             session_id=tp.get("_session_id"))
            memory.save_place_interactions(db, user_id=user_id, trip_id=state["trip_id"],
                                           destination=tp["destination"],
                                           preference_packet=state["preference_packet"],
                                           discovery_result=state.get("discovery_result"))
    except Exception:
        pass

    # Rebuild inferred behavioral preferences
    try:
        from sqlalchemy import text
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_memory import UserMemoryStore
        with SessionLocal() as db:
            rows = db.execute(
                text("SELECT place_name, place_type, destination, reaction, notes, place_attributes "
                     "FROM place_interactions WHERE trip_id = :tid AND user_id = :uid"),
                {"tid": state["trip_id"], "uid": user_id},
            ).fetchall()
            interactions = [{"place_name": r[0], "place_type": r[1], "destination": r[2],
                             "reaction": r[3], "notes": r[4],
                             "place_attributes": dict(r[5]) if r[5] else None} for r in rows]
            if interactions:
                UserMemoryStore().refresh_inferred_preferences(
                    db, user_id, interactions,
                    special_requests=tp.get("special_requests", "") or ""
                )
    except Exception:
        pass


async def finalize_node(state: TravelState) -> dict:
    """Inject coords, travel times, restaurant media; save trip memory and preferences."""
    from ai_travel_agent.api.itinerary_utils import itinerary_json_to_markdown

    itinerary = _inject_coords_from_skeleton(
        state["itinerary_json"],
        state.get("ilp_skeleton", {}),
        state.get("restaurant_result", "{}"),
        state["hotel_lat"],
        state["hotel_lng"],
    )
    itinerary = _inject_restaurant_media(itinerary, state.get("restaurant_result", "{}"))
    itinerary = _compute_daily_travel_times(itinerary, state["hotel_lat"], state["hotel_lng"])

    # Inject hotel coords + authoritative Booking URL
    if "accommodation" in itinerary:
        accom = itinerary["accommodation"]
        if not accom.get("lat"):
            accom["lat"] = state["hotel_lat"]
            accom["lng"] = state["hotel_lng"]
        hotel_name = state.get("hotel_name", "")
        hotel_booking_url = next(
            (h.get("url") for h in state.get("discovery_result", {}).get("hotels", [])
             if h.get("name") == hotel_name and h.get("url")),
            None,
        )
        if hotel_booking_url:
            accom["url"] = hotel_booking_url

    md = itinerary_json_to_markdown(itinerary)
    await _post_plan_saves(state, itinerary, md)

    log.info("finalize_node done: itinerary has %d days", len(itinerary.get("days", [])))
    return {"itinerary_json": itinerary, "itinerary_md": md}
