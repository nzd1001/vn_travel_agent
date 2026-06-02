# CrewAI → LangGraph Migration Design

**Date:** 2026-06-02
**Branch:** redesign2
**Scope:** Full stack — replace `crew.py` + `orchestrator.py` with a single LangGraph `StateGraph`, checkpointer-backed HITL, and LangSmith tracing.

---

## Motivation

| Goal | Current pain | LangGraph solution |
|---|---|---|
| **B — Control** | CrewAI's tool loop is opaque; brace-escaping hacks in task templates; no retry on bad JSON; HITL is a manual `threading.Thread` + `hitl_wait` DB dance | Custom nodes with explicit ReAct loops; `with_structured_output` + retry; `interrupt()` for first-class HITL |
| **C — Observability** | Manual `---TRACE---` block parsing; `agent_traces` table; `tracing.py` boilerplate | LangSmith auto-traces every node, tool call, LLM invocation via env vars only |

**Out of scope:** chat agent (`chat_agent.py`), React frontend logic, all tools, OR-Tools optimizer, DB schema (except adding checkpointer tables).

---

## Architecture

### Single Graph, One Thread ID per Trip

One `StateGraph[TravelState]` handles the full lifecycle. `thread_id = trip_id` throughout. The checkpointer preserves all state across the `interrupt()` — no re-serializing, no second job record.

```
START
  │
  ├─ route_researchers()  ← conditional Send (parallel fan-out)
  │     ├── hotel_researcher_node
  │     ├── activity_researcher_node
  │     ├── attraction_researcher_node
  │     └── flight_researcher_node  (only when task_packet.origin_city is set)
  │                     (fan-in — LangGraph waits for all Send targets)
  ▼
synthesizer_node          ← merges parallel outputs → DiscoveryResult (structured output + 3-attempt retry)
  │
  ▼
hitl_checkpoint_node      ← interrupt(discovery_result)
  │                          graph pauses; frontend shows HITL cards
  │                          resumes via Command(resume=preference_packet)
  ▼
geocode_hotel_node         ← Goong geocode (pure Python, no LLM)
  │
  ▼
ilp_optimizer_node         ← OR-Tools MIP (pure Python, unchanged from optimization.py)
  │
  ▼
restaurant_node            ← LLM + SerpAPI tools (custom ReAct loop)
  │
  ▼
planner_node               ← LLM gpt-5.1 + goong/weather tools → ItineraryJSON structured output + retry
  │
  ▼
finalize_node              ← inject coords + travel times + restaurant media (pure Python)
  │
  END
```

**Replaces:**
- `discovery_crew()` + parallel async tasks → `route_researchers()` + parallel nodes
- `targeted_crew()` + `restaurant_crew()` + `planner_crew()` → `restaurant_node` + `planner_node`
- `orchestrator._run_discovery()` + `_run_planning()` + `threading.Thread` → graph execution
- `hitl_wait` DB status + `submit_preferences()` thread → `interrupt()` + `Command(resume=...)`

---

## State

```python
# graph/state.py
from typing import TypedDict

class TravelState(TypedDict):
    # Input
    task_packet: dict          # TaskPacket fields (destination, days, budget, etc.)
    user_id: str | None
    trip_id: str

    # Parallel researcher outputs (each node writes a unique key — no reducer conflict)
    hotel_result: str
    activity_result: str
    attraction_result: str
    flight_result: str         # empty string when no flight needed

    # Discovery → HITL
    discovery_result: dict     # DiscoveryResult (set by synthesizer_node)
    preference_packet: dict    # PreferencePacket (returned by interrupt() on resume)

    # Planning phase
    hotel_name: str
    hotel_lat: float
    hotel_lng: float
    ilp_skeleton: dict
    evening_pool: list
    restaurant_result: str
    itinerary_json: dict
    itinerary_md: str
```

---

## Custom Nodes

### Shared ReAct loop helper

All researcher and restaurant nodes share one async helper. Replaces CrewAI's opaque tool loop.

```python
# graph/nodes/utils.py
async def run_react_loop(llm, messages: list, max_iterations: int = 8) -> str:
    for _ in range(max_iterations):
        response = await llm.ainvoke(messages)
        if not response.tool_calls:
            return response.content
        messages.append(response)
        for tc in response.tool_calls:
            result = await execute_tool(tc)
            messages.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
    return response.content
```

`max_iterations` prevents infinite loops. Each node can override it.

