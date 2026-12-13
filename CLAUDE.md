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

# Run unit/wiring tests (pytest)
uv run pytest test/

# Benchmark the LangGraph pipeline end-to-end (auto-resolves HITL; Claude judge + structural/grounding/efficiency metrics)
python scripts/run_benchmark.py    # --runs N, --conditions "Baseline A,Baseline B (LLM-ordering),Proposed System", --test-file, --out-csv, --no-grounding

# Analyze a benchmark CSV: summary tables, Wilcoxon paired tests, charts
python scripts/analyze_benchmark.py exports/benchmark/benchmark_results_<ts>.csv

# Seed the destination knowledge base (attractions/cuisines tables)
python scripts/seed_kb.py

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
| `ANTHROPIC_API_KEY` | Claude judge for benchmark evaluation (only needed to run `scripts/run_benchmark.py`) |
| `JUDGE_MODEL` | (optional) Judge model override — defaults to `claude-sonnet-4-6` |
| `JWT_SECRET_KEY` | (optional) Secret for signing JWTs — defaults to a dev placeholder if absent |
| `DATABASE_URL` | (optional) SQLAlchemy DB URL — defaults to `sqlite:///data/travel_agent.db` |
| `MEM0_DATABASE_URL` | (optional) Postgres URL for the Mem0 pgvector store — falls back to `DATABASE_URL`. Mem0 personalization is disabled if neither is a Postgres URL. |
| `LANGSMITH_API_KEY` | (optional) LangSmith tracing — disabled if absent |
| `LANGCHAIN_TRACING_V2` | Set `true` to enable LangSmith tracing |
| `LANGCHAIN_PROJECT` | LangSmith project name, e.g. `vn-travel-agent` |

## Architecture

The project has three frontends that share the same LangGraph backend:

- **`app.py`** — Streamlit web UI with chat interface, session memory, and ZIP download
- **`app/`** — React SPA (port 3001) with chat-to-plan flow, itinerary viewer, and map. Proxies API calls to the FastAPI backend.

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
  - **Modification endpoints** (LangGraph-backed via `build_modification_graph()`):
    - `POST /api/orchestrate/{trip_id}/modify` — loads completed `plan_jobs` row, runs the modification mini-graph in a background thread, tracks job in `trip_store`
    - `GET /api/orchestrate/{trip_id}/modify/{modify_id}/stream` — SSE poll on `trip_store` for the modification result
- **`auth.py`** — JWT auth router (prefix `/api/auth`). Endpoints: `POST /register`, `POST /login`, `GET /me`. HS256 JWTs (30-day expiry).
- **`deps.py`** — `get_optional_user` dependency: Bearer token → user ID or `None`.
- **`chat_agent.py`** — GPT-4o chat assistant "Hành Trình AI". Vietnam-only scope: declines foreign destinations and suggests Vietnamese alternatives without calling `confirm_trip_ready`. Collects `trip_type` (`full_days` vs `days_nights`) when `days > 1`; auto-set to `full_days` for 1-day trips. Function-calling tools: `confirm_trip_ready`, `request_modification`. Returns `ready_to_plan=True` / `modification_requested=True`.
- **`models.py`** — `TripInfo` (incl. `trip_type`: `full_days`|`days_nights`), `ModificationRequest`, `ModifyPlanRequest`, `ChatRequest`, `ChatResponse`.
- **`orchestrator_models.py`** — `TaskPacket` (incl. `trip_type`), `HitlCard` (incl. `address` — used for hotel geocoding), `DiscoveryResult`, `PreferenceEntry`, `PreferencePacket`. Used by synthesizer and HITL checkpoint nodes.
- **`itinerary_schema.py`** — `ItineraryJSON`, `Day`, `Section`, `Activity` (incl. `transit_note` — planner-filled "~X phút lái xe (Y km)" string sourced from backbone `travel_mins_from_prev`/`distance_km_from_prev`, null for hotel-based/fabricated stops), `Accommodation`, `CostSummary`. Used as `with_structured_output` target in `planner_node`.
- **`itinerary_utils.py`** — `extract_day_section()`, `itinerary_json_to_markdown()`.
- **`pdf_generator.py`** — PDF via fpdf2. Full Unicode/Vietnamese. Called by download endpoints.
- **`trip_store.py`** — In-memory store for in-flight modification jobs (`ModificationJob`); polled by the modify SSE stream.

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
- **`attractions`** — pre-curated attraction KB per destination: id, destination, name, name_en, description, lat, lng, photo_url, google_maps_url, time_restriction, rating, price, area, duration_hours, tags (text[], GIN-indexed), source. Unique on (destination, name). Queried by `DestinationAttractionsSearchTool`.
- **`cuisines`** — pre-curated must-try dish KB per destination: id, destination, name, description, tags (text[], GIN-indexed), source. Unique on (destination, name). Queried by `DestinationCuisineSearchTool`.
- **`mem0_memories`** — Mem0-owned vector table (pgvector) holding natural-language user preference memories scoped by user_id. Created and managed by the Mem0 library, not by `init_db()`. See `memory/mem0_store.py`. (The legacy `user_preferences` table is no longer read or written.)

