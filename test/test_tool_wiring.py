import os
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("GOONG_KEY", "test-key")
os.environ.setdefault("OPENWEATHER_KEY", "test-key")
os.environ.setdefault("TRIPADVISOR_API_KEY", "test-key")
os.environ.setdefault("SERPER_API_KEY", "")

import sys
sys.path.insert(0, "src")

from ai_travel_agent.tools.goong_tool import GoongDistanceMatrixTool, GoongGeocodeTool, GoongTripOptimizationTool
from ai_travel_agent.tools.tripadvisor_tool import TripAdvisorSearchTool, TripAdvisorDetailsTool, TripAdvisorReviewsTool
from ai_travel_agent.tools.custom_tool import OpenWeatherAssistantTool


def test_itinerary_planner_has_goong_routing_tools():
    from ai_travel_agent.crew import AiTravelAgent
    crew_instance = AiTravelAgent()
    planner = crew_instance.itinerary_planner()
    tool_types = {type(t) for t in planner.tools}
    assert GoongDistanceMatrixTool in tool_types, "Missing GoongDistanceMatrixTool"
    assert GoongTripOptimizationTool in tool_types, "Missing GoongTripOptimizationTool"
    assert GoongGeocodeTool in tool_types, "Missing GoongGeocodeTool"
    assert OpenWeatherAssistantTool in tool_types, "Missing OpenWeatherAssistantTool on planner"


def test_destination_researcher_has_tripadvisor_tools():
    from ai_travel_agent.crew import AiTravelAgent
    crew_instance = AiTravelAgent()
    researcher = crew_instance.destination_researcher()
    tool_types = {type(t) for t in researcher.tools}
    assert TripAdvisorSearchTool in tool_types, "Missing TripAdvisorSearchTool"
    assert TripAdvisorDetailsTool in tool_types, "Missing TripAdvisorDetailsTool"
    assert TripAdvisorReviewsTool in tool_types, "Missing TripAdvisorReviewsTool"
    assert OpenWeatherAssistantTool in tool_types, "Missing OpenWeatherAssistantTool on researcher"


def test_calendar_formatter_only_has_calendar_tool():
    from ai_travel_agent.tools.custom_tool import CalendarGeneratorTool
    from ai_travel_agent.crew import AiTravelAgent
    crew_instance = AiTravelAgent()
    formatter = crew_instance.calendar_formatter()
    tool_types = {type(t) for t in formatter.tools}
    assert CalendarGeneratorTool in tool_types, "Missing CalendarGeneratorTool"
    routing_types = {GoongDistanceMatrixTool, GoongTripOptimizationTool}
    assert tool_types.isdisjoint(routing_types), "calendar_formatter should not have Goong routing tools"
