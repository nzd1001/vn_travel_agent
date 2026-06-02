# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

This repository is a master thesis of a DSAI student
## Commands

```bash
# Install dependencies (uses uv via crewai)
crewai install

# Run the Streamlit web app (primary interface)
uv run streamlit run app.py

# Run the FastAPI backend (port 8000)
run_api          # or: uvicorn ai_travel_agent.api.server:app --reload

# Run the React frontend (port 3001) — from the app/ directory
cd app && npm start

# Run the crew from the CLI (non-interactive, outputs files to exports/)
run_crew          # or: python -m ai_travel_agent.main

# Run unit/wiring tests (pytest)
uv run pytest test/

# CrewAI training / replay / test
train             # args: <n_iterations> <output_filename>
replay            # args: <task_id>
test              # args: <n_iterations> <eval_llm>

# Ad-hoc API key validation scripts (not a test suite)
python test/test_serper_key.py
python test/test_openweather_endpoint.py
python test/goong/test_autocomplete_endpoint.py
python test/test_tripadvisor_key.py
python test_agoda_api.py
```

## Environment Variables

Required in `.env`:

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | GPT-4o (LLM for all agents and chat assistant) |
| `SERPER_API_KEY` | Google search via Serper (optional — crew degrades gracefully if missing/invalid) |
| `OPENWEATHER_KEY` | OpenWeather Assistant API for weather-aware planning |
| `GOONG_KEY` | Goong Maps API (geocoding, routing tools) |
| `TRIPADVISOR_API_KEY` | TripAdvisor Content API for location search, details, reviews, and photos |
| `RAPID_API_KEY` | Booking.com via RapidAPI for hotel search, details, and flights |
| `SERPAPI_KEY` | SerpAPI Google Maps search for HITL card enrichment (optional — gracefully skipped if absent) |
| `JWT_SECRET_KEY` | (optional) Secret for signing JWTs — defaults to a dev placeholder if absent |
| `DATABASE_URL` | (optional) SQLAlchemy DB URL — defaults to `sqlite:///data/travel_agent.db` |
| `LANGFUSE_PUBLIC_KEY` | (optional) Langfuse tracing via OpenLit — disabled if absent |
| `LANGFUSE_SECRET_KEY` | (optional) Langfuse tracing via OpenLit — disabled if absent |

## Architecture

The project has three frontends that share the same CrewAI backend:

- **`app.py`** — Streamlit web UI with chat interface, session memory, and ZIP download
- **`app/`** — React SPA (port 3001) with chat-to-plan flow, itinerary viewer, and map. Proxies API calls to the FastAPI backend.
- **`src/ai_travel_agent/main.py`** — CLI entry point; hardcoded example inputs, useful for quick testing

### FastAPI Backend (`src/ai_travel_agent/api/`)

Serves the React frontend at `http://localhost:8000`. Key modules:

