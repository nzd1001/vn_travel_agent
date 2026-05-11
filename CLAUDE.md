# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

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
|---|---|
| `OPENAI_API_KEY` | GPT-4o (LLM for all agents and chat assistant) |
| `SERPER_API_KEY` | Google search via Serper (optional — crew degrades gracefully if missing/invalid) |
| `OPENWEATHER_KEY` | OpenWeather Assistant API for weather-aware planning |
| `GOONG_KEY` | Goong Maps API (geocoding, routing tools) |
| `TRIPADVISOR_API_KEY` | TripAdvisor Content API for location search, details, reviews, and photos |
| `RAPID_API_KEY` | Booking.com via RapidAPI for hotel search and details |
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
  - `POST /api/chat` — conversational assistant (`chat_agent.py`). Accepts optional `session_id` and `itinerary`. Persists messages to DB for logged-in users. Returns `ready_to_plan`, `trip_info`, and optionally `modification_requested` + `modification_request`.
  - `POST /api/plan/start` — kicks off CrewAI pipeline in a background thread; returns `trip_id`
  - `GET /api/plan/{trip_id}/stream` — SSE stream polling job status (heartbeat every 3s, emits `complete`/`error`)
  - `POST /api/plan/{trip_id}/modify` — starts a modification mini-crew in a background thread; returns `modify_id`
  - `GET /api/plan/{trip_id}/modify/{modify_id}/stream` — SSE stream for modification status; emits `complete` with updated `itinerary_json` and `itinerary`
  - `GET /api/plan/{trip_id}/download/zip` — returns ZIP of `travel_itinerary.md`, `calendar_events.txt`, and `.ics`
  - `GET /api/photos?q=<place>` — fetches a TripAdvisor photo URL for a place name; in-process cache
- **`auth.py`** — JWT auth router (prefix `/api/auth`). Endpoints: `POST /register`, `POST /login`, `GET /me`. Uses HS256 JWTs (30-day expiry). Passwords hashed via `user_repo`.
- **`deps.py`** — `get_optional_user` FastAPI dependency: extracts user ID from Bearer token if present, returns `None` for unauthenticated requests.
- **`chat_agent.py`** — GPT-4o chat assistant named "Hành Trình AI". Uses OpenAI function-calling tools (`confirm_trip_ready`, `request_modification`) to signal when to plan or when user wants to modify the itinerary. Returns `ready_to_plan=True`/`modification_requested=True` with structured request objects.
- **`models.py`** — Pydantic models: `Message`, `ChatRequest`, `ChatResponse`, `TripInfo` (destination, days, start_date, budget, people, interests, accommodation, special_requests), `ModificationRequest` (what, details, day), `ModifyPlanRequest`, `PlanRequest`
- **`itinerary_schema.py`** — Pydantic schema for structured itinerary JSON: `ItineraryJSON`, `Day`, `Section`, `Activity`, `Accommodation`, `CostSummary`. Used as `output_pydantic` on the planner task and for modification output validation.
- **`itinerary_utils.py`** — `extract_day_section(itinerary, day)` helper: extracts a single `## Day N` block from markdown by regex.
- **`preferences.py`** — `format_user_profile()` builds a profile string injected into chat context. `extract_preferences_from_trip()` calls GPT-4o after planning to extract and persist user preferences from the conversation.
- **`trip_store.py`** — Thread-safe in-memory store (`TripStore`) tracking `PlanJob` (`pending` → `running` → `complete`/`error`) and `ModificationJob`. `PlanJob` stores destination, days, start_date, and preferences for use in modification inputs. `update_itinerary()` patches a completed job's result after modification.

### Database (`src/ai_travel_agent/db/`)

SQLite via SQLAlchemy. DB file: `data/travel_agent.db` (auto-created). Override with `DATABASE_URL`.

- **`database.py`** — `engine`, `SessionLocal`, `Base`, `init_db()`. `init_db()` drops and recreates tables if the schema is stale (column set mismatch on `users`).
- **`models.py`** — `User` (id, email, name, password_hash, avatar_url, preferences_json, created_at, updated_at), `ChatSession` (id, user_id, created_at), `ChatMessage` (id, session_id, role, content, created_at).
- **`user_repo.py`** — CRUD helpers: `create_user`, `get_user_by_email`, `get_user_by_id`, `verify_password`, `create_session`, `save_message`, `get_recent_messages`, `update_preferences`.

### React Frontend (`app/src/`)

Built with Create React App on port 3001. Key components:

