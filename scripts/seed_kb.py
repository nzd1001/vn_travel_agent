"""Offline seed script for the `attractions` and `cuisines` knowledge base tables.

Populates pre-curated attraction and cuisine knowledge for popular Vietnam destinations,
combining SerpAPI Maps POI data (verbatim coordinates/photos/URLs) with Wikipedia narrative
context, synthesized via LLM into tagged entries.

Usage:
    python scripts/seed_kb.py
    python scripts/seed_kb.py --destinations "Hanoi,Hue"
    python scripts/seed_kb.py --tables attractions
    python scripts/seed_kb.py --destinations "Hoi An" --force
"""

import argparse
import asyncio
import json
import logging
import uuid
from typing import Literal, Optional

import requests
from crewai_tools import SerperDevTool
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field
from sqlalchemy import text

load_dotenv()

from ai_travel_agent.db.database import SessionLocal  # noqa: E402
from ai_travel_agent.db.dkb_constants import ATTRACTION_TAGS, CANONICAL_DESTINATIONS, CUISINE_TAGS  # noqa: E402
from ai_travel_agent.db.dkb_store import _ascii  # noqa: E402
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("seed_kb")

DEFAULT_DESTINATIONS = CANONICAL_DESTINATIONS


# ── Wikipedia ──────────────────────────────────────────────────────────────────

def fetch_wikipedia_extract(title: str, lang: str = "vi") -> str:
    """Fetch the intro extract of a Wikipedia page. Falls back to English if vi page is missing."""
    langs = (lang, "en") if lang != "en" else ("en",)
    for try_lang in langs:
        try:
            r = requests.get(
                f"https://{try_lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query", "prop": "extracts", "exintro": 1,
                    "explaintext": 1, "format": "json", "titles": title, "redirects": 1,
                },
                timeout=20,
                headers={"User-Agent": "vn-travel-agent-seed-script/1.0"},
            )
            r.raise_for_status()
            pages = r.json().get("query", {}).get("pages", {})
            for page in pages.values():
                extract = (page.get("extract") or "").strip()
                if extract:
                    return extract[:4000]
        except Exception as exc:
            log.warning("wikipedia fetch failed for %r (%s): %s", title, try_lang, exc)
    return ""


# ── SerpAPI POI search ───────────────────────────────────────────────────────────

def search_pois(destination: str, query: str, limit: int = 10) -> list[dict]:
    raw = SerpApiMapsSearchTool()._run(query=query, destination=destination, limit=limit)
    try:
        return json.loads(raw).get("results", [])
    except Exception as exc:
        log.warning("POI search failed for %r/%r: %s", destination, query, exc)
        return []


# ── Serper web search (Google) ──────────────────────────────────────────────────

def search_web(query: str, n_results: int = 10) -> str:
    """Run a Google search via Serper, return concatenated title+snippet text."""
    try:
        tool = SerperDevTool(n_results=n_results, country="vn", locale="vi")
        result = tool.run(search_query=query)
        organic = result.get("organic", []) if isinstance(result, dict) else []
        lines = [f"{r.get('title', '')}: {r.get('snippet', '')}" for r in organic]
        return "\n".join(lines)
    except Exception as exc:
        log.warning("Serper search failed for %r: %s", query, exc)
        return ""


# ── LLM synthesis schemas ──────────────────────────────────────────────────────

class SeedAttractionItem(BaseModel):
    name: str
    name_en: str
    description: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    photo_url: Optional[str] = None
    google_maps_url: Optional[str] = None
    rating: Optional[float] = None
    area: str = ""
    price: Optional[str] = None
    time_restriction: Literal["Day", "Night", "Anytime"] = "Day"
    duration_hours: Optional[float] = None
    tags: list[str] = Field(default_factory=list)


class SeedAttractionBatch(BaseModel):
    items: list[SeedAttractionItem]


class SeedCuisineItem(BaseModel):
    name: str
    description: str
    tags: list[str] = Field(default_factory=list)


class SeedCuisineBatch(BaseModel):
    items: list[SeedCuisineItem]


