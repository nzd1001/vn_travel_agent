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
        "hotel_researcher", "activity_researcher", "attraction_researcher",
        "flight_researcher", "synthesizer", "hitl_checkpoint",
        "geocode_hotel", "ilp_optimizer", "restaurant", "planner", "finalize",
    ]:
        assert expected in nodes, f"Missing node: {expected}"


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