#### Repos and stores

- **`database.py`** — `engine`, `SessionLocal`, `Base`, `init_db()`. `init_db()` drops and recreates ORM tables if schema is stale.
- **`user_repo.py`** — CRUD helpers: `create_user`, `get_user_by_email`, `get_user_by_id`, `verify_password`, `create_session`, `save_message`, `get_recent_messages`, `update_preferences`.
- **`plan_job_repo.py`** — CRUD for `plan_jobs`: `create_job`, `update_status`, `set_discovery_result`, `set_preference_packet`, `set_result`, `set_error`, `get_job`, `update_result_itinerary`.
- **`agent_trace_repo.py`** — `write_trace`, `get_traces_for_job`, `extract_trace_from_output` (parses `---TRACE---` JSON block or falls back to bullet heuristic).
- **`dkb_store.py`** — `DKBStore`: cache-aside store for destination knowledge. `lookup()` exact structured read; `semantic_search()` pgvector similarity; `get_destination_context()` pre-fetch all categories for a destination; `write()` upserts structured row + embeds text via OpenAI ada-002. ASCII-normalizes destination names so diacritics match.
- **`dkb_constants.py`** — `TTL_BY_CATEGORY` (dict of category → TTL days), `CATEGORIES` list, `SEMANTIC_SCORE_THRESHOLD = 0.75`, `ATTRACTION_TAGS`/`CUISINE_TAGS` (fixed tag vocabularies for the `attractions`/`cuisines` tables), `CANONICAL_DESTINATIONS` (single source of truth for destination names, also used as the default seed list in `scripts/seed_kb.py`).
- **`user_memory.py`** — `UserMemoryStore`: `get_user_context()` loads name + past trips; `format_context_for_prompt()` builds a base profile string (name + past-trip destinations — learned preferences come from Mem0); `get_session_messages()` loads chat history; `save_trip()` inserts into `trips` + embeds summary; `save_place_interactions()` persists HITL reactions to `place_interactions`.
- **`memory/mem0_store.py`** — Mem0-backed user profiling layer (replaces the old three-tier tag system). `get_memory()` lazily builds a self-hosted `mem0.Memory` on the existing Supabase pgvector (reuses `MEM0_DATABASE_URL`/`DATABASE_URL`; `gpt-4o-mini` + `text-embedding-3-small`); returns `None` and all helpers no-op if Postgres/Mem0 is unavailable. `remember_conversation()` and `remember_hitl()` write preference memories; `recall()` / `recall_profile_text()` semantic-search them for prompt injection. Injected into the chat agent (`server.py`) and the planning graph (`context_extractor_node` → `memory_profile` state field → every researcher + planner task).

### React Frontend (`app/src/`)

Built with Create React App on port 3001. Key components:

- **`App.jsx`** — top-level router (`BrowserRouter`). Routes: `/` (HomePage), `/login` (LoginPage), `/chat/:tripId` (ChatPage wrapped in AuthGuard). Wildcard redirects to `/`.
- **`pages/ChatPage.jsx`** — main page; drives the chat → confirm → plan → modify flow via `useChat` hook
- **`pages/HomePage.jsx`** — landing page
- **`pages/LoginPage.jsx`** — login/signup page with mode toggle. Validates name (2+ chars), email, password (6+ chars). Calls `login()` / `register()` from `useAuth`. Redirects to home on success.
- **`components/AuthGuard.jsx`** — route protection wrapper; redirects unauthenticated users to `/login`.
- **`components/PlanView.jsx`** — renders completed itinerary with tabbed `ItineraryView` and `MapView`. Shows `modifyStatus` overlay on the map panel while a modification is running.
- **`components/ItineraryView.jsx`** / **`ItineraryView.css`** — tabbed day-by-day itinerary with activity cards and TripAdvisor photos. Prefers `itineraryJson` (structured) over markdown parsing via `parseItinerary`. Shows accommodation card with hotel photo.
- **`components/HITLCheckpoint.jsx`** / **`HITLCheckpoint.css`** — HITL checkpoint shown between discovery and planning phases. Hotel panel: single-select radio style. Single "Things to do" panel (merged activities+attractions, two-row card grid): multi-react (must_have / interested / rejected) with per-card notes. Confirm button disabled until hotel selected + at least one thing to do reacted to. Emits `PreferencePacket`-shaped object via `onSubmit` (`attractions` always `[]`).
- **`components/ModifyCheckpoint.jsx`** / **`ModifyCheckpoint.css`** — option picker shown during modification flow; single-select card grid.
- **`components/ChatInput.jsx`**, **`ChatMessage.jsx`**, **`TripCard.jsx`**, **`MapView.jsx`** — UI primitives
- **`hooks/useChat.js`** — manages chat messages, `POST /api/chat` calls, plan confirmation flow, and modification flow (`isModifying`, `modifyStatus`). Accepts `userId` for per-user localStorage scoping.
- **`hooks/useTrips.js`** — manages plan start and SSE streaming
- **`hooks/useAuth.js`** — auth state; `getStoredToken()` used by `api.js` to attach Bearer tokens
- **`utils/api.js`** — fetch helpers: `sendChatMessage`, `getSession`, `startOrchestratedPlanning`, `streamOrchestratedPlanning`, `submitPreferences`, `startModification`, `streamModification`, `getDownloadUrl`, `getPdfUrl`, `getPlacePhoto`. All mutating calls include `Authorization: Bearer <token>` via `authHeaders()`.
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
      activity_researcher     # SerpAPI maps + DKB → ActivityResearchResult — merged "things to do" (places + experiences, 10-16 items)
      transport_researcher    # SerpAPI Directions + FlightSearch → TransportResearchResult (only if origin_city set)
  → synthesizer               # with_structured_output(DiscoveryResult); 3-attempt retry
  → hitl_checkpoint           # interrupt() — graph pauses; SerpAPI enrichment; frontend shows cards
  → [conditional: _route_after_hitl]
      action="modify" + hitl_round < 3:
        → hitl_modification_router  # gpt-4o-mini parses change request → modification_targets + per-category modification_feedback
        → [Send] only targeted researchers → synthesizer → hitl_checkpoint  # loop; modified category replaced wholesale
      else (action="proceed", blank request, or round cap):
        → geocode_hotel
  → geocode_hotel             # Goong geocode (pure Python); short-name-first fallback chain
  → restaurant_candidates     # LLM+SerpAPI/DKB: searches a lunch/dinner restaurant candidate POOL (does NOT place meals); → state.meal_candidates
  → route_optimizer           # OR-Tools OP-TW (pure Python): selects + orders + schedules from the FULL discovery pool by deterministic utility (HITL must_have=mandatory + boost, rejected=excluded, interested=boost, base=rating); meals chosen IN-solver as per-day time-windowed nodes (lunch 11:00–13:30, dinner 18:00–20:30, soft-skippable); → route_backbone + optw_diagnostics
  → travel_times              # Goong Distance Matrix (pure Python); injects travel_mins_from_prev + distance_km_from_prev onto backbone stops
  → planner                   # gpt-5.1; with_structured_output(ItineraryJSON); BINDING — writes prose only over the fixed backbone (no add/drop/reorder, no restaurant search); 3-attempt retry
  → finalize                  # inject coords from backbone + restaurant media + save trip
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

