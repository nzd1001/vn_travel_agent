# src/ai_travel_agent/graph/graphs.py
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from ai_travel_agent.graph.nodes.planners import (
    finalize_node,
    geocode_hotel_node,
    llm_route_optimizer_node,
    planner_node,
    restaurant_candidates_node,
    route_optimizer_node,
    travel_times_node,
)
from ai_travel_agent.graph.nodes.researchers import (
    activity_researcher_node,
    hotel_researcher_node,
    transport_researcher_node,
)
from ai_travel_agent.graph.nodes.context_extractor import context_extractor_node
from ai_travel_agent.graph.nodes.hitl_modification import hitl_modification_router_node
from ai_travel_agent.graph.nodes.synthesizer import (
    hitl_checkpoint_node,
    synthesizer_node,
)
from ai_travel_agent.graph.state import ModificationState, TravelState


def _route_researchers(state: TravelState) -> list[Send]:
    """Fan-out to parallel researcher nodes. Includes transport only when origin_city set."""
    sends = [
        Send("hotel_researcher", state),
        Send("activity_researcher", state),
    ]
    if state["task_packet"].get("origin_city"):
        sends.append(Send("transport_researcher", state))
    return sends


MAX_HITL_ROUNDS = 3


def _route_after_hitl(state: TravelState) -> str:
    """After HITL resume: re-research loop on a valid modify request, else planning."""
    pp = state.get("preference_packet") or {}
    if (
        pp.get("action") == "modify"
        and (pp.get("modification_request") or "").strip()
        and state.get("hitl_round", 0) < MAX_HITL_ROUNDS
    ):
        return "hitl_modification_router"
    return "geocode_hotel"


def _route_modification_researchers(state: TravelState) -> str | list[Send]:
    """Fan-out to only the researchers the router targeted; no targets → re-present cards."""
    targets = state.get("modification_targets") or []
    sends = [
        Send(f"{t}_researcher", state)
        for t in targets
        if t in ("hotel", "activity")
    ]
    return sends or "hitl_checkpoint"


def build_travel_graph(optimizer: str = "optw") -> StateGraph:
    """Build the main travel planning StateGraph (uncompiled).

    `optimizer`: "optw" (default — OR-Tools OP-TW solver) or "llm" (ablation —
    an LLM performs select+order+schedule). Only the `route_optimizer` node
    differs; the rest of the pipeline is identical.

    Call .compile(checkpointer=cp) on the result before using.
    """
    g = StateGraph(TravelState)
    optimizer_node = llm_route_optimizer_node if optimizer == "llm" else route_optimizer_node

    g.add_node("context_extractor",     context_extractor_node)
    g.add_node("hotel_researcher",      hotel_researcher_node)
    g.add_node("activity_researcher",   activity_researcher_node)
    g.add_node("transport_researcher",   transport_researcher_node)
    g.add_node("synthesizer",           synthesizer_node)
    g.add_node("hitl_checkpoint",       hitl_checkpoint_node)
    g.add_node("hitl_modification_router", hitl_modification_router_node)
    g.add_node("geocode_hotel",         geocode_hotel_node)
    g.add_node("restaurant_candidates", restaurant_candidates_node)
    g.add_node("route_optimizer",       optimizer_node)
    g.add_node("travel_times",          travel_times_node)
    g.add_node("planner",               planner_node)
    g.add_node("finalize",              finalize_node)

    g.add_edge(START, "context_extractor")
    g.add_conditional_edges("context_extractor", _route_researchers)

    g.add_edge("hotel_researcher",       "synthesizer")
    g.add_edge("activity_researcher",    "synthesizer")
    g.add_edge("transport_researcher",   "synthesizer")

    g.add_edge("synthesizer",     "hitl_checkpoint")
    g.add_conditional_edges(
        "hitl_checkpoint", _route_after_hitl,
        ["geocode_hotel", "hitl_modification_router"],
    )
    g.add_conditional_edges(
        "hitl_modification_router", _route_modification_researchers,
        ["hotel_researcher", "activity_researcher", "hitl_checkpoint"],
    )
    g.add_edge("geocode_hotel",         "restaurant_candidates")
    g.add_edge("restaurant_candidates", "route_optimizer")
    g.add_edge("route_optimizer",       "travel_times")
    g.add_edge("travel_times",          "planner")
    g.add_edge("planner",         "finalize")
    g.add_edge("finalize",        END)

    return g


