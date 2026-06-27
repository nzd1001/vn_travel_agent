# src/ai_travel_agent/graph/nodes/planners.py
import json
import logging
import math
from collections import defaultdict
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from ai_travel_agent.api.orchestrator_models import HitlCard, PreferencePacket
from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, budget_tier_line, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.optimization import solve_travel_itinerary
from ai_travel_agent.optimization.utility import meal_policy, poi_utility, restaurant_utility

log = logging.getLogger(__name__)


# ── Geocode hotel (pure Python) ───────────────────────────────────────────────

def _geocode_hotel(
    hotel_name: str,
    destination: str,
    hotel_area: str | None = None,
    hotel_address: str | None = None,
) -> tuple[float, float]:
    """Geocode hotel via Goong. Falls back: address → name → area → city centroid."""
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

    # Direct address from Booking is the most precise — try it first
    if hotel_address:
        coords = _try(hotel_address if "Việt Nam" in hotel_address else f"{hotel_address}, Việt Nam")
        if coords:
            return coords

    # Short name first (strip subtitles after " - " to avoid Goong confusion)
    short_name = hotel_name.split(" - ")[0].strip()
    coords = _try(f"{short_name}, {destination}, Việt Nam")
    if coords:
        return coords
    if short_name != hotel_name:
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
    """Resolve chosen hotel → (lat, lng) via Goong geocoding, preferring its Booking address."""
    pref = PreferencePacket(**state["preference_packet"])
    must_have = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_have[0].name if must_have else state["task_packet"]["destination"]

    chosen_id = must_have[0].id if must_have else None
    hotel_area: str | None = None
    hotel_address: str | None = None
    for h in state["discovery_result"].get("hotels", []):
        if h.get("id") == chosen_id or h.get("name") == hotel_name:
            hotel_area = h.get("area") or None
            hotel_address = h.get("address") or None
            break

    lat, lng = _geocode_hotel(hotel_name, state["task_packet"]["destination"], hotel_area, hotel_address)
    log.info("Hotel '%s' geocoded via %s → (%.4f, %.4f)",
             hotel_name, "address" if hotel_address else "name/area", lat, lng)
    return {"hotel_name": hotel_name, "hotel_lat": lat, "hotel_lng": lng}


# ── VRP route optimizer ────────────────────────────────────────────────────────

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
            "id": c.id,
            "name": c.name,
            "lat": c.lat,
            "lng": c.lng,
            "time_restriction": c.time_restriction or "Day",
            "duration_mins": int((c.duration_hours or 2.0) * 60),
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


def _hitl_pref_by_id(state: TravelState) -> dict[str, str]:
    """Map discovery card id → HITL reaction ('must_have' | 'interested' | 'rejected')."""
    pref = PreferencePacket(**state["preference_packet"])
    out: dict[str, str] = {}
    for e in (pref.activities + pref.attractions):
        out[e.id] = e.preference
    return out


def _build_optw_candidates(state: TravelState) -> list[dict]:
    """Full discovery things-to-do pool → OP-TW candidate dicts.

    HITL shaping: rejected excluded; must_have → mandatory + boost; interested → boost;
    no reaction → base utility. Utility is deterministic (personalization via interests).
    """
    prefs = _hitl_pref_by_id(state)
    interests = (state.get("activity_context") or {}).get("interests") or []
    disc = state["discovery_result"]
    raw = (disc.get("activities", []) or []) + (disc.get("attractions", []) or [])

    candidates: list[dict] = []
    for c in raw:
        cid = c.get("id")
        reaction = prefs.get(cid)
        if reaction == "rejected":
            continue
        if c.get("lat") is None or c.get("lng") is None:
            continue
        candidates.append({
            "id": cid or c.get("name"),
            "name": c["name"],
            "lat": c["lat"],
            "lng": c["lng"],
            "duration_mins": int((c.get("duration_hours") or 2.0) * 60),
            "time_restriction": c.get("time_restriction") or "Day",
            "utility": poi_utility(c, interests, reaction),
            "mandatory": reaction == "must_have" or bool(c.get("is_must_have")),
            "photo_url": c.get("photo_url"),
            "google_maps_url": c.get("google_maps_url"),
            "description": c.get("description", ""),
            "rating": c.get("rating"),
            "area": c.get("area", ""),
            "url": c.get("url", ""),
        })
    return candidates


