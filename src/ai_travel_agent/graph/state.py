# src/ai_travel_agent/graph/state.py
from typing import TypedDict


class TravelState(TypedDict):
    # ── Input ─────────────────────────────────────────────────────────────────
    task_packet: dict      # TaskPacket fields: destination, days, budget, start_date, language, origin_city, etc.
    user_id: str | None
    trip_id: str

    # ── Context extractor outputs (categorized preferences per agent) ───────────
    hotel_context: str      # accommodation style, location pref, room type
    activity_context: str   # sightseeing, cultural, outdoor interests
    restaurant_context: str # food preferences, dietary restrictions, cuisine style
    flight_context: str     # cabin class pref, flight-specific requests
    planner_context: str    # full vibe, pacing, all preferences combined

    # ── Parallel researcher outputs (each node writes a unique key) ────────────
    hotel_result: str
    activity_result: str
    attraction_result: str
    flight_result: str     # empty string when no flight needed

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
