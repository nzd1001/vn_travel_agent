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

    # ------------------------------------------------------------------ agents

    @agent
    def hotel_researcher(self) -> Agent:
        """Agent responsible for researching hotels and accommodation"""
        return Agent(
            config=self.agents_config['hotel_researcher'],  # type: ignore[index]
            tools=[
                self.booking_search_locations,
                self.booking_search_hotels,
                self.booking_hotel_details,
            ],
            verbose=True,
        )

    @agent
    def restaurant_researcher(self) -> Agent:
        """Agent responsible for researching restaurants and dining"""
        tools = [
            self.tripadvisor_search,
            self.tripadvisor_details,
            self.tripadvisor_reviews,
        ]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['restaurant_researcher'],  # type: ignore[index]
            tools=tools,
            verbose=True,
        )

    @agent
    def attractions_researcher(self) -> Agent:
        """Agent responsible for researching attractions and activities"""
        tools = [
            self.tripadvisor_search,
            self.tripadvisor_details,
            self.tripadvisor_reviews,
            self.weather_tool,
        ]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['attractions_researcher'],  # type: ignore[index]
            tools=tools,
            verbose=True,
        )

    @agent
    def research_synthesizer(self) -> Agent:
        """Agent that merges the three research reports into a single brief — no tools"""
        return Agent(
            config=self.agents_config['research_synthesizer'],  # type: ignore[index]
            tools=[],
            verbose=True,
        )

    @agent
    def location_geocoder(self) -> Agent:
        """Agent that geocodes all locations from the synthesized brief"""
        tools = [self.goong_geocode]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['location_geocoder'],  # type: ignore[index]
            tools=tools,
            verbose=True,
        )

    @agent
    def itinerary_planner(self) -> Agent:
        """Agent responsible for creating themed, route-optimized itineraries"""
        return Agent(
            config=self.agents_config['itinerary_planner'],  # type: ignore[index]
            tools=[
                self.weather_tool,
                self.goong_distance_matrix,
                self.goong_trip_optimization,
            ],
            verbose=True,
        )

    # ------------------------------------------------------------------ tasks

    @task
    def research_hotels_task(self) -> Task:
        """Task for researching hotels — runs in parallel with other research tasks"""
        return Task(
            config=self.tasks_config['research_hotels_task'],  # type: ignore[index]
            async_execution=True,
        )

    @task
    def research_restaurants_task(self) -> Task:
        """Task for researching restaurants — runs in parallel with other research tasks"""
        return Task(
            config=self.tasks_config['research_restaurants_task'],  # type: ignore[index]
            async_execution=True,
        )

    @task
    def research_attractions_task(self) -> Task:
        """Task for researching attractions — runs in parallel with other research tasks"""
        return Task(
            config=self.tasks_config['research_attractions_task'],  # type: ignore[index]
            async_execution=True,
        )

    @task
    def synthesize_research_task(self) -> Task:
        """Task that merges hotel/restaurant/attraction reports — waits for all three async tasks"""
        return Task(
            config=self.tasks_config['synthesize_research_task'],  # type: ignore[index]
        )

    @task
    def geocode_locations_task(self) -> Task:
        """Task that geocodes all locations from the synthesized brief"""
        return Task(
            config=self.tasks_config['geocode_locations_task'],  # type: ignore[index]
        )

    @task
    def plan_itinerary_task(self) -> Task:
        """Task for planning the itinerary — waits for all three research tasks"""
        os.makedirs('exports', exist_ok=True)
        return Task(
            config=self.tasks_config['plan_itinerary_task'],  # type: ignore[index]
            output_file='exports/travel_itinerary.md',
        )

    # ------------------------------------------------------------------ crew

    @crew
    def crew(self) -> Crew:
        """Creates the AiTravelAgent crew"""
        return Crew(
            agents=self.agents,   # automatically populated by @agent decorators
            tasks=self.tasks,     # automatically populated by @task decorators
            process=Process.sequential,
            verbose=True,
            memory=False,
            embedder=None,
        )