- **`graph/state.py`** — `TravelState` TypedDict. Fields: `task_packet`, `user_id`, `trip_id`; context strings (`hotel_context`, `activity_context`, `restaurant_context`, `transport_context`, `planner_context`); researcher outputs (`hotel_result`, `activity_result`, `transport_result`); planning outputs (`hotel_name`, `hotel_lat/lng`, `route_backbone`, `evening_pool`, `meal_candidates`, `optw_diagnostics`, `restaurant_result`, `itinerary_json`, `itinerary_md`); HITL fields (`discovery_result`, `preference_packet`, `hitl_round`, `modification_targets`, `modification_feedback`, `previous_options`).
- **`graph/graphs.py`** — `build_travel_graph(optimizer="optw"|"llm")`, `build_modification_graph()`. The `optimizer` arg node-swaps `route_optimizer`: `"optw"` (default, OR-Tools solver) or `"llm"` (`llm_route_optimizer_node` — ablation condition). Everything else identical.
- **`graph/checkpointer.py`** — `get_checkpointer()`: `AsyncPostgresSaver` (Supabase prod) or `AsyncSqliteSaver` (`data/lg_checkpoints.db` dev).
- **`graph/prompts.py`** — `get_agent_prompt(name)`: loads `config/agents.yaml` → combined system prompt (role + goal + backstory).
- **`graph/schemas.py`** — Pydantic output schemas: `HotelResearchResult`, `ActivityResearchResult` (merged things-to-do, incl. `is_must_have`), `TransportResearchResult` (flight + ground modes; aliased as `FlightResearchResult`), `RestaurantResearchResult`.
- **`graph/enrichment.py`** — SerpAPI photo/URL enrichment helpers (`enrich_hotel_urls`, `enrich_missing_urls`, `enrich_restaurant_urls`, `write_discovery_to_dkb`).
- **`graph/nodes/utils.py`** — `wrap_for_bind()` (converts CrewAI tools for `bind_tools()`), `bind_crewai_tools()`, `run_react_loop()`, `budget_tier_line()` (soft budget-tier prompt hint).
- **`graph/nodes/context_extractor.py`** — `context_extractor_node`: one LLM call before parallel researchers; splits `task_packet` into 5 targeted context strings + classifies `budget_tier` (`economy`|`mid-range`|`upscale`|`luxury` — soft spending-level signal, no exact accounting). Tier is injected into activity/attraction/restaurant/planner tasks via `budget_tier_line()` and used as `accommodation_style` fallback for the hotel researcher; the planner also receives the raw budget string and fills `cost_summary.budget`, flagging honest over-budget estimates in `notes`.
- **`graph/nodes/researchers.py`** — hotel, activity (merged "things to do" — places + experiences), transport researcher nodes. Each: ReAct loop + structured extraction. The things-to-do researcher gets `DestinationAttractionsSearchTool` (DKB) alongside SerpAPI maps search. The transport researcher gets `SerpApiDirectionsTool` + `FlightSearchTool`, picks flight vs ground based on `transport_context.preferred_mode` (or distance check when unspecified).
- **`graph/nodes/hitl_modification.py`** — `hitl_modification_router_node`: gpt-4o-mini-based `with_structured_output(ModificationIntent)` parses a HITL change request into `modification_targets` (`hotel`/`activity`) + per-category feedback (converts relative asks like "cheaper" into absolute constraints using the previously shown cards as baseline), merges into `modification_feedback`, snapshots `previous_options`, increments `hitl_round`.
- **`graph/nodes/synthesizer.py`** — `synthesizer_node` + `hitl_checkpoint_node` (SerpAPI enrichment + `interrupt()`). DKB cache write skipped when `BENCHMARK_MODE=1` or on modification rounds (`hitl_round > 0`).
- **`graph/nodes/planners.py`** — `geocode_hotel_node`, `restaurant_candidates_node`, `route_optimizer_node`, `travel_times_node`, `planner_node`, `finalize_node` + helper functions (`_geocode_hotel`, `_hitl_pref_by_id`, `_build_optw_candidates`, `_parse_day1_arrival`, `_parse_final_departure`, `_build_planner_task`, `_inject_coords_from_backbone`, `_inject_restaurant_media_from_backbone`, `_post_plan_saves`). (The old `restaurant_node` + meal-injection helpers were removed — meals are now scheduled in-solver.)
  - `restaurant_candidates_node` — LLM+SerpAPI/DKB; searches a lunch/dinner restaurant candidate pool (with coords/utility) BEFORE the solver; returns `meal_candidates`. Does NOT place meals.
  - `route_optimizer_node` — builds the OP-TW candidate pool via `_build_optw_candidates` (full discovery pool, HITL-shaped deterministic utility from `optimization/utility.py`), feeds it + `meal_candidates` to `solve_travel_itinerary` (via `_solve_with_fallback`, which demotes `must_have`→soft and retries once on an infeasible over-selected solve); returns `route_backbone`, `evening_pool`, `optw_diagnostics`.
  - `llm_route_optimizer_node` — **ablation** drop-in for `route_optimizer_node`: an LLM (gpt-5.1) selects+orders+schedules the same candidate pool into the same `route_backbone` shape, with post-hoc `optw_diagnostics` (utility scored with the same `poi_utility`). Used by `build_travel_graph(optimizer="llm")`. Isolates the optimizer's contribution.
  - `travel_times_node` — pure Python; calls Goong Distance Matrix (staircase diagonal pattern) per day's backbone stop chain; writes `travel_mins_from_prev` + `distance_km_from_prev` onto each stop (haversine fallback at 25 km/h if Goong fails or returns >2× haversine estimate). Runs after `route_optimizer`, before `planner`.