def _parse_day1_arrival(state: TravelState) -> dict:
    """Extract Day 1 arrival timing from transport_result for the VRP solver."""
    transport_str = state.get("transport_result") or ""
    if not transport_str:
        return {"hour": 9, "minute": 0, "friction_buffer_mins": 0}
    try:
        data = json.loads(transport_str)
        mode = data.get("transport_mode", "")
        if mode == "flight":
            flights = data.get("flights", [])
            outbound = next(
                (f for f in flights if f.get("direction", "outbound") == "outbound"),
                flights[0] if flights else None,
            )
            if outbound:
                dest_time = outbound.get("destination_time", "")
                if dest_time and ":" in dest_time:
                    parts = dest_time.split(":")
                    h, m = int(parts[0]), int(parts[1])
                    return {"hour": h, "minute": m, "friction_buffer_mins": 60}
        elif data.get("duration_s"):
            # Ground: depart 08:00, add road travel time
            arrival_min = 8 * 60 + int(data["duration_s"]) // 60
            h, m = divmod(arrival_min, 60)
            return {"hour": int(h), "minute": int(m), "friction_buffer_mins": 30}
    except Exception:
        pass
    return {"hour": 9, "minute": 0, "friction_buffer_mins": 0}


def _parse_final_departure(state: TravelState) -> dict:
    """Final-day return cutoff. days_nights → noon checkout; full_days → 21:00 (allows dinner)."""
    trip_type = (state.get("task_packet") or {}).get("trip_type") or "full_days"
    if trip_type == "days_nights":
        return {"hour": 12, "minute": 0, "friction_buffer_mins": 30}
    return {"hour": 21, "minute": 0, "friction_buffer_mins": 0}


async def route_optimizer_node(state: TravelState) -> dict:
    """OP-TW: select + order + schedule the full discovery pool (HITL-shaped utility)
    plus in-solver meals, into per-day time-ordered routes."""
    all_cards = _build_optw_candidates(state)
    num_days = state["task_packet"]["days"]

    vrp_candidates: list[dict] = []
    evening_pool: list[dict] = []
    for card in all_cards:
        restriction = (card.get("time_restriction") or "Day").strip().lower()
        if restriction in ("night", "evening"):
            evening_pool.append(card)
        else:
            vrp_candidates.append({
                "id": card["id"], "name": card["name"], "lat": card["lat"], "lng": card["lng"],
                "duration_mins": card.get("duration_mins", 120),
                "time_window_mins": (0, 720),
                "utility": card["utility"], "mandatory": card["mandatory"],
                "photo_url": card.get("photo_url"), "google_maps_url": card.get("google_maps_url"),
                "description": card.get("description", ""), "rating": card.get("rating"),
                "area": card.get("area", ""), "url": card.get("url", ""),
            })

    if not vrp_candidates:
        raise ValueError("No attractions available to plan. Please select more activities.")

    agent_state = {
        "hotel_info": {"name": state["hotel_name"], "lat": state["hotel_lat"], "lng": state["hotel_lng"]},
        "raw_attractions": vrp_candidates,
        "meal_candidates": state.get("meal_candidates") or {"lunch": [], "dinner": []},
        "meal_policy": meal_policy(),
        "day_1_arrival": _parse_day1_arrival(state),
        "final_day_departure": _parse_final_departure(state),
        "total_days": num_days,
    }

    result = solve_travel_itinerary(agent_state)
    if result["status"] == "FAILED":
        raise ValueError("Optimizer could not build a feasible itinerary.")

    log.info("OP-TW: %d days, utility=%.1f, dropped=%d",
             num_days, result["diagnostics"]["total_utility"], len(result["diagnostics"]["dropped"]))
    return {
        "route_backbone": result["backbone"],
        "evening_pool": evening_pool,
        "optw_diagnostics": result["diagnostics"],
    }


# ── Restaurant node ────────────────────────────────────────────────────────────

class _MealStop(BaseModel):
    day: int = 1
    meal_type: str = "lunch"        # "lunch" | "dinner"
    insert_after_stop: str = ""     # exact stop name from backbone to insert after
    name: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    photo_url: Optional[str] = None
    google_maps_url: Optional[str] = None
    duration_mins: int = 60
    cuisine: str = ""


