# test/graph/test_modification_graph.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import AIMessage


def _make_planner_itinerary():
    """Helper: create a minimal ItineraryJSON for mock planner responses."""
    from ai_travel_agent.api.itinerary_schema import (
        Accommodation, CostSummary, Day, ItineraryJSON,
    )
    return ItineraryJSON(
        destination="Hà Nội",
        start_date="2026-08-01",
        days=[Day(number=1, date="2026-08-01", theme="Old Quarter", weather="sunny",
                  sections=[], total_cost="500000 VND")],
        accommodation=Accommodation(
            name="Sofitel", price="250", address="Old Quarter",
            description="Luxury", total="750",
        ),
        cost_summary=CostSummary(
            accommodation_total="750", daily_totals=[],
            grand_total="750", budget="medium", notes="",
        ),
    )


SCHEDULE_STATE = {
    "modification": {
        "what": "schedule",
        "details": "Move Temple of Literature to Day 2 morning",
        "day": "1",
        "trip_context": "3 days in Hà Nội, hotel in Hoàn Kiếm",
        "current_itinerary_json": {},
    },
    "research_result": "",
    "updated_itinerary_json": {},
}


async def test_modification_graph_schedule_skips_researcher():
    """For schedule/general changes, graph routes directly to planner (no researcher)."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_modification_graph

    mock_itinerary = _make_planner_itinerary()
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_itinerary)

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)

    with patch("langchain_openai.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        config = {"configurable": {"thread_id": "mod-test-sched-1"}}
        result = await graph.ainvoke(SCHEDULE_STATE, config=config)

    assert "updated_itinerary_json" in result
    assert result["updated_itinerary_json"]["destination"] == "Hà Nội"


async def test_modification_graph_compiles():
    """build_modification_graph() compiles without error."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_modification_graph

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)
    assert graph is not None


async def test_modification_graph_hotel_runs_researcher():
    """For hotel changes, graph routes through mod_hotel_researcher then planner."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_modification_graph

    mock_itinerary = _make_planner_itinerary()

    hotel_state = {
        **SCHEDULE_STATE,
        "modification": {
            **SCHEDULE_STATE["modification"],
            "what": "hotel",
            "details": "Find a cheaper 3-star hotel under $100/night",
        },
    }

    # Mock the researcher LLM (bind_tools path) and planner LLM (with_structured_output path)
    researcher_response = AIMessage(content="Hotel options: Hanoi La Siesta, $85/night")
    researcher_response.tool_calls = []

    mock_researcher_llm = MagicMock()
    mock_researcher_llm.ainvoke = AsyncMock(return_value=researcher_response)
    mock_researcher_llm.bind_tools = MagicMock(return_value=mock_researcher_llm)

    mock_planner_llm = MagicMock()
    mock_planner_llm.ainvoke = AsyncMock(return_value=mock_itinerary)

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)

    with patch("langchain_openai.ChatOpenAI") as mock_cls:
        # All ChatOpenAI instances share the same mock. bind_tools returns researcher mock,
        # with_structured_output returns planner mock.
        mock_instance = MagicMock()
        mock_instance.bind_tools = MagicMock(return_value=mock_researcher_llm)
        mock_instance.with_structured_output = MagicMock(return_value=mock_planner_llm)
        mock_cls.return_value = mock_instance

        config = {"configurable": {"thread_id": "mod-test-hotel-1"}}
        result = await graph.ainvoke(hotel_state, config=config)

    assert "updated_itinerary_json" in result
