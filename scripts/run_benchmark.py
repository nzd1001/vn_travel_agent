import os
os.environ["BENCHMARK_MODE"] = "1"

import json
import time
import csv
import asyncio
import argparse
from datetime import datetime
from dotenv import load_dotenv

from langchain_openai import ChatOpenAI
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage

from ai_travel_agent.api.eval_runner import run_automated_eval, run_automated_discovery_eval, JUDGE_MODEL
from ai_travel_agent.api.eval_grounding import compute_grounding_metrics
from ai_travel_agent.api.eval_optimization import compute_optimization_metrics, preference_adherence
from ai_travel_agent.graph.graphs import build_travel_graph
from ai_travel_agent.graph.nodes import synthesizer as synth_mod
from ai_travel_agent.graph.nodes.utils import bind_crewai_tools, run_react_loop
from ai_travel_agent.tools.serpapi_maps import SerpApiMapsSearchTool
from ai_travel_agent.api.orchestrator_models import TaskPacket, PreferencePacket, DiscoveryResult
from ai_travel_agent.api.itinerary_schema import ItineraryJSON

LAST_PACKET: dict = {}


def mock_interrupt(value):
    print("Mocking langgraph interrupt for automated benchmark.")
    # 'value' is the DiscoveryResult dict passed into interrupt()
    packet = {
        "hotels": [],
        "activities": [],
        "attractions": [],
        "general_notes": "Auto-selected for benchmark"
    }
    if value.get("hotels"):
        h = value["hotels"][0]
        packet["hotels"].append({"id": h["id"], "name": h["name"], "preference": "must_have", "notes": ""})
    # Single merged "things to do" category — attractions arrive empty.
    for a in value.get("activities", [])[:4]:
        packet["activities"].append({"id": a["id"], "name": a["name"], "preference": "interested", "notes": ""})
    LAST_PACKET.clear()
    LAST_PACKET.update(packet)
    return packet

# synthesizer.py does `from langgraph.types import interrupt`, binding its own
# reference at import time — patching langgraph.types.interrupt afterward is a no-op.
# Patch the name where it's actually called.
synth_mod.interrupt = mock_interrupt

load_dotenv()


# ── Efficiency tracking ───────────────────────────────────────────────────────

# USD per 1M tokens (input, output). Longest-prefix match on model name.
# Update if provider pricing changes.
PRICE_PER_MTOK = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-5.1": (1.25, 10.00),
}


class BenchmarkCallback(AsyncCallbackHandler):
    """Accumulates token usage, estimated LLM cost, and tool-call counts.

    Attached via config={"callbacks": [cb]} — LangChain propagates it through
    LangGraph nodes to every chat-model call (requires Python >= 3.11 for
    automatic async context propagation).
    """

    def __init__(self):
        self.input_tokens = 0
        self.output_tokens = 0
        self.est_cost_usd = 0.0
        self.tool_calls = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @staticmethod
    def _price_for(model_name: str) -> tuple[float, float]:
        for prefix in sorted(PRICE_PER_MTOK, key=len, reverse=True):
            if model_name.startswith(prefix):
                return PRICE_PER_MTOK[prefix]
        return (0.0, 0.0)

    async def on_llm_end(self, response, **kwargs):
        for gens in response.generations:
            for gen in gens:
                msg = getattr(gen, "message", None)
                if msg is None:
                    continue
                usage = getattr(msg, "usage_metadata", None) or {}
                in_t = usage.get("input_tokens", 0) or 0
                out_t = usage.get("output_tokens", 0) or 0
                self.input_tokens += in_t
                self.output_tokens += out_t
                model = (getattr(msg, "response_metadata", None) or {}).get("model_name", "")
                p_in, p_out = self._price_for(model)
                self.est_cost_usd += in_t * p_in / 1e6 + out_t * p_out / 1e6
                self.tool_calls += len(getattr(msg, "tool_calls", None) or [])


def _trip_prompt(test_case) -> str:
    return (
        f"Plan a {test_case['days']}-day trip to {test_case['destination']}. "
        f"Budget: {test_case['budget']}. "
        f"Preferences: {test_case['interests']}. "
        f"Start date: {test_case['start_date']}."
    )


