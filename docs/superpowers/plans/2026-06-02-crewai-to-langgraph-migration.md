# CrewAI → LangGraph Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the CrewAI crew/orchestrator layer with a single LangGraph `StateGraph` backed by an async Postgres/SQLite checkpointer, giving first-class HITL via `interrupt()`, full LangSmith tracing, and explicit retry logic — without touching any tools, DB models, or the React frontend's behavior.

**Architecture:** A single `TravelState`-typed graph runs discovery nodes in parallel (via `Send`), pauses at a HITL checkpoint via `interrupt()`, then resumes through planning nodes. A separate `ModificationGraph` handles post-plan edits. Both graphs compile with an `AsyncSqliteSaver` (dev) / `AsyncPostgresSaver` (prod) checkpointer. New `/api/langgraph/*` FastAPI routes replace `/api/orchestrate/*` routes.

**Tech Stack:** `langgraph>=0.3`, `langgraph-checkpoint-sqlite`, `langgraph-checkpoint-postgres`, `langsmith`, `langchain-openai`, `langchain-core`, `pytest-asyncio`

**Critical note on tools:** All project tools inherit from `crewai.tools.BaseTool` which is NOT a subclass of `langchain_core.tools.BaseTool`. A `wrap_for_bind()` utility converts them for `bind_tools()`. Execution still calls the original `_run()` directly.

---

## File Map

### New files
```
src/ai_travel_agent/graph/__init__.py
src/ai_travel_agent/graph/state.py           # TravelState + ModificationState TypedDicts
src/ai_travel_agent/graph/prompts.py         # loads agents.yaml → system prompt strings
src/ai_travel_agent/graph/checkpointer.py    # AsyncSqliteSaver / AsyncPostgresSaver factory
src/ai_travel_agent/graph/enrichment.py      # photo/URL enrichment helpers (extracted from orchestrator.py)
src/ai_travel_agent/graph/graphs.py          # build_travel_graph() + build_modification_graph()
src/ai_travel_agent/graph/nodes/__init__.py
src/ai_travel_agent/graph/nodes/utils.py     # wrap_for_bind, bind_crewai_tools, run_react_loop
src/ai_travel_agent/graph/nodes/researchers.py  # hotel, activity, attraction, flight nodes
src/ai_travel_agent/graph/nodes/synthesizer.py  # synthesizer_node + hitl_checkpoint_node
src/ai_travel_agent/graph/nodes/planners.py     # geocode, ilp, restaurant, planner, finalize nodes
test/graph/__init__.py
test/graph/test_utils.py
test/graph/test_researchers.py
test/graph/test_synthesizer.py
test/graph/test_planners.py
test/graph/test_graphs.py
test/graph/test_modification_graph.py
```

### Modified files
```
pyproject.toml                               # add langgraph, langsmith, pytest-asyncio deps
src/ai_travel_agent/db/plan_job_repo.py      # add store_trip_inputs, load_trip_inputs, mark_trip_resuming
src/ai_travel_agent/api/server.py            # add /api/langgraph/* routes + async lifespan
```

### Deleted (Task 15 only — after new routes are validated)
```
src/ai_travel_agent/crew.py
src/ai_travel_agent/api/orchestrator.py
src/ai_travel_agent/tracing.py
src/ai_travel_agent/db/agent_trace_repo.py
```

---

## Task 1: Add Dependencies

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add LangGraph, LangSmith, and test packages to pyproject.toml**

```toml
# pyproject.toml — add to dependencies list:
"langgraph>=0.3.0",
"langgraph-checkpoint-sqlite>=2.0.0",
"langgraph-checkpoint-postgres>=2.0.0",
"langsmith>=0.1.0",
"langchain-openai>=0.2.0",
"langchain-core>=0.3.0",
```

```toml
# pyproject.toml — add to [dependency-groups] dev:
"pytest-asyncio>=0.24.0",
```

- [ ] **Step 2: Sync dependencies**

```bash
crewai install
```

Expected: installs without error. If version conflicts, relax the lower bound (e.g. `>=0.2.0`).

- [ ] **Step 3: Verify imports work**

```bash
uv run python -c "import langgraph; import langsmith; import langchain_openai; print('OK')"
```

Expected output: `OK`

- [ ] **Step 4: Create directory structure**

```bash
mkdir -p src/ai_travel_agent/graph/nodes
mkdir -p test/graph
```

```bash
# Create __init__.py files
echo "" > src/ai_travel_agent/graph/__init__.py
echo "" > src/ai_travel_agent/graph/nodes/__init__.py
echo "" > test/graph/__init__.py
```

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/ai_travel_agent/graph/ test/graph/
git commit -m "feat: add langgraph and langsmith dependencies"
```

---

## Task 2: TravelState + Prompts Loader

**Files:**
- Create: `src/ai_travel_agent/graph/state.py`
- Create: `src/ai_travel_agent/graph/prompts.py`
- Create: `test/graph/test_utils.py` (prompts test here for now)

- [ ] **Step 1: Write failing tests**

```python
# test/graph/test_utils.py
import pytest
from pathlib import Path


def test_travel_state_is_typed_dict():
    from ai_travel_agent.graph.state import TravelState
    assert hasattr(TravelState, "__annotations__")
    keys = TravelState.__annotations__.keys()
    assert "task_packet" in keys
    assert "hotel_result" in keys
    assert "discovery_result" in keys
    assert "preference_packet" in keys
    assert "itinerary_json" in keys


def test_modification_state_is_typed_dict():
    from ai_travel_agent.graph.state import ModificationState
    keys = ModificationState.__annotations__.keys()
    assert "modification" in keys
    assert "research_result" in keys
    assert "updated_itinerary_json" in keys


def test_get_agent_prompt_hotel():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    prompt = get_agent_prompt("hotel_researcher")
    assert "hotel" in prompt.lower()
    assert len(prompt) > 50


def test_get_agent_prompt_unknown_raises():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    with pytest.raises(KeyError):
        get_agent_prompt("nonexistent_agent_xyz")


def test_get_agent_prompt_all_agents():
    from ai_travel_agent.graph.prompts import get_agent_prompt
    for name in ["hotel_researcher", "restaurant_researcher", "attractions_researcher",
                 "flight_researcher", "research_synthesizer", "itinerary_planner"]:
        prompt = get_agent_prompt(name)
        assert isinstance(prompt, str)
        assert len(prompt) > 20
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_utils.py -v
```

Expected: `ImportError` or `ModuleNotFoundError`

- [ ] **Step 3: Create state.py**

```python
# src/ai_travel_agent/graph/state.py
from typing import TypedDict


class TravelState(TypedDict):
    # ── Input ─────────────────────────────────────────────────────────────────
    task_packet: dict      # TaskPacket fields: destination, days, budget, start_date, language, origin_city, etc.
    user_id: str | None
    trip_id: str

    # ── Parallel researcher outputs (each node writes a unique key) ────────────
    hotel_result: str
    activity_result: str
    attraction_result: str
    flight_result: str     # empty string when no flight needed

    # ── Discovery → HITL ──────────────────────────────────────────────────────
    discovery_result: dict     # DiscoveryResult.model_dump()
    preference_packet: dict    # PreferencePacket.model_dump() (returned by interrupt() on resume)

    # ── Planning phase ─────────────────────────────────────────────────────────
    hotel_name: str
    hotel_lat: float
    hotel_lng: float
    ilp_skeleton: dict
    evening_pool: list
    restaurant_result: str
    itinerary_json: dict
    itinerary_md: str


class ModificationState(TypedDict):
    modification: dict              # {what, details, day, trip_context, current_itinerary_json}
    research_result: str            # set by optional researcher node; empty string if skipped
    updated_itinerary_json: dict    # final output
```

- [ ] **Step 4: Create prompts.py**

```python
# src/ai_travel_agent/graph/prompts.py
import yaml
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _load_agents_config() -> dict:
    path = Path(__file__).parent.parent / "config" / "agents.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_agent_prompt(agent_name: str) -> str:
    """Return combined system prompt for agent from agents.yaml (role + goal + backstory)."""
    config = _load_agents_config()
    if agent_name not in config:
        raise KeyError(f"Agent '{agent_name}' not found in agents.yaml. "
                       f"Available: {list(config.keys())}")
    cfg = config[agent_name]
    role = cfg.get("role", "").strip()
    goal = cfg.get("goal", "").strip()
    backstory = cfg.get("backstory", "").strip()
    return f"Role: {role}\n\nGoal: {goal}\n\n{backstory}"
```

- [ ] **Step 5: Run tests to verify pass**

```bash
uv run pytest test/graph/test_utils.py -v
```

Expected: all 5 tests PASS

- [ ] **Step 6: Commit**

```bash
git add src/ai_travel_agent/graph/state.py src/ai_travel_agent/graph/prompts.py test/graph/test_utils.py
git commit -m "feat(graph): add TravelState, ModificationState, and prompts loader"
```

---

## Task 3: ReAct Loop Utilities

**Files:**
- Create: `src/ai_travel_agent/graph/nodes/utils.py`
- Modify: `test/graph/test_utils.py` (add ReAct loop tests)

- [ ] **Step 1: Write failing tests**

```python
# Append to test/graph/test_utils.py

import pytest


@pytest.mark.asyncio
async def test_run_react_loop_no_tool_calls():
    """Loop returns immediately when LLM produces no tool calls."""
    from unittest.mock import AsyncMock, MagicMock
    from langchain_core.messages import AIMessage, HumanMessage
    from ai_travel_agent.graph.nodes.utils import run_react_loop

    mock_response = AIMessage(content="Final answer here")
    mock_response.tool_calls = []

    bound_llm = MagicMock()
    bound_llm.ainvoke = AsyncMock(return_value=mock_response)

    messages = [HumanMessage(content="Do something")]
    result = await run_react_loop(bound_llm, messages, tool_map={})

    assert result == "Final answer here"
    bound_llm.ainvoke.assert_called_once()


@pytest.mark.asyncio
async def test_run_react_loop_one_tool_call():
    """Loop executes one tool call then returns LLM's final text."""
    from unittest.mock import AsyncMock, MagicMock
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from ai_travel_agent.graph.nodes.utils import run_react_loop

    first_response = AIMessage(content="")
    first_response.tool_calls = [{"id": "call1", "name": "my_tool", "args": {"x": 1}}]
    final_response = AIMessage(content="Done")
    final_response.tool_calls = []

    bound_llm = MagicMock()
    bound_llm.ainvoke = AsyncMock(side_effect=[first_response, final_response])

    mock_tool = MagicMock()
    mock_tool._run = MagicMock(return_value="tool output")

    messages = [HumanMessage(content="Do something")]
    result = await run_react_loop(bound_llm, messages, tool_map={"my_tool": mock_tool})

    assert result == "Done"
    mock_tool._run.assert_called_once_with(x=1)
    assert bound_llm.ainvoke.call_count == 2
    # ToolMessage appended to messages
    assert any(isinstance(m, ToolMessage) for m in messages)


