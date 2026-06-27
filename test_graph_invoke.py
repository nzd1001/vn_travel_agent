# -*- coding: utf-8 -*-
"""
Real end-to-end test of the LangGraph travel planning pipeline.

Runs discovery, pauses at HITL, auto-accepts all results, then runs planning.
Requires .env with real API keys.

Usage:
    python test_graph_invoke.py
    python test_graph_invoke.py --destination "Đà Nẵng" --days 3
"""

import asyncio
import io
import json
import sys
import os
import argparse
from pathlib import Path

# Force UTF-8 on Windows (crewai patches stdout with cp1252)
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv()

# ── Parse args ────────────────────────────────────────────────────────────────

parser = argparse.ArgumentParser(description="End-to-end LangGraph travel graph test")
parser.add_argument("--destination", default="Nha Trang", help="Trip destination")
parser.add_argument("--days", type=int, default=2, help="Number of days")
parser.add_argument("--start-date", default="2026-09-01", dest="start_date")
parser.add_argument("--budget", default="medium - 2 trieu VND/ngay")
parser.add_argument("--language", default="vi")
parser.add_argument("--origin", default=None, help="Origin city if flight needed")
parser.add_argument("--modify", default=None,
                    help="HITL change request to test the modification round, e.g. 'cheaper hotels under 800k VND'")
args = parser.parse_args()

TRIP_ID = f"real-test-{args.destination.replace(' ', '-').lower()}-{args.days}d"


# ── Helpers ───────────────────────────────────────────────────────────────────

def hr(title: str) -> None:
    print(f"\n{'='*60}\n  {title}\n{'='*60}\n")

