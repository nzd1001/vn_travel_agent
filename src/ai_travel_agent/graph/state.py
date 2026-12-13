# src/ai_travel_agent/graph/state.py
from typing import TypedDict


class TravelState(TypedDict):
    """Shared state of the main travel-planning graph (discovery → HITL → planning)."""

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
    budget_tier: str         # "economy" | "mid-range" | "upscale" | "luxury" — soft spending-level signal
    memory_profile: str      # Mem0-recalled learned preferences from past trips (empty if none)

    # ── Parallel researcher outputs (each node writes a unique key) ────────────
    hotel_result: str
    activity_result: str  # merged "things to do" research (places + experiences)
    transport_result: str  # empty string when origin_city not set

    # ── Discovery → HITL ──────────────────────────────────────────────────────
    discovery_result: dict     # DiscoveryResult.model_dump()
    preference_packet: dict    # PreferencePacket.model_dump() (returned by interrupt() on resume)

    # ── HITL modification loop ─────────────────────────────────────────────────
    hitl_round: int            # completed modification rounds (0 on first pass)
    modification_targets: list # categories the router chose this round: hotel | activity
    modification_feedback: dict# {"hotel": str, "activity": str}, accumulated across rounds
    previous_options: dict     # per-category "name — price" list of cards shown before the re-run (avoid repeats / price baseline)

    # ── Planning phase ─────────────────────────────────────────────────────────
    hotel_name: str
    hotel_lat: float
    hotel_lng: float
    route_backbone: dict
    evening_pool: list
    meal_candidates: dict   # {"lunch": [card...], "dinner": [card...]} searched before OP-TW
    optw_diagnostics: dict  # {selected, dropped, total_utility, meals_selected}
    restaurant_result: str
    itinerary_json: dict
    itinerary_md: str


class ModificationState(TypedDict):
    """State of the post-completion modification mini-graph."""

    modification: dict              # {what, details, day, trip_context, current_itinerary_json}
    research_result: str            # set by optional researcher node; empty string if skipped
    updated_itinerary_json: dict    # final output