- **`optimization/optw.py`** — `solve_travel_itinerary(agent_state)`: OR-Tools OP-TW solver (one vehicle per day, depot=hotel). Optional attractions get drop-penalty ∝ utility (prize-collecting); `must_have` = mandatory (no disjunction); per-day lunch/dinner candidate groups pinned to that day's vehicle (`VehicleVar.SetValues([day,-1])`) with time windows and a soft `MEAL_PENALTY` (skippable when no in-window fit, e.g. late arrival). Returns `backbone` + `diagnostics` (`selected`, `dropped`, `total_utility`, `meals_selected`). `DAY_HORIZON_MINS=720`.
- **`optimization/utility.py`** — deterministic utility scoring: `poi_utility(card, hitl_preference)` = `WEIGHTS.rating·(rating/5)` + HITL boost (must_have +60 / interested +15); `restaurant_utility(card)` = rating only; `meal_policy()`. Personalization is applied at the research/retrieval stage (interest-targeted search) and via HITL verdicts — the utility scores generic quality + the explicit HITL choice, not free-text interests.

#### HITL two-phase flow

**Phase 1** (discovery):
`POST /api/langgraph/start` → `GET /api/langgraph/{id}/stream` → graph runs to `interrupt()` → emits `hitl_checkpoint` with `discovery_result` → SSE closes

**Phase 2** (planning):
`POST /api/langgraph/{id}/preferences` (stores `PreferencePacket`) → reconnect `GET /api/langgraph/{id}/stream` → `Command(resume=packet)` → graph resumes from `hitl_checkpoint` → planning nodes run → emits `complete`

**Modification round** (optional, max 3): user types a change request into the HITL comment box and clicks "Request changes" → same `/preferences` POST with `action="modify"` + `modification_request` → resume routes to `hitl_modification_router` → targeted researchers re-run → new `hitl_checkpoint` interrupt → SSE emits updated cards. Frontend (`useChat.js`) re-enters `hitl` phase, restores prior reactions on unchanged categories by name match.