- **`server.py`** — FastAPI app with CORS for `localhost:3001`. Calls `init_db()` on startup. Endpoints:
  - `GET /api/health` — liveness check
  - `POST /api/chat` — conversational assistant (`chat_agent.py`). Accepts optional `session_id`, `itinerary`, and `trip_id`. Persists messages to DB for logged-in users. Loads enriched user context via `UserMemoryStore` (including `inferred_profile`). Injects agent traces into chat context if `trip_id` provided. On `ready_to_plan`, calls `update_stated_from_conversation()` + `reconcile_profile()` + `upsert_inferred_profile()` to update stated/resolved preference layers. Returns `ready_to_plan`, `trip_info`, and optionally `modification_requested` + `modification_request`.
  - `GET /api/sessions/{session_id}` — returns messages for a session (for state restore on reload)
  - `POST /api/plan/start` — kicks off legacy CrewAI pipeline in a background thread; returns `trip_id`
  - `GET /api/plan/{trip_id}/stream` — SSE stream polling legacy job status (heartbeat every 3s, emits `complete`/`error`)
  - `POST /api/plan/{trip_id}/modify` — starts a modification mini-crew in a background thread; returns `modify_id`
  - `GET /api/plan/{trip_id}/modify/{modify_id}/stream` — SSE stream for modification status; emits `complete` with updated `itinerary_json` and `itinerary`
  - `GET /api/plan/{trip_id}/download/zip` — returns ZIP of `travel_itinerary.md`, `calendar_events.txt`, and `.ics`
  - `GET /api/plan/{trip_id}/download/pdf` — returns PDF of the itinerary via `pdf_generator.py`
  - `GET /api/photos?q=<place>` — fetches a TripAdvisor photo URL for a place name; in-process cache
  - **Orchestrator endpoints** (new two-phase flow):
    - `POST /api/orchestrate/start` — starts discovery phase via `TravelOrchestrator`; returns server-assigned `trip_id`
    - `GET /api/orchestrate/{trip_id}/stream` — SSE stream; emits `status`, `hitl_checkpoint` (with `discovery_result`), `complete`, or `error`
    - `POST /api/orchestrate/{trip_id}/preferences` — submits HITL `PreferencePacket`; unblocks targeted planning
    - `GET /api/orchestrate/{trip_id}/status` — REST poll; returns job status + `discovery_result` / `result` / `error`
    - `GET /api/orchestrate/{trip_id}/traces` — returns all agent traces for the trip
    - `POST /api/orchestrate/{trip_id}/modify` — starts modification mini-crew; updates result in `plan_jobs` DB
    - `GET /api/orchestrate/{trip_id}/modify/{modify_id}/stream` — SSE stream for orchestrated modification
- **`auth.py`** — JWT auth router (prefix `/api/auth`). Endpoints: `POST /register`, `POST /login`, `GET /me`. Uses HS256 JWTs (30-day expiry). Passwords hashed via `user_repo`.
- **`deps.py`** — `get_optional_user` FastAPI dependency: extracts user ID from Bearer token if present, returns `None` for unauthenticated requests.
- **`chat_agent.py`** — GPT-4o chat assistant named "Hành Trình AI". Uses OpenAI function-calling tools (`confirm_trip_ready`, `request_modification`) to signal when to plan or when user wants to modify the itinerary. Returns `ready_to_plan=True`/`modification_requested=True` with structured request objects.
- **`models.py`** — Pydantic models: `Message`, `ChatRequest` (now includes `trip_id`), `ChatResponse`, `TripInfo`, `ModificationRequest`, `ModifyPlanRequest`, `PlanRequest`
- **`orchestrator.py`** — `TravelOrchestrator` class (singleton `orchestrator`). Owns full trip lifecycle: `start()` kicks off discovery crew in background thread; `submit_preferences()` accepts HITL `PreferencePacket` and kicks off targeted planning; `get_job()` reads from `plan_jobs` DB. No in-memory state — all state in Postgres. Writes agent traces post-crew. Reads/writes DKB cache per destination. Calls `UserMemoryStore.save_trip()` and `save_place_interactions()` after planning.
- **`orchestrator_models.py`** — Pydantic models for orchestrator layer: `TaskPacket` (destination, days, start_date, budget, people, interests, accommodation, special_requests, language), `HitlCard` (id, type, name, description, price, rating, area, tags, duration_hours, season_note, url), `DiscoveryResult` (hotels, activities, attractions, restaurant_brief), `PreferenceEntry` (id, name, preference, notes), `PreferencePacket` (hotels, activities, attractions, general_notes — has `to_prompt_str()`), `OrchestrateStartRequest`, `OrchestratePreferencesRequest`
- **`itinerary_schema.py`** — Pydantic schema for structured itinerary JSON: `ItineraryJSON`, `Day`, `Section`, `Activity`, `Accommodation`, `CostSummary`. Used as `output_pydantic` on the planner task and for modification output validation.
- **`itinerary_utils.py`** — `extract_day_section(itinerary, day)` helper: extracts a single `## Day N` block from markdown by regex.
- **`preferences.py`** — Three-tier preference framework:
  - `format_user_profile()` — builds profile string injected into chat context
  - `extract_preferences_from_trip()` — calls GPT-4o after planning to extract initial `deduced_preferences` + `exemplars`
  - `extract_initial_behavioral()` — first-time behavioral extraction from place interactions using `PREFERENCE_TAGS` with confidence scoring
  - `merge_behavioral()` — delta update: reinforces repeated patterns, weakens contradictions across trips
  - `reconcile_profile()` — pure-logic merge of behavioral + stated corrections → resolved profile (no LLM)
  - `update_stated_from_conversation()` — extract stated preference corrections from chat messages
