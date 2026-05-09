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
| `LANGFUSE_PUBLIC_KEY` | (optional) Langfuse tracing via OpenLit — disabled if absent |
| `LANGFUSE_SECRET_KEY` | (optional) Langfuse tracing via OpenLit — disabled if absent |

## Architecture

The project has three frontends that share the same CrewAI backend:

- **`app.py`** — Streamlit web UI with chat interface, session memory, and ZIP download
- **`app/`** — React SPA (port 3001) with chat-to-plan flow, itinerary viewer, and map. Proxies API calls to the FastAPI backend.
- **`src/ai_travel_agent/main.py`** — CLI entry point; hardcoded example inputs, useful for quick testing

### FastAPI Backend (`src/ai_travel_agent/api/`)

Serves the React frontend at `http://localhost:8000`. Key modules:

- **`server.py`** — FastAPI app with CORS for `localhost:3001`. Endpoints:
  - `GET /api/health` — liveness check
  - `POST /api/chat` — conversational assistant (`chat_agent.py`) that gathers trip info and fires `confirm_trip_ready` tool call when ready
  - `POST /api/plan/start` — kicks off CrewAI pipeline in a background thread; returns `trip_id`
  - `GET /api/plan/{trip_id}/stream` — SSE stream polling job status (heartbeat every 3s, emits `complete`/`error`)
  - `GET /api/plan/{trip_id}/download/zip` — returns ZIP of `travel_itinerary.md`, `calendar_events.txt`, and `.ics`
  - `GET /api/photos?q=<place>` — fetches a TripAdvisor photo URL for a place name; in-process cache
- **`chat_agent.py`** — GPT-4o chat assistant named "Hành Trình AI". Uses an OpenAI function-calling tool (`confirm_trip_ready`) to signal when destination, days, start_date, and budget are collected. Returns `ready_to_plan=True` and a `TripInfo` object.
- **`models.py`** — Pydantic models: `Message`, `ChatRequest`, `ChatResponse`, `TripInfo`, `PlanRequest`
- **`trip_store.py`** — Thread-safe in-memory store (`TripStore`) tracking job status (`pending` → `running` → `complete`/`error`)

### React Frontend (`app/src/`)

Built with Create React App on port 3001. Key components:

- **`pages/ChatPage.jsx`** — main page; drives the chat → confirm → plan flow via `useChat` hook
- **`pages/HomePage.jsx`** — landing page
- **`components/PlanView.jsx`** — renders the completed itinerary with tabbed `ItineraryView`
- **`components/ItineraryView.jsx`** / **`ItineraryView.css`** — tabbed day-by-day itinerary with activity cards and TripAdvisor photos
- **`components/ChatInput.jsx`**, **`ChatMessage.jsx`**, **`TripCard.jsx`**, **`MapView.jsx`** — UI primitives
- **`hooks/useChat.js`** — manages chat messages and `POST /api/chat` calls
- **`hooks/useTrips.js`** — manages plan start and SSE streaming
- **`utils/api.js`** — fetch helpers for the FastAPI backend
- **`utils/parseItinerary.js`** — parses raw markdown itinerary into structured day/activity objects
- **`utils/storage.js`** — localStorage helpers

### CrewAI Pipeline (`src/ai_travel_agent/`)

Three agents run sequentially (defined in `config/agents.yaml`, wired in `crew.py`):

1. **`destination_researcher`** — Uses `SerperDevTool` (web search) + `OpenWeatherAssistantTool` + three `TripAdvisorTool`s to gather destination info, attractions, restaurants, accommodations, and weather.
2. **`itinerary_planner`** — Consumes researcher output to produce a day-by-day markdown itinerary with times, costs, and route-optimized scheduling via Goong tools.
3. **`calendar_formatter`** — Transforms the itinerary into structured calendar events, then calls `CalendarGeneratorTool` to write a `.ics` file.

Task definitions (descriptions, expected outputs, agent assignments, context dependencies) live in `config/tasks.yaml`. The `context:` key on tasks controls which prior task outputs are passed forward.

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

Both entry points write to `exports/` in the working directory:
- `<destination>_itinerary.ics` — importable calendar file
- The Streamlit UI and FastAPI server also write `travel_itinerary.md` and `calendar_events.txt`, and bundle all files into a ZIP for download.

### Knowledge

`knowledge/user_preference.txt` is a CrewAI knowledge file injected into agents at runtime with user profile context (name, role, location).

### Tests

`test/` contains two kinds of files:

- **Unit/wiring tests** (`test_tool_wiring.py`, `test_goong_tool_unit.py`, `test_tripadvisor_tool_unit.py`) — run with `pytest`, no real API keys needed (stub keys are set in the test files).
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
