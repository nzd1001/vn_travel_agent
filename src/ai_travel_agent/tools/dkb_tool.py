"""Destination knowledge base retrieval tools — pre-curated attractions & cuisine per destination."""

import json
import logging
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from sqlalchemy import text

from ai_travel_agent.db.database import SessionLocal
from ai_travel_agent.db.dkb_constants import ATTRACTION_TAGS, CANONICAL_DESTINATIONS, CUISINE_TAGS, _ascii

logger = logging.getLogger(__name__)


class DKBSearchInput(BaseModel):
    destination: str = Field(
        description=(
            "Trip destination. If it matches one of these KB-covered cities, pass that "
            f"exact name: {CANONICAL_DESTINATIONS}. Otherwise pass the destination as-is "
            "(KB will return no entries — use live search instead)."
        )
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Filter tags (see tool description for valid values). Empty = no filter.",
    )


class DestinationAttractionsSearchTool(BaseTool):
    name: str = "Destination Attractions Knowledge Base"
    description: str = (
        "Search pre-curated attraction knowledge for a destination. "
        f"Valid tags: {ATTRACTION_TAGS}. "
        "Returns name (Vietnamese), name_en (English), description, lat, lng, photo_url, "
        "google_maps_url, rating, time_restriction, duration_hours, area, price, tags. "
        "Use this FIRST before live Google Maps search — supplement with live search if "
        "results are insufficient (fewer than needed) or empty."
    )
    args_schema: Type[BaseModel] = DKBSearchInput

    def _run(self, destination: str, tags: list[str] = []) -> str:
        """Query the curated attractions KB for a destination, optionally tag-filtered."""
        try:
            db = SessionLocal()
            try:
                rows = db.execute(
                    text("""
                        SELECT name, name_en, description, lat, lng, photo_url, google_maps_url,
                               time_restriction, rating, price, area, duration_hours, tags
                        FROM attractions
                        WHERE destination = :dest
                          AND (cardinality(CAST(:tags AS text[])) = 0 OR tags && CAST(:tags AS text[]))
                        ORDER BY rating DESC NULLS LAST
                        LIMIT 15
                    """),
                    {"dest": _ascii(destination), "tags": tags},
                ).fetchall()
            finally:
                db.close()
        except Exception as exc:
            logger.warning("DestinationAttractionsSearchTool failed for %r: %s", destination, exc)
            return json.dumps({"error": str(exc), "results": []})

        if not rows:
            return json.dumps({"results": [], "note": "no KB entries — use live search"})

        results = [
            {
                "name": r[0], "name_en": r[1], "description": r[2], "lat": r[3], "lng": r[4],
                "photo_url": r[5], "google_maps_url": r[6], "time_restriction": r[7],
                "rating": float(r[8]) if r[8] is not None else None, "price": r[9],
                "area": r[10], "duration_hours": float(r[11]) if r[11] is not None else None,
                "tags": r[12],
            }
            for r in rows
        ]
        return json.dumps({"results": results}, ensure_ascii=False)


class DestinationCuisineSearchTool(BaseTool):
    name: str = "Destination Cuisine Knowledge Base"
    description: str = (
        "Search pre-curated must-try dish/cuisine knowledge for a destination. "
        f"Valid tags: {CUISINE_TAGS}. "
        "Returns name (dish), description, tags. Use this to identify what local dishes/"
        "cuisines to look for, then use Google Maps Search to find specific restaurants serving them."
    )
    args_schema: Type[BaseModel] = DKBSearchInput

    def _run(self, destination: str, tags: list[str] = []) -> str:
        """Query the curated cuisine KB for a destination, optionally tag-filtered."""
        try:
            db = SessionLocal()
            try:
                rows = db.execute(
                    text("""
                        SELECT name, description, tags
                        FROM cuisines
                        WHERE destination = :dest
                          AND (cardinality(CAST(:tags AS text[])) = 0 OR tags && CAST(:tags AS text[]))
                        ORDER BY name
                        LIMIT 8
                    """),
                    {"dest": _ascii(destination), "tags": tags},
                ).fetchall()
            finally:
                db.close()
        except Exception as exc:
            logger.warning("DestinationCuisineSearchTool failed for %r: %s", destination, exc)
            return json.dumps({"error": str(exc), "results": []})

        if not rows:
            return json.dumps({"results": [], "note": "no KB entries — use live search"})

        results = [{"name": r[0], "description": r[1], "tags": r[2]} for r in rows]
        return json.dumps({"results": results}, ensure_ascii=False)
