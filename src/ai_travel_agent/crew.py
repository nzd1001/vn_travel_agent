from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai_tools import SerperDevTool
from typing import List
import json
import os
from urllib import error, request
from ai_travel_agent.api.itinerary_schema import ItineraryJSON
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
            output_pydantic=ItineraryJSON,
            output_file='exports/travel_itinerary.json',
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

    def modification_crew(self, modification: dict) -> Crew:
        """Assemble a targeted mini-crew to apply a single itinerary modification.

        Uses existing agents only — no new agent definitions required.
        Only the agents relevant to the change type are included.
        """
        what = (modification or {}).get("what", "general").lower()
        details = modification.get("details", "")
        day = modification.get("day", "")
        trip_context = modification.get("trip_context", "")
        current_itinerary_json = modification.get("current_itinerary_json", {})

        day_scope = f"Day {day} only" if day else "all days"

        _json_schema_reminder = """\
Return the COMPLETE updated itinerary as a valid JSON object matching this schema exactly:
{ "destination", "start_date", "days": [{ "number", "date", "theme", "weather",
  "sections": [{ "label", "section_time", "activities": [{ "time", "name",
  "description", "address", "cost", "travel" }] }], "total_cost" }],
  "accommodation": { "name", "price", "address", "description", "total" },
  "cost_summary": { "accommodation_total", "daily_totals", "grand_total", "budget", "notes" } }
Use "" for missing fields. Output ONLY the JSON — no preamble, no explanation, no code fences.\
"""

        _modify_task_desc = f"""\
You are given the current travel itinerary as JSON and a modification request.
Apply the requested change to the relevant part(s) only. Preserve all days and activities NOT affected.

Current itinerary JSON:
{json.dumps(current_itinerary_json, ensure_ascii=False, indent=2)}

Trip context: {trip_context}
Modification ({day_scope}): {details}

RULES:
- Preserve ALL days, sections, and activities NOT affected by the change.
- Apply the change only to {day_scope} and only to what was requested.
- Use real names, addresses, and prices.
- Update total_cost on affected days and cost_summary if costs change.
{_json_schema_reminder}\
"""

        if what == "hotel":
            research_task = Task(
                description=f"""\
Find hotel alternatives that match this request: {details}
Location / trip context: {trip_context}

TOOL CALL PLAN — follow in order:
  1. Call Booking Search Locations with the city name (no Vietnamese diacritics).
  2. Call Booking Search Hotels with the dest_id from step 1.
     Set checkin/checkout based on: {trip_context}.
     Filter by budget implied in: {details}.
  3. Call Booking Hotel Details for the top 2 results.

Output: for each hotel — name, address, price/night (USD), rating, key amenities.\
""",
                expected_output="2 hotel options with name, address, nightly price, rating, amenities",
                agent=self.hotel_researcher(),
            )
            modify_task = Task(
                description=_modify_task_desc,
                expected_output="Complete updated itinerary JSON with new hotel",
                output_pydantic=ItineraryJSON,
                agent=self.itinerary_planner(),
                context=[research_task],
            )
            tasks = [research_task, modify_task]

        elif what == "restaurant":
            research_task = Task(
                description=f"""\
Find restaurant or dining alternatives that match this request: {details}
Location / trip context: {trip_context}

TOOL CALL PLAN — follow in order:
  1. TripAdvisor Location Search — use the cuisine or dish name as search_query,
     city from trip context as address (no diacritics), language = "en".
  2. TripAdvisor Location Details for the top 3 results (language = "en").
  3. TripAdvisor Reviews for the top 2 results (language = "en").

Output: for each restaurant — name, address, price range per person, rating, must-try dish.\
""",
                expected_output="2-3 restaurant options with name, address, price, rating",
                agent=self.restaurant_researcher(),
            )
            modify_task = Task(
                description=_modify_task_desc,
                expected_output="Complete updated itinerary JSON with new restaurant",
                output_pydantic=ItineraryJSON,
                agent=self.itinerary_planner(),
                context=[research_task],
            )
            tasks = [research_task, modify_task]

        elif what == "activity":
            research_task = Task(
                description=f"""\
Find activity or attraction alternatives that match this request: {details}
Location / trip context: {trip_context}

TOOL CALL PLAN — follow in order:
  1. TripAdvisor Location Search — use the activity type as search_query,
     city from trip context as address (no diacritics), language = "en".
  2. TripAdvisor Location Details for the top 3 results (language = "en").
  3. TripAdvisor Reviews for the top 2 results (language = "en").

Output: for each activity — name, address, entry fee, visit duration, rating.\
""",
                expected_output="2-3 activity options with name, address, cost, duration, rating",
                agent=self.attractions_researcher(),
            )
            modify_task = Task(
                description=_modify_task_desc,
                expected_output="Complete updated itinerary JSON with new activity",
                output_pydantic=ItineraryJSON,
                agent=self.itinerary_planner(),
                context=[research_task],
            )
            tasks = [research_task, modify_task]

        else:
            # "schedule" or "general" — planner only, no data lookup needed
            modify_task = Task(
                description=_modify_task_desc,
                expected_output="Complete updated itinerary JSON",
                output_pydantic=ItineraryJSON,
                agent=self.itinerary_planner(),
            )
            tasks = [modify_task]

        return Crew(
            agents=[t.agent for t in tasks],
            tasks=tasks,
            process=Process.sequential,
            verbose=True,
            memory=False,
            embedder=None,
        )