# ── Conditions ────────────────────────────────────────────────────────────────

async def run_baseline_a(test_case, callbacks=None):
    """Zero-shot generation representing an LLM naive approach."""
    print(f"Running Baseline A for {test_case['id']}...")
    llm = ChatOpenAI(model="gpt-4o", temperature=0.2)
    llm_structured = llm.with_structured_output(ItineraryJSON)
    config = {"callbacks": callbacks} if callbacks else None

    system_prompt = (
        "You are a professional travel agent. Create a highly detailed travel itinerary. "
        "Strictly adhere to geographic feasibility, realistic transition times, and rich descriptions. "
        "Do not hallucinate impossible routes."
    )

    start_time = time.time()
    try:
        result = await llm_structured.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=_trip_prompt(test_case))],
            config=config,
        )
        latency = time.time() - start_time
        return result.model_dump(), {}, {}, latency
    except Exception as e:
        print(f"Baseline A failed: {e}")
        return {}, {}, {}, time.time() - start_time


async def run_baseline_b(test_case, callbacks=None):
    """LLM + search-tool baseline: GPT-4o with the SAME SerpAPI Maps search tool
    the proposed system's researcher uses, in a ReAct loop, then structured
    extraction. Controls for data access — isolates the architecture contribution.
    """
    print(f"Running Baseline B for {test_case['id']}...")
    llm = ChatOpenAI(model="gpt-4o", temperature=0.2)
    bound_llm, tool_map = bind_crewai_tools(llm, [SerpApiMapsSearchTool()])
    config = {"callbacks": callbacks} if callbacks else None

    system_prompt = (
        "You are a professional travel agent with access to Google Maps search. "
        "Research real places (attractions, restaurants, hotels) with the search tool "
        "before composing the itinerary — include their real names, addresses, GPS "
        "coordinates and ratings. Create a highly detailed travel itinerary. "
        "Strictly adhere to geographic feasibility and realistic transition times. "
        "Do not invent places you did not find."
    )
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=_trip_prompt(test_case))]

    start_time = time.time()
    try:
        draft = await run_react_loop(bound_llm, messages, tool_map, max_iterations=10, config=config)
        llm_structured = llm.with_structured_output(ItineraryJSON)
        result = await llm_structured.ainvoke(
            [
                SystemMessage(content=(
                    "Convert the following itinerary draft into the structured schema. "
                    "Preserve all place names, coordinates, addresses, costs and travel notes exactly."
                )),
                HumanMessage(content=draft),
            ],
            config=config,
        )
        latency = time.time() - start_time
        return result.model_dump(), {}, {}, latency
    except Exception as e:
        print(f"Baseline B failed: {e}")
        return {}, {}, {}, time.time() - start_time


async def run_proposed_system(test_case, callbacks=None):
    """Invokes the LangGraph Proposed System, passing a mock PreferencePacket to bypass the HITL checkpoint."""
    print(f"Running Proposed System for {test_case['id']}...")
    # Get the graph WITHOUT the DB checkpointer so we can manually send the state through.
    graph = build_travel_graph().compile()

    task_packet = TaskPacket(
        destination=test_case["destination"],
        days=test_case["days"],
        budget=test_case["budget"],
        start_date=test_case["start_date"],
        people=test_case.get("people"),
        travel_with=test_case.get("travel_with"),
        interests=test_case.get("interests"),
        accommodation=test_case.get("accommodation"),
        special_requests=test_case.get("special_requests"),
        origin_city=test_case.get("origin_city"),
        transport=test_case.get("transport"),
        trip_type=test_case.get("trip_type"),
    )

    state = {
        "task_packet": task_packet.model_dump(),
        "user_id": None,
        "trip_id": test_case["id"]
    }

    config = {"configurable": {"thread_id": test_case["id"]}}
    if callbacks:
        config["callbacks"] = callbacks

    final_itinerary = {}
    discovery_captured = {}
    optw_diag = {}
    start_time = time.time()

    try:
        # Overwrite on every sighting — the last snapshot is the enriched one
        # (hitl_checkpoint_node fills google_maps_url/lat right before interrupt()).
        async for output in graph.astream(state, config=config, stream_mode="values"):
            if "discovery_result" in output:
                discovery_captured = output["discovery_result"]
            if "optw_diagnostics" in output:
                optw_diag = output["optw_diagnostics"]
            final_itinerary = output.get("itinerary_json", {})
    except Exception as e:
        print(f"Proposed System execution failed for {test_case['id']}: {e}")

    latency = time.time() - start_time

    return final_itinerary, discovery_captured, optw_diag, latency


