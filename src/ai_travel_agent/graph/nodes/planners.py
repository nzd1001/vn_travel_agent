# src/ai_travel_agent/graph/nodes/planners.py
import logging

from ai_travel_agent.api.orchestrator_models import HitlCard, PreferencePacket
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.optimization import optimize_daily_schedule

log = logging.getLogger(__name__)


# ── Geocode hotel (pure Python) ───────────────────────────────────────────────

def _geocode_hotel(hotel_name: str, destination: str, hotel_area: str | None = None) -> tuple[float, float]:
    """Geocode hotel via Goong. Falls back: name → area → city centroid."""
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    def _try(query: str) -> tuple[float, float] | None:
        try:
            data = GoongApiClient().get_json("/geocode", {"address": query})
            results = data.get("results", [])
            if results:
                loc = results[0]["geometry"]["location"]
                return float(loc["lat"]), float(loc["lng"])
        except Exception as e:
            log.warning("Goong geocode error for '%s': %s", query, e)
        return None

    coords = _try(f"{hotel_name}, {destination}, Việt Nam")
    if coords:
        return coords
    if hotel_area:
        coords = _try(f"{hotel_area}, {destination}, Việt Nam")
        if coords:
            return coords
    coords = _try(f"{destination}, Việt Nam")
    if coords:
        return coords
    raise RuntimeError(f"Cannot geocode hotel '{hotel_name}' in {destination}.")


async def geocode_hotel_node(state: TravelState) -> dict:
    """Resolve chosen hotel name → (lat, lng) via Goong geocoding."""
    pref = PreferencePacket(**state["preference_packet"])
    must_have = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_have[0].name if must_have else state["task_packet"]["destination"]

    chosen_id = must_have[0].id if must_have else None
    hotel_area: str | None = None
    for h in state["discovery_result"].get("hotels", []):
        if h.get("id") == chosen_id or h.get("name") == hotel_name:
            hotel_area = h.get("area") or None
            break

    lat, lng = _geocode_hotel(hotel_name, state["task_packet"]["destination"], hotel_area)
    log.info("Hotel '%s' geocoded → (%.4f, %.4f)", hotel_name, lat, lng)
    return {"hotel_name": hotel_name, "hotel_lat": lat, "hotel_lng": lng}


# ── ILP optimizer (pure Python) ────────────────────────────────────────────────

def _filter_accepted_cards(state: TravelState) -> list[dict]:
    """Return cards accepted (must_have or interested) by the user in HITL."""
    pref = PreferencePacket(**state["preference_packet"])
    accepted_ids = {
        e.id for e in (pref.activities + pref.attractions)
        if e.preference in ("must_have", "interested")
    }
    disc = state["discovery_result"]
    all_cards = [
        HitlCard(**c) if isinstance(c, dict) else c
        for c in (disc.get("activities", []) + disc.get("attractions", []))
    ]
    return [
        {
            "name": c.name,
            "lat": c.lat,
            "lng": c.lng,
            "time_restriction": c.time_restriction or "Anytime",
            "photo_url": c.photo_url,
            "google_maps_url": c.google_maps_url,
            "description": c.description,
            "rating": c.rating,
            "area": c.area,
            "url": c.url,
        }
        for c in all_cards
        if c.id in accepted_ids and c.lat is not None and c.lng is not None
    ]


async def ilp_optimizer_node(state: TravelState) -> dict:
    """Run OR-Tools MIP to assign accepted attractions to (day, slot) pairs."""
    attractions = _filter_accepted_cards(state)
    try:
        result = optimize_daily_schedule(
            num_days=state["task_packet"]["days"],
            hotel_coords=(state["hotel_lat"], state["hotel_lng"]),
            attractions=attractions,
        )
    except ValueError:
        raise ValueError(
            "Not enough attractions selected for the trip length. "
            "Please go back and select more activities or attractions."
        )
    log.info("OR-Tools ILP done: %d days, %d evening_pool items",
             state["task_packet"]["days"], len(result["evening_pool"]))
    return {"ilp_skeleton": result["schedule"], "evening_pool": result["evening_pool"]}