### Researcher nodes (hotel, activity, attraction, flight)

All follow identical pattern — hotel shown as example:

```python
# graph/nodes/researchers.py
async def hotel_researcher_node(state: TravelState) -> dict:
    llm = ChatOpenAI(model="gpt-4o-mini").bind_tools([
        BookingSearchLocationsTool(),
        BookingSearchHotelsTool(),
        BookingHotelDetailsTool(),
    ])
    messages = [
        SystemMessage(PROMPTS["hotel_researcher"]),   # loaded from agents.yaml
        HumanMessage(build_hotel_task(state["task_packet"])),
    ]
    result = await run_react_loop(llm, messages)
    return {"hotel_result": result}
```

- `activity_researcher_node` → `{"activity_result": ...}`
- `attraction_researcher_node` → `{"attraction_result": ...}`
- `flight_researcher_node` → `{"flight_result": ...}` (only invoked when `origin_city` set)

### Parallel fan-out via Send

```python
# graph/graphs.py
from langgraph.types import Send

def route_researchers(state: TravelState) -> list[Send]:
    sends = [
        Send("hotel_researcher", state),
        Send("activity_researcher", state),
        Send("attraction_researcher", state),
    ]
    if state["task_packet"].get("origin_city"):
        sends.append(Send("flight_researcher", state))
    return sends
```

LangGraph waits for all `Send` targets before executing `synthesizer_node`.

### Synthesizer node — structured output + retry

```python
# graph/nodes/synthesizer.py
async def synthesizer_node(state: TravelState) -> dict:
    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(DiscoveryResult)
    prompt = build_synthesis_prompt(state)
    for attempt in range(3):
        try:
            result: DiscoveryResult = await llm.ainvoke([
                SystemMessage(PROMPTS["research_synthesizer"]),
                HumanMessage(prompt),
            ])
            return {"discovery_result": result.model_dump()}
        except Exception:
            if attempt == 2:
                return {"discovery_result": DiscoveryResult(
                    destination=state["task_packet"]["destination"]
                ).model_dump()}
```

No brace-escaping — `with_structured_output` handles JSON parsing internally.

### HITL checkpoint node

```python
# graph/nodes/synthesizer.py
from langgraph.types import interrupt

async def hitl_checkpoint_node(state: TravelState) -> dict:
    # Enrich discovery result (SerpAPI photo/URL fill)
    enriched = enrich_discovery_result(
        state["discovery_result"],
        state["task_packet"]["destination"],
    )
    # Write enriched result to DKB cache
    _write_discovery_to_dkb(state["task_packet"]["destination"], enriched)

    # Graph pauses here. enriched is surfaced as interrupt value.
    # Resumes when Command(resume=preference_packet) is submitted.
    preference_packet: dict = interrupt(enriched)

    return {
        "discovery_result": enriched,
        "preference_packet": preference_packet,
    }
```

### Planning nodes

```python
# graph/nodes/planners.py

async def geocode_hotel_node(state: TravelState) -> dict:
    # Pure Python — _geocode_hotel() moved unchanged from orchestrator.py
    hotel_name, lat, lng = _resolve_hotel(state)
    return {"hotel_name": hotel_name, "hotel_lat": lat, "hotel_lng": lng}

async def ilp_optimizer_node(state: TravelState) -> dict:
    # Pure Python — optimize_daily_schedule() from optimization.py unchanged
    result = optimize_daily_schedule(
        num_days=state["task_packet"]["days"],
        hotel_coords=(state["hotel_lat"], state["hotel_lng"]),
        attractions=_filter_accepted_cards(state),
    )
    return {"ilp_skeleton": result["schedule"], "evening_pool": result["evening_pool"]}

async def restaurant_node(state: TravelState) -> dict:
    # LLM + SerpAPI — same ReAct loop pattern as researchers
    llm = ChatOpenAI(model="gpt-4o-mini").bind_tools([SerpApiMapsSearchTool()])
    ...
    return {"restaurant_result": result}

async def planner_node(state: TravelState) -> dict:
    # LLM gpt-5.1 + structured output + 3-attempt retry with correction prompt
    llm = ChatOpenAI(model="gpt-5.1").with_structured_output(ItineraryJSON)
    messages = build_planner_messages(state)
    for attempt in range(3):
        try:
            result = await llm.ainvoke(messages)
            return {"itinerary_json": result.model_dump()}
        except Exception as e:
            if attempt == 2: raise
            messages.append(HumanMessage(f"Output failed validation: {e}. Fix and retry."))

async def finalize_node(state: TravelState) -> dict:
    # Pure Python — all helpers moved unchanged from orchestrator.py
    itinerary = _inject_coords_from_skeleton(
        state["itinerary_json"], state["ilp_skeleton"],
        state["restaurant_result"], state["hotel_lat"], state["hotel_lng"],
    )
    itinerary = _inject_restaurant_media(itinerary, state["discovery_result"])
    itinerary = compute_daily_travel_times(itinerary, state["hotel_lat"], state["hotel_lng"])
    _inject_hotel_meta(itinerary, state)
    md = itinerary_json_to_markdown(itinerary)
    # Save trip memory + preferences post-plan
    await _post_plan_saves(state, itinerary, md)
    return {"itinerary_json": itinerary, "itinerary_md": md}
```

