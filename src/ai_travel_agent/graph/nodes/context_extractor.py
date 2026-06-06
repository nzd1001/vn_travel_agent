# src/ai_travel_agent/graph/nodes/context_extractor.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)

_SYSTEM = """\
Extract the user's travel preferences into 5 structured context objects.
Do NOT repeat general trip info (destination, dates, budget, party size) — those are passed separately.
Only populate fields when the user has stated or clearly implied the preference.
Leave all optional fields empty/default when uncertain.

hotel_context:
  location_preference — specific area/district for hotel search, formatted for Booking.com location lookup.
    e.g. "My Khe Beach Da Nang", "Hoan Kiem Hanoi", "Old Town Hoi An", "Beachfront Phu Quoc".
    Use "<area> <city>" format. Leave empty if no preference.
  accommodation_style — star rating tier: "budget" (1-2★) | "mid-range" (3★) | "upscale" (4★) | "luxury" (5★).
    Leave empty if not stated.
  must_haves — list of explicitly required amenities, e.g. ["pool", "breakfast", "gym", "parking", "spa", "wifi"].
    Only include what user explicitly asked for.

activity_context:
  travel_vibe — pick EXACTLY ONE dominant vibe:
    "Culture & Heritage" | "Adventure & Outdoor" | "Beach & Chill" | "Foodie" |
    "Nature & Eco" | "Nightlife & Social" | "Family & Fun" | "Romantic" | "Mixed"
    Infer from interests, travel_with, and special_requests.
  must_have_places — list of SPECIFIC NAMED places or activities the user explicitly requested.
    e.g. ["Marble Mountains", "My Son Sanctuary", "Ha Long Bay cruise", "cooking class"].
    Do NOT include generic preferences here — only named places.
  interests — list of keyword topics for targeted search queries.
    e.g. ["historical sites", "outdoor hiking", "photography spots", "water sports"].
    Infer from user's stated interests and vibe.

restaurant_context:
  dietary_restrictions — list of dietary constraints to enforce for ALL restaurant searches.
    Valid values only: "vegetarian" | "vegan" | "halal" | "no pork" | "no seafood" | "gluten-free" | "dairy-free".
    Leave empty list if none stated.
  must_try_dishes — list of specific dishes or cuisines the user explicitly wants.
    e.g. ["phở", "bánh mì", "cao lầu", "bún bò Huế", "seafood", "pizza"].
    Only include explicitly requested items.

transport_context:
  preferred_mode — user's explicit transport preference.
    Values: "flight" | "car" | "bus" | "train" | "taxi" | "motorbike". Leave empty = auto-decide.
  cabin_class — "economy" | "business" | "first". Default "economy".

planner_context:
  pacing — trip pace: "relaxed" | "moderate" | "packed". Infer from user's language and group type.
    Family with kids / senior = relaxed. Solo backpacker saying "want to see everything" = packed.
    Default "moderate".
  special_occasions — e.g. "honeymoon", "birthday", "anniversary", "graduation". Leave empty if none.
  summary — 2-3 sentence holistic summary of ALL preferences for the itinerary planner.
    Cover vibe, must-haves, dietary needs, pacing, and any special notes.
"""


class HotelContext(BaseModel):
    location_preference: str = ""
    accommodation_style: str = ""
    must_haves: list[str] = Field(default_factory=list)


class ActivityContext(BaseModel):
    travel_vibe: str = ""
    must_have_places: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)


class RestaurantContext(BaseModel):
    dietary_restrictions: list[str] = Field(default_factory=list)
    must_try_dishes: list[str] = Field(default_factory=list)


class TransportContext(BaseModel):
    preferred_mode: str = ""
    cabin_class: str = "economy"


class PlannerContext(BaseModel):
    pacing: str = "moderate"
    special_occasions: str = ""
    summary: str = ""


class TripContext(BaseModel):
    hotel_context: HotelContext
    activity_context: ActivityContext
    restaurant_context: RestaurantContext
    transport_context: TransportContext
    planner_context: PlannerContext


async def context_extractor_node(state: TravelState) -> dict:
    """Extract and categorize user preferences from task_packet into per-agent structured dicts."""
    tp = state["task_packet"]

    user_request = (
        f"Interests: {tp.get('interests') or 'not specified'}\n"
        f"Accommodation preference: {tp.get('accommodation') or 'not specified'}\n"
        f"Special requests: {tp.get('special_requests') or 'none'}\n"
        f"Traveling as: {tp.get('travel_with') or 'not specified'}\n"
        f"Transport preference: {tp.get('transport') or 'not specified'}\n"
        f"Origin city: {tp.get('origin_city') or 'not specified'}\n"
    )

    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(TripContext)
    result: TripContext = await llm.ainvoke([
        SystemMessage(content=_SYSTEM),
        HumanMessage(content=user_request),
    ])

    log.info(
        "context_extractor done: vibe=%s, must_have_places=%d, dietary=%s, pacing=%s",
        result.activity_context.travel_vibe,
        len(result.activity_context.must_have_places),
        result.restaurant_context.dietary_restrictions or "none",
        result.planner_context.pacing,
    )
    return {
        "hotel_context":      result.hotel_context.model_dump(),
        "activity_context":   result.activity_context.model_dump(),
        "restaurant_context": result.restaurant_context.model_dump(),
        "transport_context":  result.transport_context.model_dump(),
        "planner_context":    result.planner_context.model_dump(),
    }
