import os
import json
import sys

os.environ["OPENAI_API_KEY"] = "test-key"
sys.path.insert(0, "src")

from unittest.mock import MagicMock, patch
import pytest

import ai_travel_agent.api.chat_agent as chat_agent_module
from ai_travel_agent.api.models import Message


def _mock_response(content="Hi there!", tool_calls=None):
    msg = MagicMock()
    msg.content = content
    msg.tool_calls = tool_calls
    choice = MagicMock()
    choice.message = msg
    choice.finish_reason = "tool_calls" if tool_calls else "stop"
    resp = MagicMock()
    resp.choices = [choice]
    return resp


def test_chat_returns_message():
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = _mock_response(
            "Where do you want to go?"
        )
        result = chat_agent_module.chat([Message(role="user", content="I want to plan a trip")])
        assert result.message == "Where do you want to go?"
        assert result.ready_to_plan is False


def test_chat_detects_confirm_tool_call():
    tool_call = MagicMock()
    tool_call.function.name = "confirm_trip_ready"
    tool_call.function.arguments = json.dumps(
        {
            "destination": "Ha Long Bay",
            "days": 3,
            "start_date": "2026-06-01",
            "budget": "3,000,000 VND",
            "people": 2,
        }
    )
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = _mock_response(
            tool_calls=[tool_call]
        )
        result = chat_agent_module.chat([Message(role="user", content="Yes, let's plan!")])
        assert result.ready_to_plan is True
        assert result.trip_info.destination == "Ha Long Bay"
        assert result.trip_info.days == 3


def test_chat_with_itinerary_omits_tools():
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = _mock_response(
            "Day 2 has a beach tour."
        )
        chat_agent_module.chat(
            [Message(role="user", content="What's on Day 2?")],
            itinerary="# Day 2\nBeach tour.",
        )
        call_kwargs = MockOpenAI.return_value.chat.completions.create.call_args.kwargs
        assert "tools" not in call_kwargs
