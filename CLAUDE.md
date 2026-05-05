# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies (uses uv via crewai)
crewai install

# Run the Streamlit web app (primary interface)
uv run streamlit run app.py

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
| `OPENAI_API_KEY` | GPT-4o (LLM for all agents) |
| `SERPER_API_KEY` | Google search via Serper (optional — crew degrades gracefully if missing/invalid) |
| `OPENWEATHER_KEY` | OpenWeather Assistant API for weather-aware planning |
| `GOONG_KEY` | Goong Maps API (geocoding, routing tools) |
| `TRIPADVISOR_API_KEY` | TripAdvisor Content API for location search, details, and reviews |

## Architecture

The app has two Python entry points that share the same CrewAI backend, plus an unused React scaffold:

- **`app.py`** — Streamlit web UI with chat interface, session memory, and ZIP download
- **`src/ai_travel_agent/main.py`** — CLI entry point; hardcoded example inputs, useful for quick testing
- **`app/`** — Boilerplate Create React App scaffold (not yet developed)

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

### Serper Availability Check

`crew.py` validates the Serper key before building the crew (HTTP POST to Serper with a test query). If it returns 401/403, `SerperDevTool` is omitted silently so the crew still runs without web search.

### Output Files

Both entry points write to `exports/` in the working directory:
- `<destination>_itinerary.ics` — importable calendar file
- The Streamlit UI also writes `travel_itinerary.md` and `calendar_events.txt`, and bundles all files into a ZIP for download.

### Knowledge

`knowledge/user_preference.txt` is a CrewAI knowledge file injected into agents at runtime with user profile context (name, role, location).

### Tests

`test/` contains two kinds of files:

- **Unit/wiring tests** (`test_tool_wiring.py`, `test_goong_tool_unit.py`, `test_tripadvisor_tool_unit.py`) — run with `pytest`, no real API keys needed (stub keys are set in the test files).
- **Live endpoint scripts** (`test_serper_key.py`, `test_openweather_endpoint.py`, `test_tripadvisor_key.py`, `goong/`) — require real keys; run manually to validate credentials.
