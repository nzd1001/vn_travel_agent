"""SerpAPI Google Maps — utility function + CrewAI tool for restaurant research."""

import json
import os
import logging
import time
import requests
from typing import Optional, Type
from pydantic import BaseModel, Field, field_validator
from crewai.tools import BaseTool

logger = logging.getLogger(__name__)

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
SERPAPI_BASE = "https://serpapi.com/search"


def _serpapi_get(params: dict, timeout: int = 30) -> requests.Response:
    """GET from SerpAPI with retries on timeout and 429 rate-limit bursts.

    Discovery + HITL enrichment fire many requests in quick succession; SerpAPI
    throttles those with 429s, which silently strips photos from cards. A short
    backoff recovers most of them.
    """
    r: requests.Response | None = None
    for attempt in range(3):
        try:
            r = requests.get(SERPAPI_BASE, params=params, timeout=timeout)
        except requests.exceptions.Timeout:
            if attempt == 2:
                raise
            logger.warning("SerpAPI timeout on attempt %d, retrying…", attempt + 1)
            continue
        if r.status_code == 429 and attempt < 2:
            wait = 1.5 * (attempt + 1)
            logger.warning("SerpAPI 429 rate-limited, retrying in %.1fs…", wait)
            time.sleep(wait)
            continue
        return r
    return r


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

def serpapi_maps_search(name: str, destination: str, hl: str = "vi") -> dict | None:
    """Return first local_result from SerpAPI Google Maps search, or None.

    Used as fallback enrichment when a HitlCard has no TripAdvisor URL.
    `hl` sets the result language — pass "en" when the query is English so
    returned titles are comparable (used by eval_grounding).
    """
    if not SERPAPI_KEY:
        return None
    params = {
        "engine": "google_maps",
        "q": f"{name} {destination}",
        "type": "search",
        "api_key": SERPAPI_KEY,
        "hl": hl,
        "gl": "vn",
    }
    try:
        r = _serpapi_get(params)
        r.raise_for_status()
        data = r.json()
        results = data.get("local_results", [])
        if results:
            item = results[0]
        else:
            # Specific-place queries resolve to a single place_results object
            # instead of a local_results array
            item = data.get("place_results")
            if not item:
                return None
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
        """Search Google Maps via SerpAPI; return matching places as JSON text."""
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
            r = _serpapi_get(params)
            r.raise_for_status()
            data = r.json()
            raw = data.get("local_results", [])
            if not raw and data.get("place_results"):
                # Specific-place queries (common with Vietnamese phrasing) resolve
                # to a single place_results object instead of a local_results array.
                raw = [data["place_results"]]
            raw = raw[:limit]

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


# ── Directions tool ───────────────────────────────────────────────────────────

class SerpApiDirectionsInput(BaseModel):
    start_addr: str = Field(description="Origin address or place name, e.g. 'Sân bay Đà Nẵng'")
    end_addr: str = Field(description="Destination address or place name, e.g. 'Hội An Ancient Town'")
    travel_mode: str = Field(
        default="driving",
        description="One of: driving, transit, walking, cycling",
    )

    @field_validator("start_addr", "end_addr", "travel_mode", mode="before")
    @classmethod
    def coerce_to_str(cls, v):
        if isinstance(v, dict):
            for key in ("value", "default", "description"):
                if isinstance(v.get(key), str) and v[key]:
                    return v[key]
            return str(next(iter(v.values()), ""))
        return v


class SerpApiDirectionsTool(BaseTool):
    name: str = "Google Maps Directions"
    description: str = (
        "Get directions and travel time between two locations via Google Maps. "
        "Returns fastest route summary (via, distance, duration, tolls) and "
        "travel time estimates for driving/transit/walking/cycling. "
        "Pass plain address strings only — do NOT pass schema objects or dicts."
    )
    args_schema: Type[BaseModel] = SerpApiDirectionsInput

    def _run(self, start_addr: str, end_addr: str, travel_mode: str = "driving") -> str:
        """Get directions between two addresses via SerpAPI; return route info as JSON text."""
        if not SERPAPI_KEY:
            return json.dumps({"error": "SERPAPI_KEY not set"})

        params = {
            "engine": "google_maps_directions",
            "start_addr": start_addr,
            "end_addr": end_addr,
            "hl": "vi",
            "gl": "vn",
            "api_key": SERPAPI_KEY,
        }

        try:
            r = _serpapi_get(params)
            r.raise_for_status()
            data = r.json()

            places = data.get("places_info", [])
            start_info = places[0] if len(places) > 0 else {}
            end_info = places[1] if len(places) > 1 else {}

            directions = data.get("directions", [])
            route = next(
                (d for d in directions if d.get("travel_mode", "").lower() == travel_mode.lower()),
                directions[0] if directions else {},
            )

            fastest_route = {
                "via": route.get("via", ""),
                "distance_m": route.get("distance"),
                "duration_s": route.get("duration"),
                "formatted_distance": route.get("formatted_distance", ""),
                "formatted_duration": route.get("formatted_duration", ""),
                "extensions": route.get("extensions", []),
            }

            all_mode_durations = [
                {
                    "travel_mode": d.get("travel_mode", ""),
                    "duration_s": d.get("duration"),
                    "formatted_duration": d.get("formatted_duration", ""),
                }
                for d in data.get("durations", [])
            ]

            return json.dumps(
                {
                    "start": {
                        "address": start_info.get("address", start_addr),
                        "gps_coordinates": start_info.get("gps_coordinates", {}),
                    },
                    "end": {
                        "address": end_info.get("address", end_addr),
                        "gps_coordinates": end_info.get("gps_coordinates", {}),
                    },
                    "fastest_route": fastest_route,
                    "all_mode_durations": all_mode_durations,
                },
                ensure_ascii=False,
            )

        except Exception as exc:
            logger.warning("SerpApiDirectionsTool failed %r→%r: %s", start_addr, end_addr, exc)
            return json.dumps({"error": str(exc)})