def test_wrap_for_bind_creates_structured_tool():
    """wrap_for_bind converts a CrewAI tool to a LangChain StructuredTool."""
    from unittest.mock import MagicMock
    from pydantic import BaseModel, Field
    from langchain_core.tools import StructuredTool
    from ai_travel_agent.graph.nodes.utils import wrap_for_bind

    class FakeSchema(BaseModel):
        query: str = Field(..., description="search query")

    fake_tool = MagicMock()
    fake_tool.name = "fake_tool"
    fake_tool.description = "A fake tool"
    fake_tool.args_schema = FakeSchema
    fake_tool._run = MagicMock(return_value="result")

    lc_tool = wrap_for_bind(fake_tool)

    assert isinstance(lc_tool, StructuredTool)
    assert lc_tool.name == "fake_tool"
    assert lc_tool.description == "A fake tool"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_utils.py -v -k "react_loop or wrap_for_bind"
```

Expected: `ImportError` on `from ai_travel_agent.graph.nodes.utils import run_react_loop`

- [ ] **Step 3: Create nodes/utils.py**

```python
# src/ai_travel_agent/graph/nodes/utils.py
import logging
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import StructuredTool

log = logging.getLogger(__name__)


def wrap_for_bind(tool: Any) -> StructuredTool:
    """Convert a CrewAI BaseTool to a LangChain StructuredTool for use with bind_tools().

    CrewAI's BaseTool is not a subclass of langchain_core BaseTool.
    This wrapper exposes the same schema so the LLM can generate tool calls,
    while execution still routes back to the original _run() method.
    """
    captured = tool

    def _invoke(**kwargs: Any) -> str:
        return str(captured._run(**kwargs))

    return StructuredTool.from_function(
        func=_invoke,
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        return_direct=False,
    )


def bind_crewai_tools(llm: Any, tools: list) -> tuple[Any, dict[str, Any]]:
    """Bind CrewAI tools to an LLM for schema-aware tool calling.

    Returns:
        bound_llm: LLM with tool schemas attached.
        tool_map: dict of tool.name → original CrewAI tool (for execution).
    """
    lc_tools = [wrap_for_bind(t) for t in tools]
    bound_llm = llm.bind_tools(lc_tools)
    tool_map = {t.name: t for t in tools}
    return bound_llm, tool_map


async def run_react_loop(
    bound_llm: Any,
    messages: list[BaseMessage],
    tool_map: dict[str, Any],
    max_iterations: int = 8,
) -> str:
    """Async ReAct loop: LLM call → execute tool calls → repeat until no tool calls.

    Args:
        bound_llm: LLM already bound with tool schemas.
        messages: Conversation history (mutated in place — caller sees appended messages).
        tool_map: Map of tool name → CrewAI tool instance for execution.
        max_iterations: Max number of LLM+tool rounds before returning.

    Returns:
        The final LLM text response (content of the last AIMessage with no tool calls).
    """
    response: AIMessage | None = None

    for iteration in range(max_iterations):
        response = await bound_llm.ainvoke(messages)

        if not response.tool_calls:
            return response.content or ""

        messages.append(response)
        for tc in response.tool_calls:
            tool = tool_map.get(tc["name"])
            if tool is None:
                result_str = f"Unknown tool '{tc['name']}'. Available: {list(tool_map)}"
                log.warning("Unknown tool requested: %s", tc["name"])
            else:
                try:
                    result_str = str(tool._run(**tc["args"]))
                except Exception as exc:
                    result_str = f"Tool error: {exc}"
                    log.warning("Tool '%s' raised: %s", tc["name"], exc)

            messages.append(
                ToolMessage(
                    content=result_str,
                    tool_call_id=tc["id"],
                    name=tc["name"],
                )
            )
        log.debug("react_loop iteration %d: %d tool calls processed", iteration + 1, len(response.tool_calls))

    log.warning("react_loop hit max_iterations=%d — returning last response", max_iterations)
    return response.content if response else ""
```

- [ ] **Step 4: Run tests to verify pass**

```bash
uv run pytest test/graph/test_utils.py -v
```

Expected: all tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/ai_travel_agent/graph/nodes/utils.py test/graph/test_utils.py
git commit -m "feat(graph): add wrap_for_bind, bind_crewai_tools, run_react_loop"
```

---

## Task 4: Researcher Nodes (Hotel, Activity, Attraction)

**Files:**
- Create: `src/ai_travel_agent/graph/nodes/researchers.py`
- Create: `test/graph/test_researchers.py`

- [ ] **Step 1: Write failing tests**

```python
# test/graph/test_researchers.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from langchain_core.messages import AIMessage


def _make_mock_llm(content: str) -> MagicMock:
    """Return a mock LLM that returns a no-tool-call AIMessage."""
    response = AIMessage(content=content)
    response.tool_calls = []
    mock = MagicMock()
    mock.ainvoke = AsyncMock(return_value=response)
    mock.bind_tools = MagicMock(return_value=mock)
    return mock


BASE_STATE = {
    "task_packet": {
        "destination": "Hội An",
        "days": 3,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-123",
    "hotel_result": "",
    "activity_result": "",
    "attraction_result": "",
    "flight_result": "",
}


@pytest.mark.asyncio
async def test_hotel_researcher_node_returns_hotel_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import hotel_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Hotels: Anantara Hoi An")):
        result = await hotel_researcher_node(BASE_STATE)

    assert "hotel_result" in result
    assert "Anantara" in result["hotel_result"]
    assert list(result.keys()) == ["hotel_result"]


@pytest.mark.asyncio
async def test_activity_researcher_node_returns_activity_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import activity_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Activities: cooking class")):
        result = await activity_researcher_node(BASE_STATE)

    assert "activity_result" in result
    assert "cooking" in result["activity_result"]


@pytest.mark.asyncio
async def test_attraction_researcher_node_returns_attraction_result():
    from unittest.mock import patch
    from ai_travel_agent.graph.nodes.researchers import attraction_researcher_node

    with patch("ai_travel_agent.graph.nodes.researchers.ChatOpenAI", return_value=_make_mock_llm("Attractions: Old Town")):
        result = await attraction_researcher_node(BASE_STATE)

    assert "attraction_result" in result
    assert "Old Town" in result["attraction_result"]
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_researchers.py -v
```

Expected: `ImportError` on `from ai_travel_agent.graph.nodes.researchers import hotel_researcher_node`

- [ ] **Step 3: Create researchers.py**

```python
# src/ai_travel_agent/graph/nodes/researchers.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.tools.booking_tool import (
    BookingHotelDetailsTool,
    BookingSearchHotelsTool,
    BookingSearchLocationsTool,
)
from ai_travel_agent.tools.flight_tool import FlightSearchTool
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

log = logging.getLogger(__name__)


def _currency(tp: dict) -> str:
    return "VND" if tp.get("language", "vi") == "vi" else "USD"


def _build_hotel_task(tp: dict) -> str:
    return (
        f"Research hotels in {tp['destination']} for {tp['days']} nights.\n"
        f"Check-in: {tp['start_date']}. Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        "Follow your tool call plan exactly: Search Locations → Search Hotels → Hotel Details for top 3.\n"
        "Output a JSON array of hotels with id, name, price, rating, area, description, url."
    )


def _build_activity_task(tp: dict) -> str:
    return (
        f"Research ACTIVITIES (experiences to DO) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        "Use Google Maps Search. Call it twice: once broad ('activities tours {destination}'), "
        "once targeted to user interests.\n"
        "Return 5-8 activities with: name, description, lat, lng, photo_url, google_maps_url, "
        "time_restriction (Day/Night/Anytime), rating, price, area, duration_hours."
    )


def _build_attraction_task(tp: dict) -> str:
    return (
        f"Research ATTRACTIONS (places to GO/SEE) in {tp['destination']}.\n"
        f"Trip: {tp['days']} days starting {tp['start_date']}. Currency: {_currency(tp)}.\n"
        "Use Google Maps Search. Call it twice with different queries.\n"
        "Return 5-8 attractions with: name, description, lat, lng, photo_url, google_maps_url, "
        "time_restriction (Day/Night/Anytime), rating, price, area, duration_hours."
    )


def _build_flight_task(tp: dict) -> str:
    origin = tp.get("origin_city", "Hanoi")
    return (
        f"Find flights from {origin} to {tp['destination']}.\n"
        f"Departure: {tp['start_date']}. Trip: {tp['days']} days. "
        f"Budget: {tp['budget']}. Currency: {_currency(tp)}.\n"
        "Follow your tool call plan. Return a JSON object with 'flights' array and 'recommendation' string."
    )


async def hotel_researcher_node(state: TravelState) -> dict:
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("hotel_researcher")),
        HumanMessage(content=_build_hotel_task(state["task_packet"])),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("hotel_researcher done (%d chars)", len(result))
    return {"hotel_result": result}


async def activity_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_activity_task(state["task_packet"])),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("activity_researcher done (%d chars)", len(result))
    return {"activity_result": result}


async def attraction_researcher_node(state: TravelState) -> dict:
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=_build_attraction_task(state["task_packet"])),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    log.info("attraction_researcher done (%d chars)", len(result))
    return {"attraction_result": result}


async def flight_researcher_node(state: TravelState) -> dict:
    tools = [FlightSearchTool()]
    llm = ChatOpenAI(model="gpt-4o")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("flight_researcher")),
        HumanMessage(content=_build_flight_task(state["task_packet"])),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map, max_iterations=4)
    log.info("flight_researcher done (%d chars)", len(result))
    return {"flight_result": result}
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest test/graph/test_researchers.py -v
```

Expected: all 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/ai_travel_agent/graph/nodes/researchers.py test/graph/test_researchers.py
git commit -m "feat(graph): add hotel, activity, attraction, flight researcher nodes"
```

---

## Task 5: Enrichment Helpers + Synthesizer Node

**Files:**
- Create: `src/ai_travel_agent/graph/enrichment.py`
- Create: `src/ai_travel_agent/graph/nodes/synthesizer.py`
- Create: `test/graph/test_synthesizer.py`

- [ ] **Step 1: Write failing tests**

```python
# test/graph/test_synthesizer.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