_ATTRACTION_SYNTH_SYSTEM = (
    "You are building a travel knowledge base entry for {destination}, Vietnam.\n\n"
    "You are given:\n"
    "1. A list of POIs from Google Maps search (JSON) — each has name, rating, address, "
    "gps_coordinates, thumbnail, google_maps_url, type.\n"
    "2. Wikipedia background text about the destination.\n\n"
    "Produce 12-15 attraction entries. For POIs from the input list:\n"
    "- name: the Vietnamese name (copy from POI input, or the commonly used Vietnamese name).\n"
    "- name_en: the English translation/commonly used English name for the same place.\n"
    "- Copy lat/lng from gps_coordinates.latitude/longitude VERBATIM.\n"
    "- Copy thumbnail -> photo_url and google_maps_url VERBATIM.\n"
    "- Copy rating VERBATIM. Use address for area.\n"
    "- Write a 2-3 sentence description (use Wikipedia context where relevant).\n"
    "- Assign 1-3 tags from this exact list (lowercase, use only these values): "
    f"{ATTRACTION_TAGS}\n"
    "- Set time_restriction (Day/Night/Anytime): if the POI's operating_hours/hours fields show "
    "it's only open during the day, use Day; if it's primarily a night-time experience "
    "(night market, night show, bar/nightlife), use Night; otherwise Anytime. Use the "
    "operating_hours data as evidence when present, don't just guess from the place type.\n"
    "- Set duration_hours based on what kind of place it is and how long a typical visit takes.\n\n"
    "NEVER invent or alter lat, lng, photo_url, google_maps_url, or rating — leave them null "
    "if not present in the input POI list. You may add additional well-known attractions "
    "mentioned only in the Wikipedia text (with lat/lng/photo_url/google_maps_url left null) "
    "to reach 12-15 total, but prioritize POIs that have coordinates. Always fill both name "
    "and name_en for every item, even if they end up being the same string."
)

_CUISINE_SYNTH_SYSTEM = (
    "You are building a travel knowledge base entry for {destination}, Vietnam cuisine.\n\n"
    "Below is a Wikipedia extract and a set of Google search results (title + snippet) for "
    "\"Đặc sản {destination}\" (specialties of {destination}). These are your primary sources — "
    "extract the actual signature dish names mentioned in them.\n\n"
    "List 8-10 must-try dishes or local food specialties specific to {destination}. "
    "For each: the dish name (Vietnamese), a 1-2 sentence description, and 1-3 tags from this "
    f"exact list (lowercase, use only these values): {CUISINE_TAGS}\n\n"
    "Prioritize dishes that are repeated across multiple search results — these are the true "
    "local specialties. Only fall back to well-known general Vietnamese dishes if the sources "
    "give nothing destination-specific."
)


async def synthesize_attractions(destination: str, pois: list[dict], wiki_text: str) -> list[SeedAttractionItem]:
    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(SeedAttractionBatch)
    user_content = (
        f"POIs (JSON):\n{json.dumps(pois, ensure_ascii=False)}\n\n"
        f"Wikipedia background:\n{wiki_text or '(none available)'}"
    )
    try:
        result: SeedAttractionBatch = await llm.ainvoke([
            SystemMessage(content=_ATTRACTION_SYNTH_SYSTEM.format(destination=destination)),
            HumanMessage(content=user_content),
        ])
    except Exception as exc:
        log.warning("attraction synthesis failed for %r: %s", destination, exc)
        return []
    return [item for item in result.items if _filter_tags(item, ATTRACTION_TAGS)]


async def synthesize_cuisine(destination: str, wiki_text: str, search_context: str) -> list[SeedCuisineItem]:
    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(SeedCuisineBatch)
    user_content = (
        f"Wikipedia background:\n{wiki_text or '(none available)'}\n\n"
        f"Google search results for 'Đặc sản {destination}':\n{search_context or '(none)'}"
    )
    try:
        result: SeedCuisineBatch = await llm.ainvoke([
            SystemMessage(content=_CUISINE_SYNTH_SYSTEM.format(destination=destination)),
            HumanMessage(content=user_content),
        ])
    except Exception as exc:
        log.warning("cuisine synthesis failed for %r: %s", destination, exc)
        return []
    return [item for item in result.items if _filter_tags(item, CUISINE_TAGS)]


def _filter_tags(item, valid_tags: list[str]) -> bool:
    """Drop tags not in the fixed vocabulary (in place). Always keep the item."""
    bad = [t for t in item.tags if t not in valid_tags]
    if bad:
        log.warning("dropping invalid tags %s for %r", bad, item.name)
        item.tags = [t for t in item.tags if t in valid_tags]
    return True


# ── DB upsert ──────────────────────────────────────────────────────────────────

def already_seeded(table: str, destination: str) -> bool:
    db = SessionLocal()
    try:
        row = db.execute(
            text(f"SELECT 1 FROM {table} WHERE destination = :dest LIMIT 1"),
            {"dest": _ascii(destination)},
        ).fetchone()
        return row is not None
    finally:
        db.close()


