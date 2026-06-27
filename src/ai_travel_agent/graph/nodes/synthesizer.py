# src/ai_travel_agent/graph/nodes/synthesizer.py
import logging
import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.types import interrupt

from ai_travel_agent.api.orchestrator_models import DiscoveryResult
from ai_travel_agent.graph.enrichment import (
    enrich_hotel_urls,
    enrich_missing_urls,
    enrich_restaurant_urls,
    write_discovery_to_dkb,
)
from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)

_SYNTHESIS_TEMPLATE = """\
Merge the research outputs below into a single DiscoveryResult JSON object.

Destination: {destination}

HOTEL RESEARCH:
{hotel_result}

THINGS-TO-DO RESEARCH:
{activity_result}

TRANSPORT RESEARCH:
{transport_result}

Rules:
- transport_mode = transport_mode field from transport research (e.g. "flight", "car", "bus"). If absent → "".
- transport_summary = for ground modes: human-readable summary like "Car via QL1A — 30 km, 45 min".
  For flight mode or if absent → "".
- flights = array from transport research "flights" key. If transport_mode != "flight" or absent → [].
- flight_recommendation = recommendation string from transport research. If absent → "".
- activities: copy EVERY item from THINGS-TO-DO RESEARCH, EXCEPT drop any that are
  restaurants/cafes/bars/fine-dining venues (places to sit down and eat a meal — those are
  handled separately). Never filter by is_must_have.
- attractions = [] (merged into activities).
- DEDUPE: collapse items that are the SAME real-world place under different names (e.g. local
  vs English name, with/without diacritics, with/without brand suffix, near-identical
  lat/lng or address) into ONE entry — keep the most complete name and merge non-empty fields
  (prefer whichever copy has photo_url/google_maps_url/coordinates). Dedupe hotels among
  hotels and activities among activities.
- restaurants = [] (restaurant research happens after HITL).
- Preserve url, photo_url, google_maps_url, lat, lng, address, is_must_have fields exactly as found.
"""


async def synthesizer_node(state: TravelState) -> dict:
    """Merge parallel researcher outputs into a structured DiscoveryResult."""
    llm = ChatOpenAI(model=get_agent_model("research_synthesizer")).with_structured_output(DiscoveryResult)
    tp = state["task_packet"]
    prompt = _SYNTHESIS_TEMPLATE.format(
        destination=tp["destination"],
        hotel_result=state.get("hotel_result", ""),
        activity_result=state.get("activity_result", ""),
        transport_result=state.get("transport_result", "No transport research requested."),
    )
    for attempt in range(3):
        try:
            result: DiscoveryResult = await llm.ainvoke([
                SystemMessage(content=get_agent_prompt("research_synthesizer")),
                HumanMessage(content=prompt),
            ])
            log.info(
                "synthesizer done: %d hotels, %d things to do",
                len(result.hotels), len(result.activities),
            )
            return {"discovery_result": result.model_dump()}
        except Exception as exc:
            log.warning("synthesizer attempt %d failed: %s", attempt + 1, exc)
    log.error("synthesizer failed 3 times — returning empty DiscoveryResult")
    return {"discovery_result": DiscoveryResult(destination=tp["destination"]).model_dump()}


async def hitl_checkpoint_node(state: TravelState) -> dict:
    """Enrich discovery result then pause for HITL user input via interrupt().

    The interrupt() call pauses the graph here. The enriched discovery_result is
    surfaced to the frontend. When the frontend submits preferences via
    POST /api/langgraph/{trip_id}/preferences, the graph resumes and interrupt()
    returns the submitted PreferencePacket dict.
    """
    destination = state["task_packet"]["destination"]
    disc_dict = state["discovery_result"]

    # Enrich: fill missing photo_url + google_maps_url via SerpAPI (non-critical)
    try:
        disc = DiscoveryResult(**disc_dict)
        disc.hotels = enrich_hotel_urls(list(disc.hotels), destination)
        disc.activities = enrich_missing_urls(list(disc.activities), destination)
        disc.attractions = enrich_missing_urls(list(disc.attractions), destination)
        disc.restaurants = enrich_restaurant_urls(list(disc.restaurants), destination)
        enriched = disc.model_dump()
    except Exception as exc:
        log.warning("hitl enrichment failed: %s — using unenriched discovery", exc)
        enriched = disc_dict

    # Normalize IDs across categories so they're unique in the shared selections dict.
    # LLM may generate hotel id="1" AND activity id="1" — these collide in the
    # frontend's single selections{} keyed by card.id.
    for i, h in enumerate(enriched.get("hotels", []), 1):
        h["id"] = f"h{i}"
    for i, a in enumerate(enriched.get("activities", []), 1):
        a["id"] = f"a{i}"

    # Write to DKB cache (non-critical) — skip during benchmark runs so synthetic
    # discovery results don't pollute the shared cache real users read from, and
    # skip on modification rounds (round 1 already wrote this destination).
    if not os.environ.get("BENCHMARK_MODE") and not state.get("hitl_round"):
        try:
            write_discovery_to_dkb(destination, DiscoveryResult(**enriched))
        except Exception:
            pass

    log.info("hitl_checkpoint: presenting cards (round=%d)", state.get("hitl_round", 0))

    # Graph pauses here. enriched dict is surfaced as the interrupt value.
    # Graph resumes when Command(resume=preference_packet) is submitted.
    preference_packet: dict = interrupt(enriched)

    return {
        "discovery_result": enriched,
        "preference_packet": preference_packet,
    }