# ── Modification mini-graph ───────────────────────────────────────────────────

def _route_modification(state: ModificationState) -> str | list[Send]:
    """Route to optional researcher node based on modification type."""
    what = (state.get("modification") or {}).get("what", "general").lower()
    if what == "hotel":
        return [Send("mod_hotel_researcher", state)]
    elif what == "restaurant":
        return [Send("mod_restaurant_researcher", state)]
    elif what == "activity":
        return [Send("mod_activity_researcher", state)]
    else:
        return "modification_planner"


async def _mod_hotel_researcher_node(state: ModificationState) -> dict:
    """Research hotel alternatives for a modification request (Booking tools)."""
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
    from ai_travel_agent.tools.booking_tool import (
        BookingHotelDetailsTool,
        BookingSearchHotelsTool,
        BookingSearchLocationsTool,
    )
    mod = state["modification"]
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model=get_agent_model("hotel_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("hotel_researcher")),
        HumanMessage(content=(
            f"Find hotel alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Booking tools: Search Locations → Search Hotels → Hotel Details for top 2."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _mod_restaurant_researcher_node(state: ModificationState) -> dict:
    """Research restaurant alternatives for a modification request (SerpAPI Maps)."""
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
    mod = state["modification"]
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("restaurant_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("restaurant_researcher")),
        HumanMessage(content=(
            f"Find restaurant alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Google Maps Search to find 2-3 options with google_maps_url and photo_url."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _mod_activity_researcher_node(state: ModificationState) -> dict:
    """Research activity alternatives for a modification request (SerpAPI Maps)."""
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
    mod = state["modification"]
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model=get_agent_model("attractions_researcher"))
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=(
            f"Find activity/attraction alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Google Maps Search to find 2-3 options with coordinates and google_maps_url."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _modification_planner_node(state: ModificationState) -> dict:
    """Apply modification to existing itinerary via structured LLM output."""
    import json
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON
    from ai_travel_agent.graph.prompts import get_agent_model, get_agent_prompt

    mod = state["modification"]
    current = mod.get("current_itinerary_json", {})
    day = mod.get("day", "")
    day_scope = f"Day {day} only" if day else "all days"
    research = state.get("research_result", "")

    llm = ChatOpenAI(model=get_agent_model("modification_planner")).with_structured_output(ItineraryJSON)
    task = (
        f"Apply this modification to the itinerary ({day_scope}): {mod.get('details', '')}\n"
        f"Trip context: {mod.get('trip_context', '')}\n"
        + (f"\nResearch results for alternatives:\n{research}\n" if research else "")
        + f"\nCurrent itinerary JSON:\n{json.dumps(current, ensure_ascii=False, indent=2)}\n\n"
        "Rules: Preserve ALL days and activities NOT affected. "
        "Update total_cost and cost_summary if costs change. "
        "Output ONLY the complete updated itinerary JSON."
    )
    messages = [
        SystemMessage(content=get_agent_prompt("itinerary_planner")),
        HumanMessage(content=task),
    ]
    for attempt in range(3):
        try:
            result: ItineraryJSON = await llm.ainvoke(messages)
            return {"updated_itinerary_json": result.model_dump()}
        except Exception as exc:
            if attempt < 2:
                messages.append(HumanMessage(content=f"Validation failed: {exc}. Fix and retry."))
    raise RuntimeError("modification_planner failed 3 times")


def build_modification_graph() -> StateGraph:
    """Build the modification mini-graph (uncompiled).

    Handles hotel/restaurant/activity/schedule changes to an existing itinerary.
    """
    g = StateGraph(ModificationState)

    g.add_node("mod_hotel_researcher",      _mod_hotel_researcher_node)
    g.add_node("mod_restaurant_researcher", _mod_restaurant_researcher_node)
    g.add_node("mod_activity_researcher",   _mod_activity_researcher_node)
    g.add_node("modification_planner",      _modification_planner_node)

    g.add_conditional_edges(START, _route_modification)
    g.add_edge("mod_hotel_researcher",      "modification_planner")
    g.add_edge("mod_restaurant_researcher", "modification_planner")
    g.add_edge("mod_activity_researcher",   "modification_planner")
    g.add_edge("modification_planner",      END)

    return g
