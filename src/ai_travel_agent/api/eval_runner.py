"""Automated itinerary/discovery evaluation: structural metrics + a Claude judge."""
import os
import json
import logging

from pydantic import BaseModel, Field

from ai_travel_agent.api.eval_metrics import compute_structural_metrics, compute_discovery_structural_metrics

logger = logging.getLogger(__name__)

# Judge from a different model family than the generators (GPT-4o baselines,
# gpt-5.1 planner) to avoid self-preference bias. Override via env JUDGE_MODEL.
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-sonnet-4-6")


class JudgeScores(BaseModel):
    """Structured-output schema for the LLM judge's per-axis scores."""

    authenticity: int = Field(ge=1, le=10)
    diversity: int = Field(ge=1, le=10)
    interest_fit: int = Field(ge=1, le=10)
    overall: float
    rationale: str = ""


_ZERO_SCORES = {
    "authenticity": 0, "diversity": 0, "interest_fit": 0,
    "overall": 0.0, "rationale": "Error connecting to judge LLM",
}


def _judge_llm():
    """Construct the Claude judge chat model (temperature 0)."""
    from langchain_anthropic import ChatAnthropic
    return ChatAnthropic(model=JUDGE_MODEL, temperature=0.0)


def _run_judge(prompt: str) -> dict:
    """Invoke the judge on a prompt; return zero scores if the call fails."""
    try:
        llm = _judge_llm().with_structured_output(JudgeScores)
        scores: JudgeScores = llm.invoke(prompt)
        return scores.model_dump()
    except Exception as e:
        logger.error(f"LLM Judge ({JUDGE_MODEL}) failed: {e}")
        return dict(_ZERO_SCORES)


JUDGE_PROMPT = """
You are an expert travel planner evaluating an AI-generated itinerary.
Score the itinerary on each axis from 1 (very poor) to 10 (excellent).

Itinerary JSON:
{itinerary_json}

Trip context: {days} days in {destination}, budget {budget}, preferences: {preferences}

Scoring guide:
- authenticity: local cuisine, off-the-beaten-path spots vs. generic tourist recommendations
- diversity: mix of activity types across the days
- interest_fit: conceptually matches the user's requested themes or implicit preferences
- overall: average of the three axes above
- rationale: 2-3 sentence summary of your judgement
"""

def run_automated_eval(itinerary_json: dict, destination: str, days: int, budget: str, preferences: str) -> dict:
    """Score a finished itinerary: structural metrics + judge axes."""
    structural = compute_structural_metrics(itinerary_json)

    prompt = JUDGE_PROMPT.format(
        itinerary_json=json.dumps(itinerary_json, indent=2, ensure_ascii=False),
        days=days,
        destination=destination,
        budget=budget,
        preferences=preferences
    )

    return {
        "structural": structural,
        "judge": _run_judge(prompt),
        "judge_model": JUDGE_MODEL,
    }

JUDGE_DISCOVERY_PROMPT = """
You are an expert travel researcher evaluating a curated list of suggested places for an upcoming trip.
Score this discovery phase on each axis from 1 (very poor) to 10 (excellent).

Discovery JSON:
{discovery_json}

Trip context: {destination}, budget {budget}, preferences: {preferences}

Scoring guide:
- authenticity: are these genuine, high-quality local recommendations rather than generic traps?
- diversity: is there a good variety of options presented to the user?
- interest_fit: do these options match the user's specific preferences and budget?
- overall: average of the three axes above
- rationale: 2-3 sentence summary of your judgement
"""

def run_automated_discovery_eval(discovery_json: dict, destination: str, budget: str, preferences: str) -> dict:
    """Score a pre-HITL discovery result: structural metrics + judge axes."""
    structural = compute_discovery_structural_metrics(discovery_json)

    prompt = JUDGE_DISCOVERY_PROMPT.format(
        discovery_json=json.dumps(discovery_json, indent=2, ensure_ascii=False),
        destination=destination,
        budget=budget,
        preferences=preferences
    )

    return {
        "structural": structural,
        "judge": _run_judge(prompt),
        "judge_model": JUDGE_MODEL,
    }