---

## Graph Wiring

```python
# graph/graphs.py
from langgraph.graph import StateGraph, START, END

def build_travel_graph() -> StateGraph:
    g = StateGraph(TravelState)

    g.add_node("hotel_researcher",      hotel_researcher_node)
    g.add_node("activity_researcher",   activity_researcher_node)
    g.add_node("attraction_researcher", attraction_researcher_node)
    g.add_node("flight_researcher",     flight_researcher_node)
    g.add_node("synthesizer",           synthesizer_node)
    g.add_node("hitl_checkpoint",       hitl_checkpoint_node)
    g.add_node("geocode_hotel",         geocode_hotel_node)
    g.add_node("ilp_optimizer",         ilp_optimizer_node)
    g.add_node("restaurant",            restaurant_node)
    g.add_node("planner",               planner_node)
    g.add_node("finalize",              finalize_node)

    g.add_conditional_edges(START, route_researchers)
    g.add_edge("hotel_researcher",      "synthesizer")
    g.add_edge("activity_researcher",   "synthesizer")
    g.add_edge("attraction_researcher", "synthesizer")
    g.add_edge("flight_researcher",     "synthesizer")
    g.add_edge("synthesizer",           "hitl_checkpoint")
    g.add_edge("hitl_checkpoint",       "geocode_hotel")
    g.add_edge("geocode_hotel",         "ilp_optimizer")
    g.add_edge("ilp_optimizer",         "restaurant")
    g.add_edge("restaurant",            "planner")
    g.add_edge("planner",               "finalize")
    g.add_edge("finalize",              END)

    return g
```

---

## Checkpointer

```python
# graph/checkpointer.py
async def get_checkpointer():
    db_url = os.getenv("DATABASE_URL", "")
    if "postgres" in db_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        cp = AsyncPostgresSaver.from_conn_string(db_url)
        await cp.setup()   # creates langgraph_checkpoints + langgraph_writes in Supabase
        return cp
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    return AsyncSqliteSaver.from_conn_string("data/checkpoints.db")
```

Graph compiled once at FastAPI startup:

```python
# api/server.py (lifespan)
checkpointer = await get_checkpointer()
travel_graph = build_travel_graph().compile(checkpointer=checkpointer)
```

---

## FastAPI Endpoints (new `/api/langgraph/*`)

All three replace the existing `/api/orchestrate/*` routes. Existing routes kept during transition.

### POST `/api/langgraph/start`
Saves initial inputs to `plan_jobs`, returns `trip_id` immediately. Does not start graph.

### GET `/api/langgraph/{trip_id}/stream`
Starts (or resumes) graph execution, streams SSE events:

```python
async def generate():
    config = {"configurable": {"thread_id": trip_id}}
    inputs = await load_trip_inputs(trip_id)   # TaskPacket dict OR Command(resume=packet)

    async for event in travel_graph.astream_events(inputs, config=config, version="v2"):
        if event["event"] == "on_chain_start" and event["name"] in PLAN_NODES:
            yield sse({"type": "status", "node": event["name"]})
        elif event["event"] == "on_tool_start":
            yield sse({"type": "tool_call", "tool": event["name"]})

    state = await travel_graph.aget_state(config)
    if state.next:   # graph paused at interrupt()
        discovery = state.tasks[0].interrupts[0].value
        yield sse({"type": "hitl_checkpoint", "discovery_result": discovery})
    else:
        yield sse({"type": "complete", "result": state.values["itinerary_json"]})
```

