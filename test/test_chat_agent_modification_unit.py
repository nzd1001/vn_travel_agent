import json
from unittest.mock import MagicMock, patch
from ai_travel_agent.api.chat_agent import chat
from ai_travel_agent.api.models import Message

SAMPLE_ITINERARY = "# 3-Day Hanoi Itinerary\n## Day 1\n- **Hoan Kiem Hotel** (~$60/night)\n"


def _tool_call_response(function_name, arguments):
    tool_call = MagicMock()
    tool_call.function.name = function_name
    tool_call.function.arguments = arguments
    choice = MagicMock()
    choice.finish_reason = "tool_calls"
    choice.message.tool_calls = [tool_call]
    choice.message.content = None
    response = MagicMock()
    response.choices = [choice]
    return response


def _text_response(content):
    choice = MagicMock()
    choice.finish_reason = "stop"
    choice.message.tool_calls = None
    choice.message.content = content
    response = MagicMock()
    response.choices = [choice]
    return response


def test_modification_tool_fires_and_returns_structured_request():
    args = json.dumps({"what": "hotel", "details": "find cheaper hotel", "day": 1})
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = (
            _tool_call_response("request_plan_modification", args)
        )
        result = chat(
            [Message(role="user", content="Can you change the hotel to something cheaper?")],
            itinerary=SAMPLE_ITINERARY,
        )
    assert result.modification_requested is True
    assert result.modification_request.what == "hotel"
    assert result.modification_request.day == 1
    assert result.ready_to_plan is False


def test_modification_tool_not_offered_without_itinerary():
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = (
            _text_response("Where would you like to go?")
        )
        chat([Message(role="user", content="hi")], itinerary=None)
        call_kwargs = MockOpenAI.return_value.chat.completions.create.call_args.kwargs
        tool_names = [t["function"]["name"] for t in call_kwargs.get("tools", [])]
    assert "request_plan_modification" not in tool_names


def test_qa_about_itinerary_returns_plain_text():
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = (
            _text_response("Check-in is at 09:00.")
        )
        result = chat(
            [Message(role="user", content="What time is check-in?")],
            itinerary=SAMPLE_ITINERARY,
        )
    assert result.modification_requested is False
    assert "09:00" in result.message


def test_itinerary_injected_into_system_prompt():
    with patch("ai_travel_agent.api.chat_agent.OpenAI") as MockOpenAI:
        MockOpenAI.return_value.chat.completions.create.return_value = (
            _text_response("Yes!")
        )
        chat([Message(role="user", content="Any tips?")], itinerary=SAMPLE_ITINERARY)
        call_kwargs = MockOpenAI.return_value.chat.completions.create.call_args.kwargs
        system_msg = call_kwargs["messages"][0]["content"]
    assert "## Current Itinerary" in system_msg
    assert "Hoan Kiem Hotel" in system_msg


from ai_travel_agent.api.trip_store import TripStore


def test_modification_job_lifecycle():
    store = TripStore()
    store.add_modification("mod1", "trip1")
    job = store.get_modification("mod1")
    assert job is not None
    assert job.status == "pending"
    assert job.trip_id == "trip1"

    store.set_modification_running("mod1")
    assert store.get_modification("mod1").status == "running"

    store.set_modification_result("mod1", "## Day 1\n- Updated content\n")
    job = store.get_modification("mod1")
    assert job.status == "complete"
    assert "Updated content" in job.updated_itinerary


def test_modification_job_error_state():
    store = TripStore()
    store.add_modification("mod2", "trip2")
    store.set_modification_error("mod2", "crew failed")
    job = store.get_modification("mod2")
    assert job.status == "error"
    assert job.error == "crew failed"


def test_modification_job_unknown_id_is_noop():
    store = TripStore()
    store.set_modification_running("nonexistent")
    assert store.get_modification("nonexistent") is None
