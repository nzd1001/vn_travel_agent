# src/ai_travel_agent/graph/enrichment.py
"""Photo URL validation and SerpAPI enrichment helpers.

Extracted from TravelOrchestrator — standalone functions, no class state needed.
"""
import logging
from urllib.parse import urlparse

log = logging.getLogger(__name__)


def validate_place_url(url: str | None) -> str | None:
    """Accept only Google Maps URLs. Reject blogs/travel sites."""
    if not url:
        return None
    try:
        domain = urlparse(url).netloc.lower().lstrip("www.")
        if domain.endswith("google.com"):
            return url
    except Exception:
        pass
    return None


def validate_photo_url(url: str | None) -> str | None:
    """Accept only known-public Google Maps CDN photo URLs."""
    if not url:
        return None
    if "lh3.googleusercontent.com/gps-cs-s/" in url:
        return url
    if "serpapi.com/images/" in url:
        return url
    return None


def enrich_missing_urls(cards: list, destination: str) -> list:
    """For activities/attractions missing photo_url or google_maps_url, fetch from SerpAPI."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in cards:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        has_maps = bool(card.get("google_maps_url") if isinstance(card, dict) else card.google_maps_url)
        if has_photo and has_maps:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if not result:
            continue
        if not has_photo:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
        if not has_maps:
            place_id = result.get("place_id")
            if place_id:
                maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                if isinstance(card, dict):
                    card["google_maps_url"] = maps_url
                else:
                    card.google_maps_url = maps_url
    return cards


def enrich_hotel_urls(hotels: list, destination: str) -> list:
    """Fetch photo_url for hotels missing one (Booking.com returns no photos)."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in hotels:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        if has_photo:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if result:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
    return hotels


def enrich_restaurant_urls(restaurants: list, destination: str) -> list:
    """Fetch SerpAPI data for restaurants missing valid photo_url or place_id google_maps_url."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in restaurants:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        gm_url = card.get("google_maps_url") if isinstance(card, dict) else card.google_maps_url
        has_place_id = bool(gm_url and "place_id" in gm_url)
        if has_photo and has_place_id:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if not result:
            continue
        if not has_photo:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
        if not has_place_id:
            place_id = result.get("place_id")
            if place_id:
                url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                if isinstance(card, dict):
                    card["google_maps_url"] = url
                    card["url"] = url
                else:
                    card.google_maps_url = url
                    card.url = url
    return restaurants


def write_discovery_to_dkb(destination: str, discovery) -> None:
    """Write discovery results back to DKB cache. Moved from orchestrator._write_discovery_to_dkb."""
    try:
        from ai_travel_agent.db.dkb_store import DKBStore
        store = DKBStore()
        if discovery.hotels:
            store.write(destination=destination, category="hotels",
                        content={"hotels": [h.model_dump() for h in discovery.hotels]},
                        source="booking_crew", ttl_days=30)
        if discovery.activities:
            store.write(destination=destination, category="activities",
                        content={"activities": [a.model_dump() for a in discovery.activities]},
                        source="tripadvisor_crew", ttl_days=60)
        if discovery.attractions:
            store.write(destination=destination, category="attractions",
                        content={"attractions": [a.model_dump() for a in discovery.attractions]},
                        source="tripadvisor_crew", ttl_days=60)
        if discovery.restaurants:
            store.write(destination=destination, category="cuisine",
                        content={"restaurants": [r.model_dump() for r in discovery.restaurants]},
                        source="restaurant_crew", ttl_days=90)
    except Exception:
        pass
