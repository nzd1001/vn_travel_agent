# test/graph/test_synthesizer.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


BASE_STATE = {
    "task_packet": {
        "destination": "Hà Nội",
        "days": 3,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-synth-1",
    "hotel_result": "Hotels: Sofitel Legend Metropole Hanoi, price 250 USD/night, rating 9.2",
    "activity_result": "Things to do: cyclo tour Old Quarter, cooking class, Hoan Kiem Lake, Temple of Literature",
}

MOCK_DISCOVERY = {
    "destination": "Hà Nội",
    "hotels": [{"id": "h1", "type": "hotel", "name": "Sofitel Legend Metropole",
                "description": "Luxury hotel", "price": "250", "rating": 9.2,
                "area": "Hoàn Kiếm", "tags": [], "url": None, "photo_url": None,
                "google_maps_url": None, "time_restriction": None, "lat": None, "lng": None}],
    "activities": [],
    "attractions": [],
    "restaurants": [],
    "flights": [],
    "flight_recommendation": "",
}


@pytest.mark.asyncio
async def test_synthesizer_node_returns_discovery_result():
    from ai_travel_agent.graph.nodes.synthesizer import synthesizer_node
    from ai_travel_agent.api.orchestrator_models import DiscoveryResult

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=DiscoveryResult(**MOCK_DISCOVERY))

    with patch("ai_travel_agent.graph.nodes.synthesizer.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await synthesizer_node(BASE_STATE)

    assert "discovery_result" in result
    assert isinstance(result["discovery_result"], dict)
    assert "hotels" in result["discovery_result"]


@pytest.mark.asyncio
async def test_synthesizer_node_falls_back_on_repeated_failure():
    """After 3 LLM failures, returns an empty DiscoveryResult rather than raising."""
    from ai_travel_agent.graph.nodes.synthesizer import synthesizer_node

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(side_effect=ValueError("parse error"))

    with patch("ai_travel_agent.graph.nodes.synthesizer.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await synthesizer_node(BASE_STATE)

    assert "discovery_result" in result
    assert result["discovery_result"]["destination"] == "Hà Nội"
    assert result["discovery_result"]["hotels"] == []


def test_validate_photo_url_accepts_google_cdn():
    from ai_travel_agent.graph.enrichment import validate_photo_url
    url = "https://lh3.googleusercontent.com/gps-cs-s/photo123"
    assert validate_photo_url(url) == url


def test_validate_photo_url_rejects_auth_required():
    from ai_travel_agent.graph.enrichment import validate_photo_url
    assert validate_photo_url("https://lh5.googleusercontent.com/AF1Qip...") is None
    assert validate_photo_url(None) is None


@pytest.mark.asyncio
async def test_hitl_checkpoint_writes_dkb_only_on_first_round():
    """DKB cache write happens on round 0 but is skipped on modification rounds."""
    from ai_travel_agent.graph.nodes import synthesizer as synth_mod

    state = {
        **BASE_STATE,
        "discovery_result": MOCK_DISCOVERY,
        "hitl_round": 0,
    }
    fake_packet = {"hotels": [], "activities": [], "attractions": [], "general_notes": ""}

    with patch.object(synth_mod, "enrich_hotel_urls", side_effect=lambda c, d: c), \
         patch.object(synth_mod, "enrich_missing_urls", side_effect=lambda c, d: c), \
         patch.object(synth_mod, "enrich_restaurant_urls", side_effect=lambda c, d: c), \
         patch.object(synth_mod, "write_discovery_to_dkb") as mock_dkb, \
         patch.object(synth_mod, "interrupt", return_value=fake_packet):
        result = await synth_mod.hitl_checkpoint_node(state)
        assert mock_dkb.call_count == 1
        assert result["preference_packet"] == fake_packet

        mock_dkb.reset_mock()
        await synth_mod.hitl_checkpoint_node({**state, "hitl_round": 1})
        mock_dkb.assert_not_called()