- **`preference_tags.py`** — Canonical vocabulary for preference tagging. Exports `PREFERENCE_TAGS` (dict with 6 categories: accommodation, food, activity, environment, avoid, pace_style; 62 total tags), `FLAT_TAG_LIST`, `FLAT_TAG_STR`. Used by `preferences.py` for structured extraction and confidence scoring.
- **`pdf_generator.py`** — PDF generation for travel itineraries via fpdf2. Exports `generate_pdf_from_itinerary()`. Full Unicode/Vietnamese support via system font detection (Arial/DejaVu/Liberation). Called by `GET /api/plan/{trip_id}/download/pdf`.
- **`trip_store.py`** — Thread-safe in-memory store (`TripStore`) for legacy `/api/plan/*` endpoints. Still used by modification jobs (both legacy and orchestrated paths share `trip_store` for modification state).

### Database (`src/ai_travel_agent/db/`)

SQLite via SQLAlchemy (dev). Supabase Postgres target (production). DB file: `data/travel_agent.db` (auto-created). Override with `DATABASE_URL`.

#### SQLAlchemy ORM models (`models.py`)

- **`User`** (id, email, name, password_hash, avatar_url, preferences_json, inferred_profile_json, created_at, updated_at)
- **`ChatSession`** (id, user_id, created_at)
- **`ChatMessage`** (id, session_id, role, content, created_at)

#### Raw-SQL tables (Supabase migrations — not in ORM models)

- **`plan_jobs`** — orchestrator job state: id, user_id, destination, days, start_date, task_packet_json, preference_packet_json, discovery_result_json, result_json, status (`pending`→`research_r1`→`hitl_wait`→`planning`→`complete`/`error`), error, created_at, updated_at
- **`agent_traces`** — per-agent decision log: id, job_id, agent_name, options_considered (jsonb), filtered_out (jsonb), selected (jsonb), reasoning, confidence, created_at
- **`trips`** — completed trip records: id, user_id, session_id, destination, days, start_date, budget, itinerary_json (jsonb), itinerary_md, created_at
- **`trip_embeddings`** — pgvector embeddings of trip summaries: id, trip_id, user_id, text_chunk, embedding (vector), created_at
- **`place_interactions`** — HITL reactions per user: id, user_id, trip_id, destination, place_name, place_type, reaction (`must_have`|`interested`|`rejected`), notes, created_at
- **`destination_knowledge`** — DKB structured cache: id, destination (ASCII-normalized), category, content_json (jsonb), source, expires_at, created_at, updated_at, fetch_count. Unique on (destination, category).
- **`destination_embeddings`** — DKB semantic vectors: id, destination, category, text_chunk, embedding (vector), source, expires_at, created_at
- **`user_preferences`** — behavioral preference store (raw SQL, Supabase): id, user_id, inferred_profile (jsonb), last_extracted_at. Keyed by user_id. Written by `upsert_inferred_profile()`, read by `get_inferred_profile()`.

#### Repos and stores

