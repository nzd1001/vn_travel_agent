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