def section(title: str) -> None:
    print(f"\n--- {title} ---")


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    hr("LangGraph Travel Agent - Real Flow Test")
    print(f"  Destination : {args.destination}")
    print(f"  Days        : {args.days}")
    print(f"  Start date  : {args.start_date}")
    print(f"  Budget      : {args.budget}")
    print(f"  Language    : {args.language}")
    print(f"  Origin city : {args.origin or '(none - no flight)'}")
    print(f"  Trip ID     : {TRIP_ID}")

    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from ai_travel_agent.graph.graphs import build_travel_graph

    cp = MemorySaver()
    graph = build_travel_graph().compile(checkpointer=cp)
    config = {"configurable": {"thread_id": TRIP_ID}}

    initial_state = {
        "task_packet": {
            "destination": args.destination,
            "days": args.days,
            "start_date": args.start_date,
            "budget": args.budget,
            "people": 2,
            "travel_with": "couple",
            "interests": "history, beach, local culture",
            "accommodation": "boutique hotel near beach",
            "special_requests": "must visit Vinpearl Land, I am vegetarian",
            "language": args.language,
            "origin_city": args.origin,
            "transport": "flight" if args.origin else None,
        },
        "user_id": None,
        "trip_id": TRIP_ID,
        "hotel_context":      {},
        "activity_context":   {},
        "restaurant_context": {},
        "transport_context":  {},
        "planner_context":    {},
        "hotel_result":       "",
        "activity_result":    "",
        "transport_result":   "",
    }

    # ── PHASE 1: Discovery ────────────────────────────────────────────────────

    hr("PHASE 1: Discovery")
    print("  Running: hotel + things-to-do researchers in parallel")
    print("  Then: synthesizer -> HITL interrupt\n")

    async for event in graph.astream_events(initial_state, config=config, version="v2"):
        evt  = event.get("event", "")
        name = event.get("name", "")
        if evt == "on_chain_start" and name in {
            "context_extractor",
            "hotel_researcher", "activity_researcher",
            "transport_researcher", "synthesizer", "hitl_checkpoint",
        }:
            print(f"  [start] {name}")
        elif evt == "on_tool_start":
            tool_input = event.get("data", {}).get("input", "")
            short = str(tool_input)[:80].replace("\n", " ")
            print(f"           tool -> {name}  {short}")
        elif evt == "on_chain_end" and name in {
            "context_extractor",
            "hotel_researcher", "activity_researcher",
            "transport_researcher", "synthesizer",
        }:
            print(f"  [done]  {name}")

    # ── Check interrupt ───────────────────────────────────────────────────────

    state = await graph.aget_state(config)

    if not state.next:
        print("\nERROR: Graph did not pause at HITL checkpoint.")
        print(f"State keys: {list(state.values.keys())}")
        return

    print(f"\n  Graph paused at: {state.next}")

    interrupt_val = state.tasks[0].interrupts[0].value if state.tasks else {}
    discovery = interrupt_val if isinstance(interrupt_val, dict) else {}

    section("Discovery Results")
    hotels      = discovery.get("hotels", [])
    activities  = discovery.get("activities", [])
    attractions = discovery.get("attractions", [])
    restaurants = discovery.get("restaurants", [])
    flights     = discovery.get("flights", [])

    print(f"  Hotels:      {len(hotels)}")
    print(f"  Activities:  {len(activities)}")
    print(f"  Attractions: {len(attractions)}")
    print(f"  Restaurants: {len(restaurants)}")
    print(f"  Flights:     {len(flights)}")

    if hotels:
        print("\n  HOTELS:")
        for h in hotels:
            print(f"    [{h.get('id')}] {h.get('name')}")
            print(f"           price={h.get('price')}  rating={h.get('rating')}  area={h.get('area')}")

    if activities:
        print("\n  ACTIVITIES:")
        for a in activities:
            print(f"    [{a.get('id')}] {a.get('name')}  ({a.get('time_restriction')})  rating={a.get('rating')}")

    if attractions:
        print("\n  ATTRACTIONS:")
        for t in attractions:
            print(f"    [{t.get('id')}] {t.get('name')}  ({t.get('time_restriction')})  rating={t.get('rating')}")

    if flights:
        print("\n  FLIGHTS:")
        for f in flights:
            print(f"    [{f.get('id')}] {f.get('airline')} {f.get('flight_number')}  "
                  f"{f.get('origin_city')} -> {f.get('destination_city')}  {f.get('price')}")

    # ── Optional: HITL modification round ─────────────────────────────────────

    if args.modify:
        hr("PHASE 1.5: HITL Modification Round")
        print(f"  Change request: {args.modify}\n")

        old_names = {
            "hotels":      [h.get("name") for h in hotels],
            "activities":  [a.get("name") for a in activities],
            "attractions": [t.get("name") for t in attractions],
        }

        modify_packet = {
            "hotels": [], "activities": [], "attractions": [],
            "general_notes": "",
            "action": "modify",
            "modification_request": args.modify,
        }

        async for event in graph.astream_events(
            Command(resume=modify_packet), config=config, version="v2"
        ):
            evt  = event.get("event", "")
            name = event.get("name", "")
            if evt == "on_chain_start" and name in {
                "hitl_modification_router",
                "hotel_researcher", "activity_researcher",
                "synthesizer", "hitl_checkpoint",
            }:
                print(f"  [start] {name}")
            elif evt == "on_tool_start":
                tool_input = event.get("data", {}).get("input", "")
                short = str(tool_input)[:80].replace("\n", " ")
                print(f"           tool -> {name}  {short}")

        state = await graph.aget_state(config)
        if not state.next or not (state.tasks and state.tasks[0].interrupts):
            print("\nERROR: Graph did not re-pause at HITL after modification round.")
            print(f"next={state.next}")
            return

        new_discovery = state.tasks[0].interrupts[0].value
        hotels      = new_discovery.get("hotels", [])
        activities  = new_discovery.get("activities", [])
        attractions = new_discovery.get("attractions", [])

        section("Modification diff")
        for cat, cards in (("hotels", hotels), ("activities", activities), ("attractions", attractions)):
            new_names = [c.get("name") for c in cards]
            changed = set(new_names) != set(old_names[cat])
            print(f"  {cat:12s} {'REPLACED' if changed else 'unchanged'} ({len(old_names[cat])} -> {len(new_names)})")
            if changed:
                for n in new_names:
                    print(f"      + {n}")

    # ── Auto-build preferences from discovery ─────────────────────────────────

    section("Auto-accepting preferences")
    print("  Strategy: first hotel = must_have, all activities/attractions = must_have")

    pref_hotels = []
    if hotels:
        first = hotels[0]
        pref_hotels.append({
            "id": first["id"], "name": first["name"],
            "preference": "must_have", "notes": "",
        })
        print(f"  Hotel selected: {first['name']}")

    pref_activities = [
        {"id": a["id"], "name": a["name"], "preference": "must_have", "notes": ""}
        for a in activities
    ]
    pref_attractions = [
        {"id": t["id"], "name": t["name"], "preference": "must_have", "notes": ""}
        for t in attractions
    ]
    if pref_activities:
        print(f"  Activities accepted: {[a['name'] for a in pref_activities]}")
    if pref_attractions:
        print(f"  Attractions accepted: {[t['name'] for t in pref_attractions]}")

    preference_packet = {
        "hotels":      pref_hotels,
        "activities":  pref_activities,
        "attractions": pref_attractions,
        "general_notes": "",
    }

    # ── PHASE 2: Planning ─────────────────────────────────────────────────────

    hr("PHASE 2: Planning")
    print("  Running: geocode -> route_optimizer -> restaurant -> planner -> finalize\n")

    async for event in graph.astream_events(
        Command(resume=preference_packet), config=config, version="v2"
    ):
        evt  = event.get("event", "")
        name = event.get("name", "")
        if evt == "on_chain_start" and name in {
            "geocode_hotel", "route_optimizer", "restaurant", "planner", "finalize",
        }:
            print(f"  [start] {name}")
        elif evt == "on_tool_start":
            tool_input = event.get("data", {}).get("input", "")
            short = str(tool_input)[:80].replace("\n", " ")
            print(f"           tool -> {name}  {short}")
        elif evt == "on_chain_end" and name in {
            "geocode_hotel", "route_optimizer", "restaurant", "planner", "finalize",
        }:
            print(f"  [done]  {name}")

    # ── Result ────────────────────────────────────────────────────────────────

    final = await graph.aget_state(config)

    if final.next:
        print(f"\nERROR: Graph still has nodes remaining: {final.next}")
        print("Planning phase may have failed. Check logs.")
        return

    itinerary_json = final.values.get("itinerary_json", {})
    itinerary_md   = final.values.get("itinerary_md", "")

    if not itinerary_json:
        print("\nERROR: No itinerary_json in final state.")
        print(f"State keys: {list(final.values.keys())}")
        return

    hr("RESULT")
    print(f"  Destination : {itinerary_json.get('destination')}")
    print(f"  Start date  : {itinerary_json.get('start_date')}")
    print(f"  Days        : {len(itinerary_json.get('days', []))}")
    accom = itinerary_json.get("accommodation", {})
    print(f"  Hotel       : {accom.get('name')}  {accom.get('price')}")
    cs = itinerary_json.get("cost_summary", {})
    print(f"  Total cost  : {cs.get('grand_total')}")

    print()
    for day in itinerary_json.get("days", []):
        n = sum(len(s.get("activities", [])) for s in day.get("sections", []))
        print(f"  Day {day['number']} ({day.get('date')}) : {day.get('theme')}  [{n} activities]")

    # Save outputs
    out_dir = Path("exports")
    out_dir.mkdir(exist_ok=True)

    json_path = out_dir / "test_graph_output.json"
    json_path.write_text(json.dumps(itinerary_json, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  JSON saved -> {json_path}")

    if itinerary_md:
        md_path = out_dir / "test_graph_output.md"
        md_path.write_text(itinerary_md, encoding="utf-8")
        print(f"  MD saved   -> {md_path}")

    hr("DONE")


if __name__ == "__main__":
    asyncio.run(main())