- **`database.py`** — `engine`, `SessionLocal`, `Base`, `init_db()`. `init_db()` drops and recreates ORM tables if schema is stale.
- **`user_repo.py`** — CRUD helpers: `create_user`, `get_user_by_email`, `get_user_by_id`, `verify_password`, `create_session`, `save_message`, `get_recent_messages`, `update_preferences`, `upsert_inferred_profile` (upserts to `user_preferences` raw-SQL table), `get_inferred_profile` (reads from same; returns `{}` if absent).
- **`plan_job_repo.py`** — CRUD for `plan_jobs`: `create_job`, `update_status`, `set_discovery_result`, `set_preference_packet`, `set_result`, `set_error`, `get_job`, `update_result_itinerary`.
- **`agent_trace_repo.py`** — `write_trace`, `get_traces_for_job`, `extract_trace_from_output` (parses `---TRACE---` JSON block or falls back to bullet heuristic).
- **`dkb_store.py`** — `DKBStore`: cache-aside store for destination knowledge. `lookup()` exact structured read; `semantic_search()` pgvector similarity; `get_destination_context()` pre-fetch all categories for a destination; `write()` upserts structured row + embeds text via OpenAI ada-002. ASCII-normalizes destination names so diacritics match.
- **`dkb_constants.py`** — `TTL_BY_CATEGORY` (dict of category → TTL days), `CATEGORIES` list, `SEMANTIC_SCORE_THRESHOLD = 0.75`.
- **`user_memory.py`** — `UserMemoryStore`: `get_user_context()` loads preferences + past trips + place history + `inferred_profile`; `format_context_for_prompt()` builds enriched profile string (includes resolved behavioral profile); `get_session_messages()` loads chat history; `save_trip()` inserts into `trips` + embeds summary; `save_place_interactions()` persists HITL reactions to `place_interactions`; `rebuild_inferred_profile()` calls `extract_initial_behavioral()` / `merge_behavioral()` + `upsert_inferred_profile()` after each completed trip.

### React Frontend (`app/src/`)

Built with Create React App on port 3001. Key components:

- **`App.jsx`** — top-level router (`BrowserRouter`). Routes: `/` (HomePage), `/login` (LoginPage), `/chat/:tripId` (ChatPage wrapped in AuthGuard). Wildcard redirects to `/`.
- **`pages/ChatPage.jsx`** — main page; drives the chat → confirm → plan → modify flow via `useChat` hook
- **`pages/HomePage.jsx`** — landing page
- **`pages/LoginPage.jsx`** — login/signup page with mode toggle. Validates name (2+ chars), email, password (6+ chars). Calls `login()` / `register()` from `useAuth`. Redirects to home on success.
- **`components/AuthGuard.jsx`** — route protection wrapper; redirects unauthenticated users to `/login`.
- **`components/PlanView.jsx`** — renders completed itinerary with tabbed `ItineraryView` and `MapView`. Shows `modifyStatus` overlay on the map panel while a modification is running.
- **`components/ItineraryView.jsx`** / **`ItineraryView.css`** — tabbed day-by-day itinerary with activity cards and TripAdvisor photos. Prefers `itineraryJson` (structured) over markdown parsing via `parseItinerary`. Shows accommodation card with hotel photo.
- **`components/HITLCheckpoint.jsx`** / **`HITLCheckpoint.css`** — HITL checkpoint shown between discovery and planning phases. Hotel panel: single-select radio style. Activity/Attraction panels: multi-react (must_have / interested / rejected) with per-card notes. Confirm button disabled until hotel selected + at least one activity and attraction reacted to. Emits `PreferencePacket`-shaped object via `onSubmit`.
- **`components/ModifyCheckpoint.jsx`** / **`ModifyCheckpoint.css`** — option picker shown during modification flow; single-select card grid.
- **`components/ChatInput.jsx`**, **`ChatMessage.jsx`**, **`TripCard.jsx`**, **`MapView.jsx`** — UI primitives
- **`hooks/useChat.js`** — manages chat messages, `POST /api/chat` calls, plan confirmation flow, and modification flow (`isModifying`, `modifyStatus`). Accepts `userId` for per-user localStorage scoping.
- **`hooks/useTrips.js`** — manages plan start and SSE streaming
- **`hooks/useAuth.js`** — auth state; `getStoredToken()` used by `api.js` to attach Bearer tokens
- **`utils/api.js`** — fetch helpers: `sendChatMessage`, `startPlanning`, `streamPlanning`, `startModification`, `streamModification`, `getDownloadUrl`, `getPlacePhoto`. All mutating calls include `Authorization: Bearer <token>` via `authHeaders()`.
- **`utils/parseItinerary.js`** — parses raw markdown itinerary into structured day/activity objects (fallback when `itineraryJson` is unavailable)
- **`utils/storage.js`** — localStorage helpers for persisting conversation state (messages, itinerary, itinerary_json, phase) keyed by userId + tripId

