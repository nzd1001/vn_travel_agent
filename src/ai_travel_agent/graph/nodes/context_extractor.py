# src/ai_travel_agent/graph/nodes/context_extractor.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)


class HotelContext(BaseModel):
    """Hotel-researcher context extracted from the task packet."""

    location_preference: str = ""
    accommodation_style: str = ""
    must_haves: list[str] = Field(default_factory=list)


class ActivityContext(BaseModel):
    """Things-to-do researcher context extracted from the task packet."""

    travel_vibe: str = ""
    must_have_places: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)


class RestaurantContext(BaseModel):
    """Restaurant-search context extracted from the task packet."""

    dietary_restrictions: list[str] = Field(default_factory=list)
    must_try_dishes: list[str] = Field(default_factory=list)


class TransportContext(BaseModel):
    """Transport-researcher context extracted from the task packet."""

    preferred_mode: str = ""
    cabin_class: str = "economy"


class PlannerContext(BaseModel):
    """Planner context: pacing, occasions, and a free-text trip summary."""

    pacing: str = "moderate"
    special_occasions: str = ""
    summary: str = ""


class TripContext(BaseModel):
    """Structured-output schema bundling all per-agent context sections."""

    hotel_context: HotelContext
    activity_context: ActivityContext
    restaurant_context: RestaurantContext
    transport_context: TransportContext
    planner_context: PlannerContext
    budget_tier: str = Field(
        default="mid-range",
        description='Spending level of the trip: "economy" | "mid-range" | "upscale" | "luxury"',
    )


async def context_extractor_node(state: TravelState) -> dict:
    """Extract and categorize user preferences from task_packet into per-agent structured dicts.

    Also recalls learned preferences from Mem0 (past trips) and stores them in
    state['memory_profile'] for injection into every researcher + the planner.
    """
    tp = state["task_packet"]

    # Recall learned preferences (no-op if Mem0 unavailable or new user).
    memory_profile = ""
    try:
        from ai_travel_agent.memory.mem0_store import recall_profile_text
        memory_profile = recall_profile_text(state.get("user_id"), tp.get("destination")) or ""
        if memory_profile:
            log.info("context_extractor: injected Mem0 profile (%d chars)", len(memory_profile))
    except Exception as exc:
        log.warning("context_extractor: Mem0 recall failed: %s", exc)

    user_request = (
        f"Interests: {tp.get('interests') or 'not specified'}\n"
        f"Accommodation preference: {tp.get('accommodation') or 'not specified'}\n"
        f"Special requests: {tp.get('special_requests') or 'none'}\n"
        f"Traveling as: {tp.get('travel_with') or 'not specified'}\n"
        f"Transport preference: {tp.get('transport') or 'not specified'}\n"
        f"Origin city: {tp.get('origin_city') or 'not specified'}\n"
        f"\nFor budget_tier classification only:\n"
        f"Destination: {tp.get('destination') or 'not specified'}\n"
        f"Trip length: {tp.get('days') or '?'} days\n"
        f"Party size: {tp.get('people') or '?'}\n"
        f"Budget: {tp.get('budget') or 'not specified'}\n"
    )

    llm = ChatOpenAI(model=get_agent_model("context_extractor")).with_structured_output(TripContext)
    result: TripContext = await llm.ainvoke([
        SystemMessage(content=get_agent_prompt("context_extractor")),
        HumanMessage(content=user_request),
    ])

    log.info(
        "context_extractor done: vibe=%s, must_have_places=%d, dietary=%s, pacing=%s, budget_tier=%s",
        result.activity_context.travel_vibe,
        len(result.activity_context.must_have_places),
        result.restaurant_context.dietary_restrictions or "none",
        result.planner_context.pacing,
        result.budget_tier,
    )
    return {
        "hotel_context":      result.hotel_context.model_dump(),
        "activity_context":   result.activity_context.model_dump(),
        "restaurant_context": result.restaurant_context.model_dump(),
        "transport_context":  result.transport_context.model_dump(),
        "planner_context":    result.planner_context.model_dump(),
        "budget_tier":        result.budget_tier,
        "memory_profile":     memory_profile,
    }
