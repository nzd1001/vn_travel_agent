# Setup & Run Guide

This guide covers installing, configuring, and running the AI Travel Agent
(Vietnam trip planner) — the FastAPI backend, the React frontend, the Streamlit
UI, the test suite, and the evaluation benchmark.

For the architecture and module-level reference, see [CLAUDE.md](CLAUDE.md).

---

## 1. Prerequisites

| Tool | Version | Purpose |
| --- | --- | --- |
| Python | 3.10 – 3.13 | backend, graph pipeline, scripts |
| [`uv`](https://docs.astral.sh/uv/) | latest | Python dependency manager (used via crewai) |
| Node.js | 18+ | React frontend (`app/`) |
| Git | any | clone the repo |

On Windows, use **Git Bash** or **PowerShell**. A note on Windows + Vietnamese
output appears in §8 (Troubleshooting).

---

## 2. Get the code

```bash
git clone <repo-url>
cd vn_travel_agent
```

---

## 3. Install dependencies

```bash
# Python deps (resolves + installs via uv)
crewai install

# React frontend deps
cd app && npm install && cd ..
```

If `crewai install` is unavailable, the equivalent is `uv sync`.

---

## 4. Configure environment variables

Create a `.env` file in the project root. Only `OPENAI_API_KEY` is strictly
required to start; the rest enable specific capabilities and degrade gracefully if
absent.

### Required

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | GPT-4o / GPT-5.1 — all agents, chat, planner |

### Recommended for the full planning pipeline

| Variable | Purpose |
| --- | --- |
| `GOONG_KEY` | Goong Maps — geocoding + Distance Matrix (travel times) |
| `RAPID_API_KEY` | Booking.com via RapidAPI — hotels + flights |
| `SERPAPI_KEY` | SerpAPI Google Maps — things-to-do + restaurant search, photo enrichment |
| `TRIPADVISOR_API_KEY` | TripAdvisor Content API — location details, reviews, photos |
| `OPENWEATHER_KEY` | OpenWeather — weather-aware planning |

### Optional

| Variable | Purpose |
| --- | --- |
| `SERPER_API_KEY` | Google search via Serper (graceful if missing) |
| `ANTHROPIC_API_KEY` | Claude judge — **only** needed to run the evaluation benchmark |
| `JUDGE_MODEL` | Judge model override (default `claude-sonnet-4-6`) |
| `JWT_SECRET_KEY` | JWT signing secret (dev placeholder if absent) |
| `DATABASE_URL` | SQLAlchemy DB URL (defaults to `sqlite:///data/travel_agent.db`) |
| `MEM0_DATABASE_URL` | Postgres URL for Mem0 preference memory (falls back to `DATABASE_URL`; Mem0 disabled if neither is Postgres) |
| `LANGSMITH_API_KEY` | LangSmith tracing (disabled if absent) |
| `LANGCHAIN_TRACING_V2` | `true` to enable LangSmith tracing |
| `LANGCHAIN_PROJECT` | LangSmith project name, e.g. `vn-travel-agent` |

Example minimal `.env`:

```dotenv
OPENAI_API_KEY=sk-...
GOONG_KEY=...
RAPID_API_KEY=...
SERPAPI_KEY=...
TRIPADVISOR_API_KEY=...
OPENWEATHER_KEY=...
```

---

## 5. Database

By default the app uses **SQLite** at `data/travel_agent.db`, created automatically
on first run — no setup needed. `init_db()` builds the ORM tables on startup.

For production, set `DATABASE_URL` to a Supabase/Postgres connection string (pgvector
recommended for embeddings + Mem0). The raw-SQL tables (`plan_jobs`, `trips`,
`destination_knowledge`, etc.) are created via the Supabase migrations, not by
`init_db()`.

Optional: seed the curated attractions/cuisines knowledge base:

```bash
python scripts/seed_kb.py            # or: --destinations "Hà Nội,Huế" --tables attractions --force
```

---

## 6. Run the app

The system has three frontends sharing one LangGraph backend. Start the backend
first.

```bash
# 1) FastAPI backend — http://localhost:8000
run_api                 # or: uvicorn ai_travel_agent.api.server:app --reload
```

```bash
# 2) React SPA (primary UI) — http://localhost:3001  (proxies to backend)
cd app && npm start
```

```bash
# 3) Streamlit UI (alternative) — http://localhost:8501
uv run streamlit run app.py
```

Typical local development uses the backend (8000) + the React app (3001). Open
`http://localhost:3001`, start a chat, confirm a trip, react to the HITL cards, and
the itinerary + map render.

---

## 7. Tests

```bash
uv run pytest test/
```

The suite is offline (no API keys needed) — external calls are mocked. A small set
of `test/*_key.py` / `test/goong/` scripts are live credential validators, run
manually, not part of the pytest suite.

> On Windows, if `uv run` fails with a file-lock error on `run_api.exe` or
> `orjson`, a server/worker is holding the venv — stop it and retry, or use
> `uv run --no-sync` (skips the pre-run sync).

---

## 8. Evaluation benchmark (optional)

Benchmarks the pipeline against two baselines (zero-shot GPT-4o, and an
LLM-ordering ablation) and writes a results CSV. Requires `ANTHROPIC_API_KEY` for
the Claude judge, plus the generation keys (OpenAI, Goong, SerpAPI, Booking).

```bash
# Full run: 3 conditions × cases × runs
python scripts/run_benchmark.py --runs 3

# Subset / single case, skip the SerpAPI place-verification metric at scoring time:
python scripts/run_benchmark.py --test-file data/benchmark_test_cases.json --runs 1 --no-grounding

# Analyze a results CSV → summary tables, Wilcoxon tests, charts:
python scripts/analyze_benchmark.py exports/benchmark/benchmark_results_<timestamp>.csv

# Optimizer sensitivity (collected utility vs daily time budget):
python scripts/optw_sensitivity.py
```

> The benchmark generates itineraries with live APIs (real cost + several minutes
> per case). On Windows, prefix with `PYTHONIOENCODING=utf-8` so Vietnamese place
> names print without a `UnicodeEncodeError` (see §9).

See [docs/evaluation_chapter.md](docs/evaluation_chapter.md) and
[docs/optimization_algorithm.md](docs/optimization_algorithm.md) for the methodology
and results.

---

## 9. Troubleshooting

**`UnicodeEncodeError: 'charmap' codec can't encode character` (Windows).** Console
output defaults to cp1252, which can't print Vietnamese diacritics. Set the encoding
before running scripts that print place names:

```bash
PYTHONIOENCODING=utf-8 python scripts/run_benchmark.py ...
```

**`uv run` fails: "The process cannot access the file ... run_api.exe / orjson"
(Windows).** A running backend or a stray Python worker is locking the virtualenv.
Stop the server (and any orphaned `python.exe` from it), then retry. For read-only
commands you can use `uv run --no-sync` to skip the dependency re-sync.

**Goong returns 403 / 1010.** The client already sends a `curl/8.0.1` User-Agent to
work around Goong rejecting the default urllib agent; ensure `GOONG_KEY` is valid.

**Mem0 / personalization disabled.** Mem0 requires a Postgres + pgvector URL
(`MEM0_DATABASE_URL` or a Postgres `DATABASE_URL`). With the default SQLite, Mem0
no-ops and the app runs without cross-trip personalization.

**Backend starts but planning fails on tools.** Check the recommended keys in §4 —
the researchers degrade gracefully when a single provider is missing, but a hotel or
maps key absence will visibly reduce results.
```
