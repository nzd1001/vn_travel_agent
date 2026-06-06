# src/ai_travel_agent/graph/state.py
from typing import TypedDict


class TravelState(TypedDict):
    # ── Input ─────────────────────────────────────────────────────────────────
    task_packet: dict      # TaskPacket fields: destination, days, budget, start_date, language, origin_city, etc.
    user_id: str | None
    trip_id: str

    # ── Context extractor outputs (structured dicts, one per agent) ─────────────
    hotel_context: dict      # HotelContext: location_preference, accommodation_style, must_haves
    activity_context: dict   # ActivityContext: travel_vibe, must_have_places, interests
    restaurant_context: dict # RestaurantContext: dietary_restrictions, must_try_dishes
    transport_context: dict  # TransportContext: preferred_mode, cabin_class
    planner_context: dict    # PlannerContext: pacing, special_occasions, summary

    # ── Parallel researcher outputs (each node writes a unique key) ────────────
    hotel_result: str
    activity_result: str
    attraction_result: str
    transport_result: str  # empty string when origin_city not set

    # ── Discovery → HITL ──────────────────────────────────────────────────────
    discovery_result: dict     # DiscoveryResult.model_dump()
    preference_packet: dict    # PreferencePacket.model_dump() (returned by interrupt() on resume)

    # ── Planning phase ─────────────────────────────────────────────────────────
    hotel_name: str
    hotel_lat: float
    hotel_lng: float
    ilp_skeleton: dict
    evening_pool: list
    restaurant_result: str
    itinerary_json: dict
    itinerary_md: str


class ModificationState(TypedDict):
    modification: dict              # {what, details, day, trip_context, current_itinerary_json}
    research_result: str            # set by optional researcher node; empty string if skipped
    updated_itinerary_json: dict    # final output