CONDITIONS = [
    ("Baseline A", run_baseline_a),
    ("Baseline B", run_baseline_b),
    ("Proposed System", run_proposed_system),
]

FIELDNAMES = [
    "id", "destination", "condition", "run", "status", "days", "latency_sec",
    "disc_hotel_cnt", "disc_act_cnt", "disc_attr_cnt", "disc_completeness",
    "disc_authenticity", "disc_diversity", "disc_interest_fit", "disc_overall_judge", "disc_rationale",
    "coverage", "density", "completeness", "avg_travel_min", "avg_travel_km",
    "grounding_rate", "coord_err_km", "travel_realism_pct", "n_places_checked",
    "total_tokens", "est_cost_usd", "tool_calls",
    "total_utility", "tw_violation_rate", "pref_adherence", "n_meals",
    "authenticity", "diversity", "interest_fit", "overall_judge", "rationale", "judge_model",
]

_TEXT_COLUMNS = {"disc_rationale", "rationale", "judge_model"}
_NON_METRIC_COLUMNS = {"id", "destination", "condition", "run", "status", "days", "latency_sec"}
# Metrics that are None when no data was checkable — written as "" not 0
_NULLABLE_COLUMNS = {"coord_err_km", "travel_realism_pct"}


def _zeroed_metric_columns() -> dict:
    """Metric columns defaulted to 0 (text columns to "") — fills rows for skipped/error conditions."""
    return {
        k: ("" if k in _TEXT_COLUMNS else 0)
        for k in FIELDNAMES if k not in _NON_METRIC_COLUMNS
    }


def _row(tc, condition, run_idx, status, latency, disc=None, structural=None,
         judge=None, disc_judge=None, grounding=None, efficiency=None, judge_model="",
         optw=None):
    row = {
        "id": tc["id"], "destination": tc["destination"], "condition": condition,
        "run": run_idx, "status": status, "days": tc["days"],
        "latency_sec": round(latency, 2),
        **_zeroed_metric_columns(),
    }
    if disc is not None:
        row.update({
            "disc_hotel_cnt": disc["hotel_count"],
            "disc_act_cnt": disc["activity_count"],
            "disc_attr_cnt": disc["attraction_count"],
            "disc_completeness": disc["discovery_completeness"],
        })
    if disc_judge is not None:
        row.update({
            "disc_authenticity": disc_judge["authenticity"],
            "disc_diversity": disc_judge["diversity"],
            "disc_interest_fit": disc_judge["interest_fit"],
            "disc_overall_judge": disc_judge["overall"],
            "disc_rationale": disc_judge.get("rationale", ""),
        })
    if structural is not None:
        row.update({
            "coverage": structural["coverage_score"],
            "density": structural["activity_density"],
            "completeness": structural["completeness_score"],
            "avg_travel_min": structural["avg_travel_minutes"],
            "avg_travel_km": structural["avg_travel_km"],
        })
    if grounding is not None:
        row.update({
            "grounding_rate": grounding["place_verification_rate"],
            "coord_err_km": grounding["median_coord_error_km"],
            "travel_realism_pct": grounding["travel_time_realism_pct"],
            "n_places_checked": grounding["n_places_checked"],
        })
        for col in _NULLABLE_COLUMNS:
            if row[col] is None:
                row[col] = ""
    if efficiency is not None:
        row.update({
            "total_tokens": efficiency.total_tokens,
            "est_cost_usd": round(efficiency.est_cost_usd, 4),
            "tool_calls": efficiency.tool_calls,
        })
    if judge is not None:
        row.update({
            "authenticity": judge["authenticity"],
            "diversity": judge["diversity"],
            "interest_fit": judge["interest_fit"],
            "overall_judge": judge["overall"],
            "rationale": judge.get("rationale", ""),
            "judge_model": judge_model,
        })
    if optw is not None:
        row.update({
            "total_utility": optw.get("total_utility", 0),
            "tw_violation_rate": optw.get("tw_violation_rate", 0),
            "pref_adherence": optw.get("pref_adherence", 0),
            "n_meals": optw.get("n_meals", 0),
        })
    return row


