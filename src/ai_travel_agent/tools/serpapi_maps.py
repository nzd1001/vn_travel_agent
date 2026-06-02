"""SerpAPI Google Maps — utility function + CrewAI tool for restaurant research."""

import json
import os
import logging
import requests
from typing import Optional, Type
from pydantic import BaseModel, Field, field_validator
from crewai.tools import BaseTool

logger = logging.getLogger(__name__)

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
SERPAPI_BASE = "https://serpapi.com/search"


def _best_thumbnail(item: dict) -> str:
    """Return best accessible thumbnail URL.

    lh3/gps-cs-s = publicly served CDN (preferred).
    serpapi_thumbnail = SerpAPI-proxied, always accessible (fallback).
    lh5/p/AF1Qip = Google Places photo ref, requires auth — rejected.
    """
    thumb = item.get("thumbnail", "")
    if thumb and "lh3.googleusercontent.com/gps-cs-s/" in thumb:
        return thumb
    # Fallback: SerpAPI-proxied URL, accessible without auth
    return item.get("serpapi_thumbnail", "") or ""


# ── Low-level helper (used by orchestrator for HITL card enrichment) ──────────

def serpapi_maps_search(name: str, destination: str) -> dict | None:
    """Return first local_result from SerpAPI Google Maps search, or None.

    Used as fallback enrichment when a HitlCard has no TripAdvisor URL.
    """
    if not SERPAPI_KEY:
        return None
    params = {
        "engine": "google_maps",
        "q": f"{name} {destination}",
        "type": "search",
        "api_key": SERPAPI_KEY,
        "hl": "vi",
        "gl": "vn",
    }
    try:
        for _attempt in range(2):
            try:
                r = requests.get(SERPAPI_BASE, params=params, timeout=30)
                break
            except requests.exceptions.Timeout:
                if _attempt == 1:
                    raise
                logger.warning("SerpAPI enrichment timeout on attempt 1, retrying…")
        r.raise_for_status()
        results = r.json().get("local_results", [])
        if not results:
            return None
        item = results[0]
        item["thumbnail"] = _best_thumbnail(item)
        return item
    except Exception as exc:
        logger.warning("SerpAPI maps search failed for %r: %s", name, exc)
        return None


# ── CrewAI tool (used by restaurant_researcher agent) ─────────────────────────

class SerpApiMapsInput(BaseModel):
    query: str = Field(description="Search query string, e.g. 'bún bò Huế'")
    destination: str = Field(description="City name string, e.g. 'Huế'")
    ll: Optional[str] = Field(
        default=None,
        description="GPS anchor string '@lat,lng,13z' to bias results near a location",
    )
    limit: int = Field(default=10, description="Max results 1-20")

    @field_validator("query", "destination", mode="before")
    @classmethod
    def coerce_to_str(cls, v):
        """Guard against LLM passing the field schema dict instead of a plain string."""
        if isinstance(v, dict):
            # Extract the most useful string: prefer known text keys over raw repr
            for key in ("value", "default", "description"):
                if isinstance(v.get(key), str) and v[key]:
                    return v[key]
            return str(next(iter(v.values()), ""))
        return v


class SerpApiMapsSearchTool(BaseTool):
    name: str = "Google Maps Search"
    description: str = (
        "Search Google Maps for places (restaurants, attractions, activities) in a city. "
        "Returns name, rating, address, gps_coordinates, thumbnail, place_id, google_maps_url. "
        "Example call: query='bún bò Huế', destination='Huế'. "
        "Pass plain strings only — do NOT pass schema objects or dicts."
    )
    args_schema: Type[BaseModel] = SerpApiMapsInput

    def _run(self, query: str, destination: str, ll: Optional[str] = None, limit: int = 10) -> str:
        if not SERPAPI_KEY:
            return json.dumps({"error": "SERPAPI_KEY not set", "results": []})

        params = {
            "engine": "google_maps",
            "q": f"{query} {destination}",
            "type": "search",
            "api_key": SERPAPI_KEY,
            "hl": "vi",
            "gl": "vn",
        }
        if ll:
            # SerpAPI requires @lat,lng,zoom — normalize if LLM omits @ or zoom
            if not ll.startswith("@"):
                ll = f"@{ll}"
            if not ll.rstrip().endswith("z"):
                ll = f"{ll},14z"
            params["ll"] = ll

        try:
            for _attempt in range(2):
                try:
                    r = requests.get(SERPAPI_BASE, params=params, timeout=30)
                    break
                except requests.exceptions.Timeout:
                    if _attempt == 1:
                        raise
                    logger.warning("SerpAPI timeout on attempt 1, retrying…")
            r.raise_for_status()
            raw = r.json().get("local_results", [])[:limit]

            results = []
            for item in raw:
                place_id = item.get("place_id", "")
                results.append({
                    "name": item.get("title", ""),
                    "rating": item.get("rating"),
                    "reviews": item.get("reviews"),
                    "price": item.get("price"),
                    "type": item.get("type", ""),
                    "address": item.get("address", ""),
                    "phone": item.get("phone", ""),
                    "hours": item.get("open_state", ""),
                    "operating_hours": item.get("operating_hours", {}),
                    "gps_coordinates": item.get("gps_coordinates", {}),
                    "thumbnail": _best_thumbnail(item),
                    "place_id": place_id,
                    "google_maps_url": (
                        f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                        if place_id else ""
                    ),
                    "website": item.get("website", ""),
                })

            return json.dumps({"results": results, "count": len(results)}, ensure_ascii=False)

        except Exception as exc:
            logger.warning("SerpApiMapsSearchTool failed for %r: %s", query, exc)
            return json.dumps({"error": str(exc), "results": []})
