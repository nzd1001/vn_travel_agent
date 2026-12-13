# src/ai_travel_agent/graph/nodes/researchers.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.graph.nodes.utils import (
    bind_crewai_tools,
    budget_tier_line,
    fmt_list,
    memory_block,
    run_react_loop,
)
from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
from ai_travel_agent.graph.schemas import (
    ActivityResearchResult,
    HotelResearchResult,
    TransportResearchResult,
)
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.tools.booking_tool import (
    BookingHotelDetailsTool,
    BookingSearchHotelsTool,
    BookingSearchLocationsTool,
)
from ai_travel_agent.tools.dkb_tool import DestinationAttractionsSearchTool
from ai_travel_agent.tools.flight_tool import FlightSearchTool
from ai_travel_agent.tools.serpapi_maps import SerpApiDirectionsTool, SerpApiMapsSearchTool

log = logging.getLogger(__name__)

_EXTRACT_SYSTEM = (
    "Extract the research data from the text into the exact schema. "
    "Copy coordinates, URLs, and photo_url VERBATIM from the source — never invent values. "
    "Set null for any field not found in the source."
)


def _currency(tp: dict) -> str:
    """Currency code for the trip, derived from the task-packet language."""
    return "VND" if tp.get("language", "vi") == "vi" else "USD"


def _party(tp: dict) -> str:
    """Human-readable party description, e.g. '2 people (couple)'."""
    people = tp.get("people") or "?"
    with_whom = tp.get("travel_with") or "group"
    return f"{people} people ({with_whom})"


async def _extract(raw: str, schema_cls, llm_model: str = None):
    """Run structured extraction on raw researcher output using schema_cls."""
    llm = ChatOpenAI(model=llm_model or get_agent_model("research_extraction")).with_structured_output(schema_cls)
    for attempt in range(2):
        try:
            return await llm.ainvoke([
                SystemMessage(content=_EXTRACT_SYSTEM),
                HumanMessage(content=raw),
            ])
        except Exception as exc:
            if attempt == 1:
                log.warning("structured extraction failed for %s: %s", schema_cls.__name__, exc)
                return None
    return None


# ── Task prompt builders ──────────────────────────────────────────────────────

def _feedback_block(state: TravelState, category: str) -> str:
    """HITL change-request block for one researcher category. Empty string if none."""
    fb = (state.get("modification_feedback") or {}).get(category) or ""
    if not fb:
        return ""
    block = (
        "\nUSER CHANGE REQUEST (user reviewed previous options — this OVERRIDES any "
        "conflicting preference above):\n" + fb + "\n"
    )
    prev = (state.get("previous_options") or {}).get(category) or ""
    if prev:
        block += (
            "PREVIOUS OPTIONS the user already reviewed — do NOT return these again, and "
            "apply the constraint above relative to their prices:\n" + prev + "\n"
        )
    return block


_TIER_TO_STYLE = {"economy": "budget", "mid-range": "mid-range", "upscale": "upscale", "luxury": "luxury"}


def _build_hotel_task(state: TravelState) -> str:
    """Build the hotel researcher's task prompt from trip context and HITL feedback."""
    tp = state["task_packet"]
    ctx = state.get("hotel_context") or {}
    # When the user never stated a style, fall back to the budget tier so the
    # star-class filter still reflects the trip's spending level.
    style = ctx.get("accommodation_style") or _TIER_TO_STYLE.get(state.get("budget_tier") or "", "any")
    return (
        f"Research hotels in {tp['destination']} for {tp['days']} nights.\n"
        f"Check-in: {tp['start_date']}. Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n\n"
        f"LOCATION PREFERENCE: {ctx.get('location_preference') or 'anywhere in ' + tp['destination']}\n"
        f"ACCOMMODATION STYLE: {style}\n"
        f"MUST HAVES: {fmt_list(ctx.get('must_haves') or [])}\n"
        + memory_block(state)
        + _feedback_block(state, "hotel")
        + "\nFollow your tool call plan. Collect: name, price/night, rating, area/district, "
        "description, direct Booking.com URL."
    )


