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
            "4. RESTAURANTS: Include the full restaurant_brief from discovery as-is.\n"
            "5. FLIGHTS: If discovery JSON has a non-empty flight_brief field, copy it verbatim "
            "into the planning brief under '## Flight Options'. If empty or missing, omit the section.\n"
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
                description=(
                    f"Research flight options from {_origin} to {destination} for {days} days "
                    f"starting {start_date}. Budget context: {budget}."
                    f"{profile_hint}\n\n"
                    "PROXIMITY CHECK — do this FIRST before any tool call:\n"
                    f"  Are '{_origin}' and '{destination}' the same city, or well-served by ground transport?\n"
                    "  Known close pairs (NO flight needed — output ground transport note and STOP):\n"
                    "    Hanoi <-> Hai Phong (120 km, 2h bus)\n"
                    "    Hanoi <-> Ninh Binh (90 km, 2h bus)\n"
                    "    Ho Chi Minh City <-> Vung Tau (120 km, 2h bus)\n"
                    "    Ho Chi Minh City <-> Can Tho (170 km, 3h bus)\n"
                    "    Da Nang <-> Hoi An (30 km, 45 min taxi)\n"
                    "    Da Nang <-> Hue (100 km, 2h bus)\n"
                    "    Nha Trang <-> Da Lat (135 km, 3h bus)\n"
                    f"  If '{_origin}' == '{destination}' → same city, output NO FLIGHT NEEDED and STOP.\n"
                    "  If pair matches above list → output 'NO FLIGHT NEEDED: [reason]' and STOP immediately.\n"
                    "  Do NOT call Flight Search for close pairs.\n\n"
                    "AIRPORT CODE RULE (only if proximity check passes):\n"
                    "If unsure of any IATA code → Serper search first.\n"
                    "Common Vietnam codes (use directly): "
                    "SGN.AIRPORT (Ho Chi Minh City), HAN.AIRPORT (Hanoi), "
                    "DAD.AIRPORT (Da Nang), CXR.AIRPORT (Nha Trang), "
                    "PQC.AIRPORT (Phu Quoc), HUI.AIRPORT (Hue), DLI.AIRPORT (Dalat).\n"
                    "For all other airports and all international airports → Serper search first.\n\n"
                    "TOOL CALL PLAN — only if proximity check passes (max 3 Flight Search calls):\n"
                    f"1. Determine origin airport code for {_origin}. If unsure → Serper search.\n"
                    f"2. Determine destination airport code for {destination}. If unsure → Serper search.\n"
                    f"3. Flight Search ONEWAY: origin → destination, depart_date={start_date}, "
                    f"adults=2, currency={currency}, order_by=BEST, cabin_class=ECONOMY.\n"
                    f"4. Flight Search ONEWAY (return): destination → origin, "
                    f"depart_date=trip end date ({start_date} + {days} days), same params.\n"
                    "5. If destination requires domestic connection from a hub "
                    "(e.g. international → SGN → DAD), add one more Flight Search for that leg only.\n\n"
                    "FINAL OUTPUT — write a clean markdown summary (NO raw JSON, NO tool output dumps):\n"
                    "## Outbound Flights\n"
                    "For each flight, two lines:\n"
                    "  `Airline FlightNo | DepCity DEP_TIME -> ArrCity ARR_TIME | Xh Ym | stops | $price`\n"
                    "  `logo:AirlineName=https://...logo_url...` (copy verbatim from tool output logo: lines)\n"
                    "  `book:https://...booking_url...` (copy verbatim from tool output book: line, if present)\n"
                    "## Return Flights\n"
                    "Same two-line format.\n"
                    "## Domestic Connection\n"
                    "Only if needed. Same format.\n"
                    "## Recommendation\n"
                    "One sentence: best combination and why.\n"
                    "IMPORTANT: copy every logo:Name=URL line exactly as-is from tool output. Keep entire output under 50 lines."
                ),
                expected_output=(
                    "Clean markdown flight brief under 40 lines. "
                    "Sections: Outbound Flights, Return Flights, Recommendation. "
                    "No raw JSON, no tool dumps."
                ),
                agent=self.flight_researcher(),
                async_execution=True,
            )

        hotel_task = Task(
            description=(
                f"Research 3-5 hotel options for {destination} "
                f"({days} days, budget: {budget}, check-in: {start_date})."
                f"{profile_hint}"
                f"{_dkb_hint(['transport', 'tips'])}\n\n"
                "TOOL CALL PLAN (follow in order):\n"
                "1. Booking Search Locations — city name WITHOUT diacritics "
                "(e.g. 'Ha Noi', 'Hoi An').\n"
                f"2. Booking Search Hotels — checkin {start_date}, {days} nights, "
                f"currency {currency}, order_by bayesian_review_score.\n"
                "3. Booking Hotel Details — top 3-4 results. Extract hotel URL from each.\n\n"
                "Output a JSON array (no preamble, no code fences), each item:\n"
                '{"id": "h1", "type": "hotel", "name": "...", "price": "$X/night", '
                '"rating": 8.5, "area": "district", "description": "1-sentence why suited", '
                '"tags": ["pool", "central"], "url": "full booking.com URL"}'
            ),
            expected_output="JSON array of 3-5 hotel objects with url field",
            agent=self.hotel_researcher(),
            async_execution=True,
        )

        # Separate Agent instances for parallel async activity + attraction tasks
        activities_agent = Agent(
            config=self.agents_config['attractions_researcher'],
            tools=[self.tripadvisor_search, self.tripadvisor_details, self.weather_tool],
            verbose=True,
        )
        attractions_agent = Agent(
            config=self.agents_config['attractions_researcher'],
            tools=[self.tripadvisor_search, self.tripadvisor_details],
            verbose=True,
        )

        activity_task = Task(
            description=(
                f"Research 4-6 ACTIVITIES (experiences/things to DO) in {destination} "
                f"for {days} days starting {start_date}."
                f"{profile_hint}"
                f"{_dkb_hint(['activities', 'weather_patterns', 'tips'])}\n\n"
                "ACTIVITIES = tours, cooking classes, kayaking, cyclo rides, boat trips, "
                "street food tours, bike rides, workshops. NOT temples or museums — those are attractions.\n\n"
                f"SEASON FILTER: Use {start_date} month + Vietnamese season knowledge to exclude "
                "activities unsuitable for that season. If trip starts within 14 days, "
                "call OpenWeather once to verify.\n\n"
                "TOOL CALL PLAN:\n"
                f"1. TripAdvisor Location Search — category 'attractions', "
                f"search_query 'tour experience activity {destination}', language 'en'.\n"
                "2. TripAdvisor Location Details — top 5-6 results. Extract web_url. NO reviews.\n\n"
                "Output a JSON array (no preamble, no code fences), each item:\n"
                '{"id": "act1", "type": "activity", "name": "...", '
                '"description": "what it involves + why worth doing", "price": "~$X per person", '
                '"area": "pickup area or district", "tags": ["outdoor", "cultural"], '
                '"duration_hours": 3.0, "season_note": "best Oct-Apr", '
                '"url": "tripadvisor web_url from details"}'
            ),
            expected_output="JSON array of 4-6 activity objects with season_note and url fields",
            agent=activities_agent,
            async_execution=True,
        )

        attraction_task = Task(
            description=(
                f"Research 5-8 ATTRACTIONS (places to GO/SEE) in {destination}."
                f"{profile_hint}"
                f"{_dkb_hint(['attractions', 'weather_patterns', 'tips'])}\n\n"
                "ATTRACTIONS = temples, pagodas, museums, beaches, markets, old towns, "
                "viewpoints, historical sites, natural landmarks. NOT tours or experiences.\n\n"
                "TOOL CALL PLAN:\n"
                f"1. TripAdvisor Location Search — category 'attractions', "
                f"search_query 'landmarks sights {destination}', language 'en'.\n"
                "2. TripAdvisor Location Details — top 6-7 results. Extract web_url. NO reviews.\n\n"
                "Output a JSON array (no preamble, no code fences), each item:\n"
                '{"id": "atr1", "type": "attraction", "name": "...", '
                '"description": "what it is + why worth visiting", '
                '"price": "Free | ~$X entry fee", "area": "district", '
                '"tags": ["temple", "historical"], "duration_hours": 1.5, '
                '"url": "tripadvisor web_url from details"}'
            ),
            expected_output="JSON array of 5-8 attraction objects with url fields",
            agent=attractions_agent,
            async_execution=True,
        )

        restaurant_task = Task(
            description=(
                f"Research restaurants for every meal type in {destination} "
                f"({days} days, budget: {budget})."
                f"{_dkb_hint(['cuisine', 'tips'])}\n\n"
                f"Cover {days * 3} meal slots total (breakfast + lunch + dinner per day).\n\n"
                "WORKFLOW:\n"
                f"1. Serper search: 'signature dishes of {destination}' — identify top 5-8 dishes.\n"
                "2. For each dish, Serper search: "
                f"'best [dish] restaurant {destination}' — note top 2-3 spots.\n"
                "3. TripAdvisor Location Search: category 'restaurants', "
                f"search_query 'restaurant {destination}', language 'en'.\n"
                "   TripAdvisor Location Details: top 4-5 results. Extract web_url. NO reviews.\n\n"
                f"Output structured markdown grouped by meal type. Each entry must include: "
                f"name, cuisine, price range ({currency}), neighborhood/area, must-try dish, url."
            ),
            expected_output="Markdown restaurant brief grouped by Breakfast/Lunch/Dinner with URLs",
            agent=self.restaurant_researcher(),
            async_execution=True,
        )

        # flight_task is NOT in synthesizer context — multi-line markdown embedding
        # breaks json.loads. Orchestrator injects flight_brief directly from
        # _flight_task.output.raw after kickoff.
        synth_context = [hotel_task, activity_task, attraction_task, restaurant_task]

        synthesize_task = Task(
            description=(
                f"Merge the discovery research outputs into a single DiscoveryResult JSON.\n\n"
                "Inputs:\n"
                "  - hotel_task: JSON array of hotel cards\n"
                "  - activity_task: JSON array of activity cards\n"
                "  - attraction_task: JSON array of attraction cards\n"
                "  - restaurant_task: markdown restaurant brief\n\n"
                "Fix any malformed JSON. Preserve all url fields.\n"
                "Ensure types: hotel/activity/attraction.\n\n"
                "Output EXACTLY this JSON structure (no preamble, no code fences):\n"
                "{\n"
                f'  "destination": "{destination}",\n'
                '  "hotels": [<hotel array>],\n'
                '  "activities": [<activity array>],\n'
                '  "attractions": [<attraction array>],\n'
                '  "restaurant_brief": "<full markdown from restaurant_task as a JSON string>"\n'
                "}"
            ),
            expected_output=(
                "DiscoveryResult JSON with destination, hotels, activities, "
                "attractions, and restaurant_brief"
            ),
            agent=self.research_synthesizer(),
            context=synth_context,
        )

        parallel_tasks = [hotel_task, activity_task, attraction_task, restaurant_task]
        if flight_task:
            parallel_tasks.insert(0, flight_task)

        all_agents = [
            self.hotel_researcher(),
            self.restaurant_researcher(),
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
