from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai_tools import SerperDevTool
from pathlib import Path
from typing import List
import json
import os
import yaml
from urllib import error, request
from ai_travel_agent.api.itinerary_schema import ItineraryJSON
from ai_travel_agent.tools.custom_tool import CalendarGeneratorTool, OpenWeatherAssistantTool
from ai_travel_agent.tools.tripadvisor_tool import (
    TripAdvisorSearchTool,
    TripAdvisorDetailsTool,
    TripAdvisorReviewsTool,
)
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
from ai_travel_agent.tools.booking_tool import (
    BookingSearchLocationsTool,
    BookingSearchHotelsTool,
    BookingHotelDetailsTool,
)
from ai_travel_agent.tools.flight_tool import FlightSearchTool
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
        self.serpapi_maps = SerpApiMapsSearchTool()
        self.tripadvisor_search = TripAdvisorSearchTool()
        self.tripadvisor_details = TripAdvisorDetailsTool()
        self.tripadvisor_reviews = TripAdvisorReviewsTool()
        self.booking_search_locations = BookingSearchLocationsTool()
        self.booking_search_hotels = BookingSearchHotelsTool()
        self.booking_hotel_details = BookingHotelDetailsTool()
        self.goong_distance_matrix = GoongDistanceMatrixTool()
        self.goong_geocode = GoongGeocodeTool()
        self.goong_trip_optimization = GoongTripOptimizationTool()
        self.flight_search = FlightSearchTool()

    @staticmethod
    def _render_task(template: str, **kwargs) -> str:
        """Format a YAML task template string. Pre-escapes hint values that may contain braces."""
        safe_kwargs = {}
        for k, v in kwargs.items():
            s = str(v)
            if k in ('profile_hint', 'dkb_hint'):
                s = s.replace('{', '{{').replace('}', '}}')
            safe_kwargs[k] = s
        return template.format(**safe_kwargs)

    # ------------------------------------------------------------------ agents

    @agent
    def flight_researcher(self) -> Agent:
        """Agent responsible for searching flights — uses Serper to resolve unknown airport codes."""
        tools = [self.flight_search]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['flight_researcher'],  # type: ignore[index]
            tools=tools,
            verbose=True,
        )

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
        tools = [self.serpapi_maps]
        if self.search_tool:
            tools.append(self.search_tool)
        return Agent(
            config=self.agents_config['restaurant_researcher'],  # type: ignore[index]
            tools=tools,
            verbose=True,
        )

    @agent
    def attractions_researcher(self) -> Agent:
        """Agent responsible for researching attractions and activities via Google Maps (SerpAPI)."""
        return Agent(
            config=self.agents_config['attractions_researcher'],  # type: ignore[index]
            tools=[self.serpapi_maps],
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
    def research_flights_task(self) -> Task:
        """Task for researching flights — runs in parallel with other research tasks."""
        return Task(
            config=self.tasks_config['research_flights_task'],  # type: ignore[index]
            async_execution=True,
        )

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

    def targeted_crew(
        self,
        discovery_json: str = "{}",
        pref_str: str = "",
        job_id: str | None = None,
    ) -> Crew:
        """Targeted planning crew: synthesize discovery + preferences → geocode → plan.

        No research tasks — all research done in discovery_crew.
        discovery_json and pref_str are embedded directly to avoid CrewAI template
        interpolation issues with JSON curly braces.
        """
        os.makedirs('exports', exist_ok=True)

        # Escape braces so CrewAI's str.format() engine treats them as literals
        safe_json = discovery_json.replace('{', '{{').replace('}', '}}')
        safe_prefs = pref_str.replace('{', '{{').replace('}', '}}')

        synthesize_desc = (
            "Build a structured planning brief from the discovery research and user preferences.\n"
            "No tool calls — pure synthesis and filtering.\n\n"
            f"DISCOVERY RESULT JSON:\n{safe_json}\n\n"
            f"USER PREFERENCES:\n{safe_prefs}\n\n"
            "RULES:\n"
            "1. HOTEL: Find hotel named in 'CHOSEN HOTEL:' from preferences in the hotels array.\n"
            "   Extract its price, area, description, url. If not found, use first must_have hotel.\n"
            "2. ACTIVITIES: Include items marked 'MUST include' and 'also interested in'.\n"
            "   Exclude items marked 'SKIP'. Preserve name, description, duration_hours, area, url.\n"
            "3. ATTRACTIONS: Same filtering as activities.\n"
            "4. RESTAURANTS: Format the restaurants array from discovery into a markdown section "
            "grouped by meal_slot (Breakfast / Lunch / Dinner). Each entry: name, cuisine, "
            "price_range, area, must_try_dish, url.\n"
            "5. FLIGHTS: If discovery JSON has a non-empty flights array, format it as a "
            "'## Flight Options' markdown section listing outbound/return flights (airline, "
            "flight_number, origin_city origin_time -> destination_city destination_time, "
            "duration, stops, price, booking_url). Append flight_recommendation. "
            "If flights array is empty or missing, omit the section entirely.\n"
            "6. Preserve all URLs. Use empty string '' if url is missing.\n"
        )

        synthesizer = self.research_synthesizer()
        geocoder    = self.location_geocoder()
        planner     = self.itinerary_planner()

        synthesize_t = Task(
            description=synthesize_desc,
            expected_output=self.tasks_config['synthesize_from_discovery_task']['expected_output'],
            agent=synthesizer,
        )
        geocode_t = Task(
            description=self.tasks_config['geocode_locations_task']['description'],
            expected_output=self.tasks_config['geocode_locations_task']['expected_output'],
            agent=geocoder,
            context=[synthesize_t],
        )
        plan_t = Task(
            description=self.tasks_config['plan_itinerary_task']['description'],
            expected_output=self.tasks_config['plan_itinerary_task']['expected_output'],
            agent=planner,
            context=[synthesize_t, geocode_t],
            output_pydantic=ItineraryJSON,
            output_file='exports/travel_itinerary.json',
        )

        return Crew(
            agents=[synthesizer, geocoder, planner],
            tasks=[synthesize_t, geocode_t, plan_t],
            process=Process.sequential,
            verbose=True,
            memory=False,
            embedder=None,
        )

    def discovery_crew(
        self,
        destination: str,
        days: int,
        start_date: str,
        budget: str,
        language: str = "vi",
        dkb_context: dict | None = None,
        job_id: str | None = None,
        user_profile: str | None = None,
        needs_flight: bool = False,
        origin_city: str | None = None,
    ) -> Crew:
        """Round-1 discovery crew — 4 parallel researchers + synthesizer.

        Hotels: full Booking research (researched once, no re-research).
        Activities: TripAdvisor search+details, season-filtered (researched once).
        Attractions: TripAdvisor search+details (researched once).
        Restaurants: Serper+TripAdvisor full research (no HITL, passes to planner).
        Synthesizer: merges into DiscoveryResult JSON for HITL + restaurant_brief for planner.
        """
        _disc_cfg_path = Path(__file__).parent / 'config' / 'discovery_tasks.yaml'
        with open(_disc_cfg_path, encoding='utf-8') as _f:
             _disc_cfg = yaml.safe_load(_f)

        def _dkb_hint(categories: list[str]) -> str:
            if not dkb_context:
                return ""
            relevant = {k: v for k, v in dkb_context.items() if k in categories}
            if not relevant:
                print(f"[DKB] no relevant categories {categories} in context keys {list(dkb_context.keys())}", flush=True)
                return ""
            print(f"[DKB] injecting categories {list(relevant.keys())} into task", flush=True)
            snippet = json.dumps(relevant, ensure_ascii=False, indent=2)[:1500]
            return (
                f"\n\nCached options from previous research:\n{snippet}\n"
                f"DECISION: Review the cached options above against the user's request "
                f"(budget: {budget}, {days} days, check-in: {start_date}). "
                "If cached options sufficiently match — use them directly, skip tool calls. "
                "If cached options are missing, outdated, mismatched in budget/style/availability "
                "— proceed with tool calls to find better matches."
            )

        currency = "VND" if language == "vi" else "USD"
        profile_hint = (
            f"\n\nReturning traveler profile — use to bias results:\n{user_profile}"
            if user_profile else ""
        )

        # Only create flight_task when the trip requires a flight
        flight_task = None
        if needs_flight:
            _origin = origin_city or "Hanoi"
            flight_task = Task(
                description=self._render_task(
                    _disc_cfg['discovery_flight_task']['description'],
                    origin=_origin,
                    destination=destination,
                    days=days,
                    start_date=start_date,
                    budget=budget,
                    currency=currency,
                    profile_hint=profile_hint,
                ),
                expected_output=_disc_cfg['discovery_flight_task']['expected_output'],
                agent=self.flight_researcher(),
                async_execution=True,
            )

        hotel_task = Task(
            description=self._render_task(
                _disc_cfg['discovery_hotel_task']['description'],
                destination=destination,
                days=days,
                budget=budget,
                start_date=start_date,
                currency=currency,
                profile_hint=profile_hint,
                dkb_hint=_dkb_hint(['transport', 'tips']),
            ),
            expected_output=_disc_cfg['discovery_hotel_task']['expected_output'],
            agent=self.hotel_researcher(),
            async_execution=True,
        )

        # Separate Agent instances for parallel async activity + attraction tasks
        # Both now use Google Maps Search (SerpAPI) — no TripAdvisor
        activities_agent = Agent(
            config=self.agents_config['attractions_researcher'],
            tools=[self.serpapi_maps],
            verbose=True,
        )
        attractions_agent = Agent(
            config=self.agents_config['attractions_researcher'],
            tools=[self.serpapi_maps],
            verbose=True,
        )

        activity_task = Task(
            description=self._render_task(
                _disc_cfg['discovery_activity_task']['description'],
                destination=destination,
                days=days,
                start_date=start_date,
                currency=currency,
                profile_hint=profile_hint,
                dkb_hint=_dkb_hint(['activities', 'weather_patterns', 'tips']),
            ),
            expected_output=_disc_cfg['discovery_activity_task']['expected_output'],
            agent=activities_agent,
            async_execution=True,
        )

        attraction_task = Task(
            description=self._render_task(
                _disc_cfg['discovery_attraction_task']['description'],
                destination=destination,
                currency=currency,
                profile_hint=profile_hint,
                dkb_hint=_dkb_hint(['attractions', 'weather_patterns', 'tips']),
            ),
            expected_output=_disc_cfg['discovery_attraction_task']['expected_output'],
            agent=attractions_agent,
            async_execution=True,
        )

        # Restaurant research removed from discovery phase — happens post-OR-Tools
        # after HITL so we know hotel location + daily schedule skeleton.

        synth_context = [hotel_task, activity_task, attraction_task]
        if flight_task:
            synth_context.append(flight_task)

        synthesize_task = Task(
            description=self._render_task(
                _disc_cfg['discovery_synthesize_task']['description'],
                destination=destination,
            ),
            expected_output=_disc_cfg['discovery_synthesize_task']['expected_output'],
            agent=self.research_synthesizer(),
            context=synth_context,
        )

        parallel_tasks = [hotel_task, activity_task, attraction_task]
        if flight_task:
            parallel_tasks.insert(0, flight_task)

        all_agents = [
            self.hotel_researcher(),
            self.research_synthesizer(),
            activities_agent,
            attractions_agent,
        ]
        if flight_task:
            all_agents.insert(0, self.flight_researcher())

        disc_crew = Crew(
            agents=all_agents,
            tasks=parallel_tasks + [synthesize_task],
            process=Process.sequential,
            verbose=True,
            memory=False,
            embedder=None,
        )
        disc_crew._flight_task = flight_task  # None when needs_flight=False
        return disc_crew

    def restaurant_crew(
        self,
        skeleton_json: str,
        hotel_lat: float,
        hotel_lng: float,
        destination: str,
        days: int,
        pref_str: str = "",
        language: str = "vi",
    ) -> Crew:
        """Post-OR-Tools restaurant researcher: lunch near morning attraction, dinner near hotel."""
        currency = "VND" if language == "vi" else "USD"
        safe_skeleton = skeleton_json.replace('{', '{{').replace('}', '}}')
        safe_prefs = pref_str.replace('{', '{{').replace('}', '}}')

        _task_cfg = self.tasks_config['research_restaurants_for_skeleton_task']
        desc = (
            _task_cfg['description']
            .replace('{skeleton_json}', safe_skeleton)
            .replace('{hotel_lat}', str(hotel_lat))
            .replace('{hotel_lng}', str(hotel_lng))
            .replace('{destination}', destination)
            .replace('{days}', str(days))
            .replace('{preferences}', safe_prefs)
            .replace('{currency}', currency)
        )

        agent = self.restaurant_researcher()
        task = Task(
            description=desc,
            expected_output=_task_cfg['expected_output'],
            agent=agent,
        )
        return Crew(
            agents=[agent],
            tasks=[task],
            process=Process.sequential,
            verbose=True,
            memory=False,
            embedder=None,
        )

    def planner_crew(
        self,
        skeleton_json: str,
        restaurants_json: str,
        evening_pool_json: str,
        hotel_name: str,
        hotel_lat: float,
        hotel_lng: float,
        destination: str,
        days: int,
        start_date: str,
        pref_str: str = "",
        language: str = "vi",
    ) -> Crew:
        """Final planner: evening-fill + Goong distance matrix + narrative generation."""
        os.makedirs('exports', exist_ok=True)
        currency = "VND" if language == "vi" else "USD"

        safe_skeleton    = skeleton_json.replace('{', '{{').replace('}', '}}')
        safe_restaurants = restaurants_json.replace('{', '{{').replace('}', '}}')
        safe_evening     = evening_pool_json.replace('{', '{{').replace('}', '}}')
        safe_prefs       = pref_str.replace('{', '{{').replace('}', '}}')

        _task_cfg = self.tasks_config['plan_itinerary_task']
        desc = (
            _task_cfg['description']
            .replace('{skeleton_json}', safe_skeleton)
            .replace('{restaurants_json}', safe_restaurants)
            .replace('{evening_pool_json}', safe_evening)
            .replace('{hotel_name}', hotel_name)
            .replace('{hotel_lat}', str(hotel_lat))
            .replace('{hotel_lng}', str(hotel_lng))
            .replace('{destination}', destination)
            .replace('{days}', str(days))
            .replace('{start_date}', start_date)
            .replace('{preferences}', safe_prefs)
            .replace('{language}', language)
            .replace('{currency}', currency)
        )

        planner = self.itinerary_planner()
        task = Task(
            description=desc,
            expected_output=_task_cfg['expected_output'],
            agent=planner,
            output_pydantic=ItineraryJSON,
            output_file='exports/travel_itinerary.json',
        )
        return Crew(
            agents=[planner],
            tasks=[task],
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
  1. Google Maps Search — query: dish or cuisine type + city name, destination: city name.
     Pick top 3 results by rating (>= 3.8, reviews >= 20).
  2. If Serper is available, search "đặc sản <city>" to confirm signature dishes.

Output: for each restaurant — name, address, price range per person, rating, must-try dish,
google_maps_url (copy verbatim from tool output), thumbnail photo_url (copy verbatim).\
""",
                expected_output="2-3 restaurant options with name, address, price, rating, google_maps_url, photo_url",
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
