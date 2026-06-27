# test/graph/test_utils.py
import pytest
from pathlib import Path


def test_travel_state_is_typed_dict():
    from ai_travel_agent.graph.state import TravelState
    assert hasattr(TravelState, "__annotations__")
    keys = TravelState.__annotations__.keys()
    assert "task_packet" in keys
    assert "hotel_result" in keys
    assert "discovery_result" in keys
    assert "preference_packet" in keys
    assert "itinerary_json" in keys


def test_modification_state_is_typed_dict():
    from ai_travel_agent.graph.state import ModificationState
    keys = ModificationState.__annotations__.keys()
    assert "modification" in keys
    assert "research_result" in keys
    assert "updated_itinerary_json" in keys


def test_get_agent_prompt_hotel():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    prompt = get_agent_prompt("hotel_researcher")
    assert "hotel" in prompt.lower()
    assert len(prompt) > 50


def test_get_agent_prompt_unknown_raises():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    with pytest.raises(KeyError):
        get_agent_prompt("nonexistent_agent_xyz")


def test_get_agent_prompt_all_agents():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    for name in ["hotel_researcher", "restaurant_researcher", "attractions_researcher",
                 "flight_researcher", "research_synthesizer", "itinerary_planner"]:
        prompt = get_agent_prompt(name)
        assert isinstance(prompt, str)
        assert len(prompt) > 20


@pytest.mark.asyncio
async def test_run_react_loop_no_tool_calls():
    """Loop returns immediately when LLM produces no tool calls."""
    from unittest.mock import AsyncMock, MagicMock
    from langchain_core.messages import AIMessage, HumanMessage
    from ai_travel_agent.graph.nodes.utils import run_react_loop

    mock_response = AIMessage(content="Final answer here")
    mock_response.tool_calls = []

    bound_llm = MagicMock()
    bound_llm.ainvoke = AsyncMock(return_value=mock_response)

    messages = [HumanMessage(content="Do something")]
    result = await run_react_loop(bound_llm, messages, tool_map={})

    assert result == "Final answer here"
    bound_llm.ainvoke.assert_called_once()


@pytest.mark.asyncio
async def test_run_react_loop_one_tool_call():
    """Loop executes one tool call then returns LLM's final text."""
    from unittest.mock import AsyncMock, MagicMock
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from ai_travel_agent.graph.nodes.utils import run_react_loop

    first_response = AIMessage(content="")
    first_response.tool_calls = [{"id": "call1", "name": "my_tool", "args": {"x": 1}}]
    final_response = AIMessage(content="Done")
    final_response.tool_calls = []

    bound_llm = MagicMock()
    bound_llm.ainvoke = AsyncMock(side_effect=[first_response, final_response])

    mock_tool = MagicMock()
    mock_tool._run = MagicMock(return_value="tool output")

    messages = [HumanMessage(content="Do something")]
    result = await run_react_loop(bound_llm, messages, tool_map={"my_tool": mock_tool})

    assert result == "Done"
    mock_tool._run.assert_called_once_with(x=1)
    assert bound_llm.ainvoke.call_count == 2
    # ToolMessage appended to messages
    assert any(isinstance(m, ToolMessage) for m in messages)


def test_wrap_for_bind_creates_structured_tool():
    """wrap_for_bind converts a CrewAI tool to a LangChain StructuredTool."""
    from unittest.mock import MagicMock
    from pydantic import BaseModel, Field
    from langchain_core.tools import StructuredTool
    from ai_travel_agent.graph.nodes.utils import wrap_for_bind

    class FakeSchema(BaseModel):
        query: str = Field(..., description="search query")

    fake_tool = MagicMock()
    fake_tool.name = "fake_tool"
    fake_tool.description = "A fake tool"
    fake_tool.args_schema = FakeSchema
    fake_tool._run = MagicMock(return_value="result")

    lc_tool = wrap_for_bind(fake_tool)

    assert isinstance(lc_tool, StructuredTool)
    assert lc_tool.name == "fake_tool"
    assert lc_tool.description == "A fake tool"