### CrewAI Pipeline (`src/ai_travel_agent/`)

Two crew modes: legacy full crew (6 agents, `crew.py`) and new two-phase orchestrated crews.

#### Legacy full crew (`AiTravelAgent.crew()`)

Seven agents defined in `config/agents.yaml`. First research tasks run in **parallel** (`async_execution=True`); subsequent tasks sequential.

1. **`hotel_researcher`** — Uses three `BookingTool`s to research hotels and accommodation options.
2. **`restaurant_researcher`** — Uses three `TripAdvisorTool`s + `SerpApiMapsSearchTool` + optional `SerperDevTool` to research signature dishes and top eateries.
3. **`attractions_researcher`** — Uses three `TripAdvisorTool`s + `OpenWeatherAssistantTool` + optional `SerperDevTool` to research attractions and weather.
4. **`flight_researcher`** — Uses `FlightSearchTool` to search Booking.com Flights API. Only included when `needs_flight=True` (origin city provided).
5. **`research_synthesizer`** — No tools. Merges parallel research reports into a single structured brief.
6. **`location_geocoder`** — Uses `GoongGeocodeTool` + optional `SerperDevTool` to geocode every named location.
7. **`itinerary_planner`** — Uses `OpenWeatherAssistantTool` + `GoongDistanceMatrixTool` + `GoongTripOptimizationTool`. Produces final itinerary as JSON matching `ItineraryJSON` schema, saved to `exports/travel_itinerary.json`.

#### Discovery crew (`AiTravelAgent.discovery_crew()`)

Round 1 light research. Accepts `needs_flight: bool` (derived from `origin_city` in `TaskPacket`). Runs hotel_researcher + restaurant_researcher + attractions_researcher in parallel; also runs flight_researcher in parallel when `needs_flight=True`. Output is a `DiscoveryResult` JSON (hotels/activities/attractions/restaurant_brief, optional flights) for HITL cards. Checks DKB cache first; writes back to DKB after. Task definitions may use `config/discovery_task2.yaml` for stricter structured-output constraints.

#### Targeted crew (`AiTravelAgent.targeted_crew()`)

Round 2 deep research + planning after HITL. Receives `discovery_json` (raw Round 1 result) + `pref_str` (formatted `PreferencePacket`). Runs research_synthesizer → location_geocoder → itinerary_planner.

#### Modification Mini-Crew (`AiTravelAgent.modification_crew()`)

Assembles a targeted 1-2 agent crew to apply a single change to an existing itinerary:

- `hotel` change → `hotel_researcher` + `itinerary_planner`
- `restaurant` change → `restaurant_researcher` + `itinerary_planner`
- `activity` change → `attractions_researcher` + `itinerary_planner`
- `schedule`/`general` → `itinerary_planner` only

Task definitions (descriptions, expected outputs, agent assignments, context dependencies) live in `config/tasks.yaml`.

#### Agent Traces

Each crew task optionally emits a `---TRACE---` JSON block in its output with keys: `options_considered`, `filtered_out`, `selected`, `reasoning`, `confidence`. `extract_trace_from_output()` parses this; falls back to bullet-list heuristics. Traces stored in `agent_traces` table and surfaced to chat agent via `GET /api/orchestrate/{trip_id}/traces`.

### Custom Tools (`src/ai_travel_agent/tools/`)

- **`custom_tool.py`** — Two tools:
  - `OpenWeatherAssistantTool` — calls `https://api.openweathermap.org/assistant/session` with a natural-language prompt
  - `CalendarGeneratorTool` — parses structured event text and writes an `.ics` file to `exports/<destination>_itinerary.ics`
