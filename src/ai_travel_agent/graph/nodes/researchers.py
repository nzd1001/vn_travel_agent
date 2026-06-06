# src/ai_travel_agent/graph/nodes/researchers.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.schemas import (
    ActivityResearchResult,
    AttractionResearchResult,
    HotelResearchResult,
    TransportResearchResult,
)
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.tools.booking_tool import (
    BookingHotelDetailsTool,
    BookingSearchHotelsTool,
    BookingSearchLocationsTool,
)
from ai_travel_agent.tools.flight_tool import FlightSearchTool
from ai_travel_agent.tools.serpapi_maps import SerpApiDirectionsTool, SerpApiMapsSearchTool

log = logging.getLogger(__name__)

_EXTRACT_SYSTEM = (
    "Extract the research data from the text into the exact schema. "
    "Copy coordinates, URLs, and photo_url VERBATIM from the source — never invent values. "
    "Set null for any field not found in the source."
)


def _currency(tp: dict) -> str:
    return "VND" if tp.get("language", "vi") == "vi" else "USD"


def _party(tp: dict) -> str:
    people = tp.get("people") or "?"
    with_whom = tp.get("travel_with") or "group"
    return f"{people} people ({with_whom})"


async def _extract(raw: str, schema_cls, llm_model: str = "gpt-4o-mini"):
    """Run structured extraction on raw researcher output using schema_cls."""
    llm = ChatOpenAI(model=llm_model).with_structured_output(schema_cls)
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

def _fmt_list(items: list) -> str:
    return ", ".join(items) if items else "none"


def _build_hotel_task(state: TravelState) -> str:
    tp = state["task_packet"]
    ctx = state.get("hotel_context") or {}
    return (
        f"Research hotels in {tp['destination']} for {tp['days']} nights.\n"
        f"Check-in: {tp['start_date']}. Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n\n"
        f"LOCATION PREFERENCE: {ctx.get('location_preference') or 'anywhere in ' + tp['destination']}\n"
        f"ACCOMMODATION STYLE: {ctx.get('accommodation_style') or 'any'}\n"
        f"MUST HAVES: {_fmt_list(ctx.get('must_haves') or [])}\n\n"
        "Follow your tool call plan. Collect: name, price/night, rating, area/district, "
        "description, direct Booking.com URL."
    )


def _build_activity_task(state: TravelState) -> str:
    tp = state["task_packet"]
    ctx = state.get("activity_context") or {}
    # Activities = experiences to DO — no must-have places here (those go to attraction researcher)
    return (
        f"Research ACTIVITIES (experiences to DO) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n\n"
        f"TRAVEL VIBE: {ctx.get('travel_vibe') or 'general sightseeing'}\n"
        f"INTERESTS: {_fmt_list(ctx.get('interests') or [])}\n\n"
        "Return 5-8 activities. All items have is_must_have=false.\n"
        "Run vibe-targeted queries first, then interest-targeted query.\n"
        "For each result copy EXACTLY from tool output: lat, lng, thumbnail→photo_url, "
        "google_maps_url. Never estimate coordinates."
    )


def _build_attraction_task(state: TravelState) -> str:
    tp = state["task_packet"]
    ctx = state.get("activity_context") or {}
    must_haves = ctx.get("must_have_places") or []
    return (
        f"Research ATTRACTIONS (places to GO/SEE) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n\n"
        f"TRAVEL VIBE: {ctx.get('travel_vibe') or 'general sightseeing'}\n"
        f"MUST HAVE PLACES: {_fmt_list(must_haves)}\n"
        f"INTERESTS: {_fmt_list(ctx.get('interests') or [])}\n\n"
        "Return 5-8 attractions total.\n"
        + (f"Search must-have places first (is_must_have=true): {_fmt_list(must_haves)}.\n" if must_haves else "")
        + "Then run vibe-targeted queries and interest-targeted query to find MORE attractions.\n"
        "Do NOT stop after finding must-have places — always complete all search steps.\n"
        "For each result copy EXACTLY from tool output: lat, lng, thumbnail→photo_url, "
        "google_maps_url. Never estimate coordinates."
    )


_GROUND_TO_TRAVEL_MODE = {
    "car": "driving", "taxi": "driving", "motorbike": "driving",
    "bus": "transit", "train": "transit",
    "walking": "walking", "cycling": "cycling",
}


def _build_transport_task(state: TravelState) -> str:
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
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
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
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_activity_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map)

    structured: ActivityResearchResult = await _extract(raw, ActivityResearchResult)
    result = structured.model_dump_json() if structured else raw
    log.info("activity_researcher: %d activities", len(structured.activities) if structured else 0)
    return {"activity_result": result}


async def attraction_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_attraction_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map)

    structured: AttractionResearchResult = await _extract(raw, AttractionResearchResult)
    result = structured.model_dump_json() if structured else raw
    log.info("attraction_researcher: %d attractions", len(structured.attractions) if structured else 0)
    return {"attraction_result": result}


async def transport_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiDirectionsTool(), FlightSearchTool()]
    llm = ChatOpenAI(model="gpt-4o")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("transport_researcher")),
        HumanMessage(content=_build_transport_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=5)

    structured: TransportResearchResult = await _extract(raw, TransportResearchResult, llm_model="gpt-4o")
    result = structured.model_dump_json() if structured else raw
    log.info(
        "transport_researcher: mode=%s, flights=%d",
        structured.transport_mode if structured else "?",
        len(structured.flights) if structured else 0,
    )
    return {"transport_result": result}
