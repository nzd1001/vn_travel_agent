<div align="center">

# 🇻🇳 Hành Trình AI — Agentic Vietnam Trip Planner

**A multi-agent LLM system that researches, optimizes, and writes personalized day-by-day itineraries for Vietnam, with a human in the loop.**

*Master's thesis project · Data Science & Artificial Intelligence*

[![Python](https://img.shields.io/badge/Python-3.10–3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C?logo=langchain&logoColor=white)](https://github.com/langchain-ai/langgraph)
[![OR-Tools](https://img.shields.io/badge/OR--Tools-OP--TW_solver-4285F4?logo=google&logoColor=white)](https://developers.google.com/optimization)
[![FastAPI](https://img.shields.io/badge/FastAPI-SSE_streaming-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Supabase](https://img.shields.io/badge/Supabase-Postgres_+_pgvector-3FCF8E?logo=supabase&logoColor=white)](https://supabase.com/)
[![Tests](https://img.shields.io/badge/tests-172_passing-brightgreen?logo=pytest&logoColor=white)](test/)

### [▶️ Watch the demo](https://drive.google.com/file/d/13CnPmd_oqmTjo2pporhv6254AcsZuq-f/view?usp=drive_link)

<img src="assets/plan.png" alt="Generated 3-day Phan Thiết itinerary: chat on the left, day-by-day plan with transit times in the middle, route map on the right" width="100%">

</div>

---

## ✨ Highlights

- **Multi-agent LangGraph pipeline.** Hotel, things-to-do, and transport researcher agents run in parallel. Each one runs a ReAct tool-calling loop over real travel APIs, and its output is checked against a Pydantic schema.
- **Human-in-the-loop checkpoint.** The graph pauses with `interrupt()` and shows option cards. The user picks a hotel and marks each place as *must-have*, *interested*, or *rejected*, or types a change request in natural language. A change request re-runs only the affected agents, for up to 3 rounds.
- **Constraint optimization instead of LLM guesswork.** An OR-Tools **Orienteering Problem with Time Windows (OP-TW)** solver picks, orders, and schedules places within each day's time budget. Lunch and dinner are placed by the solver inside their time windows, and real travel times come from a distance matrix.
- **Grounded generation.** The final LLM (GPT-5.1, structured output) only writes descriptions over the solver's fixed plan. It cannot add, drop, reorder, or invent places.
- **Long-term personalization.** Self-hosted **Mem0** on pgvector learns user preferences from chat and HITL reactions. Those preferences are fed into every agent on later trips.
- **Production-style backend.** FastAPI with SSE streaming and JWT auth. The two-phase HITL flow is stored in a Postgres checkpointer, so it survives server restarts, and LangSmith traces every run.
- **Rigorous evaluation.** A controlled ablation measures the optimizer's contribution with deterministic metrics that need no judge, plus an LLM judge from a different model family (Claude) to avoid self-preference bias.

## 📸 Human-in-the-Loop Checkpoint

Between research and planning, the user picks a hotel and reacts to things to do. These choices become hard constraints and boosts in the solver.

<img src="assets/options.png" alt="HITL checkpoint: hotel option cards with photos, prices and ratings, followed by the things-to-do selection grid" width="100%">

## 📊 Results

The full pipeline with the OP-TW solver is compared with **the same pipeline where an LLM does the select/order/schedule step** (optimizer ablation) and with a zero-shot GPT-4o baseline. The test set has 7 trips across Vietnam.

| Metric | Zero-shot GPT-4o | Pipeline + LLM ordering | **Pipeline + OP-TW (proposed)** |
| --- | ---: | ---: | ---: |
| Constraint satisfaction ↑ (share of valid days) | n/a | 0.29 ± 0.26 | **1.00 ± 0.00** |
| Transit share ↓ (travel / (travel + visit)) | n/a | 0.089 ± 0.046 | **0.067 ± 0.036** |
| LLM-judge overall (1–10) | 7.71 | 7.80 | 7.81 |
| Cost per trip (USD) | 0.024 | 0.100 | 0.095 |

- **Feasibility:** every day the solver produced was valid. The LLM ordering produced at least one infeasible or out-of-window day **in every trip**.
- **Routing:** the solver's routes were tighter **in 7/7 trips** (sign test p ≈ 0.016), with no extra cost or latency.
- **Finding:** the subjective LLM judge **could not tell** feasible plans from infeasible ones. That is why the thesis relies on deterministic metrics.

## 🏗️ Architecture

```mermaid
flowchart TD
    U([User · React SPA]) -->|chat| C[Chat agent<br/>GPT-4o function calling]
    C -->|trip confirmed| X[context_extractor]
    X --> H[hotel_researcher<br/>Booking.com]
    X --> A[activity_researcher<br/>SerpAPI Maps + KB]
    X --> T[transport_researcher<br/>Flights + Directions]
    H & A & T --> S[synthesizer]
    S --> I{{hitl_checkpoint<br/>interrupt}}
    I -->|change request| M[hitl_modification_router] -->|re-run targeted agents| S
    I -->|proceed| G[geocode_hotel]
    G --> R[restaurant_candidates]
    R --> O[route_optimizer<br/>OR-Tools OP-TW]
    O --> TT[travel_times<br/>Goong Distance Matrix]
    TT --> P[planner<br/>GPT-5.1 · binding prose]
    P --> F[finalize<br/>coords · photos · save]
    F --> U
```

| Layer | Role |
| --- | --- |
| **React SPA** (`app/`) | Chat → HITL cards → tabbed itinerary + interactive Mapbox map; post-plan modification |
| **FastAPI** (`src/ai_travel_agent/api/`) | Chat, auth, LangGraph start/stream/resume endpoints (SSE), ZIP export |
| **LangGraph** (`src/ai_travel_agent/graph/`) | `StateGraph` above + a modification mini-graph for edits after the plan is done |
| **Optimization** (`src/ai_travel_agent/optimization/`) | OP-TW solver + deterministic utility (rating + HITL verdicts) |
| **Data** | Supabase Postgres: users, jobs, trips, curated attraction/cuisine knowledge base, Mem0 vectors |

For the module-by-module reference, see [CLAUDE.md](CLAUDE.md). For the solver formulation, see [docs/optimization_algorithm.md](docs/optimization_algorithm.md).

## 🧰 Tech Stack

| Area | Tools |
| --- | --- |
| **LLM & agents** | LangGraph, LangChain, OpenAI GPT-4o / GPT-4o-mini / GPT-5.1, Anthropic Claude (judge) |
| **Optimization** | Google OR-Tools (prize-collecting vehicle routing with time windows) |
| **Backend** | FastAPI, SQLAlchemy, Supabase Postgres + pgvector, Mem0, JWT |
| **Frontend** | React 19, Mapbox GL |
| **External APIs** | Booking.com (RapidAPI), TripAdvisor, SerpAPI Google Maps, Goong Maps, OpenWeather |
| **Quality** | pytest (172 unit tests), LangSmith tracing, benchmark harness with Wilcoxon tests |

## 🚀 Getting Started

**Prerequisites:** Python 3.10–3.13, [`uv`](https://docs.astral.sh/uv/), Node.js. Put the API keys in a `.env` file at the project root (the full list is in [CLAUDE.md](CLAUDE.md#environment-variables)).

```bash
# Install
crewai install            # Python deps via uv
cd app && npm install     # frontend deps

# Run
run_api                   # FastAPI backend → http://localhost:8000
cd app && npm start       # React frontend → http://localhost:3001

# Test
uv run pytest test/
```

### Reproduce the evaluation

```bash
python scripts/run_benchmark.py --runs 3                                          # 3 conditions × cases × runs → CSV
python scripts/analyze_benchmark.py exports/benchmark/benchmark_results_<ts>.csv  # tables, Wilcoxon tests, charts
python scripts/optw_sensitivity.py                                                # utility vs. daily time budget
```

## 📁 Project Structure

```text
src/ai_travel_agent/
├── api/            # FastAPI server, chat agent, auth, schemas, eval metrics
├── graph/          # LangGraph pipeline: nodes, state, prompts, checkpointer
├── optimization/   # OR-Tools OP-TW solver + utility scoring
├── memory/         # Mem0 preference memory
├── db/             # SQLAlchemy models and repositories
└── tools/          # Booking, TripAdvisor, Goong, SerpAPI, flights, weather, knowledge-base tools
app/                # React SPA (chat, HITL checkpoint, itinerary, map)
scripts/            # Benchmark, analysis, knowledge-base seeding, sensitivity sweep
test/               # pytest unit tests + live API key checks
```

<div align="center">
<sub>Built as a master's thesis in Data Science & Artificial Intelligence.</sub>
</div>