BASE_STATE = {
    "task_packet": {
        "destination": "Hà Nội",
        "days": 3,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-synth-1",
    "hotel_result": "Hotels: Sofitel Legend Metropole Hanoi, price 250 USD/night, rating 9.2",
    "activity_result": "Activities: cyclo tour Old Quarter, cooking class",
    "attraction_result": "Attractions: Hoan Kiem Lake, Temple of Literature",
    "flight_result": "",
}

MOCK_DISCOVERY = {
    "destination": "Hà Nội",
    "hotels": [{"id": "h1", "type": "hotel", "name": "Sofitel Legend Metropole",
                "description": "Luxury hotel", "price": "250", "rating": 9.2,
                "area": "Hoàn Kiếm", "tags": [], "url": None, "photo_url": None,
                "google_maps_url": None, "time_restriction": None, "lat": None, "lng": None}],
    "activities": [],
    "attractions": [],
    "restaurants": [],
    "flights": [],
    "flight_recommendation": "",
}


@pytest.mark.asyncio
async def test_synthesizer_node_returns_discovery_result():
    from ai_travel_agent.graph.nodes.synthesizer import synthesizer_node
    from ai_travel_agent.api.orchestrator_models import DiscoveryResult

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=DiscoveryResult(**MOCK_DISCOVERY))

    with patch("ai_travel_agent.graph.nodes.synthesizer.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await synthesizer_node(BASE_STATE)

    assert "discovery_result" in result
    assert isinstance(result["discovery_result"], dict)
    assert "hotels" in result["discovery_result"]


@pytest.mark.asyncio
async def test_synthesizer_node_falls_back_on_repeated_failure():
    """After 3 LLM failures, returns an empty DiscoveryResult rather than raising."""
    from ai_travel_agent.graph.nodes.synthesizer import synthesizer_node

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(side_effect=ValueError("parse error"))

    with patch("ai_travel_agent.graph.nodes.synthesizer.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await synthesizer_node(BASE_STATE)

    assert "discovery_result" in result
    assert result["discovery_result"]["destination"] == "Hà Nội"
    assert result["discovery_result"]["hotels"] == []


def test_validate_photo_url_accepts_google_cdn():
    from ai_travel_agent.graph.enrichment import validate_photo_url
    url = "https://lh3.googleusercontent.com/gps-cs-s/photo123"
    assert validate_photo_url(url) == url


def test_validate_photo_url_rejects_auth_required():
    from ai_travel_agent.graph.enrichment import validate_photo_url
    assert validate_photo_url("https://lh5.googleusercontent.com/AF1Qip...") is None
    assert validate_photo_url(None) is None
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_synthesizer.py -v
```

Expected: `ImportError`

- [ ] **Step 3: Create enrichment.py (extracted from orchestrator.py)**

```python
# src/ai_travel_agent/graph/enrichment.py
"""Photo URL validation and SerpAPI enrichment helpers.

Extracted from TravelOrchestrator — standalone functions, no class state needed.
"""
import logging
from urllib.parse import urlparse

log = logging.getLogger(__name__)


def validate_place_url(url: str | None) -> str | None:
    """Accept only Google Maps URLs. Reject blogs/travel sites."""
    if not url:
        return None
    try:
        domain = urlparse(url).netloc.lower().lstrip("www.")
        if domain.endswith("google.com"):
            return url
    except Exception:
        pass
    return None


def validate_photo_url(url: str | None) -> str | None:
    """Accept only known-public Google Maps CDN photo URLs."""
    if not url:
        return None
    if "lh3.googleusercontent.com/gps-cs-s/" in url:
        return url
    if "serpapi.com/images/" in url:
        return url
    return None


def enrich_missing_urls(cards: list, destination: str) -> list:
    """For activities/attractions missing photo_url or google_maps_url, fetch from SerpAPI."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in cards:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        has_maps = bool(card.get("google_maps_url") if isinstance(card, dict) else card.google_maps_url)
        if has_photo and has_maps:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if not result:
            continue
        if not has_photo:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
        if not has_maps:
            place_id = result.get("place_id")
            if place_id:
                maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                if isinstance(card, dict):
                    card["google_maps_url"] = maps_url
                else:
                    card.google_maps_url = maps_url
    return cards


def enrich_hotel_urls(hotels: list, destination: str) -> list:
    """Fetch photo_url for hotels missing one (Booking.com returns no photos)."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in hotels:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        if has_photo:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if result:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
    return hotels


def enrich_restaurant_urls(restaurants: list, destination: str) -> list:
    """Fetch SerpAPI data for restaurants missing valid photo_url or place_id google_maps_url."""
    from ai_travel_agent.tools.serpapi_maps import serpapi_maps_search
    for card in restaurants:
        has_photo = bool(card.get("photo_url") if isinstance(card, dict) else card.photo_url)
        gm_url = card.get("google_maps_url") if isinstance(card, dict) else card.google_maps_url
        has_place_id = bool(gm_url and "place_id" in gm_url)
        if has_photo and has_place_id:
            continue
        name = card.get("name") if isinstance(card, dict) else card.name
        result = serpapi_maps_search(name, destination)
        if not result:
            continue
        if not has_photo:
            photo = validate_photo_url(result.get("thumbnail"))
            if isinstance(card, dict):
                card["photo_url"] = photo
            else:
                card.photo_url = photo
        if not has_place_id:
            place_id = result.get("place_id")
            if place_id:
                url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
                if isinstance(card, dict):
                    card["google_maps_url"] = url
                    card["url"] = url
                else:
                    card.google_maps_url = url
                    card.url = url
    return restaurants
```

- [ ] **Step 4: Create synthesizer.py**

```python
# src/ai_travel_agent/graph/nodes/synthesizer.py
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.types import interrupt

from ai_travel_agent.api.orchestrator_models import DiscoveryResult
from ai_travel_agent.graph.enrichment import (
    enrich_hotel_urls,
    enrich_missing_urls,
    enrich_restaurant_urls,
)
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)

_SYNTHESIS_TEMPLATE = """\
Merge the research outputs below into a single DiscoveryResult JSON object.

Destination: {destination}

HOTEL RESEARCH:
{hotel_result}

ACTIVITY RESEARCH:
{activity_result}

ATTRACTION RESEARCH:
{attraction_result}

FLIGHT RESEARCH:
{flight_result}

Rules:
- flights = array extracted from flight research. If no flights or not needed → [].
- flight_recommendation = recommendation string from flight research. If absent → "".
- restaurants = [] (restaurant research happens after HITL).
- Preserve all url, photo_url, google_maps_url, lat, lng fields exactly as found in inputs.
- Deduplicate by name within each category.
"""


async def synthesizer_node(state: TravelState) -> dict:
    """Merge parallel researcher outputs into a structured DiscoveryResult."""
    llm = ChatOpenAI(model="gpt-4o-mini").with_structured_output(DiscoveryResult)
    tp = state["task_packet"]
    prompt = _SYNTHESIS_TEMPLATE.format(
        destination=tp["destination"],
        hotel_result=state.get("hotel_result", ""),
        activity_result=state.get("activity_result", ""),
        attraction_result=state.get("attraction_result", ""),
        flight_result=state.get("flight_result", "No flight research requested."),
    )
    for attempt in range(3):
        try:
            result: DiscoveryResult = await llm.ainvoke([
                SystemMessage(content=get_agent_prompt("research_synthesizer")),
                HumanMessage(content=prompt),
            ])
            log.info(
                "synthesizer done: %d hotels, %d activities, %d attractions",
                len(result.hotels), len(result.activities), len(result.attractions),
            )
            return {"discovery_result": result.model_dump()}
        except Exception as exc:
            log.warning("synthesizer attempt %d failed: %s", attempt + 1, exc)
    log.error("synthesizer failed 3 times — returning empty DiscoveryResult")
    return {"discovery_result": DiscoveryResult(destination=tp["destination"]).model_dump()}


async def hitl_checkpoint_node(state: TravelState) -> dict:
    """Enrich discovery result then pause for HITL user input via interrupt().

    The interrupt() call pauses the graph here. The enriched discovery_result is
    surfaced to the frontend. When the frontend submits preferences via
    POST /api/langgraph/{trip_id}/preferences, the graph resumes and interrupt()
    returns the submitted PreferencePacket dict.
    """
    destination = state["task_packet"]["destination"]
    disc_dict = state["discovery_result"]

    # Enrich: fill missing photo_url + google_maps_url via SerpAPI (non-critical)
    try:
        from ai_travel_agent.api.orchestrator_models import DiscoveryResult, HitlCard, RestaurantCard
        disc = DiscoveryResult(**disc_dict)
        disc.hotels = enrich_hotel_urls(list(disc.hotels), destination)
        disc.activities = enrich_missing_urls(list(disc.activities), destination)
        disc.attractions = enrich_missing_urls(list(disc.attractions), destination)
        disc.restaurants = enrich_restaurant_urls(list(disc.restaurants), destination)
        enriched = disc.model_dump()
    except Exception as exc:
        log.warning("hitl enrichment failed: %s — using unenriched discovery", exc)
        enriched = disc_dict

    # Write to DKB cache (non-critical)
    try:
        from ai_travel_agent.api.orchestrator import _write_discovery_to_dkb
        from ai_travel_agent.api.orchestrator_models import DiscoveryResult
        _write_discovery_to_dkb(destination, DiscoveryResult(**enriched))
    except Exception:
        pass

    # Graph pauses here. enriched dict is surfaced as the interrupt value.
    # Graph resumes when Command(resume=preference_packet) is submitted.
    preference_packet: dict = interrupt(enriched)

    return {
        "discovery_result": enriched,
        "preference_packet": preference_packet,
    }
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest test/graph/test_synthesizer.py -v
```

Expected: all 4 tests PASS

- [ ] **Step 6: Commit**

```bash
git add src/ai_travel_agent/graph/enrichment.py src/ai_travel_agent/graph/nodes/synthesizer.py test/graph/test_synthesizer.py
git commit -m "feat(graph): add enrichment helpers, synthesizer_node, hitl_checkpoint_node"
```

---

## Task 6: Planning Nodes — Geocode + ILP

**Files:**
- Create: `src/ai_travel_agent/graph/nodes/planners.py`
- Create: `test/graph/test_planners.py`

- [ ] **Step 1: Write failing tests**

```python
# test/graph/test_planners.py
import pytest
from unittest.mock import MagicMock, patch


BASE_PLANNING_STATE = {
    "task_packet": {
        "destination": "Hội An",
        "days": 2,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-plan-1",
    "hotel_result": "",
    "activity_result": "",
    "attraction_result": "",
    "flight_result": "",
    "discovery_result": {
        "destination": "Hội An",
        "hotels": [{"id": "h1", "name": "Anantara Hoi An", "type": "hotel",
                    "description": "", "price": "150", "rating": 9.0,
                    "area": "Old Town", "tags": [], "url": None,
                    "photo_url": None, "google_maps_url": None,
                    "time_restriction": None, "lat": 15.8801, "lng": 108.3380}],
        "activities": [],
        "attractions": [],
        "restaurants": [],
        "flights": [],
        "flight_recommendation": "",
    },
    "preference_packet": {
        "hotels": [{"id": "h1", "name": "Anantara Hoi An", "preference": "must_have", "notes": ""}],
        "activities": [],
        "attractions": [],
        "general_notes": "",
    },
    "hotel_name": "",
    "hotel_lat": 0.0,
    "hotel_lng": 0.0,
    "ilp_skeleton": {},
    "evening_pool": [],
    "restaurant_result": "",
    "itinerary_json": {},
    "itinerary_md": "",
}


@pytest.mark.asyncio
async def test_geocode_hotel_node_returns_coords():
    from ai_travel_agent.graph.nodes.planners import geocode_hotel_node

    with patch("ai_travel_agent.graph.nodes.planners._geocode_hotel", return_value=(15.8801, 108.3380)):
        result = await geocode_hotel_node(BASE_PLANNING_STATE)

    assert result["hotel_name"] == "Anantara Hoi An"
    assert abs(result["hotel_lat"] - 15.8801) < 0.001
    assert abs(result["hotel_lng"] - 108.3380) < 0.001


@pytest.mark.asyncio
async def test_ilp_optimizer_node_returns_skeleton():
    from ai_travel_agent.graph.nodes.planners import ilp_optimizer_node

    state_with_coords = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara Hoi An",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "preference_packet": {
            "hotels": [{"id": "h1", "name": "Anantara Hoi An", "preference": "must_have", "notes": ""}],
            "activities": [
                {"id": "a1", "name": "Cooking Class", "preference": "must_have", "notes": ""},
                {"id": "a2", "name": "Cyclo Tour", "preference": "must_have", "notes": ""},
            ],
            "attractions": [
                {"id": "t1", "name": "Hoi An Old Town", "preference": "must_have", "notes": ""},
                {"id": "t2", "name": "My Son Sanctuary", "preference": "must_have", "notes": ""},
            ],
            "general_notes": "",
        },
        "discovery_result": {
            **BASE_PLANNING_STATE["discovery_result"],
            "activities": [
                {"id": "a1", "name": "Cooking Class", "type": "activity", "description": "",
                 "price": "30", "rating": 4.8, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8775, "lng": 108.3350},
                {"id": "a2", "name": "Cyclo Tour", "type": "activity", "description": "",
                 "price": "10", "rating": 4.5, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8800, "lng": 108.3370},
            ],
            "attractions": [
                {"id": "t1", "name": "Hoi An Old Town", "type": "attraction", "description": "",
                 "price": "0", "rating": 4.9, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8793, "lng": 108.3358},
                {"id": "t2", "name": "My Son Sanctuary", "type": "attraction", "description": "",
                 "price": "15", "rating": 4.7, "area": "Duy Xuyen", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.7762, "lng": 108.1228},
            ],
        },
    }

    result = await ilp_optimizer_node(state_with_coords)

    assert "ilp_skeleton" in result
    assert "evening_pool" in result
    assert "Day_1" in result["ilp_skeleton"]
    assert "Day_2" in result["ilp_skeleton"]
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_planners.py::test_geocode_hotel_node_returns_coords test/graph/test_planners.py::test_ilp_optimizer_node_returns_skeleton -v
```

Expected: `ImportError`

- [ ] **Step 3: Create planners.py (geocode + ILP nodes only)**

```python
# src/ai_travel_agent/graph/nodes/planners.py
import json
import logging
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from ai_travel_agent.api.itinerary_schema import ItineraryJSON
from ai_travel_agent.api.orchestrator_models import HitlCard, PreferencePacket
from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.graph.prompts import get_agent_prompt
from ai_travel_agent.graph.state import TravelState
from ai_travel_agent.optimization import optimize_daily_schedule
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool

log = logging.getLogger(__name__)


# ── Geocode hotel (pure Python) ───────────────────────────────────────────────

def _geocode_hotel(hotel_name: str, destination: str, hotel_area: str | None = None) -> tuple[float, float]:
    """Geocode hotel via Goong. Falls back: name → area → city centroid.

    Copied from orchestrator._geocode_hotel — same logic, module-level function.
    """
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    def _try(query: str) -> tuple[float, float] | None:
        try:
            data = GoongApiClient().get_json("/geocode", {"address": query})
            results = data.get("results", [])
            if results:
                loc = results[0]["geometry"]["location"]
                return float(loc["lat"]), float(loc["lng"])
        except Exception as e:
            log.warning("Goong geocode error for '%s': %s", query, e)
        return None

    coords = _try(f"{hotel_name}, {destination}, Việt Nam")
    if coords:
        return coords
    if hotel_area:
        coords = _try(f"{hotel_area}, {destination}, Việt Nam")
        if coords:
            return coords
    coords = _try(f"{destination}, Việt Nam")
    if coords:
        return coords
    raise RuntimeError(f"Cannot geocode hotel '{hotel_name}' in {destination}.")


async def geocode_hotel_node(state: TravelState) -> dict:
    """Resolve chosen hotel name → (lat, lng) via Goong geocoding."""
    pref = PreferencePacket(**state["preference_packet"])
    must_have = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_have[0].name if must_have else state["task_packet"]["destination"]

    # Find hotel area from DiscoveryResult for fallback geocoding
    chosen_id = must_have[0].id if must_have else None
    hotel_area: str | None = None
    for h in state["discovery_result"].get("hotels", []):
        if h.get("id") == chosen_id or h.get("name") == hotel_name:
            hotel_area = h.get("area") or None
            break

    lat, lng = _geocode_hotel(hotel_name, state["task_packet"]["destination"], hotel_area)
    log.info("Hotel '%s' geocoded → (%.4f, %.4f)", hotel_name, lat, lng)
    return {"hotel_name": hotel_name, "hotel_lat": lat, "hotel_lng": lng}


# ── ILP optimizer (pure Python) ────────────────────────────────────────────────

def _filter_accepted_cards(state: TravelState) -> list[dict]:
    """Return cards accepted (must_have or interested) by the user in HITL."""
    pref = PreferencePacket(**state["preference_packet"])
    accepted_ids = {
        e.id for e in (pref.activities + pref.attractions)
        if e.preference in ("must_have", "interested")
    }
    disc = state["discovery_result"]
    all_cards = [
        HitlCard(**c) if isinstance(c, dict) else c
        for c in (disc.get("activities", []) + disc.get("attractions", []))
    ]
    return [
        {
            "name": c.name,
            "lat": c.lat,
            "lng": c.lng,
            "time_restriction": c.time_restriction or "Anytime",
            "photo_url": c.photo_url,
            "google_maps_url": c.google_maps_url,
            "description": c.description,
            "rating": c.rating,
            "area": c.area,
            "url": c.url,
        }
        for c in all_cards
        if c.id in accepted_ids and c.lat is not None and c.lng is not None
    ]


async def ilp_optimizer_node(state: TravelState) -> dict:
    """Run OR-Tools MIP to assign accepted attractions to (day, slot) pairs."""
    attractions = _filter_accepted_cards(state)
    try:
        result = optimize_daily_schedule(
            num_days=state["task_packet"]["days"],
            hotel_coords=(state["hotel_lat"], state["hotel_lng"]),
            attractions=attractions,
        )
    except ValueError:
        raise ValueError(
            "Not enough attractions selected for the trip length. "
            "Please go back and select more activities or attractions."
        )
    log.info("OR-Tools ILP done: %d days, %d evening_pool items",
             state["task_packet"]["days"], len(result["evening_pool"]))
    return {"ilp_skeleton": result["schedule"], "evening_pool": result["evening_pool"]}
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest test/graph/test_planners.py::test_geocode_hotel_node_returns_coords test/graph/test_planners.py::test_ilp_optimizer_node_returns_skeleton -v
```

Expected: both PASS

- [ ] **Step 5: Commit**

```bash
git add src/ai_travel_agent/graph/nodes/planners.py test/graph/test_planners.py
git commit -m "feat(graph): add geocode_hotel_node and ilp_optimizer_node"
```

---

## Task 7: Planning Nodes — Restaurant + Planner + Finalize

**Files:**
- Modify: `src/ai_travel_agent/graph/nodes/planners.py` (append nodes)
- Modify: `test/graph/test_planners.py` (append tests)

- [ ] **Step 1: Write failing tests**

```python
# Append to test/graph/test_planners.py

@pytest.mark.asyncio
async def test_restaurant_node_returns_restaurant_result():
    from unittest.mock import AsyncMock, MagicMock, patch
    from langchain_core.messages import AIMessage
    from ai_travel_agent.graph.nodes.planners import restaurant_node

    mock_response = AIMessage(content='{"day_1": {"Lunch": {"name": "Cơm Gà Bà Buội"}}}')
    mock_response.tool_calls = []
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_response)
    mock_llm.bind_tools = MagicMock(return_value=mock_llm)

    state = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "ilp_skeleton": {"Day_1": {"Morning": {"attraction_name": "Old Town", "coordinates": [15.8793, 108.3358]}}},
        "evening_pool": [],
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI", return_value=mock_llm):
        result = await restaurant_node(state)

    assert "restaurant_result" in result
    assert "Cơm Gà" in result["restaurant_result"]


@pytest.mark.asyncio
async def test_planner_node_returns_itinerary_json():
    from unittest.mock import AsyncMock, MagicMock, patch
    from ai_travel_agent.graph.nodes.planners import planner_node
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON, Day, Accommodation, CostSummary

    mock_itinerary = ItineraryJSON(
        destination="Hội An",
        start_date="2026-08-01",
        days=[Day(number=1, date="2026-08-01", theme="Old Town", weather="sunny",
                  sections=[], total_cost="500000 VND")],
        accommodation=Accommodation(name="Anantara", price="150", address="Old Town",
                                     description="Luxury", total="300"),
        cost_summary=CostSummary(accommodation_total="300", daily_totals={},
                                  grand_total="300", budget="medium", notes=""),
    )

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_itinerary)

    state = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "ilp_skeleton": {},
        "evening_pool": [],
        "restaurant_result": "{}",
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await planner_node(state)

    assert "itinerary_json" in result
    assert result["itinerary_json"]["destination"] == "Hội An"
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_planners.py::test_restaurant_node_returns_restaurant_result test/graph/test_planners.py::test_planner_node_returns_itinerary_json -v
```

Expected: `ImportError` (restaurant_node and planner_node not yet defined)

- [ ] **Step 3: Append restaurant_node, planner_node, finalize_node to planners.py**

```python
# Append to src/ai_travel_agent/graph/nodes/planners.py


# ── Restaurant node ────────────────────────────────────────────────────────────

def _build_restaurant_task(state: TravelState) -> str:
    tp = state["task_packet"]
    currency = "VND" if tp.get("language", "vi") == "vi" else "USD"
    skeleton_str = json.dumps(state.get("ilp_skeleton", {}), ensure_ascii=False)
    return (
        f"Find restaurants for each day of the trip in {tp['destination']}.\n"
        f"Hotel location: lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f}.\n"
        f"Day schedule skeleton: {skeleton_str[:1000]}\n"
        f"Days: {tp['days']}. Currency: {currency}.\n"
        "For lunch: search near the Morning attraction's location.\n"
        "For dinner: search near the hotel.\n"
        "Output JSON: {\"day_1\": {\"Lunch\": {...}, \"Dinner\": {...}}, \"day_2\": {...}}\n"
        "Each restaurant: name, cuisine, must_try_dish, price_range, area, lat, lng, "
        "google_maps_url, photo_url."
    )


async def restaurant_node(state: TravelState) -> dict:
    """Research restaurants for each day using SerpAPI Google Maps Search."""
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("restaurant_researcher")),
        HumanMessage(content=_build_restaurant_task(state)),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map, max_iterations=10)
    log.info("restaurant_node done (%d chars)", len(result))
    return {"restaurant_result": result}


# ── Planner node ───────────────────────────────────────────────────────────────