def _build_activity_task(state: TravelState) -> str:
    """Build the things-to-do researcher's task prompt (places + experiences)."""
    tp = state["task_packet"]
    ctx = state.get("activity_context") or {}
    must_haves = ctx.get("must_have_places") or []
    return (
        f"Research THINGS TO DO in {tp['destination']} — BOTH places to GO/SEE (temples, "
        "beaches, museums, viewpoints, markets, old towns) AND experiences to DO (tours, "
        "cooking classes, cruises, shows, workshops).\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        + budget_tier_line(state)
        + f"\nTRAVEL VIBE: {ctx.get('travel_vibe') or 'general sightseeing'}\n"
        f"MUST HAVE PLACES: {fmt_list(must_haves)}\n"
        f"INTERESTS: {fmt_list(ctx.get('interests') or [])}\n"
        + memory_block(state)
        + _feedback_block(state, "activity")
        + "\nReturn 10-16 things to do total.\n"
        + (f"Search must-have places first (is_must_have=true): {fmt_list(must_haves)}.\n" if must_haves else "")
        + "Then run vibe-targeted queries and interest-targeted query to find MORE options. "
        "All non-must-have items have is_must_have=false.\n"
        "Do NOT stop after finding must-have places — always complete all search steps.\n"
        "EXCLUDE RESTAURANTS/CAFES/BARS/dining venues — meals are planned separately. A "
        "'Foodie' vibe means food TOURS, cooking classes, street-food markets, food-themed "
        "experiences — NOT individual restaurants or fine-dining venues. Drop any result that "
        "is primarily a place to eat a meal.\n"
        "VARIETY IS MANDATORY: mix sights and experiences — never return a list dominated by "
        "one kind of place just because it matched a query.\n"
        "For each result copy EXACTLY from tool output: lat, lng, thumbnail→photo_url, "
        "google_maps_url. Never estimate coordinates."
    )


_GROUND_TO_TRAVEL_MODE = {
    "car": "driving", "taxi": "driving", "motorbike": "driving",
    "bus": "transit", "train": "transit",
    "walking": "walking", "cycling": "cycling",
}


def _build_transport_task(state: TravelState) -> str:
    """Build the transport researcher's task prompt (flight vs ground routing)."""
    tp = state["task_packet"]
    origin = tp.get("origin_city", "")
    ctx = state.get("transport_context") or {}
    preferred_mode = ctx.get("preferred_mode") or tp.get("transport") or ""
    cabin_class = ctx.get("cabin_class") or "economy"
    travel_mode_arg = _GROUND_TO_TRAVEL_MODE.get(preferred_mode.lower(), "driving")

    if preferred_mode.lower() == "flight":
        directions_note = (
            "PREFERRED MODE: flight — SKIP Google Maps Directions. Go directly to Flight Search.\n"
        )
    elif preferred_mode:
        directions_note = (
            f"PREFERRED MODE: {preferred_mode} (Directions travel_mode={travel_mode_arg}) — "
            "call Directions with this travel_mode, then return result. No Flight Search.\n"
        )
    else:
        directions_note = (
            "PREFERRED MODE: not specified — call Directions with travel_mode=driving to check "
            "road distance, then decide flight vs car based on distance.\n"
        )

    return (
        f"Research transport from {origin} to {tp['destination']}.\n"
        f"Trip start: {tp['start_date']}. Duration: {tp['days']} days. "
        f"Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        f"{directions_note}"
        f"CABIN CLASS: {cabin_class}\n\n"
        "Follow your STEP 1 → STEP 3 plan from your backstory instructions.\n"
        "Always return: transport_mode, origin_city, destination_city, distance_km, "
        "duration_str, via, flights (empty list if ground), recommendation."
    )


# ── Researcher nodes ──────────────────────────────────────────────────────────

async def hotel_researcher_node(state: TravelState) -> dict:
    """Research hotels via Booking.com tools; return structured `hotel_result` JSON."""
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model=get_agent_model("hotel_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("hotel_researcher")),
        HumanMessage(content=_build_hotel_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map)

    structured: HotelResearchResult = await _extract(raw, HotelResearchResult)
    result = structured.model_dump_json() if structured else raw
    log.info("hotel_researcher: %d hotels", len(structured.hotels) if structured else 0)
    return {"hotel_result": result}


async def activity_researcher_node(state: TravelState) -> dict:
    """Research things to do via SerpAPI Maps + DKB; return structured `activity_result` JSON."""
    tools = [SerpApiMapsSearchTool(), DestinationAttractionsSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("attractions_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_activity_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map)

    structured: ActivityResearchResult = await _extract(raw, ActivityResearchResult)
    result = structured.model_dump_json() if structured else raw
    log.info("activity_researcher: %d things to do", len(structured.activities) if structured else 0)
    return {"activity_result": result}


async def transport_researcher_node(state: TravelState) -> dict:
    """Research origin→destination transport (flight or ground); return `transport_result` JSON."""
    tools = [SerpApiDirectionsTool(), FlightSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("transport_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("transport_researcher")),
        HumanMessage(content=_build_transport_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=5)

    structured: TransportResearchResult = await _extract(
        raw, TransportResearchResult, llm_model=get_agent_model("transport_researcher")
    )
    result = structured.model_dump_json() if structured else raw
    log.info(
        "transport_researcher: mode=%s, flights=%d",
        structured.transport_mode if structured else "?",
        len(structured.flights) if structured else 0,
    )
    return {"transport_result": result}
