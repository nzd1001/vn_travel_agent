# src/ai_travel_agent/graph/nodes/researchers.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.schemas import (
    ActivityResearchResult,
    AttractionResearchResult,
    FlightResearchResult,
    HotelResearchResult,
)
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.tools.booking_tool import (
    BookingHotelDetailsTool,
    BookingSearchHotelsTool,
    BookingSearchLocationsTool,
)
from ai_travel_agent.tools.flight_tool import FlightSearchTool
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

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

def _build_hotel_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("hotel_context", "")
    return (
        f"Research hotels in {tp['destination']} for {tp['days']} nights.\n"
        f"Check-in: {tp['start_date']}. Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Follow your tool call plan: Search Locations → Search Hotels → Hotel Details for top 3.\n"
        "Collect: name, price/night, rating, area/district, description, direct Booking.com URL."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


def _build_activity_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("activity_context", "")
    return (
        f"Research ACTIVITIES (experiences to DO) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Use Google Maps Search twice: once broad, once targeted to traveler interests.\n"
        "For each result copy EXACTLY from tool output: lat, lng, thumbnail→photo_url, "
        "google_maps_url. Never estimate coordinates."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


def _build_attraction_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("activity_context", "")
    return (
        f"Research ATTRACTIONS (places to GO/SEE) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Use Google Maps Search twice with different queries.\n"
        "For each result copy EXACTLY from tool output: lat, lng, thumbnail→photo_url, "
        "google_maps_url. Never estimate coordinates."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


def _build_flight_task(state: TravelState) -> str:
    tp = state["task_packet"]
    origin = tp.get("origin_city", "Hanoi")
    context = state.get("flight_context", "")
    return (
        f"Find flights from {origin} to {tp['destination']}.\n"
        f"Departure: {tp['start_date']}. Trip: {tp['days']} days. "
        f"Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Follow your tool call plan. Collect: airline, flight_number, times, duration, "
        "stops, price, booking_url. Include a brief recommendation."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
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


async def flight_researcher_node(state: TravelState) -> dict:
    tools = [FlightSearchTool()]
    llm = ChatOpenAI(model="gpt-4o")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("flight_researcher")),
        HumanMessage(content=_build_flight_task(state)),
    ]
    raw = await run_react_loop(bound_llm, messages, tool_map, max_iterations=4)

    structured: FlightResearchResult = await _extract(raw, FlightResearchResult, llm_model="gpt-4o")
    result = structured.model_dump_json() if structured else raw
    log.info("flight_researcher: %d flights", len(structured.flights) if structured else 0)
    return {"flight_result": result}
