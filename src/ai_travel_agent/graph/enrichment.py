# src/ai_travel_agent/graph/enrichment.py
"""Photo URL validation and SerpAPI enrichment helpers for HITL discovery cards."""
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
    """Fetch photo_url / google_maps_url from SerpAPI for cards missing them.

    A photo_url counts as present only if it passes validate_photo_url —
    non-loadable URLs passed through by the synthesizer are treated as missing
    so a fresh, loadable thumbnail replaces them.
    """
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in cards:
        raw_photo = card.get("photo_url") if isinstance(card, dict) else card.photo_url
        has_photo = bool(validate_photo_url(raw_photo))
        if not has_photo and raw_photo:
            # Drop the unloadable URL so the card doesn't keep a dead image.
            if isinstance(card, dict):
                card["photo_url"] = None
            else:
                card.photo_url = None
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
        raw_photo = card.get("photo_url") if isinstance(card, dict) else card.photo_url
        if validate_photo_url(raw_photo):
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        photo = validate_photo_url(result.get("thumbnail")) if result else None
        if isinstance(card, dict):
            card["photo_url"] = photo
        else:
            card.photo_url = photo
    return hotels


def enrich_restaurant_urls(restaurants: list, destination: str) -> list:
    """Fetch SerpAPI data for restaurants missing valid photo_url or place_id google_maps_url."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in restaurants:
        raw_photo = card.get("photo_url") if isinstance(card, dict) else card.photo_url
        has_photo = bool(validate_photo_url(raw_photo))
        if not has_photo and raw_photo:
            if isinstance(card, dict):
                card["photo_url"] = None
            else:
                card.photo_url = None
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