def _build_planner_task(state: TravelState) -> str:
    tp = state["task_packet"]
    language = tp.get("language", "vi")
    currency = "VND" if language == "vi" else "USD"
    pref = PreferencePacket(**state["preference_packet"])
    must_hotels = [h for h in pref.hotels if h.preference == "must_have"]
    hotel_name = must_hotels[0].name if must_hotels else tp["destination"]

    skeleton_str = json.dumps(state.get("ilp_skeleton", {}), ensure_ascii=False)
    restaurants_str = state.get("restaurant_result", "{}")
    evening_str = json.dumps(state.get("evening_pool", []), ensure_ascii=False)

    return (
        f"Create a complete {tp['days']}-day itinerary for {tp['destination']}.\n"
        f"Start date: {tp['start_date']}. Language: {language}. Currency: {currency}.\n\n"
        f"HOTEL: {hotel_name} (lat={state['hotel_lat']:.4f}, lng={state['hotel_lng']:.4f})\n\n"
        f"DAY SKELETON (attraction assignments from OR-Tools):\n{skeleton_str[:2000]}\n\n"
        f"RESTAURANTS:\n{restaurants_str[:2000]}\n\n"
        f"EVENING POOL (Night attractions):\n{evening_str[:500]}\n\n"
        "Rules:\n"
        "- Follow the skeleton exactly for Morning/Afternoon slots.\n"
        "- Assign restaurants from the restaurant list to Lunch and Dinner sections.\n"
        "- Fill Evening with items from evening_pool if available.\n"
        f"- All text in {language}. All costs in {currency}.\n"
        "- Include url field for every activity (copy from skeleton or use empty string).\n"
        "- Output ONLY valid JSON matching the ItineraryJSON schema. No markdown fences.\n"
    )


async def planner_node(state: TravelState) -> dict:
    """Generate final ItineraryJSON via structured LLM output with 3-attempt retry."""
    llm = ChatOpenAI(model="gpt-5.1").with_structured_output(ItineraryJSON)
    messages = [
        SystemMessage(content=get_agent_prompt("itinerary_planner")),
        HumanMessage(content=_build_planner_task(state)),
    ]
    for attempt in range(3):
        try:
            result: ItineraryJSON = await llm.ainvoke(messages)
            log.info("planner_node done: %d days", len(result.days))
            return {"itinerary_json": result.model_dump()}
        except Exception as exc:
            log.warning("planner_node attempt %d failed: %s", attempt + 1, exc)
            if attempt < 2:
                messages.append(HumanMessage(
                    content=f"Output failed schema validation: {exc}. Fix and retry. Output ONLY valid JSON."
                ))
    raise RuntimeError("planner_node failed 3 times — cannot generate itinerary")


# ── Finalize node (pure Python) ───────────────────────────────────────────────

def _inject_coords_from_skeleton(
    itinerary_json: dict,
    skeleton: dict,
    restaurants_json_str: str,
    hotel_lat: float,
    hotel_lng: float,
) -> dict:
    """Back-fill lat/lng from skeleton + restaurant data into itinerary activities.

    Copied from orchestrator._inject_coords_from_skeleton — same logic.
    """
    coord_lookup: dict[str, tuple[float, float]] = {}
    for day_data in skeleton.values():
        for slot_name, slot in day_data.items():
            if slot_name == "Evening" or not isinstance(slot, dict):
                continue
            if slot.get("status") in ("FREE_TIME", "DYNAMIC_NIGHT_SLOT"):
                coord_lookup["free_time"] = (hotel_lat, hotel_lng)
                continue
            name = (slot.get("attraction_name") or "").strip().lower()
            coords = slot.get("coordinates")
            if name and coords and len(coords) == 2:
                coord_lookup[name] = (float(coords[0]), float(coords[1]))
    try:
        restaurants = json.loads(restaurants_json_str)
        for day_meals in restaurants.values():
            if not isinstance(day_meals, dict):
                continue
            for meal in day_meals.values():
                if not isinstance(meal, dict):
                    continue
                name = (meal.get("name") or "").strip().lower()
                lat, lng = meal.get("lat"), meal.get("lng")
                if name and lat is not None and lng is not None:
                    coord_lookup[name] = (float(lat), float(lng))
    except Exception:
        pass

    def _find(act_name: str) -> tuple[float, float] | None:
        key = act_name.strip().lower()
        if key in coord_lookup:
            return coord_lookup[key]
        for stored, coords in coord_lookup.items():
            if stored in key or key in stored:
                return coords
        return None

    for day in itinerary_json.get("days", []):
        for section in day.get("sections", []):
            for activity in section.get("activities", []):
                if activity.get("lat") and activity.get("lng"):
                    continue
                found = _find(activity.get("name", ""))
                if found:
                    activity["lat"], activity["lng"] = found
    return itinerary_json


def _inject_restaurant_media(itinerary_json: dict, discovery_result: dict) -> dict:
    """Inject photo_url + google_maps_url from RestaurantCards into matching itinerary activities.

    Copied from orchestrator._inject_restaurant_media — same logic.
    """
    restaurants = discovery_result.get("restaurants", [])
    if not restaurants:
        return itinerary_json
    lookup = {r["name"].lower(): r for r in restaurants if r.get("name")}
    for day in itinerary_json.get("days", []):
        for section in day.get("sections", []):
            for activity in section.get("activities", []):
                act_name = activity.get("name", "").lower()
                if not act_name:
                    continue
                match = lookup.get(act_name) or next(
                    (r for rn, r in lookup.items() if act_name in rn or rn in act_name), None
                )
                if match:
                    if match.get("photo_url") and not activity.get("photo_url"):
                        activity["photo_url"] = match["photo_url"]
                    if match.get("google_maps_url"):
                        activity["google_maps_url"] = match["google_maps_url"]
                        activity["url"] = match["google_maps_url"]
    return itinerary_json


def _compute_daily_travel_times(itinerary_json: dict, hotel_lat: float, hotel_lng: float) -> dict:
    """Call Goong Distance Matrix for each day's activity chain and inject travel times.

    Copied from orchestrator.compute_daily_travel_times — same logic.
    """
    from ai_travel_agent.tools.goong_tool import GoongApiClient

    _SECTION_ORDER = ["Morning", "Lunch", "Afternoon", "Dinner", "Evening",
                      "Buổi sáng", "Buổi trưa", "Buổi chiều", "Buổi tối", "Buổi tối muộn"]

    def _rank(label: str) -> int:
        ll = label.lower()
        for i, s in enumerate(_SECTION_ORDER):
            if s.lower() in ll or ll in s.lower():
                return i
        return 99

    def _fmt(lat: float, lng: float) -> str:
        return f"{lat},{lng}"

    hotel_point = (hotel_lat, hotel_lng)
    client = GoongApiClient()

    for day in itinerary_json.get("days", []):
        sections_sorted = sorted(day.get("sections", []), key=lambda s: _rank(s.get("label", "")))
        chain_points = [hotel_point]
        chain_activities = []
        for section in sections_sorted:
            for act in section.get("activities", []):
                lat, lng = act.get("lat"), act.get("lng")
                if lat is not None and lng is not None:
                    chain_points.append((float(lat), float(lng)))
                    chain_activities.append(act)
                    break
        if len(chain_points) < 2:
            continue
        origins_str = "|".join(_fmt(p[0], p[1]) for p in chain_points[:-1])
        dests_str   = "|".join(_fmt(p[0], p[1]) for p in chain_points[1:])
        try:
            data = client.get_json("/distancematrix", {"origins": origins_str, "destinations": dests_str, "vehicle": "car"}, timeout=20)
            rows = data.get("rows", [])
            for i, act in enumerate(chain_activities):
                if i >= len(rows):
                    break
                elements = rows[i].get("elements", [])
                if i >= len(elements):
                    continue
                el = elements[i]
                if el.get("status") != "OK":
                    continue
                dur = el.get("duration", {}).get("text", "")
                dist = el.get("distance", {}).get("text", "")
                if dur:
                    act["travel"] = f"{dur} ({dist})" if dist else dur
        except Exception as e:
            log.warning("Goong distance matrix failed for day %s: %s", day.get("number"), e)
    return itinerary_json


async def finalize_node(state: TravelState) -> dict:
    """Inject coords, travel times, restaurant media; save trip memory and preferences."""
    itinerary = _inject_coords_from_skeleton(
        state["itinerary_json"],
        state.get("ilp_skeleton", {}),
        state.get("restaurant_result", "{}"),
        state["hotel_lat"],
        state["hotel_lng"],
    )
    itinerary = _inject_restaurant_media(itinerary, state.get("discovery_result", {}))
    itinerary = _compute_daily_travel_times(itinerary, state["hotel_lat"], state["hotel_lng"])

    # Inject hotel coords + authoritative Booking URL
    if "accommodation" in itinerary:
        accom = itinerary["accommodation"]
        if not accom.get("lat"):
            accom["lat"] = state["hotel_lat"]
            accom["lng"] = state["hotel_lng"]
        hotel_name = state.get("hotel_name", "")
        hotel_booking_url = next(
            (h.get("url") for h in state.get("discovery_result", {}).get("hotels", [])
             if h.get("name") == hotel_name and h.get("url")),
            None,
        )
        if hotel_booking_url:
            accom["url"] = hotel_booking_url

    from ai_travel_agent.api.server import itinerary_json_to_markdown
    md = itinerary_json_to_markdown(itinerary)

    # Post-plan saves (non-critical — errors here don't fail the trip)
    await _post_plan_saves(state, itinerary, md)

    log.info("finalize_node done: itinerary has %d days", len(itinerary.get("days", [])))
    return {"itinerary_json": itinerary, "itinerary_md": md}


async def _post_plan_saves(state: TravelState, itinerary: dict, md: str) -> None:
    """Save trip memory + preferences post-plan. Copied from orchestrator._run_planning."""
    user_id = state.get("user_id")
    if not user_id:
        return

    tp = state["task_packet"]
    task_packet_data = tp

    # Save legacy preferences
    try:
        from ai_travel_agent.api.orchestrator import _extract_and_save_prefs
        from ai_travel_agent.api.orchestrator_models import TaskPacket
        _extract_and_save_prefs(user_id, TaskPacket(**tp), state.get("preference_packet", {}).get("general_notes", ""))
    except Exception:
        pass

    # Save trip memory
    try:
        from ai_travel_agent.api.orchestrator import _save_trip_memory
        from ai_travel_agent.api.orchestrator_models import PreferencePacket, TaskPacket
        _save_trip_memory(
            user_id=user_id,
            trip_id=state["trip_id"],
            task_packet=TaskPacket(**tp),
            itinerary_json=itinerary,
            itinerary_md=md,
            preference_packet=PreferencePacket(**state["preference_packet"]),
            discovery_result=state.get("discovery_result"),
            session_id=tp.get("_session_id"),
        )
    except Exception:
        pass

    # Rebuild inferred preferences
    try:
        from ai_travel_agent.api.orchestrator import _refresh_inferred_preferences
        _refresh_inferred_preferences(user_id, state["trip_id"], tp.get("special_requests", "") or "")
    except Exception:
        pass
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest test/graph/test_planners.py -v
```

Expected: all 4 tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/ai_travel_agent/graph/nodes/planners.py test/graph/test_planners.py
git commit -m "feat(graph): add restaurant_node, planner_node, finalize_node"
```

---

## Task 8: Graph Wiring + Checkpointer

**Files:**
- Create: `src/ai_travel_agent/graph/graphs.py`
- Create: `src/ai_travel_agent/graph/checkpointer.py`
- Create: `test/graph/test_graphs.py`

- [ ] **Step 1: Write failing tests**

