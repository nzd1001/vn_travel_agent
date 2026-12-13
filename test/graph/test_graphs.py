# test/graph/test_graphs.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.mark.asyncio
async def test_build_travel_graph_compiles():
    """build_travel_graph() returns a compiled graph without errors."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_travel_graph

    cp = MemorySaver()
    graph = build_travel_graph().compile(checkpointer=cp)
    assert graph is not None


@pytest.mark.asyncio
async def test_graph_has_expected_nodes():
    """Graph contains all required node names."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_travel_graph

    cp = MemorySaver()
    graph = build_travel_graph().compile(checkpointer=cp)
    nodes = set(graph.nodes.keys())
    for expected in [
        "hotel_researcher", "activity_researcher",
        "transport_researcher", "synthesizer", "hitl_checkpoint",
        "hitl_modification_router",
        "geocode_hotel", "restaurant_candidates", "route_optimizer", "travel_times", "planner", "finalize",
    ]:
        assert expected in nodes, f"Missing node: {expected}"


# ── HITL modification routing ─────────────────────────────────────────────────

def test_route_after_hitl_proceed_goes_to_planning():
    from ai_travel_agent.graph.graphs import _route_after_hitl
    state = {"preference_packet": {"action": "proceed", "modification_request": ""}, "hitl_round": 0}
    assert _route_after_hitl(state) == "geocode_hotel"


def test_route_after_hitl_legacy_packet_without_action():
    """Old packets (no action field) must keep flowing to planning."""
    from ai_travel_agent.graph.graphs import _route_after_hitl
    assert _route_after_hitl({"preference_packet": {"hotels": []}}) == "geocode_hotel"


def test_route_after_hitl_modify_goes_to_router():
    from ai_travel_agent.graph.graphs import _route_after_hitl
    state = {
        "preference_packet": {"action": "modify", "modification_request": "cheaper hotels"},
        "hitl_round": 0,
    }
    assert _route_after_hitl(state) == "hitl_modification_router"


def test_route_after_hitl_modify_blank_request_proceeds():
    from ai_travel_agent.graph.graphs import _route_after_hitl
    state = {"preference_packet": {"action": "modify", "modification_request": "   "}, "hitl_round": 0}
    assert _route_after_hitl(state) == "geocode_hotel"


def test_route_after_hitl_round_cap_forces_planning():
    from ai_travel_agent.graph.graphs import MAX_HITL_ROUNDS, _route_after_hitl
    state = {
        "preference_packet": {"action": "modify", "modification_request": "cheaper hotels"},
        "hitl_round": MAX_HITL_ROUNDS,
    }
    assert _route_after_hitl(state) == "geocode_hotel"


def test_route_modification_researchers_sends_per_target():
    from langgraph.types import Send
    from ai_travel_agent.graph.graphs import _route_modification_researchers
    result = _route_modification_researchers({"modification_targets": ["hotel", "activity"]})
    assert all(isinstance(s, Send) for s in result)
    assert {s.node for s in result} == {"hotel_researcher", "activity_researcher"}


def test_route_modification_researchers_no_targets_back_to_checkpoint():
    from ai_travel_agent.graph.graphs import _route_modification_researchers
    assert _route_modification_researchers({"modification_targets": []}) == "hitl_checkpoint"
    assert _route_modification_researchers({}) == "hitl_checkpoint"


def test_route_modification_researchers_ignores_unknown_targets():
    from ai_travel_agent.graph.graphs import _route_modification_researchers
    assert _route_modification_researchers({"modification_targets": ["flight"]}) == "hitl_checkpoint"


@pytest.mark.asyncio
async def test_build_modification_graph_compiles():
    """build_modification_graph() returns a compiled graph without errors."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_modification_graph

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)
    assert graph is not None


@pytest.mark.asyncio
async def test_get_checkpointer_returns_sqlite():
    """get_checkpointer() returns an AsyncSqliteSaver for sqlite URLs."""
    from ai_travel_agent.graph.checkpointer import get_checkpointer
    cp = await get_checkpointer(db_url="sqlite:///data/test_checkpoints.db")
    assert cp is not None