async def main():
    parser = argparse.ArgumentParser(description="Run the evaluation automated benchmark.")
    parser.add_argument("--test-file", default="data/benchmark_test_cases.json", help="Path to test cases JSON.")
    parser.add_argument("--out-csv", default=None, help="Output CSV path. Defaults to a fresh timestamped file under exports/.")
    parser.add_argument("--runs", type=int, default=3, help="Repeat each test case this many times (for variance).")
    parser.add_argument(
        "--conditions", default=None,
        help='Comma-separated subset of conditions to run, e.g. "Baseline B" or "Baseline A,Proposed System".',
    )
    parser.add_argument(
        "--no-grounding", action="store_true",
        help="Skip grounding metrics (SerpAPI place-verification lookups) to save API calls.",
    )
    args = parser.parse_args()

    out_csv = args.out_csv or f"exports/benchmark/benchmark_results_{datetime.now():%Y%m%d_%H%M%S}.csv"

    with open(args.test_file, "r", encoding="utf-8") as f:
        test_cases = json.load(f)

    conditions = CONDITIONS
    if args.conditions:
        wanted = {c.strip() for c in args.conditions.split(",")}
        conditions = [(name, fn) for name, fn in CONDITIONS if name in wanted]
        unknown = wanted - {name for name, _ in CONDITIONS}
        if unknown:
            raise SystemExit(f"Unknown conditions: {unknown}. Available: {[n for n, _ in CONDITIONS]}")

    os.makedirs(os.path.dirname(out_csv), exist_ok=True)

    with open(out_csv, mode="w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=FIELDNAMES)
        writer.writeheader()

        for i, tc in enumerate(test_cases):
            for run_idx in range(args.runs):
                print(f"--- Processing {i+1}/{len(test_cases)} ({tc['destination']}), run {run_idx+1}/{args.runs} ---")

                for cond_name, runner in conditions:
                    cb = BenchmarkCallback()
                    out, disc, optw_diag, lat = await runner(tc, callbacks=[cb])

                    if not out:
                        writer.writerow(_row(tc, cond_name, run_idx, "error", lat, efficiency=cb))
                        csv_file.flush()
                        continue

                    eval_res = run_automated_eval(out, tc["destination"], tc["days"], tc["budget"], tc["interests"])

                    kwargs = {
                        "structural": eval_res["structural"],
                        "judge": eval_res["judge"],
                        "judge_model": eval_res["judge_model"],
                        "efficiency": cb,
                    }
                    if not args.no_grounding:
                        kwargs["grounding"] = compute_grounding_metrics(out, tc["destination"])
                    if disc:
                        eval_disc = run_automated_discovery_eval(disc, tc["destination"], tc["budget"], tc["interests"])
                        kwargs["disc"] = eval_disc["structural"]
                        kwargs["disc_judge"] = eval_disc["judge"]
                    if cond_name == "Proposed System":
                        optw_metrics = compute_optimization_metrics(out, optw_diag)
                        optw_metrics["pref_adherence"] = preference_adherence(out, LAST_PACKET)
                        kwargs["optw"] = optw_metrics

                    writer.writerow(_row(tc, cond_name, run_idx, "ok", lat, **kwargs))
                    csv_file.flush()

                print(f"Finished run {run_idx+1}/{args.runs}, results written to {out_csv}.")

if __name__ == "__main__":
    asyncio.run(main())