```python
# test/graph/test_graphs.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.mark.asyncio
async def test_build_travel_graph_compiles():
    """build_travel_graph() returns a compiled graph without errors."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_travel_graph

    cp = MemorySaver()
    graph = build_travel_graph().compile(checkpointer=cp)
    assert graph is not None


@pytest.mark.asyncio
async def test_graph_routes_without_flight_when_no_origin():
    """Graph with no origin_city routes to 3 researchers (no flight)."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_travel_graph

    cp = MemorySaver()
    graph = build_travel_graph().compile(checkpointer=cp)

    # Verify the graph has the expected node names
    nodes = set(graph.nodes.keys())
    assert "hotel_researcher" in nodes
    assert "activity_researcher" in nodes
    assert "attraction_researcher" in nodes
    assert "flight_researcher" in nodes
    assert "synthesizer" in nodes
    assert "hitl_checkpoint" in nodes
    assert "geocode_hotel" in nodes
    assert "ilp_optimizer" in nodes
    assert "restaurant" in nodes
    assert "planner" in nodes
    assert "finalize" in nodes


@pytest.mark.asyncio
async def test_get_checkpointer_returns_sqlite_for_sqlite_url():
    from ai_travel_agent.graph.checkpointer import get_checkpointer

    cp = await get_checkpointer(db_url="sqlite:///data/travel_agent.db")
    assert cp is not None
    await cp.__aexit__(None, None, None) if hasattr(cp, '__aexit__') else None
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/graph/test_graphs.py -v
```

Expected: `ImportError`

- [ ] **Step 3: Create checkpointer.py**

```python
# src/ai_travel_agent/graph/checkpointer.py
import os


async def get_checkpointer(db_url: str | None = None):
    """Return an async checkpointer.

    Uses AsyncPostgresSaver if DATABASE_URL contains 'postgres', else AsyncSqliteSaver.
    The checkpointer manages LangGraph checkpoint tables separately from app tables.
    """
    url = db_url or os.getenv("DATABASE_URL", "")

    if "postgres" in url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        cp = await AsyncPostgresSaver.afrom_conn_string(url)
        await cp.setup()  # creates langgraph_checkpoints + langgraph_writes tables
        return cp

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    cp = await AsyncSqliteSaver.afrom_conn_string("data/lg_checkpoints.db")
    return cp
```

- [ ] **Step 4: Create graphs.py**

```python
# src/ai_travel_agent/graph/graphs.py
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from ai_travel_agent.graph.nodes.planners import (
    finalize_node,
    geocode_hotel_node,
    ilp_optimizer_node,
    planner_node,
    restaurant_node,
)
from ai_travel_agent.graph.nodes.researchers import (
    activity_researcher_node,
    attraction_researcher_node,
    flight_researcher_node,
    hotel_researcher_node,
)
from ai_travel_agent.graph.nodes.synthesizer import (
    hitl_checkpoint_node,
    synthesizer_node,
)
from ai_travel_agent.graph.state import ModificationState, TravelState


def _route_researchers(state: TravelState) -> list[Send]:
    """Fan-out to parallel researcher nodes. Includes flight only when origin_city set."""
    sends = [
        Send("hotel_researcher", state),
        Send("activity_researcher", state),
        Send("attraction_researcher", state),
    ]
    if state["task_packet"].get("origin_city"):
        sends.append(Send("flight_researcher", state))
    return sends


def build_travel_graph() -> StateGraph:
    """Build the main travel planning StateGraph (uncompiled).

    Call .compile(checkpointer=cp) on the result before using.
    """
    g = StateGraph(TravelState)

    # Register all nodes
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

    # Fan-out from START → parallel researchers
    g.add_conditional_edges(START, _route_researchers)

    # Fan-in: all researcher nodes → synthesizer
    g.add_edge("hotel_researcher",       "synthesizer")
    g.add_edge("activity_researcher",    "synthesizer")
    g.add_edge("attraction_researcher",  "synthesizer")
    g.add_edge("flight_researcher",      "synthesizer")

    # Discovery → HITL → Planning
    g.add_edge("synthesizer",    "hitl_checkpoint")
    g.add_edge("hitl_checkpoint","geocode_hotel")
    g.add_edge("geocode_hotel",  "ilp_optimizer")
    g.add_edge("ilp_optimizer",  "restaurant")
    g.add_edge("restaurant",     "planner")
    g.add_edge("planner",        "finalize")
    g.add_edge("finalize",       END)

    return g


# ── Modification mini-graph ───────────────────────────────────────────────────

def _route_modification(state: ModificationState) -> str | list[Send]:
    """Route to optional researcher node based on modification type."""
    what = (state.get("modification") or {}).get("what", "general").lower()
    if what == "hotel":
        return [Send("mod_hotel_researcher", state)]
    elif what == "restaurant":
        return [Send("mod_restaurant_researcher", state)]
    elif what == "activity":
        return [Send("mod_activity_researcher", state)]
    else:
        return "modification_planner"


async def _mod_hotel_researcher_node(state: ModificationState) -> dict:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_prompt
    from ai_travel_agent.tools.booking_tool import (
        BookingHotelDetailsTool, BookingSearchHotelsTool, BookingSearchLocationsTool,
    )
    mod = state["modification"]
    tools = [BookingSearchLocationsTool(), BookingSearchHotelsTool(), BookingHotelDetailsTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("hotel_researcher")),
        HumanMessage(content=(
            f"Find hotel alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Booking tools: Search Locations → Search Hotels → Hotel Details for top 2."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _mod_restaurant_researcher_node(state: ModificationState) -> dict:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_prompt
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
    mod = state["modification"]
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("restaurant_researcher")),
        HumanMessage(content=(
            f"Find restaurant alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Google Maps Search to find 2-3 options with google_maps_url and photo_url."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _mod_activity_researcher_node(state: ModificationState) -> dict:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
    from ai_travel_agent.graph.prompts import get_agent_prompt
    from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
    mod = state["modification"]
    tools = [SerpApiMapsSearchTool()]
    llm = ChatOpenAI(model="gpt-4o-mini")
    bound_llm, tool_map = bind_crewai_tools(llm, tools)
    messages = [
        SystemMessage(content=get_agent_prompt("attractions_researcher")),
        HumanMessage(content=(
            f"Find activity/attraction alternatives matching: {mod.get('details', '')}\n"
            f"Trip context: {mod.get('trip_context', '')}\n"
            "Use Google Maps Search to find 2-3 options with coordinates and google_maps_url."
        )),
    ]
    result = await run_react_loop(bound_llm, messages, tool_map)
    return {"research_result": result}


async def _modification_planner_node(state: ModificationState) -> dict:
    """Apply modification to existing itinerary via structured LLM output."""
    import json
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON
    from ai_travel_agent.graph.prompts import get_agent_prompt

    mod = state["modification"]
    current = mod.get("current_itinerary_json", {})
    day = mod.get("day", "")
    day_scope = f"Day {day} only" if day else "all days"
    research = state.get("research_result", "")

    llm = ChatOpenAI(model="gpt-5.1").with_structured_output(ItineraryJSON)
    task = (
        f"Apply this modification to the itinerary ({day_scope}): {mod.get('details', '')}\n"
        f"Trip context: {mod.get('trip_context', '')}\n"
        + (f"\nResearch results for alternatives:\n{research}\n" if research else "")
        + f"\nCurrent itinerary JSON:\n{json.dumps(current, ensure_ascii=False, indent=2)}\n\n"
        "Rules: Preserve ALL days and activities NOT affected. "
        "Update total_cost and cost_summary if costs change. "
        "Output ONLY the complete updated itinerary JSON."
    )
    messages = [
        SystemMessage(content=get_agent_prompt("itinerary_planner")),
        HumanMessage(content=task),
    ]
    for attempt in range(3):
        try:
            result: ItineraryJSON = await llm.ainvoke(messages)
            return {"updated_itinerary_json": result.model_dump()}
        except Exception as exc:
            if attempt < 2:
                messages.append(HumanMessage(content=f"Validation failed: {exc}. Fix and retry."))
    raise RuntimeError("modification_planner failed 3 times")


def build_modification_graph() -> StateGraph:
    """Build the modification mini-graph (uncompiled).

    Handles hotel/restaurant/activity/schedule changes to an existing itinerary.
    """
    g = StateGraph(ModificationState)

    g.add_node("mod_hotel_researcher",      _mod_hotel_researcher_node)
    g.add_node("mod_restaurant_researcher", _mod_restaurant_researcher_node)
    g.add_node("mod_activity_researcher",   _mod_activity_researcher_node)
    g.add_node("modification_planner",      _modification_planner_node)

    g.add_conditional_edges(START, _route_modification)
    g.add_edge("mod_hotel_researcher",      "modification_planner")
    g.add_edge("mod_restaurant_researcher", "modification_planner")
    g.add_edge("mod_activity_researcher",   "modification_planner")
    g.add_edge("modification_planner",      END)

    return g
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest test/graph/test_graphs.py -v
```

Expected: all 3 tests PASS

- [ ] **Step 6: Commit**

```bash
git add src/ai_travel_agent/graph/graphs.py src/ai_travel_agent/graph/checkpointer.py test/graph/test_graphs.py
git commit -m "feat(graph): add build_travel_graph, build_modification_graph, checkpointer factory"
```

---

## Task 9: plan_job_repo Additions

**Files:**
- Modify: `src/ai_travel_agent/db/plan_job_repo.py`
- Modify: `test/test_user_repo.py` → create `test/test_plan_job_repo.py` instead

- [ ] **Step 1: Write failing tests**

```python
# test/test_plan_job_repo.py
import pytest
from sqlalchemy import text


def _make_db():
    from ai_travel_agent.db.database import Base, SessionLocal, engine
    Base.metadata.create_all(bind=engine)
    return SessionLocal()


def test_store_and_load_trip_inputs_initial():
    """store_trip_inputs writes task_packet; load_trip_inputs returns it when no pref set."""
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs, store_trip_inputs

    trip_id = "test-repo-1"
    task_packet = {"destination": "Hà Nội", "days": 3, "budget": "medium"}

    with _make_db() as db:
        # Insert raw row first (plan_jobs table must exist)
        db.execute(text("""
            INSERT OR REPLACE INTO plan_jobs (id, destination, days, start_date, task_packet_json, status)
            VALUES (:id, :dest, :days, :sd, :tp, 'pending')
        """), {"id": trip_id, "dest": "Hà Nội", "days": 3, "sd": "2026-08-01",
               "tp": '{"destination": "Hà Nội", "days": 3, "budget": "medium"}'})
        db.commit()
        store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)
        result = load_trip_inputs(db, trip_id=trip_id)

    assert result == task_packet  # initial: returns task_packet dict


def test_mark_trip_resuming_causes_load_to_return_command():
    """mark_trip_resuming sets pref_packet; load_trip_inputs returns Command(resume=...)."""
    from langgraph.types import Command
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs, mark_trip_resuming, store_trip_inputs

    trip_id = "test-repo-2"
    task_packet = {"destination": "Đà Nẵng", "days": 2, "budget": "low"}
    pref = {"hotels": [], "activities": [], "attractions": [], "general_notes": "no seafood"}

    with _make_db() as db:
        db.execute(text("""
            INSERT OR REPLACE INTO plan_jobs (id, destination, days, start_date, task_packet_json, status)
            VALUES (:id, :dest, :days, :sd, :tp, 'pending')
        """), {"id": trip_id, "dest": "Đà Nẵng", "days": 2, "sd": "2026-09-01",
               "tp": '{"destination": "Đà Nẵng"}'})
        db.commit()
        store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)
        mark_trip_resuming(db, trip_id=trip_id, preference_packet=pref)
        result = load_trip_inputs(db, trip_id=trip_id)

    assert isinstance(result, Command)
    assert result.resume == pref
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/test_plan_job_repo.py -v
```

