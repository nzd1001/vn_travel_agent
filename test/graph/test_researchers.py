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
    "attraction_result": "",
    "flight_result": "",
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


@pytest.mark.asyncio
async def test_attraction_researcher_node_returns_attraction_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import attraction_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Attractions: Old Town")):
        result = await attraction_researcher_node(BASE_STATE)

    assert "attraction_result" in result
    assert "Old Town" in result["attraction_result"]


@pytest.mark.asyncio
async def test_flight_researcher_node_returns_flight_result():
    from unittest.mock import patch
    flight_state = {**BASE_STATE, "task_packet": {**BASE_STATE["task_packet"], "origin_city": "Hanoi"}}
    from ai_travel_agent.graph.nodes.researchers import flight_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm('{"flights": [], "recommendation": "VJ101"}')):
        result = await flight_researcher_node(flight_state)

    assert "flight_result" in result
    assert "VJ101" in result["flight_result"]
