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
| `LANGSMITH_API_KEY` | (optional) LangSmith tracing — disabled if absent |
| `LANGCHAIN_TRACING_V2` | Set `true` to enable LangSmith tracing |
| `LANGCHAIN_PROJECT` | LangSmith project name, e.g. `vn-travel-agent` |

## Architecture

The project has three frontends that share the same LangGraph backend:

- **`app.py`** — Streamlit web UI with chat interface, session memory, and ZIP download
- **`app/`** — React SPA (port 3001) with chat-to-plan flow, itinerary viewer, and map. Proxies API calls to the FastAPI backend.
- **`src/ai_travel_agent/main.py`** — CLI entry point; hardcoded example inputs, useful for quick testing

### FastAPI Backend (`src/ai_travel_agent/api/`)

Serves the React frontend at `http://localhost:8000`. On startup: `init_db()` + compiles LangGraph graph with `AsyncPostgresSaver` checkpointer.

- **`server.py`** — FastAPI app with CORS for `localhost:3001`. Key endpoints:
  - `GET /api/health` — liveness check
  - `POST /api/chat` — conversational assistant (`chat_agent.py`). Accepts optional `session_id`, `itinerary`, `trip_id`. On `ready_to_plan`, updates stated/resolved preference layers. Returns `ready_to_plan`, `trip_info`, optionally `modification_requested` + `modification_request`.
  - `GET /api/sessions/{session_id}` — returns messages for session state restore
  - `GET /api/photos?q=<place>` — Google Maps photo URL via SerpAPI; in-process cache
  - **LangGraph endpoints (primary — used by React frontend):**
    - `POST /api/langgraph/start` — creates `plan_jobs` row, stores `task_packet`, returns `trip_id`
    - `GET /api/langgraph/{trip_id}/stream` — SSE stream. Phase 1: runs graph → `interrupt()` → emits `hitl_checkpoint`. Phase 2 (after preferences): `Command(resume=...)` → planning → emits `complete`. Events: `{type: "status", node}`, `{type: "tool_call", tool}`, `{type: "heartbeat"}` (15s keepalive), `{type: "hitl_checkpoint", discovery_result}`, `{type: "complete", itinerary_json, itinerary}`, `{type: "error", error}`.
    - `POST /api/langgraph/{trip_id}/preferences` — stores `PreferencePacket` in `plan_jobs`; frontend reconnects to stream to resume
    - `GET /api/langgraph/{trip_id}/download/zip` — ZIP (itinerary.md + itinerary.json) from `plan_jobs.result_json`
    - `GET /api/langgraph/{trip_id}/download/pdf` — PDF via `pdf_generator.py` from `plan_jobs.result_json`
  - **Legacy endpoints (kept for compatibility, pending deletion):**
    - `POST /api/plan/start`, `GET /api/plan/{trip_id}/stream` — old CrewAI pipeline
    - `POST /api/orchestrate/start`, `GET /api/orchestrate/{trip_id}/stream`, `POST /api/orchestrate/{trip_id}/preferences` — old orchestrator
    - `POST /api/orchestrate/{trip_id}/modify`, `GET /api/orchestrate/{trip_id}/modify/{modify_id}/stream` — modification (now uses LangGraph `build_modification_graph()` internally)
- **`auth.py`** — JWT auth router (prefix `/api/auth`). Endpoints: `POST /register`, `POST /login`, `GET /me`. HS256 JWTs (30-day expiry).
- **`deps.py`** — `get_optional_user` dependency: Bearer token → user ID or `None`.
- **`chat_agent.py`** — GPT-4o chat assistant "Hành Trình AI". Function-calling tools: `confirm_trip_ready`, `request_modification`. Returns `ready_to_plan=True` / `modification_requested=True`.
- **`models.py`** — `TripInfo`, `ModificationRequest`, `ModifyPlanRequest`, `ChatRequest`, `ChatResponse`.
- **`orchestrator_models.py`** — `TaskPacket`, `HitlCard`, `DiscoveryResult`, `PreferenceEntry`, `PreferencePacket`. Used by synthesizer and HITL checkpoint nodes.
- **`itinerary_schema.py`** — `ItineraryJSON`, `Day`, `Section`, `Activity`, `Accommodation`, `CostSummary`. Used as `with_structured_output` target in `planner_node`.
- **`itinerary_utils.py`** — `extract_day_section()`, `itinerary_json_to_markdown()`.
- **`preferences.py`** — Three-tier preference framework: `extract_initial_behavioral()`, `merge_behavioral()`, `reconcile_profile()`, `update_stated_from_conversation()`.
- **`preference_tags.py`** — `PREFERENCE_TAGS` (6 categories, 62 tags). Used by `preferences.py`.
- **`pdf_generator.py`** — PDF via fpdf2. Full Unicode/Vietnamese. Called by download endpoints.
- **`trip_store.py`** — In-memory store for legacy modification jobs.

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