Expected: `ImportError` (functions not yet defined)

- [ ] **Step 3: Add three functions to plan_job_repo.py**

```python
# Append to src/ai_travel_agent/db/plan_job_repo.py
import json as _json


def store_trip_inputs(db, *, trip_id: str, task_packet: dict) -> None:
    """Persist initial task_packet for a trip (used by load_trip_inputs)."""
    db.execute(
        text("UPDATE plan_jobs SET task_packet_json = :tp WHERE id = :id"),
        {"tp": _json.dumps(task_packet, ensure_ascii=False), "id": trip_id},
    )
    db.commit()


def load_trip_inputs(db, *, trip_id: str):
    """Return initial inputs or Command(resume=...) depending on trip state.

    - If preference_packet_json is NULL/empty → return task_packet dict (graph starts fresh).
    - If preference_packet_json is set → return Command(resume=pref_dict) (graph resumes).
    """
    from langgraph.types import Command
    from sqlalchemy import text

    row = db.execute(
        text("SELECT task_packet_json, preference_packet_json FROM plan_jobs WHERE id = :id"),
        {"id": trip_id},
    ).fetchone()

    if not row:
        raise ValueError(f"Trip {trip_id} not found in plan_jobs")

    task_packet = _json.loads(row[0]) if row[0] else {}
    pref_packet = _json.loads(row[1]) if row[1] else None

    if pref_packet:
        return Command(resume=pref_packet)
    return task_packet


def mark_trip_resuming(db, *, trip_id: str, preference_packet: dict) -> None:
    """Store PreferencePacket dict so load_trip_inputs returns Command(resume=...) on next call."""
    from sqlalchemy import text

    db.execute(
        text("UPDATE plan_jobs SET preference_packet_json = :pp, status = 'hitl_wait' WHERE id = :id"),
        {"pp": _json.dumps(preference_packet, ensure_ascii=False), "id": trip_id},
    )
    db.commit()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest test/test_plan_job_repo.py -v
```

Expected: both PASS

- [ ] **Step 5: Commit**

```bash
git add src/ai_travel_agent/db/plan_job_repo.py test/test_plan_job_repo.py
git commit -m "feat(db): add store_trip_inputs, load_trip_inputs, mark_trip_resuming"
```

---

## Task 10: FastAPI LangGraph Endpoints

**Files:**
- Modify: `src/ai_travel_agent/api/server.py`
- Create: `test/api/test_langgraph_endpoints.py`

- [ ] **Step 1: Write failing tests**

```python
# test/api/test_langgraph_endpoints.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient


def _get_client():
    from ai_travel_agent.api.server import app
    return TestClient(app)


def test_langgraph_start_returns_trip_id():
    """POST /api/langgraph/start returns a trip_id UUID."""
    import uuid
    client = _get_client()

    with (
        patch("ai_travel_agent.api.server.travel_graph", MagicMock()),
        patch("ai_travel_agent.api.server._lg_store_trip_inputs", AsyncMock()),
    ):
        response = client.post("/api/langgraph/start", json={
            "destination": "Hà Nội",
            "days": 3,
            "start_date": "2026-08-01",
            "budget": "medium",
            "people": "2 adults",
            "interests": "history, food",
            "accommodation": "3-star hotel",
            "special_requests": "",
            "language": "vi",
        })

    assert response.status_code == 200
    body = response.json()
    assert "trip_id" in body
    # Should be a valid UUID
    uuid.UUID(body["trip_id"])


def test_langgraph_preferences_returns_ok():
    """POST /api/langgraph/{trip_id}/preferences stores pref and returns ok."""
    client = _get_client()

    with patch("ai_travel_agent.api.server._lg_mark_trip_resuming", AsyncMock()):
        response = client.post("/api/langgraph/test-trip-id/preferences", json={
            "hotels": [{"id": "h1", "name": "Sofitel", "preference": "must_have", "notes": ""}],
            "activities": [],
            "attractions": [],
            "general_notes": "",
        })

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run to verify failure**

```bash
uv run pytest test/api/test_langgraph_endpoints.py -v
```

Expected: `ImportError` or `404` (routes don't exist yet)

- [ ] **Step 3: Add LangGraph routes and startup to server.py**

Find the FastAPI `app` creation and lifespan in `src/ai_travel_agent/api/server.py`. Add the following (find the line `app = FastAPI(...)` and update the lifespan):

```python
# Add near top of server.py (after existing imports):
import asyncio
import uuid as _uuid
from contextlib import asynccontextmanager

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from ai_travel_agent.graph.checkpointer import get_checkpointer
from ai_travel_agent.graph.graphs import build_travel_graph

# Module-level graph singleton (set in lifespan)
travel_graph = None
_lg_checkpointer = None


@asynccontextmanager
async def _lifespan(app):
    """Initialize DB + LangGraph checkpointer + compile graph on startup."""
    global travel_graph, _lg_checkpointer
    # Existing DB init
    from ai_travel_agent.db.database import init_db
    init_db()
    # LangGraph
    _lg_checkpointer = await get_checkpointer()
    travel_graph = build_travel_graph().compile(checkpointer=_lg_checkpointer)
    yield
    # Cleanup (if checkpointer has a close method)
    if hasattr(_lg_checkpointer, "aclose"):
        await _lg_checkpointer.aclose()
```

Then update the `app = FastAPI(...)` line to include the lifespan (if it doesn't already):

```python
app = FastAPI(title="VN Travel Agent API", lifespan=_lifespan)
```

If `app` already has a lifespan, merge the LangGraph init into it.

Then add the three new route handlers anywhere after `app` is defined:

```python
# ── LangGraph endpoints ─────────────────────────────────────────────────────

async def _lg_store_trip_inputs(trip_id: str, task_packet: dict, user_id: str | None) -> None:
    """Create plan_jobs row + store initial task_packet."""
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import create_job, store_trip_inputs
    with SessionLocal() as db:
        create_job(
            db,
            trip_id=trip_id,
            user_id=user_id,
            destination=task_packet.get("destination", ""),
            days=task_packet.get("days", 0),
            start_date=task_packet.get("start_date", ""),
            task_packet=task_packet,
        )
        store_trip_inputs(db, trip_id=trip_id, task_packet=task_packet)


async def _lg_mark_trip_resuming(trip_id: str, preference_packet: dict) -> None:
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import mark_trip_resuming
    with SessionLocal() as db:
        mark_trip_resuming(db, trip_id=trip_id, preference_packet=preference_packet)


@app.post("/api/langgraph/start")
async def lg_start(
    request: OrchestrateStartRequest,
    user=Depends(get_optional_user),
):
    """Create a new plan job and store inputs. Graph runs when /stream is connected."""
    trip_id = str(_uuid.uuid4())
    task_packet = request.model_dump()
    user_id = str(user) if user else None
    await _lg_store_trip_inputs(trip_id, task_packet, user_id)
    return {"trip_id": trip_id}


@app.post("/api/langgraph/{trip_id}/preferences")
async def lg_preferences(trip_id: str, packet: PreferencePacket):
    """Store user HITL preferences. Frontend reconnects to /stream to resume graph."""
    await _lg_mark_trip_resuming(trip_id, packet.model_dump())
    return {"status": "ok"}


@app.get("/api/langgraph/{trip_id}/stream")
async def lg_stream(trip_id: str):
    """Stream LangGraph execution events via SSE.

    First call: starts graph from initial inputs (discovery phase).
    Second call (after preferences submitted): resumes from interrupt (planning phase).
    """
    from sse_starlette.sse import EventSourceResponse
    from ai_travel_agent.db.database import SessionLocal
    from ai_travel_agent.db.plan_job_repo import load_trip_inputs

    with SessionLocal() as db:
        inputs = load_trip_inputs(db, trip_id=trip_id)

    config = {"configurable": {"thread_id": trip_id}}
    _PLAN_NODES = {
        "hotel_researcher", "activity_researcher", "attraction_researcher",
        "flight_researcher", "synthesizer", "hitl_checkpoint",
        "geocode_hotel", "ilp_optimizer", "restaurant", "planner", "finalize",
    }

    async def generate():
        try:
            async for event in travel_graph.astream_events(inputs, config=config, version="v2"):
                evt = event.get("event", "")
                name = event.get("name", "")
                if evt == "on_chain_start" and name in _PLAN_NODES:
                    import json as _json
                    yield f"data: {_json.dumps({'type': 'status', 'node': name})}\n\n"
                elif evt == "on_tool_start":
                    import json as _json
                    yield f"data: {_json.dumps({'type': 'tool_call', 'tool': name})}\n\n"

            # Stream ended — determine why
            state = await travel_graph.aget_state(config)
            import json as _json
            if state.next:
                # Paused at interrupt() — surface discovery result
                interrupt_val = state.tasks[0].interrupts[0].value if state.tasks else {}
                yield f"data: {_json.dumps({'type': 'hitl_checkpoint', 'discovery_result': interrupt_val})}\n\n"
            else:
                result_json = state.values.get("itinerary_json", {})
                result_md   = state.values.get("itinerary_md", "")
                yield f"data: {_json.dumps({'type': 'complete', 'itinerary_json': result_json, 'itinerary': result_md})}\n\n"
        except Exception as exc:
            import json as _json
            yield f"data: {_json.dumps({'type': 'error', 'error': str(exc)})}\n\n"

    return EventSourceResponse(generate())
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest test/api/test_langgraph_endpoints.py -v
```

Expected: both PASS

- [ ] **Step 5: Smoke test the server starts**

```bash
uv run uvicorn ai_travel_agent.api.server:app --reload --port 8000 &
sleep 3
curl http://localhost:8000/api/health
```

Expected: `{"status":"ok"}` or similar health response. Kill the server after.

- [ ] **Step 6: Commit**

```bash
git add src/ai_travel_agent/api/server.py test/api/test_langgraph_endpoints.py
git commit -m "feat(api): add /api/langgraph/start, /preferences, /stream endpoints"
```

---

## Task 11: Add pytest-asyncio Configuration

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add asyncio mode configuration**

```toml
# Add to pyproject.toml:
[tool.pytest.ini_options]
asyncio_mode = "auto"
```

- [ ] **Step 2: Run all graph tests**

```bash
uv run pytest test/graph/ -v
```

Expected: all tests PASS (no "coroutine was never awaited" warnings)

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "test: configure pytest-asyncio auto mode"
```

---

## Task 11b: Add Modification Graph Test

**Files:**
- Create: `test/graph/test_modification_graph.py`

- [ ] **Step 1: Write test**