The stream endpoint clears `preference_packet_json` immediately after passing `Command(resume=...)` (consume-once, `clear_preference_packet` in `plan_job_repo.py`) and three-way dispatches on reconnect: pending interrupt → re-emit `hitl_checkpoint` without re-running; mid-run checkpoint → resume with `inputs=None`; fresh thread → full initial state.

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
- **`flight_tool.py`** — `FlightSearchTool` wrapping Booking.com Flights API via RapidAPI. Supports one-way and round-trip, multiple cabin classes. Returns structured offer summaries (airline, duration, stops, luggage, price, booking deep-link). Used by `transport_researcher` when the preferred/decided mode is flight.
- **`dkb_tool.py`** — `DestinationAttractionsSearchTool` + `DestinationCuisineSearchTool`: query the pre-curated `attractions`/`cuisines` KB tables by destination + tags (see `dkb_constants.ATTRACTION_TAGS`/`CUISINE_TAGS`). Used by the things-to-do researcher node.
- **`serpapi_maps.py`** — `SerpApiMapsSearchTool` + low-level `serpapi_maps_search(name, destination, hl="vi")` helper (returns `place_results` fallback for single-place queries; `hl="en"` used by `eval_grounding`). Searches Google Maps via SerpAPI (`SERPAPI_KEY`). Returns place data with ratings, reviews, address, hours, price_level, thumbnails. Used by the things-to-do researcher node and for HITL card photo/rating enrichment fallback when TripAdvisor unavailable. `SerpApiDirectionsTool` — driving/transit/walking/cycling directions (via, distance, duration) between two addresses; used by `transport_researcher`.


### Output Files

`finalize_node` saves itinerary to `plan_jobs.result_json` in Postgres. Download endpoints serve ZIP (itinerary.md + itinerary.json) and PDF directly from that record.

### User Preference System (Mem0)