### LangGraph Pipeline (`src/ai_travel_agent/graph/`)

Replaces the old CrewAI crew system. Single `StateGraph[TravelState]` with `AsyncPostgresSaver` checkpointer.

#### Graph flow

```
START
  → context_extractor        # gpt-4o-mini; splits task_packet into per-agent context strings
  → [parallel Send]:
      hotel_researcher        # Booking.com tools → HotelResearchResult (Pydantic)
      activity_researcher     # SerpAPI maps → ActivityResearchResult (Pydantic)
      attraction_researcher   # SerpAPI maps → AttractionResearchResult (Pydantic)
      flight_researcher       # FlightSearch → FlightResearchResult (only if origin_city set)
  → synthesizer               # with_structured_output(DiscoveryResult); 3-attempt retry
  → hitl_checkpoint           # interrupt() — graph pauses; SerpAPI enrichment; frontend shows cards
  → geocode_hotel             # Goong geocode (pure Python); 3-tier fallback
  → ilp_optimizer             # OR-Tools MIP; assigns attractions to day/slot pairs
  → restaurant                # SerpAPI → RestaurantResearchResult (Pydantic)
  → planner                   # gpt-5.1; with_structured_output(ItineraryJSON); 3-attempt retry
  → finalize                  # inject coords + Goong travel times + restaurant media + save trip
END
```

#### Modification mini-graph

`build_modification_graph()` — routes by `modification.what`:
- `hotel` / `restaurant` / `activity` → optional researcher node → `modification_planner`
- `schedule` / `general` → `modification_planner` directly

#### Node pattern (all researcher nodes)

Two-step equivalent to CrewAI's `output_json`:
1. ReAct loop (`run_react_loop`) — tool calls until LLM stops requesting tools
2. `with_structured_output(PydanticSchema)` extraction — enforces output schema

#### Key modules

- **`graph/state.py`** — `TravelState` TypedDict. Fields: `task_packet`, `user_id`, `trip_id`; context strings (`hotel_context`, `activity_context`, `restaurant_context`, `flight_context`, `planner_context`); researcher outputs (`hotel_result`, `activity_result`, `attraction_result`, `flight_result`); planning outputs (`hotel_name`, `hotel_lat/lng`, `ilp_skeleton`, `evening_pool`, `restaurant_result`, `itinerary_json`, `itinerary_md`); HITL fields (`discovery_result`, `preference_packet`).
- **`graph/graphs.py`** — `build_travel_graph()`, `build_modification_graph()`.
- **`graph/checkpointer.py`** — `get_checkpointer()`: `AsyncPostgresSaver` (Supabase prod) or `AsyncSqliteSaver` (`data/lg_checkpoints.db` dev).
- **`graph/prompts.py`** — `get_agent_prompt(name)`: loads `config/agents.yaml` → combined system prompt (role + goal + backstory).
- **`graph/schemas.py`** — Pydantic output schemas: `HotelResearchResult`, `ActivityResearchResult`, `AttractionResearchResult`, `FlightResearchResult`, `RestaurantResearchResult`.
- **`graph/enrichment.py`** — SerpAPI photo/URL enrichment helpers (`enrich_hotel_urls`, `enrich_missing_urls`, `enrich_restaurant_urls`, `write_discovery_to_dkb`).
- **`graph/nodes/utils.py`** — `wrap_for_bind()` (converts CrewAI tools for `bind_tools()`), `bind_crewai_tools()`, `run_react_loop()`.
- **`graph/nodes/context_extractor.py`** — `context_extractor_node`: one LLM call before parallel researchers; splits `task_packet` into 5 targeted context strings.
- **`graph/nodes/researchers.py`** — hotel, activity, attraction, flight nodes. Each: ReAct loop + structured extraction.
- **`graph/nodes/synthesizer.py`** — `synthesizer_node` + `hitl_checkpoint_node` (SerpAPI enrichment + `interrupt()`).
- **`graph/nodes/planners.py`** — `geocode_hotel_node`, `ilp_optimizer_node`, `restaurant_node`, `planner_node`, `finalize_node` + all helper functions (`_inject_coords_from_skeleton`, `_inject_restaurant_media`, `_compute_daily_travel_times`, `_post_plan_saves`).