class _RestaurantPlan(BaseModel):
    meals: list[_MealStop] = []


def _fmt_list(items: list) -> str:
    return ", ".join(items) if items else "none"


# ── Restaurant candidates (pre-solver search) ──────────────────────────────────

class _RestaurantCandidate(BaseModel):
    name: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    photo_url: Optional[str] = None
    google_maps_url: Optional[str] = None
    cuisine: str = ""
    rating: Optional[float] = None
    meal_slot: str = "lunch"  # lunch | dinner


class _RestaurantCandidatePool(BaseModel):
    candidates: list[_RestaurantCandidate] = []


async def restaurant_candidates_node(state: TravelState) -> dict:
    """Search a small restaurant candidate pool (lunch + dinner) BEFORE OP-TW.
    Does NOT place meals — the OP-TW solver selects/places them."""
    from ai_travel_agent.tools.dkb_tool import DestinationCuisineSearchTool
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

    tp = state["task_packet"]
    ctx = state.get("restaurant_context") or {}
    tools = [SerpApiMapsSearchTool(), DestinationCuisineSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("restaurant_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)

    task = (
        f"Find a CANDIDATE POOL of real restaurants in {tp['destination']} for a trip.\n"
        f"Hotel area near lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f}.\n"
        f"Must-try dishes: {_fmt_list(ctx.get('must_try_dishes') or [])}. "
        f"Dietary: {_fmt_list(ctx.get('dietary_restrictions') or [])}.\n"
        "Return 4-6 LUNCH options spread across the city and 4-6 DINNER options near the hotel. "
        "Use Google Maps Search; copy name, gps coordinates, photo_url, google_maps_url, rating, "
        "cuisine VERBATIM. Tag each with meal_slot 'lunch' or 'dinner'."
    )
    messages = [SystemMessage(content=get_agent_prompt("restaurant_researcher")),
                HumanMessage(content=task)]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=12)

    must_try = ctx.get("must_try_dishes") or []
    try:
        extract = ChatOpenAI(model=get_agent_model("restaurant_researcher")).with_structured_output(
            _RestaurantCandidatePool, method="function_calling"
        )
        pool: _RestaurantCandidatePool = await extract.ainvoke([
            SystemMessage(content="Extract the restaurant candidates verbatim from the research text."),
            HumanMessage(content=raw),
        ])
        cands = [c.model_dump() for c in pool.candidates if c.lat is not None and c.lng is not None]
    except Exception as exc:
        log.warning("restaurant_candidates extraction failed: %s", exc)
        cands = []

    def _pack(slot: str, dur: int) -> list[dict]:
        out = []
        for c in cands:
            if c.get("meal_slot", "lunch") != slot:
                continue
            out.append({
                "id": f"{slot}:{c['name']}",
                "name": c["name"],
                "lat": c["lat"], "lng": c["lng"],
                "utility": restaurant_utility(c, must_try),
                "duration_mins": dur,
                "photo_url": c.get("photo_url"),
                "google_maps_url": c.get("google_maps_url"),
                "cuisine": c.get("cuisine", ""),
                "rating": c.get("rating"),
            })
        return out

    meal_candidates = {"lunch": _pack("lunch", 60), "dinner": _pack("dinner", 75)}
    log.info("restaurant_candidates: %d lunch, %d dinner",
             len(meal_candidates["lunch"]), len(meal_candidates["dinner"]))
    return {"meal_candidates": meal_candidates}


def _memory_block(state: TravelState) -> str:
    """Learned-preference block from Mem0 (past trips). Empty string if none."""
    profile = state.get("memory_profile") or ""
    if not profile:
        return ""
    return (
        "\nLEARNED PREFERENCES (from this user's past trips — weight these, but the current "
        "trip's explicit requests always win on conflict):\n" + profile + "\n"
    )


def _clock_to_min(clock: str) -> int:
    try:
        h, m = map(int, clock.split(":"))
        return h * 60 + m
    except Exception:
        return 9 * 60


def _min_to_clock(total_min: int) -> str:
    h, m = divmod(int(total_min), 60)
    return f"{h:02d}:{m:02d}"


def _travel_mins(lat1: float, lng1: float, lat2: float, lng2: float, speed_kmh: float = 25) -> int:
    """Estimated travel time in minutes (urban pace, slightly slower than VRP solver)."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlng / 2) ** 2
    km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return max(5, int(km / (speed_kmh / 60)))


def _build_restaurant_task(state: TravelState) -> str:
    tp = state["task_packet"]
    currency = "VND" if tp.get("language", "vi") == "vi" else "USD"
    backbone = state.get("route_backbone", {})
    # Strip media fields to keep backbone compact for LLM context
    compact_backbone = {
        day: [
            {k: v for k, v in stop.items() if k not in ("photo_url", "google_maps_url", "url", "description")}
            for stop in stops
        ]
        for day, stops in backbone.items()
    }
    backbone_str = json.dumps(compact_backbone, ensure_ascii=False, indent=2)
    ctx = state.get("restaurant_context") or {}
    hotel_lat = state["hotel_lat"]
    hotel_lng = state["hotel_lng"]
    party = f"{tp.get('people') or '?'} people ({tp.get('travel_with') or 'group'})"

    return (
        f"Plan meals for a {tp['days']}-day trip to {tp['destination']}.\n"
        f"Party: {party}. Start date: {tp['start_date']}. Currency: {currency}.\n"
        f"Hotel: lat={hotel_lat:.4f}, lng={hotel_lng:.4f}\n"
        + budget_tier_line(state)
        + "\n"
        f"DIETARY RESTRICTIONS: {_fmt_list(ctx.get('dietary_restrictions') or [])}\n"
        f"MUST TRY DISHES: {_fmt_list(ctx.get('must_try_dishes') or [])}\n"
        "  (work each of these into ONE meal slot somewhere in the trip — not every slot. "
        "Every other lunch/dinner across the trip must be a DIFFERENT restaurant with varied "
        "cuisine — never reuse the same restaurant for multiple slots.)\n\n"
        f"DAY BACKBONE (time-ordered stops with arrival times):\n{backbone_str}\n\n"
        "TASK: For each day, find and plan meal stops.\n\n"
        "LUNCH INSTRUCTIONS:\n"
        "1. Check the depot stop's arrival_clock for that day (type='depot'). "
        "If the depot arrival is after 13:30, SKIP lunch for that day — it is too late for lunch.\n"
        "2. Otherwise find the 'hunger window': the stop whose departure time "
        "(arrival_clock + duration_mins) falls nearest to 11:00–13:30.\n"
        "   - The stop must NOT be type='depot' or type='hotel_return'.\n"
        "   - If no eligible stop departs before 13:30, SKIP lunch for that day.\n"
        "3. Use Google Maps Search to find a top-rated restaurant near that stop's coordinates.\n"
        "4. Pick the best match given dietary restrictions and local specialties.\n"
        "5. Set insert_after_stop = exact name of that stop from the backbone.\n\n"
        "DINNER INSTRUCTIONS:\n"
        "1. Search Google Maps for dinner restaurants near the hotel "
        f"(lat={hotel_lat:.4f}, lng={hotel_lng:.4f}).\n"
        "2. Prefer local cuisine, must-try dishes, and famous local dinner spots.\n"
        "3. Set insert_after_stop = name of the LAST non-hotel, non-meal stop in the day "
        "(the last activity/attraction before hotel_return).\n"
        "   - NEVER set insert_after_stop to a hotel/depot name.\n\n"
        "Copy lat, lng, google_maps_url, photo_url VERBATIM from tool output.\n"
        "Lunch duration_mins: 60. Dinner duration_mins: 75."
        + _memory_block(state)
    )


def _inject_meals_into_backbone(
    backbone: dict,
    meals: list[dict],
    hotel_lat: float,
    hotel_lng: float,
) -> dict:
    """Insert meal stops into per-day backbone lists with ripple time adjustment."""
    meals_by_day: dict[int, list] = defaultdict(list)
    for meal in meals:
        meals_by_day[meal.get("day", 1)].append(meal)

    for day_num, day_meals in meals_by_day.items():
        day_key = f"Day_{day_num}"
        if day_key not in backbone:
            continue

        # Lunch first, then dinner
        for meal in sorted(day_meals, key=lambda m: 0 if m.get("meal_type") == "lunch" else 1):
            stops = list(backbone[day_key])
            insert_name = (meal.get("insert_after_stop") or "").strip().lower()

            meal_type = meal.get("meal_type", "lunch")

            # Find insertion index by name match — depot and hotel_return are never valid targets
            insert_idx: int | None = None
            for i, stop in enumerate(stops):
                if stop.get("type") in ("depot", "hotel_return"):
                    continue
                stop_name = stop.get("name", "").strip().lower()
                if insert_name and (
                    stop_name == insert_name
                    or insert_name in stop_name
                    or stop_name in insert_name
                ):
                    insert_idx = i
                    break

            if insert_idx is None:
                # Fallback: lunch → after first non-meal activity; dinner → before hotel_return
                if meal_type == "lunch":
                    insert_idx = next(
                        (i for i, s in enumerate(stops)
                         if s.get("type") not in ("depot", "hotel_return", "lunch", "dinner")),
                        None,
                    )
                else:
                    hotel_return_idx = next(
                        (i for i, s in enumerate(stops) if s.get("type") == "hotel_return"),
                        len(stops) - 1,
                    )
                    insert_idx = hotel_return_idx - 1

            # Dinner must always go after all activities — if matched stop is too early
            # (before any real activity), force it before hotel_return instead
            if meal_type == "dinner" and insert_idx is not None:
                last_activity_idx = max(
                    (i for i, s in enumerate(stops)
                     if s.get("type") not in ("depot", "hotel_return", "lunch", "dinner")),
                    default=insert_idx,
                )
                if insert_idx < last_activity_idx:
                    hotel_return_idx = next(
                        (i for i, s in enumerate(stops) if s.get("type") == "hotel_return"),
                        len(stops) - 1,
                    )
                    insert_idx = hotel_return_idx - 1

            if insert_idx is None:
                log.warning("restaurant injection: no insertion point for %s day %d",
                            meal.get("meal_type"), day_num)
                continue

            prev = stops[insert_idx]
            prev_arr = _clock_to_min(prev["arrival_clock"])
            prev_dur = prev.get("duration_mins", 0)
            prev_lat = prev.get("lat") or hotel_lat
            prev_lng = prev.get("lng") or hotel_lng

            meal_lat = meal.get("lat") or hotel_lat
            meal_lng = meal.get("lng") or hotel_lng
            transit = _travel_mins(prev_lat, prev_lng, meal_lat, meal_lng)
            meal_arrival = prev_arr + prev_dur + transit

            meal_stop = {
                "name": meal["name"],
                "arrival_clock": _min_to_clock(meal_arrival),
                "duration_mins": meal.get("duration_mins", 60),
                "lat": meal_lat,
                "lng": meal_lng,
                "type": meal.get("meal_type", "meal"),
                "photo_url": meal.get("photo_url"),
                "google_maps_url": meal.get("google_maps_url"),
                "cuisine": meal.get("cuisine", ""),
            }

            new_stops = stops[: insert_idx + 1] + [meal_stop] + stops[insert_idx + 1 :]

            # Ripple: recalculate arrival times from meal stop onward
            for i in range(insert_idx + 2, len(new_stops)):
                p = new_stops[i - 1]
                p_arr = _clock_to_min(p["arrival_clock"])
                p_dur = p.get("duration_mins", 0)
                p_lat = p.get("lat") or hotel_lat
                p_lng = p.get("lng") or hotel_lng
                c_lat = new_stops[i].get("lat") or hotel_lat
                c_lng = new_stops[i].get("lng") or hotel_lng
                travel = _travel_mins(p_lat, p_lng, c_lat, c_lng)
                new_stops[i] = {**new_stops[i], "arrival_clock": _min_to_clock(p_arr + p_dur + travel)}

            backbone[day_key] = new_stops
            log.info("restaurant injection: %s on Day_%d at %s (after '%s')",
                     meal.get("meal_type"), day_num, meal_stop["arrival_clock"], prev.get("name"))

    return backbone


async def restaurant_node(state: TravelState) -> dict:
    """Find restaurants for each day; inject into VRP backbone with ripple time adjustment."""
    from ai_travel_agent.tools.dkb_tool import DestinationCuisineSearchTool
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

    tools = [SerpApiMapsSearchTool(), DestinationCuisineSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("restaurant_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("restaurant_researcher")),
        HumanMessage(content=_build_restaurant_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=12)

    # Structured extraction → _RestaurantPlan
    try:
        extract_llm = ChatOpenAI(model=get_agent_model("restaurant_researcher")).with_structured_output(
            _RestaurantPlan, method="function_calling"
        )
        plan: _RestaurantPlan = await extract_llm.ainvoke([
            SystemMessage(content=(
                "Extract meal stops from the research text. "
                "For each meal: day (int, 1-based), meal_type ('lunch' or 'dinner'), "
                "insert_after_stop (exact stop name from backbone), "
                "name, lat, lng, photo_url, google_maps_url, duration_mins, cuisine. "
                "Copy lat/lng/photo_url/google_maps_url VERBATIM from the research."
            )),
            HumanMessage(content=raw),
        ])
        meals = [m.model_dump() for m in plan.meals]
        log.info("restaurant_node: %d meals extracted", len(meals))
    except Exception as exc:
        log.warning("restaurant structured extraction failed: %s — skipping injection", exc)
        meals = []

    backbone = dict(state.get("route_backbone") or {})
    if meals:
        backbone = _inject_meals_into_backbone(
            backbone, meals, state["hotel_lat"], state["hotel_lng"]
        )

    log.info("restaurant_node done: enriched backbone for %d days", len(backbone))
    return {"route_backbone": backbone}


# ── Travel times node (Goong Distance Matrix) ──────────────────────────────────

async def travel_times_node(state: TravelState) -> dict:
    """Inject travel_mins_from_prev onto every backbone stop via Goong Distance Matrix."""
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    backbone = {k: [dict(s) for s in v] for k, v in (state.get("route_backbone") or {}).items()}
    client = GoongApiClient()

    for day_key, stops in backbone.items():
        if len(stops) < 2:
            continue
        pts = [(float(s["lat"]), float(s["lng"])) for s in stops]
        origins_str = "|".join(f"{p[0]},{p[1]}" for p in pts[:-1])
        dests_str   = "|".join(f"{p[0]},{p[1]}" for p in pts[1:])
        try:
            data = client.get_json(
                "/distancematrix",
                {"origins": origins_str, "destinations": dests_str, "vehicle": "car"},
                timeout=20,
            )
            rows = data.get("rows", [])
            for i, stop in enumerate(stops[1:]):
                haversine_mins = _travel_mins(
                    stops[i]["lat"], stops[i]["lng"], stop["lat"], stop["lng"]
                )
                try:
                    el = rows[i]["elements"][i]
                    dur_s = el.get("duration", {}).get("value")  # seconds
                    dist_m = el.get("distance", {}).get("value")  # metres
                    goong_mins = max(1, dur_s // 60) if dur_s else None
                    # Sanity check: reject Goong result if > 2× haversine (bad road data)
                    if goong_mins and goong_mins <= haversine_mins * 2:
                        stop["travel_mins_from_prev"] = goong_mins
                    else:
                        if goong_mins:
                            log.warning(
                                "travel_times_node: Goong %d min >> haversine %d min for %s — using haversine",
                                goong_mins, haversine_mins, stop.get("name", "?"),
                            )
                        stop["travel_mins_from_prev"] = haversine_mins
                    if dist_m:
                        stop["distance_km_from_prev"] = round(dist_m / 1000, 1)
                except Exception:
                    stop["travel_mins_from_prev"] = haversine_mins
        except Exception as e:
            log.warning("travel_times_node Goong failed for %s: %s — haversine fallback", day_key, e)
            for i, stop in enumerate(stops[1:]):
                stop["travel_mins_from_prev"] = _travel_mins(
                    stops[i]["lat"], stops[i]["lng"], stop["lat"], stop["lng"]
                )
        log.info("travel_times_node %s: %d stops enriched", day_key, len(stops) - 1)

    return {"route_backbone": backbone}


# ── Planner node ───────────────────────────────────────────────────────────────

def _build_planner_task(state: TravelState) -> str:
    tp = state["task_packet"]
    language = tp.get("language", "vi")
    currency = "VND" if language == "vi" else "USD"
    pref = PreferencePacket(**state["preference_packet"])
    must_hotels = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_hotels[0].name if must_hotels else tp["destination"]

    backbone = state.get("route_backbone", {})
    # Keep photo_url/google_maps_url for planner (needed for coord injection) but drop description/url blobs
    backbone_str = json.dumps(backbone, ensure_ascii=False)
    evening_str = json.dumps(state.get("evening_pool", []), ensure_ascii=False)

    # Transport section from discovery result
    disc = state.get("discovery_result", {})
    transport_mode = disc.get("transport_mode", "")
    transport_summary = disc.get("transport_summary", "")
    flights = disc.get("flights", [])
    transport_section = ""

    if transport_mode == "flight" and flights:
        outbound = next(
            (f for f in flights if f.get("direction", "outbound") == "outbound"),
            flights[0],
        )
        arrival_time = outbound.get("destination_time", "")
        transport_section = (
            f"TRANSPORT (Flight):\n"
            f"  {outbound.get('airline', '')} {outbound.get('flight_number', '')}: "
            f"{outbound.get('origin_city', '')} → {outbound.get('destination_city', '')} "
            f"Arrives: {arrival_time}\n"
            f"  Add a flight arrival activity block at the very start of Day 1.\n\n"
        )
    elif transport_mode and transport_mode != "flight":
        transport_section = (
            f"TRANSPORT ({transport_mode.upper()}): {transport_summary}\n"
            f"  Add a transport arrival note at the start of Day 1.\n\n"
        )

    party = f"{tp.get('people') or '?'} people ({tp.get('travel_with') or 'group'})"
    pctx = state.get("planner_context") or {}
    planner_context = pctx.get("summary", "")
    pacing = pctx.get("pacing", "moderate")
    special_occasions = pctx.get("special_occasions", "")

    return (
        f"Create a complete {tp['days']}-day itinerary for {tp['destination']}.\n"
        f"Start date: {tp['start_date']}. Language: {language}. Currency: {currency}.\n"
        f"Party: {party}. PACING: {pacing}.\n"
        f"BUDGET: {tp.get('budget') or 'not specified'}\n"
        + budget_tier_line(state)
        + (f"SPECIAL OCCASION: {special_occasions}\n" if special_occasions else "")
        + f"\nHOTEL: {hotel_name} (lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f})\n\n"
        + (transport_section if transport_section else "")
        + "DAY BACKBONE (time-ordered stops per day; restaurants already injected):\n"
        + f"{backbone_str}\n\n"
        + "EVENING POOL (night attractions — assign to Evening sections):\n"
        + f"{evening_str[:600]}\n\n"
        + "WORKING WITH THE BACKBONE:\n"
        + "- The backbone is a route-optimal DRAFT: ordered stops with draft arrival_clock,\n"
        + "  real coordinates, and real road travel_mins_from_prev/distance_km_from_prev between\n"
        + "  consecutive stops. It is NOT a script — use your planning judgment to refine it into\n"
        + "  a final schedule that feels natural for a real traveler, while keeping stop ORDER and\n"
        + "  the real travel times between them intact (you may shift clock times for a more\n"
        + "  human rhythm; you may not imply a transit time that contradicts the real data).\n"
        + "- type='depot' → hotel start (no activity card needed).\n"
        + "- type='hotel_return' → return to hotel (no activity card needed).\n"
        + "- type='lunch' → render in Lunch section; type='dinner' → Dinner section.\n"
        + "- All other stops → group into Morning/Afternoon/Evening by the FINAL times you settle on.\n"
        + "- COORDINATES: Copy lat/lng EXACTLY from each backbone stop. Never leave null, never\n"
        + "  invent, never substitute hotel coordinates. Same for photo_url/google_maps_url/url.\n"
        + "- Don't add stops beyond the backbone or drop ones that are in it — the set of places\n"
        + "  per day is fixed; how you pace and frame them is yours to shape.\n"
        + "- Fill Evening sections with items from evening_pool if they fit the day's energy.\n"
        + "- TRANSIT NOTE: if travel_mins_from_prev is roughly >= 5 min, set transit_note to\n"
        + "  '~X phút lái xe (Y km)' using the REAL numbers given. Leave null for hotel-based\n"
        + "  activities (breakfast, check-in/out) and negligible gaps. Never fabricate or zero it.\n"
        + f"- All text in {language}. All costs in {currency}.\n"
        + "- COST SUMMARY: fill cost_summary.budget with the user's stated BUDGET above (verbatim).\n"
        + "  Costs are estimates — do not change the chosen places to force a budget match. If the\n"
        + "  estimated grand_total clearly exceeds the budget, say so honestly in cost_summary.notes.\n"
        + "- Output ONLY valid JSON matching the ItineraryJSON schema. No markdown fences.\n"
        + (f"\nTraveler context and preferences:\n{planner_context}\n" if planner_context else "")
        + _memory_block(state)
    )


async def planner_node(state: TravelState) -> dict:
    """Generate final ItineraryJSON via structured LLM output with 3-attempt retry."""
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON

    llm = ChatOpenAI(model=get_agent_model("itinerary_planner")).with_structured_output(ItineraryJSON)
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

def _inject_coords_from_backbone(itinerary_json: dict, backbone: dict) -> dict:
    """Safety net: inject lat/lng from backbone stops if planner left them null."""
    coords_lookup: dict[str, tuple[float, float]] = {}
    for day_stops in backbone.values():
        for stop in day_stops:
            name = (stop.get("name") or "").strip().lower()
            lat, lng = stop.get("lat"), stop.get("lng")
            if name and lat is not None and lng is not None:
                coords_lookup[name] = (float(lat), float(lng))

    injected = 0
    for day in itinerary_json.get("days", []):
        for section in day.get("sections", []):
            for activity in section.get("activities", []):
                if activity.get("lat") and activity.get("lng"):
                    continue
                act_name = (activity.get("name") or "").strip().lower()
                coords = coords_lookup.get(act_name)
                if coords is None:
                    for stored, c in coords_lookup.items():
                        if stored in act_name or act_name in stored:
                            coords = c
                            break
                if coords:
                    activity["lat"], activity["lng"] = coords
                    injected += 1

    log.info("_inject_coords_from_backbone: %d activities got lat/lng (%d backbone entries)",
             injected, len(coords_lookup))
    return itinerary_json


def _inject_restaurant_media_from_backbone(itinerary_json: dict, backbone: dict) -> dict:
    """Safety net: inject photo_url + google_maps_url from backbone meal stops."""
    lookup: dict[str, dict] = {}
    for day_stops in backbone.values():
        for stop in day_stops:
            if stop.get("type") in ("lunch", "dinner"):
                name = (stop.get("name") or "").strip().lower()
                if name:
                    lookup[name] = stop

    if not lookup:
        return itinerary_json

    for day in itinerary_json.get("days", []):
        for section in day.get("sections", []):
            for activity in section.get("activities", []):
                act_name = (activity.get("name") or "").lower()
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



async def _post_plan_saves(state: TravelState, itinerary: dict, md: str) -> None:
    """Save trip memory + place interactions, and write preference memories to Mem0."""
    user_id = state.get("user_id")
    if not user_id:
        return
    tp = state["task_packet"]

    # Save trip record + HITL place interactions (raw history).
    session_msgs: list[dict] = []
    try:
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_memory import UserMemoryStore
        from ai_travel_agent.db.user_repo import get_recent_messages
        memory = UserMemoryStore()
        with SessionLocal() as db:
            session_msgs = get_recent_messages(db, user_id=user_id, limit=30)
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

    # Write preference memories to Mem0 (conversation + HITL reactions).
    try:
        from ai_travel_agent.memory.mem0_store import remember_conversation, remember_hitl
        remember_conversation(user_id, session_msgs)
        remember_hitl(
            user_id, tp["destination"],
            state.get("preference_packet"),
            state.get("discovery_result"),
        )
    except Exception:
        pass


async def finalize_node(state: TravelState) -> dict:
    """Inject coords, travel times, restaurant media; save trip memory and preferences."""
    from ai_travel_agent.api.itinerary_utils import itinerary_json_to_markdown

    backbone = state.get("route_backbone", {})

    itinerary = _inject_coords_from_backbone(state["itinerary_json"], backbone)
    itinerary = _inject_restaurant_media_from_backbone(itinerary, backbone)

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
