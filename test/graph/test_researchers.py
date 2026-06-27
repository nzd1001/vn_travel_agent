# test/graph/test_researchers.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from langchain_core.messages import AIMessage


def _make_mock_llm(content: str) -> MagicMock:
    """Return a mock LLM that returns a no-tool-call AIMessage."""
    response = AIMessage(content=content)
    response.tool_calls = []
    mock = MagicMock()
    mock.ainvoke = AsyncMock(return_value=response)
    mock.bind_tools = MagicMock(return_value=mock)
    return mock


BASE_STATE = {
    "task_packet": {
        "destination": "Hội An",
        "days": 3,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-123",
    "hotel_result": "",
    "activity_result": "",
}


@pytest.mark.asyncio
async def test_hotel_researcher_node_returns_hotel_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import hotel_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Hotels: Anantara Hoi An")):
        result = await hotel_researcher_node(BASE_STATE)

    assert "hotel_result" in result
    assert "Anantara" in result["hotel_result"]
    assert list(result.keys()) == ["hotel_result"]


@pytest.mark.asyncio
async def test_activity_researcher_node_returns_activity_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import activity_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Activities: cooking class")):
        result = await activity_researcher_node(BASE_STATE)

    assert "activity_result" in result
    assert "cooking" in result["activity_result"]


def test_activity_task_includes_must_have_places():
    """Merged things-to-do task carries must_have_places from activity_context."""
    from ai_travel_agent.graph.nodes.researchers import _build_activity_task

    state = {**BASE_STATE, "activity_context": {"must_have_places": ["Marble Mountains", "My Son Sanctuary"]}}
    task = _build_activity_task(state)
    assert "THINGS TO DO" in task
    assert "Marble Mountains" in task
    assert "is_must_have=true" in task


@pytest.mark.asyncio
async def test_transport_researcher_node_returns_transport_result():
    from unittest.mock import patch
    transport_state = {**BASE_STATE, "task_packet": {**BASE_STATE["task_packet"], "origin_city": "Hanoi"}}
    from ai_travel_agent.graph.nodes.researchers import transport_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm('{"flights": [], "recommendation": "VJ101"}')):
        result = await transport_researcher_node(transport_state)

    assert "transport_result" in result
    assert "VJ101" in result["transport_result"]


def test_feedback_block_in_hotel_task_when_set():
    from ai_travel_agent.graph.nodes.researchers import _build_hotel_task

    state = {**BASE_STATE, "modification_feedback": {"hotel": "cheaper hotels, under 800k VND/night"}}
    task = _build_hotel_task(state)
    assert "USER CHANGE REQUEST" in task
    assert "800k VND/night" in task


def test_feedback_block_absent_without_feedback():
    from ai_travel_agent.graph.nodes.researchers import (
        _build_activity_task, _build_hotel_task,
    )

    for builder in (_build_hotel_task, _build_activity_task):
        assert "USER CHANGE REQUEST" not in builder(BASE_STATE)


def test_feedback_block_category_isolation():
    """Hotel feedback must not leak into the things-to-do task."""
    from ai_travel_agent.graph.nodes.researchers import _build_activity_task

    state = {**BASE_STATE, "modification_feedback": {"hotel": "cheaper hotels"}}
    assert "USER CHANGE REQUEST" not in _build_activity_task(state)


def test_feedback_block_includes_previous_options():
    """Re-run researcher sees the cards it must not repeat."""
    from ai_travel_agent.graph.nodes.researchers import _build_hotel_task

    state = {
        **BASE_STATE,
        "modification_feedback": {"hotel": "hotels under 1,000,000 VND/night"},
        "previous_options": {"hotel": "- Sofitel — 2,500,000 VND/night\n- Anantara — 1,800,000 VND/night"},
    }
    task = _build_hotel_task(state)
    assert "PREVIOUS OPTIONS" in task
    assert "Sofitel" in task
    assert "do NOT return these again" in task


def test_previous_options_absent_without_feedback():
    """previous_options alone (no feedback for that category) adds nothing."""
    from ai_travel_agent.graph.nodes.researchers import _build_hotel_task

    state = {**BASE_STATE, "previous_options": {"hotel": "- Sofitel — 2.5M"}}
    assert "PREVIOUS OPTIONS" not in _build_hotel_task(state)