#### HITL two-phase flow

**Phase 1** (discovery):
`POST /api/langgraph/start` → `GET /api/langgraph/{id}/stream` → graph runs to `interrupt()` → emits `hitl_checkpoint` with `discovery_result` → SSE closes

**Phase 2** (planning):
`POST /api/langgraph/{id}/preferences` (stores `PreferencePacket`) → reconnect `GET /api/langgraph/{id}/stream` → `Command(resume=packet)` → graph resumes from `hitl_checkpoint` → planning nodes run → emits `complete`

Checkpointer stores full `TravelState` in Supabase between phases — survives server restarts.

#### Tracing

LangSmith auto-traces every node, LLM call, and tool call. Set `LANGSMITH_API_KEY`, `LANGCHAIN_TRACING_V2=true`, `LANGCHAIN_PROJECT=vn-travel-agent` in `.env`. No code changes required.

### Custom Tools (`src/ai_travel_agent/tools/`)

- **`custom_tool.py`** — Two tools:
  - `OpenWeatherAssistantTool` — calls `https://api.openweathermap.org/assistant/session` with a natural-language prompt
  - `CalendarGeneratorTool` — parses structured event text and writes an `.ics` file to `exports/<destination>_itinerary.ics`
- **`goong_tool.py`** — Six tools wrapping Goong Maps REST API v2: autocomplete, forward geocode, reverse geocode, place detail, distance matrix, trip optimization. All share `GoongApiClient` for auth and HTTP. Note: Goong may return 403/1010 with default urllib user-agent; the client sends `User-Agent: curl/8.0.1` to work around this.
- **`tripadvisor_tool.py`** — Four tools wrapping TripAdvisor Content API v1: `TripAdvisorSearchTool`, `TripAdvisorDetailsTool`, `TripAdvisorReviewsTool`, `TripAdvisorPhotosTool`. All share `TripAdvisorApiClient`. Vietnamese destination queries should use diacritics in `search_query` but strip them from `address` (handled automatically by `_strip_diacritics`).
- **`booking_tool.py`** — Three tools wrapping Booking.com API via RapidAPI (`RAPID_API_KEY`): `BookingSearchLocationsTool` (resolve dest_id), `BookingSearchHotelsTool` (v2 hotel search with price/star filters), `BookingHotelDetailsTool` (v2 hotel details). All share `BookingApiClient`. Same user-agent workaround as Goong.
- **`flight_tool.py`** — `FlightSearchTool` wrapping Booking.com Flights API via RapidAPI. Supports one-way and round-trip, multiple cabin classes. Returns structured offer summaries (airline, duration, stops, luggage, price, booking deep-link). Used by `flight_researcher` agent when `needs_flight=True`.
- **`serpapi_maps.py`** — `SerpApiMapsSearchTool` + low-level `serpapi_maps_search()` helper. Searches Google Maps via SerpAPI (`SERPAPI_KEY`). Returns place data with ratings, reviews, address, hours, price_level, thumbnails. Used by `restaurant_researcher` in the legacy crew and by `orchestrator.py` for HITL card photo/rating enrichment fallback when TripAdvisor unavailable.


### Output Files

`finalize_node` saves itinerary to `plan_jobs.result_json` in Postgres. Download endpoints serve ZIP (itinerary.md + itinerary.json) and PDF directly from that record.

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

- **Unit tests** — run with `pytest`, no real API keys needed:
  - `graph/test_utils.py` — `wrap_for_bind`, `bind_crewai_tools`, `run_react_loop`
  - `graph/test_researchers.py` — hotel, activity, attraction, flight node unit tests (mocked LLM)
  - `graph/test_synthesizer.py` — synthesizer structured extraction + fallback
  - `graph/test_planners.py` — geocode, ILP, restaurant, planner nodes
  - `graph/test_graphs.py` — graph compiles, node names, checkpointer factory
  - `graph/test_modification_graph.py` — modification graph routing + planner
  - `test_db_models.py`, `test_user_repo.py`, `test_auth_jwt.py`, `test_plan_job_repo.py` — DB layer
  - `api/test_server.py`, `api/test_langgraph_endpoints.py` — FastAPI endpoint tests via `TestClient`
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
- **End-to-end test script** — `test_graph_invoke.py`: runs full LangGraph pipeline with real API keys. Usage: `python test_graph_invoke.py` (default Hội An 2-day trip). Supports `--destination`, `--days`, `--origin` flags.
