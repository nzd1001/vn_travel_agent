# test/graph/test_hitl_modification.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from ai_travel_agent.graph.nodes.hitl_modification import (
    ModificationIntent,
    _merge_feedback,
    hitl_modification_router_node,
)


BASE_STATE = {
    "task_packet": {"destination": "Đà Nẵng", "days": 2, "budget": "medium"},
    "hotel_context": {"location_preference": "beach"},
    "activity_context": {"travel_vibe": "relaxed"},
    "preference_packet": {"action": "modify", "modification_request": "hotels too expensive, find cheaper"},
    "hitl_round": 0,
    "modification_feedback": {},
    "discovery_result": {
        "hotels": [
            {"id": "h1", "name": "Sofitel Đà Nẵng", "price": "2,500,000 VND/night", "rating": 9.1},
            {"id": "h2", "name": "Anantara Resort", "price": "1,800,000 VND/night", "rating": 8.8},
        ],
        "activities": [{"id": "a1", "name": "Cooking class", "price": "500,000 VND", "rating": 4.8}],
        "attractions": [{"id": "t1", "name": "Marble Mountains", "price": None, "rating": 4.6}],
    },
}


def _mock_llm(return_value=None, side_effect=None):
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=return_value, side_effect=side_effect)
    return mock_llm


@pytest.mark.asyncio
async def test_router_maps_request_to_hotel_target():
    intent = ModificationIntent(categories=["hotel"], hotel_feedback="cheaper hotels, under 800k VND/night")
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=_mock_llm(intent))
        result = await hitl_modification_router_node(BASE_STATE)

    assert result["modification_targets"] == ["hotel"]
    assert result["modification_feedback"]["hotel"] == "cheaper hotels, under 800k VND/night"
    assert result["hitl_round"] == 1


@pytest.mark.asyncio
async def test_router_empty_request_no_llm_call():
    state = {**BASE_STATE, "preference_packet": {"action": "modify", "modification_request": "  "}}
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        result = await hitl_modification_router_node(state)
        mock_cls.assert_not_called()

    assert result["modification_targets"] == []
    assert result["hitl_round"] == 1


@pytest.mark.asyncio
async def test_router_llm_failure_falls_back_to_no_targets():
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(
            return_value=_mock_llm(side_effect=ValueError("boom"))
        )
        result = await hitl_modification_router_node(BASE_STATE)

    assert result["modification_targets"] == []
    assert result["hitl_round"] == 1


@pytest.mark.asyncio
async def test_router_no_categories_parsed():
    intent = ModificationIntent(categories=[])  # e.g. flight-only request
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=_mock_llm(intent))
        result = await hitl_modification_router_node(BASE_STATE)

    assert result["modification_targets"] == []
    assert result["hitl_round"] == 1


@pytest.mark.asyncio
async def test_router_drops_target_with_empty_feedback():
    intent = ModificationIntent(categories=["hotel", "activity"], hotel_feedback="cheaper", activity_feedback="")
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=_mock_llm(intent))
        result = await hitl_modification_router_node(BASE_STATE)

    assert result["modification_targets"] == ["hotel"]


@pytest.mark.asyncio
async def test_router_prompt_includes_previous_option_prices():
    """Router sees the shown cards (names + prices) so it can make relative requests absolute."""
    intent = ModificationIntent(categories=["hotel"], hotel_feedback="hotels under 1,000,000 VND/night")
    mock_llm = _mock_llm(intent)
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        await hitl_modification_router_node(BASE_STATE)

    prompt_text = mock_llm.ainvoke.call_args.args[0][1].content
    assert "Sofitel Đà Nẵng" in prompt_text
    assert "2,500,000 VND/night" in prompt_text
    assert "CURRENT OPTIONS SHOWN TO USER" in prompt_text


@pytest.mark.asyncio
async def test_router_returns_previous_options_for_targets():
    """previous_options snapshot is written only for targeted categories."""
    intent = ModificationIntent(categories=["hotel"], hotel_feedback="cheaper, under 1M VND")
    with patch("ai_travel_agent.graph.nodes.hitl_modification.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=_mock_llm(intent))
        result = await hitl_modification_router_node(BASE_STATE)

    assert "Sofitel Đà Nẵng" in result["previous_options"]["hotel"]
    assert "Anantara Resort" in result["previous_options"]["hotel"]
    assert "activity" not in result["previous_options"]


def test_card_summary_formats_name_price_rating():
    from ai_travel_agent.graph.nodes.hitl_modification import _card_summary
    out = _card_summary([{"name": "Hotel A", "price": "900k", "rating": 8.0}, {"name": "Hotel B"}])
    assert "- Hotel A — 900k (rating 8.0)" in out
    assert "- Hotel B" in out


def test_merge_feedback_accumulates_across_rounds():
    round1 = _merge_feedback({}, ModificationIntent(categories=["hotel"], hotel_feedback="cheaper"))
    round2 = _merge_feedback(round1, ModificationIntent(categories=["hotel"], hotel_feedback="near the beach"))
    assert round2["hotel"] == "cheaper\nnear the beach"


def test_merge_feedback_keeps_other_categories():
    existing = {"activity": "more food tours"}
    merged = _merge_feedback(existing, ModificationIntent(categories=["hotel"], hotel_feedback="cheaper"))
    assert merged["activity"] == "more food tours"
    assert merged["hotel"] == "cheaper"
