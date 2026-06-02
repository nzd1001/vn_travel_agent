# src/ai_travel_agent/graph/nodes/researchers.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.tools.booking_tool import (
    BookingHotelDetailsTool,
    BookingSearchHotelsTool,
    BookingSearchLocationsTool,
)
from ai_travel_agent.tools.flight_tool import FlightSearchTool
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

log = logging.getLogger(__name__)


def _currency(tp: dict) -> str:
    return "VND" if tp.get("language", "vi") == "vi" else "USD"


def _party(tp: dict) -> str:
    people = tp.get("people") or "?"
    with_whom = tp.get("travel_with") or "group"
    return f"{people} people ({with_whom})"


def _build_hotel_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("hotel_context", "")
    return (
        f"Research hotels in {tp['destination']} for {tp['days']} nights.\n"
        f"Check-in: {tp['start_date']}. Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Follow your tool call plan exactly: Search Locations → Search Hotels → Hotel Details for top 3.\n"
        "Output a JSON array of hotels with id, name, price, rating, area, description, url."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


def _build_activity_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("activity_context", "")
    return (
        f"Research ACTIVITIES (experiences to DO) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Use Google Maps Search. Call it twice: once broad, once targeted to user interests.\n"
        "Return 5-8 activities with: name, description, lat, lng, photo_url, google_maps_url, "
        "time_restriction (Day/Night/Anytime), rating, price, area, duration_hours."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


def _build_attraction_task(state: TravelState) -> str:
    tp = state["task_packet"]
    context = state.get("activity_context", "")
    return (
        f"Research ATTRACTIONS (places to GO/SEE) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        f"Party: {_party(tp)}.\n"
        "Use Google Maps Search. Call it twice with different queries.\n"
        "Return 5-8 attractions with: name, description, lat, lng, photo_url, google_maps_url, "
        "time_restriction (Day/Night/Anytime), rating, price, area, duration_hours."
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
        "Follow your tool call plan. Return a JSON object with 'flights' array and 'recommendation' string."
        + (f"\n\nTraveler preferences:\n{context}" if context else "")
    )


async def hotel_researcher_node(state: TravelState) -> dict:
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("hotel_researcher")),
        HumanMessage(content=_build_hotel_task(state)),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("hotel_researcher done (%d chars)", len(result))
    return {"hotel_result": result}


async def activity_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_activity_task(state)),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("activity_researcher done (%d chars)", len(result))
    return {"activity_result": result}


async def attraction_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_attraction_task(state)),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("attraction_researcher done (%d chars)", len(result))
    return {"attraction_result": result}


async def flight_researcher_node(state: TravelState) -> dict:
    tools = [FlightSearchTool()]
    llm = ChatOpenAI(model="gpt-4o")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("flight_researcher")),
        HumanMessage(content=_build_flight_task(state)),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map, max_iterations=4)
    log.info("flight_researcher done (%d chars)", len(result))
    return {"flight_result": result}