```python
# test/graph/test_modification_graph.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import AIMessage
from ai_travel_agent.api.itinerary_schema import ItineraryJSON, Day, Accommodation, CostSummary


MOCK_ITINERARY = ItineraryJSON(
    destination="Hà Nội",
    start_date="2026-08-01",
    days=[Day(number=1, date="2026-08-01", theme="Old Quarter", weather="sunny",
              sections=[], total_cost="500000 VND")],
    accommodation=Accommodation(name="Sofitel", price="250", address="Old Quarter",
                                 description="Luxury", total="750"),
    cost_summary=CostSummary(accommodation_total="750", daily_totals={},
                              grand_total="750", budget="medium", notes=""),
)

SCHEDULE_STATE = {
    "modification": {
        "what": "schedule",
        "details": "Move Temple of Literature to Day 2 morning",
        "day": "1",
        "trip_context": "3 days in Hà Nội, hotel in Hoàn Kiếm",
        "current_itinerary_json": MOCK_ITINERARY.model_dump(),
    },
    "research_result": "",
    "updated_itinerary_json": {},
}


@pytest.mark.asyncio
async def test_modification_graph_schedule_skips_researcher():
    """For schedule/general changes, graph routes directly to planner (no researcher)."""
    from langgraph.checkpoint.memory import MemorySaver
    from ai_travel_agent.graph.graphs import build_modification_graph

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=MOCK_ITINERARY)

    with patch("ai_travel_agent.graph.graphs.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        config = {"configurable": {"thread_id": "mod-test-1"}}
        result = await graph.ainvoke(SCHEDULE_STATE, config=config)

    assert "updated_itinerary_json" in result
    assert result["updated_itinerary_json"]["destination"] == "Hà Nội"


@pytest.mark.asyncio
async def test_modification_graph_hotel_runs_researcher():
    """For hotel changes, graph runs hotel researcher before planner."""
    from langgraph.checkpoint.memory import MemorySaver
    from langchain_core.messages import AIMessage
    from ai_travel_agent.graph.graphs import build_modification_graph

    cp = MemorySaver()
    graph = build_modification_graph().compile(checkpointer=cp)

    hotel_state = {
        **SCHEDULE_STATE,
        "modification": {
            **SCHEDULE_STATE["modification"],
            "what": "hotel",
            "details": "Find a cheaper 3-star hotel under $100/night",
        },
    }

    researcher_response = AIMessage(content="Hotel options: Hanoi La Siesta, $85/night")
    researcher_response.tool_calls = []
    mock_researcher_llm = MagicMock()
    mock_researcher_llm.ainvoke = AsyncMock(return_value=researcher_response)
    mock_researcher_llm.bind_tools = MagicMock(return_value=mock_researcher_llm)

    mock_planner_llm = MagicMock()
    mock_planner_llm.ainvoke = AsyncMock(return_value=MOCK_ITINERARY)

    with (
        patch("ai_travel_agent.graph.graphs.ChatOpenAI") as mock_cls,
    ):
        # First call is researcher (bind_tools), second is planner (with_structured_output)
        mock_cls.return_value.bind_tools = MagicMock(return_value=mock_researcher_llm)
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_planner_llm)
        config = {"configurable": {"thread_id": "mod-test-2"}}
        result = await graph.ainvoke(hotel_state, config=config)

    assert "updated_itinerary_json" in result
```

- [ ] **Step 2: Run tests**

```bash
uv run pytest test/graph/test_modification_graph.py -v
```

Expected: both PASS

- [ ] **Step 3: Commit**

```bash
git add test/graph/test_modification_graph.py
git commit -m "test(graph): add modification graph tests"
```

---

## Task 12: LangSmith + Cleanup

**Files:**
- Modify: `.env` (if it exists) or create `.env.example`
- Delete: `src/ai_travel_agent/crew.py`
- Delete: `src/ai_travel_agent/api/orchestrator.py`
- Delete: `src/ai_travel_agent/tracing.py`
- Delete: `src/ai_travel_agent/db/agent_trace_repo.py`
- Modify: `src/ai_travel_agent/api/server.py` (remove old orchestrate imports)

**Important:** Only do this step after manually validating end-to-end flow with new `/api/langgraph/*` routes.

- [ ] **Step 0: Move remaining orchestrator.py helpers into graph package**

`finalize_node` and `hitl_checkpoint_node` still import from `orchestrator.py`. Before deletion, inline these imports.

In `src/ai_travel_agent/graph/enrichment.py`, append:

```python
# graph/enrichment.py — append these module-level helpers

def write_discovery_to_dkb(destination: str, discovery) -> None:
    """Write discovery results back to DKB cache. Moved from orchestrator._write_discovery_to_dkb."""
    try:
        from ai_travel_agent.db.dkb_store import DKBStore
        store = DKBStore()
        if discovery.hotels:
            store.write(destination=destination, category="hotels",
                        content={"hotels": [h.model_dump() for h in discovery.hotels]},
                        source="booking_crew", ttl_days=30)
        if discovery.activities:
            store.write(destination=destination, category="activities",
                        content={"activities": [a.model_dump() for a in discovery.activities]},
                        source="tripadvisor_crew", ttl_days=60)
        if discovery.attractions:
            store.write(destination=destination, category="attractions",
                        content={"attractions": [a.model_dump() for a in discovery.attractions]},
                        source="tripadvisor_crew", ttl_days=60)
        if discovery.restaurants:
            store.write(destination=destination, category="cuisine",
                        content={"restaurants": [r.model_dump() for r in discovery.restaurants]},
                        source="restaurant_crew", ttl_days=90)
    except Exception:
        pass
```

In `src/ai_travel_agent/graph/nodes/synthesizer.py`, replace the DKB import:

```python
# Replace:
#   from ai_travel_agent.api.orchestrator import _write_discovery_to_dkb
# With:
from ai_travel_agent.graph.enrichment import write_discovery_to_dkb

# And update the call:
#   _write_discovery_to_dkb(destination, disc)
# → write_discovery_to_dkb(destination, disc)
```

In `src/ai_travel_agent/graph/nodes/planners.py`, replace the `_post_plan_saves` helper body to inline the orchestrator logic:

```python
async def _post_plan_saves(state: TravelState, itinerary: dict, md: str) -> None:
    """Save trip memory + preferences. Inlined from orchestrator._run_planning."""
    user_id = state.get("user_id")
    if not user_id:
        return
    tp = state["task_packet"]

    # Save legacy deduced preferences
    try:
        from ai_travel_agent.api.preferences import extract_preferences_from_trip
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_repo import get_recent_messages, update_preferences
        with SessionLocal() as db:
            past = get_recent_messages(db, user_id=user_id, limit=30)
            prefs = extract_preferences_from_trip(
                messages=past, destination=tp["destination"],
                budget=tp["budget"], days=tp["days"], interests=state.get("preference_packet", {}).get("general_notes", ""),
            )
            if prefs:
                update_preferences(db, user_id=user_id, prefs=prefs)
    except Exception:
        pass

    # Save trip memory + HITL place interactions
    try:
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_memory import UserMemoryStore
        from ai_travel_agent.api.orchestrator_models import PreferencePacket
        memory = UserMemoryStore()
        with SessionLocal() as db:
            memory.save_trip(db, user_id=user_id, trip_id=state["trip_id"],
                             destination=tp["destination"], days=tp["days"],
                             start_date=tp["start_date"], budget=tp["budget"],
                             itinerary_json=itinerary, itinerary_md=md,
                             session_id=tp.get("_session_id"))
            memory.save_place_interactions(db, user_id=user_id, trip_id=state["trip_id"],
                                           destination=tp["destination"],
                                           preference_packet=state["preference_packet"],
                                           discovery_result=state.get("discovery_result"))
    except Exception:
        pass

    # Rebuild inferred behavioral preferences
    try:
        from ai_travel_agent.db.database import SessionLocal
        from ai_travel_agent.db.user_memory import UserMemoryStore
        from sqlalchemy import text
        with SessionLocal() as db:
            rows = db.execute(
                text("SELECT place_name, place_type, destination, reaction, notes, place_attributes "
                     "FROM place_interactions WHERE trip_id = :tid AND user_id = :uid"),
                {"tid": state["trip_id"], "uid": user_id},
            ).fetchall()
            interactions = [{"place_name": r[0], "place_type": r[1], "destination": r[2],
                             "reaction": r[3], "notes": r[4],
                             "place_attributes": dict(r[5]) if r[5] else None} for r in rows]
            if interactions:
                UserMemoryStore().refresh_inferred_preferences(
                    db, user_id, interactions,
                    special_requests=tp.get("special_requests", "") or ""
                )
    except Exception:
        pass
```

Run tests to confirm nothing broke:

```bash
uv run pytest test/graph/ test/api/test_langgraph_endpoints.py -v
```

Expected: all PASS

- [ ] **Step 1: Add LangSmith env vars to .env.example**

```bash
# Add to .env.example (or .env for local dev):
LANGSMITH_API_KEY=your_langsmith_api_key_here
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=vn-travel-agent
```

- [ ] **Step 2: Verify LangSmith tracing works**

```bash
uv run python -c "
import os
os.environ['LANGCHAIN_TRACING_V2'] = 'true'
os.environ['LANGSMITH_API_KEY'] = 'test'
from langchain_openai import ChatOpenAI
print('LangSmith tracing configured — check LangSmith dashboard after first graph run')
"
```

- [ ] **Step 3: Remove tracing.py import from server.py**

Open `src/ai_travel_agent/api/server.py`. Find and remove any lines importing from `tracing`:
```python
# Remove these lines if present:
# from ai_travel_agent.tracing import setup_tracing
# setup_tracing()
```

- [ ] **Step 4: Remove old orchestrate routes from server.py**

Find and remove the `/api/orchestrate/*` route handlers from `server.py` AND the imports of `orchestrator`:
```python
# Remove:
# from ai_travel_agent.api.orchestrator import orchestrator, TravelOrchestrator
# @app.post("/api/orchestrate/start") ...
# @app.get("/api/orchestrate/{trip_id}/stream") ...
# @app.post("/api/orchestrate/{trip_id}/preferences") ...
# etc.
```

- [ ] **Step 5: Delete old files**

```bash
rm src/ai_travel_agent/crew.py
rm src/ai_travel_agent/api/orchestrator.py
rm src/ai_travel_agent/tracing.py
rm src/ai_travel_agent/db/agent_trace_repo.py
```

- [ ] **Step 6: Run full test suite to verify nothing is broken**

```bash
uv run pytest test/ -v --ignore=test/test_tool_wiring.py
```

Expected: all tests PASS (test_tool_wiring.py may reference old crew imports — fix or delete it)

- [ ] **Step 7: Final commit**

```bash
git add -A
git commit -m "feat: complete CrewAI → LangGraph migration, add LangSmith tracing"
```

---

## End-to-End Validation Checklist

Before running Task 12 (cleanup), manually validate:

- [ ] `POST /api/langgraph/start` returns `trip_id`
- [ ] `GET /api/langgraph/{trip_id}/stream` connects and emits `status` events for each node
- [ ] Stream emits `hitl_checkpoint` event with `discovery_result` containing hotels/activities/attractions
- [ ] `POST /api/langgraph/{trip_id}/preferences` returns `{"status": "ok"}`
- [ ] Reconnect `GET /api/langgraph/{trip_id}/stream` — graph resumes and emits planning node events
- [ ] Stream emits `complete` event with `itinerary_json`
- [ ] LangSmith dashboard shows trace with all nodes, tool calls, and LLM invocations
- [ ] `POST /api/orchestrate/{trip_id}/modify` still works (uses old crew.py until cleanup)
