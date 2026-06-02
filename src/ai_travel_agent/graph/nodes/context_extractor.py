# src/ai_travel_agent/graph/nodes/context_extractor.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)

_SYSTEM = """\
You receive a user's travel request and extract preferences into 5 focused context strings.
Each string will be given to a specialized research agent — include only what is relevant to that agent.
Do NOT repeat general trip info (dates, destination, budget, party size) — those are passed separately.
Focus on preferences, style, restrictions, and interests only.

hotel_context: accommodation style/type (boutique, resort, hostel...), room preferences,
  location preference (near beach, city center...), any must-haves or deal-breakers for lodging.

activity_context: sightseeing interests, cultural/historical/outdoor/adventure preferences,
  experiences they want (cooking class, guided tour, kayaking...), pace (packed vs relaxed).

restaurant_context: food preferences (street food, fine dining, local cuisine...),
  dietary restrictions (vegetarian, halal, no shellfish...), must-try dishes or cuisine types,
  dining style (quick lunch vs long dinner).

flight_context: cabin class preference (economy, business...), preferred airlines or alliances,
  any flight-specific requests (direct only, extra legroom, specific departure time...).
  If no flight needed, set to empty string.

planner_context: complete picture — overall travel vibe, pacing preference (relaxed/packed),
  travel companions and their needs, special occasions, all preferences combined in 2-3 sentences.
"""


class TripContext(BaseModel):
    hotel_context: str
    activity_context: str
    restaurant_context: str
    flight_context: str
    planner_context: str


async def context_extractor_node(state: TravelState) -> dict:
    """Extract and categorize user preferences from task_packet into per-agent context strings."""
    tp = state["task_packet"]

    user_request = (
        f"Interests: {tp.get('interests') or 'not specified'}\n"
        f"Accommodation preference: {tp.get('accommodation') or 'not specified'}\n"
        f"Special requests: {tp.get('special_requests') or 'none'}\n"
        f"Traveling as: {tp.get('travel_with') or 'not specified'}\n"
        f"Origin city (flight, if applicable): {tp.get('origin_city') or 'no flight needed'}\n"
    )

    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(TripContext)
    result: TripContext = await llm.ainvoke([
        SystemMessage(content=_SYSTEM),
        HumanMessage(content=user_request),
    ])

    log.info(
        "context_extractor done: hotel=%d chars, activity=%d chars, restaurant=%d chars",
        len(result.hotel_context), len(result.activity_context), len(result.restaurant_context),
    )
    return {
        "hotel_context":      result.hotel_context,
        "activity_context":   result.activity_context,
        "restaurant_context": result.restaurant_context,
        "flight_context":     result.flight_context,
        "planner_context":    result.planner_context,
    }