def upsert_attractions(destination: str, items: list[SeedAttractionItem]) -> None:
    db = SessionLocal()
    try:
        for item in items:
            db.execute(
                text("""
                    INSERT INTO attractions
                        (id, destination, name, name_en, description, lat, lng, photo_url, google_maps_url,
                         time_restriction, rating, price, area, duration_hours, tags, source, updated_at)
                    VALUES
                        (:id, :dest, :name, :name_en, :description, :lat, :lng, :photo_url, :google_maps_url,
                         :time_restriction, :rating, :price, :area, :duration_hours,
                         CAST(:tags AS text[]), :source, NOW())
                    ON CONFLICT (destination, name) DO UPDATE SET
                        name_en          = EXCLUDED.name_en,
                        description      = EXCLUDED.description,
                        lat              = EXCLUDED.lat,
                        lng              = EXCLUDED.lng,
                        photo_url        = EXCLUDED.photo_url,
                        google_maps_url  = EXCLUDED.google_maps_url,
                        time_restriction = EXCLUDED.time_restriction,
                        rating           = EXCLUDED.rating,
                        price            = EXCLUDED.price,
                        area             = EXCLUDED.area,
                        duration_hours   = EXCLUDED.duration_hours,
                        tags             = EXCLUDED.tags,
                        source           = EXCLUDED.source,
                        updated_at       = NOW()
                """),
                {
                    "id": str(uuid.uuid4()),
                    "dest": _ascii(destination),
                    "name": item.name,
                    "name_en": item.name_en,
                    "description": item.description,
                    "lat": item.lat,
                    "lng": item.lng,
                    "photo_url": item.photo_url,
                    "google_maps_url": item.google_maps_url,
                    "time_restriction": item.time_restriction,
                    "rating": item.rating,
                    "price": item.price,
                    "area": item.area,
                    "duration_hours": item.duration_hours,
                    "tags": item.tags,
                    "source": "seed_script",
                },
            )
        db.commit()
    finally:
        db.close()


def upsert_cuisines(destination: str, items: list[SeedCuisineItem]) -> None:
    db = SessionLocal()
    try:
        for item in items:
            db.execute(
                text("""
                    INSERT INTO cuisines (id, destination, name, description, tags, source, updated_at)
                    VALUES (:id, :dest, :name, :description, CAST(:tags AS text[]), :source, NOW())
                    ON CONFLICT (destination, name) DO UPDATE SET
                        description = EXCLUDED.description,
                        tags        = EXCLUDED.tags,
                        source      = EXCLUDED.source,
                        updated_at  = NOW()
                """),
                {
                    "id": str(uuid.uuid4()),
                    "dest": _ascii(destination),
                    "name": item.name,
                    "description": item.description,
                    "tags": item.tags,
                    "source": "seed_script",
                },
            )
        db.commit()
    finally:
        db.close()


# ── Per-destination pipeline ────────────────────────────────────────────────────

async def seed_attractions_for(destination: str, force: bool) -> None:
    if not force and already_seeded("attractions", destination):
        log.info("attractions: %s already seeded, skipping (use --force to refresh)", destination)
        return

    pois: list[dict] = []
    for query in (
        f"top attractions {destination}",
        f"things to do {destination}",
        f"best places to visit {destination}",
    ):
        pois.extend(search_pois(destination, query, limit=15))

    wiki_text = fetch_wikipedia_extract(destination)

    items = await synthesize_attractions(destination, pois, wiki_text)
    if not items:
        log.warning("attractions: no items synthesized for %s", destination)
        return

    upsert_attractions(destination, items)
    log.info("attractions: seeded %d items for %s", len(items), destination)


async def seed_cuisine_for(destination: str, force: bool) -> None:
    if not force and already_seeded("cuisines", destination):
        log.info("cuisines: %s already seeded, skipping (use --force to refresh)", destination)
        return

    wiki_text = fetch_wikipedia_extract(f"Ẩm thực {destination}", lang="vi")
    if not wiki_text:
        wiki_text = fetch_wikipedia_extract(destination, lang="vi")

    search_context = search_web(f"Đặc sản {destination}")

    items = await synthesize_cuisine(destination, wiki_text, search_context)
    if not items:
        log.warning("cuisines: no items synthesized for %s", destination)
        return

    upsert_cuisines(destination, items)
    log.info("cuisines: seeded %d items for %s", len(items), destination)


async def main_async(destinations: list[str], tables: list[str], force: bool) -> None:
    for destination in destinations:
        log.info("=== %s ===", destination)
        if "attractions" in tables:
            try:
                await seed_attractions_for(destination, force)
            except Exception:
                log.exception("attractions seeding failed for %s", destination)
        if "cuisines" in tables:
            try:
                await seed_cuisine_for(destination, force)
            except Exception:
                log.exception("cuisines seeding failed for %s", destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destinations", default="", help="Comma-separated list, added to defaults")
    parser.add_argument("--tables", default="attractions,cuisines", help="Comma-separated: attractions,cuisines")
    parser.add_argument("--force", action="store_true", help="Re-seed even if already present")
    args = parser.parse_args()

    destinations = list(DEFAULT_DESTINATIONS)
    if args.destinations:
        for d in args.destinations.split(","):
            d = d.strip()
            if d and d not in destinations:
                destinations.append(d)

    tables = [t.strip() for t in args.tables.split(",") if t.strip()]

    asyncio.run(main_async(destinations, tables, args.force))


if __name__ == "__main__":
    main()
