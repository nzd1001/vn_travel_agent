import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")
os.environ.setdefault("OPENWEATHER_KEY", "test-key")
os.environ.setdefault("TRIPADVISOR_API_KEY", "test-key")
os.environ.setdefault("SERPAPI_KEY", "test-key")
os.environ.setdefault("SERPER_API_KEY", "")

import sys
sys.path.insert(0, "src")

from ai_travel_agent.tools.goong_tool import GoongDistanceMatrixTool, GoongTripOptimizationTool
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
from ai_travel_agent.tools.custom_tool import OpenWeatherAssistantTool


def test_itinerary_planner_has_goong_routing_tools():
    """Planner needs distance matrix + trip optimization for step 6.2. No geocode (pre-computed)."""
    from ai_travel_agent.crew import AiTravelAgent
    crew_instance = AiTravelAgent()
    planner = crew_instance.itinerary_planner()
    tool_types = {type(t) for t in planner.tools}
    assert GoongDistanceMatrixTool in tool_types, "Missing GoongDistanceMatrixTool"
    assert GoongTripOptimizationTool in tool_types, "Missing GoongTripOptimizationTool"
    assert OpenWeatherAssistantTool in tool_types, "Missing OpenWeatherAssistantTool on planner"


def test_attractions_researcher_uses_serpapi_only():
    """attractions_researcher now uses Google Maps (SerpAPI) only — no TripAdvisor."""
    from ai_travel_agent.crew import AiTravelAgent
    from ai_travel_agent.tools.tripadvisor_tool import TripAdvisorSearchTool, TripAdvisorDetailsTool
    crew_instance = AiTravelAgent()
    researcher = crew_instance.attractions_researcher()
    tool_types = {type(t) for t in researcher.tools}
    assert SerpApiMapsSearchTool in tool_types, "Missing SerpApiMapsSearchTool on attractions_researcher"
    assert TripAdvisorSearchTool not in tool_types, "attractions_researcher must NOT have TripAdvisorSearchTool"
    assert TripAdvisorDetailsTool not in tool_types, "attractions_researcher must NOT have TripAdvisorDetailsTool"


def test_restaurant_researcher_has_serpapi():
    """restaurant_researcher uses Google Maps Search for nearby restaurant lookup."""
    from ai_travel_agent.crew import AiTravelAgent
    crew_instance = AiTravelAgent()
    researcher = crew_instance.restaurant_researcher()
    tool_types = {type(t) for t in researcher.tools}
    assert SerpApiMapsSearchTool in tool_types, "Missing SerpApiMapsSearchTool on restaurant_researcher"