- **`pages/ChatPage.jsx`** — main page; drives the chat → confirm → plan → modify flow via `useChat` hook
- **`pages/HomePage.jsx`** — landing page
- **`components/PlanView.jsx`** — renders completed itinerary with tabbed `ItineraryView` and `MapView`. Shows `modifyStatus` overlay on the map panel while a modification is running.
- **`components/ItineraryView.jsx`** / **`ItineraryView.css`** — tabbed day-by-day itinerary with activity cards and TripAdvisor photos. Prefers `itineraryJson` (structured) over markdown parsing via `parseItinerary`. Shows accommodation card with hotel photo.
- **`components/ChatInput.jsx`**, **`ChatMessage.jsx`**, **`TripCard.jsx`**, **`MapView.jsx`** — UI primitives
- **`hooks/useChat.js`** — manages chat messages, `POST /api/chat` calls, plan confirmation flow, and modification flow (`isModifying`, `modifyStatus`). Accepts `userId` for per-user localStorage scoping.
- **`hooks/useTrips.js`** — manages plan start and SSE streaming
- **`hooks/useAuth.js`** — auth state; `getStoredToken()` used by `api.js` to attach Bearer tokens
- **`utils/api.js`** — fetch helpers: `sendChatMessage`, `startPlanning`, `streamPlanning`, `startModification`, `streamModification`, `getDownloadUrl`, `getPlacePhoto`. All mutating calls include `Authorization: Bearer <token>` via `authHeaders()`.
- **`utils/parseItinerary.js`** — parses raw markdown itinerary into structured day/activity objects (fallback when `itineraryJson` is unavailable)
- **`utils/storage.js`** — localStorage helpers for persisting conversation state (messages, itinerary, itinerary_json, phase) keyed by userId + tripId

### CrewAI Pipeline (`src/ai_travel_agent/`)

Six agents defined in `config/agents.yaml`, wired in `crew.py`. The first three research tasks run in **parallel** (`async_execution=True`); subsequent tasks are sequential.

1. **`hotel_researcher`** — Uses three `BookingTool`s to research hotels and accommodation options.
2. **`restaurant_researcher`** — Uses three `TripAdvisorTool`s + optional `SerperDevTool` to research signature dishes and top eateries.
3. **`attractions_researcher`** — Uses three `TripAdvisorTool`s + `OpenWeatherAssistantTool` + optional `SerperDevTool` to research attractions and weather.
4. **`research_synthesizer`** — No tools. Merges the three parallel research reports into a single structured brief. Receives context from all three research tasks.
5. **`location_geocoder`** — Uses `GoongGeocodeTool` + optional `SerperDevTool` to geocode every named location from the brief into a validated coordinate table.
6. **`itinerary_planner`** — Uses `OpenWeatherAssistantTool` + `GoongDistanceMatrixTool` + `GoongTripOptimizationTool`. Produces the final itinerary as a **JSON object** matching `ItineraryJSON` schema, saved to `exports/travel_itinerary.json`. Receives context from `synthesize_research_task` and `geocode_locations_task`.

Task definitions (descriptions, expected outputs, agent assignments, context dependencies) live in `config/tasks.yaml`.

#### Modification Mini-Crew (`AiTravelAgent.modification_crew()`)

Assembles a targeted 1-2 agent crew to apply a single change to an existing itinerary:

- `hotel` change → `hotel_researcher` (Booking tools) + `itinerary_planner`
- `restaurant` change → `restaurant_researcher` (TripAdvisor) + `itinerary_planner`
- `activity` change → `attractions_researcher` (TripAdvisor) + `itinerary_planner`
- `schedule`/`general` → `itinerary_planner` only

The planner always receives the full current `itinerary_json` and must return the complete updated JSON preserving all unaffected days.

### Custom Tools (`src/ai_travel_agent/tools/`)

- **`custom_tool.py`** — Two tools:
  - `OpenWeatherAssistantTool` — calls `https://api.openweathermap.org/assistant/session` with a natural-language prompt
  - `CalendarGeneratorTool` — parses structured event text and writes an `.ics` file to `exports/<destination>_itinerary.ics`
- **`goong_tool.py`** — Six tools wrapping Goong Maps REST API v2: autocomplete, forward geocode, reverse geocode, place detail, distance matrix, trip optimization. All share `GoongApiClient` for auth and HTTP. Note: Goong may return 403/1010 with default urllib user-agent; the client sends `User-Agent: curl/8.0.1` to work around this.
- **`tripadvisor_tool.py`** — Four tools wrapping TripAdvisor Content API v1: `TripAdvisorSearchTool`, `TripAdvisorDetailsTool`, `TripAdvisorReviewsTool`, `TripAdvisorPhotosTool`. All share `TripAdvisorApiClient`. Vietnamese destination queries should use diacritics in `search_query` but strip them from `address` (handled automatically by `_strip_diacritics`).
- **`booking_tool.py`** — Three tools wrapping Booking.com API via RapidAPI (`RAPID_API_KEY`): `BookingSearchLocationsTool` (resolve dest_id), `BookingSearchHotelsTool` (v2 hotel search with price/star filters), `BookingHotelDetailsTool` (v2 hotel details). All share `BookingApiClient`. Same user-agent workaround as Goong.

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

### Tests

`test/` contains two kinds of files:

- **Unit/wiring tests** (`test_tool_wiring.py`, `test_goong_tool_unit.py`, `test_tripadvisor_tool_unit.py`) — run with `pytest`, no real API keys needed (stub keys are set in the test files).
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