### POST `/api/langgraph/{trip_id}/preferences`
Stores `Command(resume=preference_packet)` in `plan_jobs.preference_packet_json`. Frontend then reconnects to stream endpoint.

`load_trip_inputs()` logic:
- If `plan_jobs.preference_packet_json` is set → return `Command(resume=preference_packet_json)` (graph resumes from interrupt)
- Else → return `task_packet_json` as dict (graph starts fresh from START)

---

## `plan_jobs` Table — Simplified

LangGraph checkpointer owns graph state. `plan_jobs` retains only trip metadata + result:

| Column | Kept | Reason |
|---|---|---|
| `id`, `user_id`, `destination`, `days`, `start_date` | ✅ | Trip metadata |
| `task_packet_json` | ✅ | `load_trip_inputs()` reads initial inputs |
| `preference_packet_json` | ✅ | Stores `Command(resume=...)` before stream reconnect |
| `result_json`, `itinerary_json` | ✅ | Download endpoints |
| `status` | ✅ simplified | `pending → running → hitl_wait → complete/error` for REST poll |
| `discovery_result_json` | ❌ | Lives in checkpointer state |

---

## LangSmith Tracing

Zero code change. Add to `.env`:

```
LANGSMITH_API_KEY=...
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=vn-travel-agent
```

Every node, tool call, and LLM invocation auto-traced. The `agent_traces` table and `agent_trace_repo.py` are deleted — LangSmith replaces them entirely.

---

## File Changes Summary

### New

```
src/ai_travel_agent/graph/
├── __init__.py
├── state.py
├── graphs.py
├── checkpointer.py
├── prompts.py           # loads agents.yaml → dict of system prompts
└── nodes/
    ├── __init__.py
    ├── utils.py         # run_react_loop, execute_tool, sse helpers
    ├── researchers.py   # hotel, activity, attraction, flight nodes
    ├── synthesizer.py   # synthesizer_node, hitl_checkpoint_node
    └── planners.py      # geocode, ilp, restaurant, planner, finalize nodes
```

### Deleted

| File | Replaced by |
|---|---|
| `src/ai_travel_agent/crew.py` | `graph/graphs.py` + `graph/nodes/` |
| `src/ai_travel_agent/api/orchestrator.py` | `graph/` package |
| `src/ai_travel_agent/tracing.py` | LangSmith env vars |
| `src/ai_travel_agent/db/agent_trace_repo.py` | LangSmith |

### Modified

| File | Change |
|---|---|
| `api/server.py` | Add `/api/langgraph/*` routes + async lifespan for checkpointer init |
| `db/plan_job_repo.py` | Add `store_trip_inputs`, `load_trip_inputs`, `mark_trip_resuming` |
| `pyproject.toml` | Add `langgraph`, `langgraph-checkpoint-sqlite`, `langgraph-checkpoint-postgres`, `langsmith` |

### Unchanged

All tools, `optimization.py`, all DB models/repos (except agent_trace_repo), `chat_agent.py`, auth, preferences, React frontend (SSE event `type` field changes, shape otherwise same), `config/agents.yaml`.

---

## Modification Mini-Graph

`modification_crew()` in `crew.py` handles post-plan changes (hotel/restaurant/activity/schedule). It becomes a separate small graph — **not** part of the main travel graph.

```
START
  │
  ├─ route_modification()  ← conditional: what = hotel/restaurant/activity → researcher node
  │     ├── hotel_researcher_node      (only for what="hotel")
  │     ├── restaurant_researcher_node (only for what="restaurant")
  │     └── attraction_researcher_node (only for what="activity")
  │                     ↓ (or skip directly to planner if what="schedule"/"general")
  ▼
modification_planner_node   ← LLM gpt-5.1 + structured output ItineraryJSON + retry
  │
  END
```

State: `ModificationState` holds `current_itinerary_json`, `modification_request` dict, optional `research_result`, `updated_itinerary_json`.

Endpoints: existing `/api/orchestrate/{trip_id}/modify` and `/modify/{modify_id}/stream` wired to this mini-graph instead of `modification_crew()`. No checkpointer needed (no interrupt — runs to completion in one pass).

Researcher nodes are reused from main graph — same node functions, different graph.

---

## Migration Strategy

Old `/api/orchestrate/*` routes and `crew.py` stay live during implementation. New `/api/langgraph/*` routes added in parallel. Frontend switches over only after new routes are validated end-to-end. Old code deleted in a final cleanup pass.