- **`goong_tool.py`** — Six tools wrapping Goong Maps REST API v2: autocomplete, forward geocode, reverse geocode, place detail, distance matrix, trip optimization. All share `GoongApiClient` for auth and HTTP. Note: Goong may return 403/1010 with default urllib user-agent; the client sends `User-Agent: curl/8.0.1` to work around this.
- **`tripadvisor_tool.py`** — Four tools wrapping TripAdvisor Content API v1: `TripAdvisorSearchTool`, `TripAdvisorDetailsTool`, `TripAdvisorReviewsTool`, `TripAdvisorPhotosTool`. All share `TripAdvisorApiClient`. Vietnamese destination queries should use diacritics in `search_query` but strip them from `address` (handled automatically by `_strip_diacritics`).
- **`booking_tool.py`** — Three tools wrapping Booking.com API via RapidAPI (`RAPID_API_KEY`): `BookingSearchLocationsTool` (resolve dest_id), `BookingSearchHotelsTool` (v2 hotel search with price/star filters), `BookingHotelDetailsTool` (v2 hotel details). All share `BookingApiClient`. Same user-agent workaround as Goong.
- **`flight_tool.py`** — `FlightSearchTool` wrapping Booking.com Flights API via RapidAPI. Supports one-way and round-trip, multiple cabin classes. Returns structured offer summaries (airline, duration, stops, luggage, price, booking deep-link). Used by `flight_researcher` agent when `needs_flight=True`.
- **`serpapi_maps.py`** — `SerpApiMapsSearchTool` + low-level `serpapi_maps_search()` helper. Searches Google Maps via SerpAPI (`SERPAPI_KEY`). Returns place data with ratings, reviews, address, hours, price_level, thumbnails. Used by `restaurant_researcher` in the legacy crew and by `orchestrator.py` for HITL card photo/rating enrichment fallback when TripAdvisor unavailable.

### Serper Availability Check

`crew.py` validates the Serper key before building the crew (HTTP POST to Serper with a test query). If it returns 401/403, `SerperDevTool` is omitted silently so the crew still runs without web search.

### Tracing (`src/ai_travel_agent/tracing.py`)

`setup_tracing()` initialises OpenLit to export traces to Langfuse via OTEL. It is a no-op if `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are absent. Currently commented out in `server.py` — uncomment the two lines at the top of `server.py` to enable.

### Output Files

The FastAPI pipeline writes to `exports/` in the working directory:

- `travel_itinerary.json` — primary output; structured `ItineraryJSON` from the planner task
- `travel_itinerary.md` — generated from the JSON by `itinerary_json_to_markdown()` in `server.py`
- `calendar_events.txt` — calendar event text
- `<destination>_itinerary.ics` — importable calendar file

All four files are bundled into `travel_package.zip` for download.

### Knowledge

`knowledge/user_preference.txt` is a CrewAI knowledge file injected into agents at runtime with user profile context (name, role, location).

### User Preference System

Three-tier framework implemented in `preferences.py` + `preference_tags.py`:

| Tier | Source | Function |
| --- | --- | --- |
| **behavioral** | HITL reactions + place interactions | `extract_initial_behavioral()` / `merge_behavioral()` |
| **stated** | Explicit chat corrections | `update_stated_from_conversation()` |
| **resolved** | Merge of both (no LLM) | `reconcile_profile()` |

The resolved profile is stored in the `user_preferences` raw-SQL table (via `upsert_inferred_profile()`) and injected into the chat agent via `inferred_profile` parameter. `UserMemoryStore.rebuild_inferred_profile()` is called after each completed trip to update behavioral layer.

Legacy `extract_preferences_from_trip()` still runs post-plan and stores `deduced_preferences` + `exemplars` in `User.preferences_json`.

### Tests

`test/` contains two kinds of files:

- **Unit/wiring tests** — run with `pytest`, no real API keys needed:
  - `test_tool_wiring.py`, `test_goong_tool_unit.py`, `test_tripadvisor_tool_unit.py` — tool wiring
  - `test_itinerary_utils_unit.py` — `extract_day_section()` unit tests
  - `test_modification_crew_unit.py` — modification crew assembly logic
  - `test_chat_agent_modification_unit.py` — chat agent modification tool-call handling
  - `test_db_models.py` — SQLAlchemy ORM model creation and defaults
  - `test_user_repo.py` — CRUD tests for `user_repo` (create, read, password hash, session, messages)
  - `test_auth_jwt.py` — JWT roundtrip (encode user ID → decode → verify)
  - `api/test_chat_agent.py`, `api/test_server.py` — FastAPI endpoint tests via `TestClient`
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
