# AI Travel Agent — Vietnam Trip Planner

An agentic system that plans personalized multi-day trips around Vietnam. Built as a master's thesis project (DSAI), it combines a LangGraph multi-agent pipeline, real-world travel APIs (hotels, flights, maps, weather, attractions), human-in-the-loop preference collection, and a route-optimization layer to produce day-by-day itineraries with maps, costs, and exportable PDFs/ZIPs.

## What it does

Given a destination, trip length, dates, and (optionally) an origin city, the system:

1. **Researches** hotels, things to do (merged activities + attractions), and transport (flight or ground) in parallel via dedicated LLM agents backed by real APIs (Booking.com, TripAdvisor, SerpAPI/Google Maps, Goong Maps).
2. **Synthesizes** the research into a discovery summary and presents curated option cards to the user (**human-in-the-loop checkpoint**) — the user picks a hotel and reacts to things to do (must-have / interested / rejected), or requests changes (up to 3 rounds) which re-runs only the affected researchers.
3. **Optimizes** the daily route with OR-Tools (VRPTW) to build an ordered stop sequence per day, injects meals based on hunger windows, and computes real travel times/distances via Goong's Distance Matrix API.
4. **Plans** a structured day-by-day itinerary (GPT-5.1 with schema-enforced output) and **finalizes** it with coordinates, photos, and cost breakdowns.
5. Persists the trip, supports **conversational modification** ("swap the hotel", "make day 2 less packed"), and learns a **personalized preference profile** via Mem0 from chat and HITL reactions across trips.

## Architecture

Three frontends share one LangGraph backend:

- **React SPA** (`app/`, port 3001) — primary UI: chat → HITL checkpoint → itinerary view + interactive map
- **Streamlit app** (`app.py`) — chat-based alternative UI with session memory and ZIP export
- **FastAPI backend** (`src/ai_travel_agent/api/`, port 8000) — serves both frontends; compiles and streams the LangGraph pipeline over SSE

### LangGraph pipeline

```text
context_extractor
  → [parallel] hotel / things-to-do / transport researchers
  → synthesizer
  → hitl_checkpoint (interrupt — waits for user preferences)
    ├─ change request → hitl_modification_router → re-run targeted researchers → synthesizer → hitl_checkpoint (loop, max 3 rounds)
    └─ proceed → geocode_hotel
  → route_optimizer (OR-Tools VRPTW route backbone)
  → restaurant (meal injection)
  → travel_times (Goong Distance Matrix)
  → planner (structured itinerary generation)
  → finalize (coords, media, persistence)
```

State and checkpoints are persisted (Postgres/SQLite via `AsyncPostgresSaver`/`AsyncSqliteSaver`), so the two-phase HITL flow survives server restarts. A separate modification mini-graph handles post-plan edit requests.

See [CLAUDE.md](CLAUDE.md) for a full module-by-module breakdown (database schema, preference system, tools, tests).

## Tech stack

- **Orchestration**: LangGraph (`StateGraph`), LangChain, OpenAI GPT-4o / GPT-5.1
- **Backend**: FastAPI, SQLAlchemy, Supabase Postgres (+ pgvector for embeddings), JWT auth, Mem0 (self-hosted preference memory)
- **Optimization**: OR-Tools (vehicle routing with time windows)
- **Frontend**: React 19 (CRA), Mapbox GL, Streamlit
- **External APIs**: Booking.com (hotels/flights via RapidAPI), TripAdvisor Content API, SerpAPI (Google Maps), Goong Maps (geocoding/routing), OpenWeather Assistant API, Serper (search)
- **Observability**: LangSmith tracing, Langfuse, OpenLIT

## Getting started

### Prerequisites

- Python 3.10–3.13, [`uv`](https://docs.astral.sh/uv/)
- Node.js (for the React frontend)
- API keys — see the table in [CLAUDE.md](CLAUDE.md#environment-variables); copy them into a `.env` file at the project root

### Install

```bash
crewai install        # installs Python deps via uv
cd app && npm install # React frontend deps
```

### Run

```bash
# Backend (FastAPI, port 8000)
run_api               # or: uvicorn ai_travel_agent.api.server:app --reload

# React frontend (port 3001)
cd app && npm start

# Streamlit alternative UI
uv run streamlit run app.py
```

### Tests

```bash
uv run pytest test/
```

## Project structure

```text
src/ai_travel_agent/
  api/        # FastAPI app, routes, schemas, chat agent, PDF/ZIP export
  graph/      # LangGraph pipeline: nodes, schemas, prompts, checkpointer
  db/         # SQLAlchemy models, repos, DKB store, user memory
  tools/      # API wrappers: Booking, TripAdvisor, Goong, SerpAPI, weather, flights
app/          # React SPA (chat, itinerary view, map, HITL checkpoint)
test/         # pytest unit tests + live API key validation scripts
```

## Notes

This is a research/thesis codebase under active development. The old CrewAI pipeline and orchestrator have been removed in favor of the LangGraph implementation above. Refer to [CLAUDE.md](CLAUDE.md) for the authoritative, up-to-date architecture reference used during development.
