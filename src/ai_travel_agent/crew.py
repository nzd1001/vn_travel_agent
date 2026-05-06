from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai_tools import SerperDevTool
from typing import List
import json
import os
from urllib import error, request
from ai_travel_agent.tools.custom_tool import CalendarGeneratorTool, OpenWeatherAssistantTool
from ai_travel_agent.tools.tripadvisor_tool import (
    TripAdvisorSearchTool,
    TripAdvisorDetailsTool,
    TripAdvisorReviewsTool,
)
from ai_travel_agent.tools.booking_tool import (
    BookingSearchLocationsTool,
    BookingSearchHotelsTool,
    BookingHotelDetailsTool,
)
from ai_travel_agent.tools.goong_tool import (
    GoongDistanceMatrixTool,
    GoongGeocodeTool,
    GoongTripOptimizationTool,
)

# If you want to run a snippet of code before or after the crew starts,
# you can use the @before_kickoff and @after_kickoff decorators
# https://docs.crewai.com/concepts/crews#example-crew-class-with-decorators

@CrewBase
class AiTravelAgent():
    """AiTravelAgent crew for generating personalized travel itineraries"""

    agents: List[BaseAgent]
    tasks: List[Task]

    def _is_serper_available(self) -> bool:
        """Validate Serper credentials to avoid runtime 401/403 failures."""
        api_key = os.getenv("SERPER_API_KEY", "").strip()
        if not api_key:
            print("Warning: SERPER_API_KEY is missing. Continuing without internet search.")
            return False

        payload = json.dumps({"q": "travel"}).encode("utf-8")
        req = request.Request(
            "https://google.serper.dev/search",
            data=payload,
            headers={
                "X-API-KEY": api_key,
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with request.urlopen(req, timeout=6):
                return True
        except error.HTTPError as e:
            if e.code in (401, 403):
                print(
                    "Warning: Serper API key is unauthorized (401/403). "
                    "Continuing without internet search."
                )
                return False
            print(f"Warning: Serper API check failed with status {e.code}.")
            return False
        except Exception as e:
            print(f"Warning: Serper API check failed: {e}")
            return False

    # Learn more about YAML configuration files here:
    # Agents: https://docs.crewai.com/concepts/agents#yaml-configuration-recommended
    # Tasks: https://docs.crewai.com/concepts/tasks#yaml-configuration-recommended
    
    # Initialize tools
    def __init__(self):
        super().__init__()
        if self._is_serper_available():
            try:
                self.search_tool = SerperDevTool()
            except Exception as e:
                print(f"Warning: SerperDevTool initialization failed: {e}")
                self.search_tool = None
        else:
            self.search_tool = None
        self.calendar_tool = CalendarGeneratorTool()
        self.weather_tool = OpenWeatherAssistantTool()
        self.tripadvisor_search = TripAdvisorSearchTool()
        self.tripadvisor_details = TripAdvisorDetailsTool()
        self.tripadvisor_reviews = TripAdvisorReviewsTool()
        self.booking_search_locations = BookingSearchLocationsTool()
        self.booking_search_hotels = BookingSearchHotelsTool()
        self.booking_hotel_details = BookingHotelDetailsTool()
        self.goong_distance_matrix = GoongDistanceMatrixTool()
        self.goong_geocode = GoongGeocodeTool()
        self.goong_trip_optimization = GoongTripOptimizationTool()

    # Travel-specific agents
    @agent
    def destination_researcher(self) -> Agent:
        """Agent responsible for researching travel destinations"""
        tools = [
            self.weather_tool,
            self.tripadvisor_search,
            self.tripadvisor_details,
            self.tripadvisor_reviews,
            self.booking_search_locations,
            self.booking_search_hotels,
            self.booking_hotel_details,
        ]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['destination_researcher'], # type: ignore[index]
            tools=tools,
            verbose=True
        )

    @agent
    def itinerary_planner(self) -> Agent:
        """Agent responsible for creating detailed day-by-day itineraries"""
        return Agent(
            config=self.agents_config['itinerary_planner'],  # type: ignore[index]
            tools=[
                self.weather_tool,
                self.goong_geocode,
                self.goong_distance_matrix,
                self.goong_trip_optimization,
            ],
            verbose=True
        )

    # @agent
    # def calendar_formatter(self) -> Agent:
    #     """Agent responsible for formatting itineraries for calendar export"""
    #     return Agent(
    #         config=self.agents_config['calendar_formatter'], # type: ignore[index]
    #         tools=[self.calendar_tool],
    #         verbose=True
    #     )

    # Travel-specific tasks
    @task
    def research_destination_task(self) -> Task:
        """Task for researching travel destinations"""
        return Task(
            config=self.tasks_config['research_destination_task'], # type: ignore[index]
        )

    @task
    def plan_itinerary_task(self) -> Task:
        """Task for planning the detailed itinerary"""
        import os
        os.makedirs('exports', exist_ok=True)
        return Task(
            config=self.tasks_config['plan_itinerary_task'], # type: ignore[index]
            output_file='exports/travel_itinerary.md'
        )

    # @task
    # def format_calendar_task(self) -> Task:
    #     """Task for formatting itinerary as calendar events"""
    #     import os
    #     os.makedirs('exports', exist_ok=True)
    #     return Task(
    #         config=self.tasks_config['format_calendar_task'], # type: ignore[index]
    #         output_file='exports/calendar_events.txt'
    #     )

    @crew
    def crew(self) -> Crew:
        """Creates the AiTravelAgent crew"""
        # To learn how to add knowledge sources to your crew, check out the documentation:
        # https://docs.crewai.com/concepts/knowledge#what-is-knowledge

        return Crew(
            agents=self.agents, # Automatically created by the @agent decorator
            tasks=self.tasks, # Automatically created by the @task decorator
            process=Process.sequential,
            verbose=True,
            memory=False,  # Disable memory to avoid timeout prompts
            embedder=None,  # Disable embedder
            # process=Process.hierarchical, # In case you wanna use that instead https://docs.crewai.com/how-to/Hierarchical/
        )