User profiling is handled by [Mem0](https://github.com/mem0ai/mem0), self-hosted on the
Supabase pgvector instance. It replaces the previous hand-rolled three-tier tag framework
(`preferences.py` + `preference_tags.py`, both removed). Mem0 auto-extracts natural-language
preference memories, manages dedup/update/contradiction internally, and serves semantic recall.

All access goes through `memory/mem0_store.py`:

| Operation | Function | Where |
| --- | --- | --- |
| Capture chat preferences | `remember_conversation()` | chat endpoint (on `ready_to_plan`) + `_post_plan_saves` |
| Capture HITL reactions | `remember_hitl()` | `_post_plan_saves` (post-plan) |
| Recall for chat prompt | `recall_profile_text()` | `chat_endpoint` (server.py) |
| Recall for planning | `recall_profile_text()` | `context_extractor_node` → `state['memory_profile']` |

Memories live in the Mem0-owned `mem0_memories` pgvector table, scoped by `user_id`. Requires
Postgres+pgvector (`MEM0_DATABASE_URL` or `DATABASE_URL`); if unavailable every helper no-ops so
the app degrades gracefully. The planning-graph injection (`memory_profile`) flows into every
researcher task and the planner task, so the itinerary itself is personalized — not just chat.

Raw history is still kept: `trips`, `trip_embeddings`, and `place_interactions` (written by
`UserMemoryStore`). Legacy `User.preferences_json` is no longer written.

### Evaluation & Benchmarking

- **`scripts/run_benchmark.py`** — runs three conditions per test case with a mocked `interrupt()` (auto-selects hotel + 4 things to do): **Baseline A** (zero-shot GPT-4o), **Baseline B (LLM-ordering)** (full pipeline with the OP-TW solver replaced by an LLM via `build_travel_graph(optimizer="llm")` — the **optimizer ablation**), **Proposed System** (full pipeline with OP-TW). Both pipeline conditions capture `route_backbone` + `optw_diagnostics` and get the deterministic optimizer metrics. Tracks tokens/cost/tool-calls per run via `BenchmarkCallback`. Sets `BENCHMARK_MODE=1` so `hitl_checkpoint_node` skips writing synthetic results to the DKB cache. Flags: `--runs`, `--conditions`, `--test-file`, `--out-csv`, `--no-grounding` (skip SerpAPI place-verification at scoring time).
- **`scripts/analyze_benchmark.py`** — reads a benchmark CSV → markdown summary (mean ± std per condition), Wilcoxon signed-rank paired tests (Proposed vs each baseline — incl. the **Proposed vs Baseline B (LLM-ordering)** optimizer ablation), grouped-bar PNG charts under `exports/benchmark/figs/` (incl. an `optimizer` family: total_utility, constraint_satisfaction, pref_adherence). Needs dev deps: `scipy`, `matplotlib`, `pandas`, `tabulate`.
- **`scripts/seed_kb.py`** — offline seeder for the `attractions`/`cuisines` tables: combines SerpAPI Maps POI data with Wikipedia context, synthesized via LLM into tagged entries. Usage: `python scripts/seed_kb.py [--destinations "Hanoi,Hue"] [--tables attractions] [--force]`.
- **`scripts/optw_sensitivity.py`** — sweeps the OP-TW per-day time budget through the solver and records collected utility → `exports/benchmark/optw_sensitivity.csv` + PNG (utility-vs-budget curve).
- **`api/eval_metrics.py`** — `compute_structural_metrics()`: deterministic itinerary metrics (coverage, activity density, info completeness, avg travel time/distance parsed from `transit_note`).
- **`api/eval_optimization.py`** — deterministic optimizer metrics (no LLM, no network), computed for both pipeline conditions:
  - `compute_optimization_metrics()` — total utility collected (from `optw_diagnostics`), meal time-window violation rate, meal count.
  - `constraint_satisfaction(backbone, trip_type)` — **headline feasibility metric**: fraction of days that are fully valid = meals in-window ∧ schedule temporally consistent (`schedule_consistency_violations`: arrival ≥ prev arrival + dwell + haversine travel) ∧ no day-budget overflow (`budget_overflow`: last stop ≤ cutoff, full_days 21:00 / days_nights final-day noon).
  - `preference_adherence()` — fraction of HITL must_have present + rejected absent.
- **`api/eval_grounding.py`** — `compute_grounding_metrics()`: factuality metrics — place verification rate (SerpAPI Maps lookup + diacritic-insensitive fuzzy name match, in-process cache), median coord error km (claimed vs verified coords, haversine), travel-time realism (claimed minutes vs haversine-at-25km/h estimate, within 2× + 10 min slack).
- **`api/eval_runner.py`** — `run_automated_eval()` / `run_automated_discovery_eval()`: combines structural metrics with a **Claude judge** (`claude-sonnet-4-6` via `langchain-anthropic`, `with_structured_output(JudgeScores)`; different model family from the GPT generators to avoid self-preference bias; override via `JUDGE_MODEL` env). Axes: authenticity, diversity, interest_fit, overall + rationale.

### Tests

`test/` contains two kinds of files:

- **Unit tests** — run with `pytest`, no real API keys needed:
  - `graph/test_utils.py` — `wrap_for_bind`, `bind_crewai_tools`, `run_react_loop`
  - `graph/test_researchers.py` — hotel, things-to-do, transport node unit tests (mocked LLM)
  - `graph/test_synthesizer.py` — synthesizer structured extraction + fallback
  - `graph/test_planners.py` — geocode, OP-TW route optimizer, planner nodes
  - `graph/test_optw_nodes.py` — `_build_optw_candidates` (full-pool, HITL-shaped utility, rejected-excluded, must_have-mandatory)
  - `graph/test_planner_binding.py` — planner prompt is binding (no add/drop/reorder, no restaurant search)
  - `optimization/test_utility.py`, `test_optw_selection.py`, `test_optw_meals.py`, `test_sensitivity.py`, `test_solver_smoke.py` — utility scoring + OP-TW selection/meals/sensitivity
  - `api/test_eval_optimization.py` — deterministic OP-TW metrics
  - `graph/test_graphs.py` — graph compiles, node names, checkpointer factory
  - `graph/test_modification_graph.py` — modification graph routing + planner
  - `test_db_models.py`, `test_user_repo.py`, `test_auth_jwt.py`, `test_plan_job_repo.py` — DB layer
  - `api/test_server.py`, `api/test_langgraph_endpoints.py` — FastAPI endpoint tests via `TestClient`
  - `tools/test_dkb_tool.py` — DKB attraction/cuisine search tool tests
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
- **End-to-end test script** — `test_graph_invoke.py`: runs full LangGraph pipeline with real API keys. Usage: `python test_graph_invoke.py` (default Hội An 2-day trip). Supports `--destination`, `--days`, `--origin` flags.
