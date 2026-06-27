# src/ai_travel_agent/graph/nodes/hitl_modification.py
import logging
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from ai_travel_agent.graph.prompts import get_agent_model
from ai_travel_agent.graph.state import TravelState

log = logging.getLogger(__name__)

_ROUTER_SYSTEM = (
    "You route a traveler's change request, made while reviewing hotel/things-to-do "
    "option cards, to the research agents that must re-run.\n"
    "Rules:\n"
    "- Pick the MINIMAL set of affected categories (hotel, activity).\n"
    "- 'activity' = things to do — BOTH experiences to DO (tours, classes, shows) AND places "
    "to GO/SEE (landmarks, museums, nature).\n"
    "- For each chosen category write its feedback as a concrete, self-contained researcher "
    "constraint in English. RELATIVE requests ('cheaper', 'closer', 'better rated', 'fancier') "
    "MUST be converted into ABSOLUTE constraints using the CURRENT OPTIONS as baseline — e.g. "
    "if the shown hotels cost 1,200,000-2,500,000 VND/night and the user says 'cheaper', write "
    "'hotels under 1,000,000 VND/night (all previous options cost 1.2M+ and were too expensive)'. "
    "Never output a bare relative word without a number or explicit reference point.\n"
    "- Leave feedback empty for unchosen categories.\n"
    "- Flights and transport are OUT OF SCOPE: ignore any flight/transport part of the request. "
    "If the request is ONLY about flights/transport, return no categories."
)

_CATEGORY_TO_DISC_KEY = {"hotel": "hotels", "activity": "activities"}


def _card_summary(cards: list, limit: int = 8) -> str:
    """One line per previously shown card: name — price (rating). Empty string if none."""
    lines = []
    for c in cards[:limit]:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        parts = [c["name"]]
        if c.get("price"):
            parts.append(f"— {c['price']}")
        if c.get("rating"):
            parts.append(f"(rating {c['rating']})")
        lines.append("- " + " ".join(str(p) for p in parts))
    return "\n".join(lines)


class ModificationIntent(BaseModel):
    """LLM-parsed routing decision for a HITL change request."""
    categories: list[Literal["hotel", "activity"]] = Field(default_factory=list)
    hotel_feedback: str = ""
    activity_feedback: str = ""


def _merge_feedback(existing: dict, intent: ModificationIntent) -> dict:
    """Accumulate per-category feedback across rounds (newline-separated)."""
    merged = dict(existing or {})
    new = {
        "hotel": intent.hotel_feedback.strip(),
        "activity": intent.activity_feedback.strip(),
    }
    for cat in intent.categories:
        fb = new.get(cat)
        if not fb:
            continue
        merged[cat] = f"{merged[cat]}\n{fb}" if merged.get(cat) else fb
    return merged


async def hitl_modification_router_node(state: TravelState) -> dict:
    """Parse the user's HITL change request into researcher targets + feedback.

    Writes modification_targets (consumed by the conditional edge) and merges
    per-category feedback into modification_feedback (consumed by researcher
    task builders). Always increments hitl_round.
    """
    next_round = state.get("hitl_round", 0) + 1
    request = ((state.get("preference_packet") or {}).get("modification_request") or "").strip()
    if not request:
        log.info("hitl_modification_router: empty request, round=%d", next_round)
        return {"modification_targets": [], "hitl_round": next_round}

    tp = state.get("task_packet") or {}
    disc = state.get("discovery_result") or {}
    prev_summaries = {
        cat: _card_summary(disc.get(key) or [])
        for cat, key in _CATEGORY_TO_DISC_KEY.items()
    }
    options_block = "\n".join(
        f"{key.capitalize()}:\n{prev_summaries[cat] or '- (none shown)'}"
        for cat, key in _CATEGORY_TO_DISC_KEY.items()
    )
    user_msg = (
        f"Destination: {tp.get('destination', '?')}\n"
        f"Budget: {tp.get('budget', 'not specified')}\n"
        f"Hotel context so far: {state.get('hotel_context') or {}}\n"
        f"Activity context so far: {state.get('activity_context') or {}}\n\n"
        f"CURRENT OPTIONS SHOWN TO USER (the baseline the request refers to):\n"
        f"{options_block}\n\n"
        f"USER CHANGE REQUEST:\n{request}"
    )

    llm = ChatOpenAI(model=get_agent_model("hitl_modification_router")).with_structured_output(
        ModificationIntent
    )
    intent: ModificationIntent | None = None
    for attempt in range(2):
        try:
            intent = await llm.ainvoke([
                SystemMessage(content=_ROUTER_SYSTEM),
                HumanMessage(content=user_msg),
            ])
            break
        except Exception as exc:
            if attempt == 1:
                log.warning("hitl_modification_router: LLM failed: %s", exc)

    if intent is None or not intent.categories:
        log.info("hitl_modification_router: no targets parsed, round=%d", next_round)
        return {"modification_targets": [], "hitl_round": next_round}

    merged = _merge_feedback(state.get("modification_feedback") or {}, intent)
    targets = [c for c in dict.fromkeys(intent.categories) if merged.get(c)]
    # Snapshot the cards each re-run researcher must avoid repeating (latest round wins).
    previous_options = {
        **(state.get("previous_options") or {}),
        **{cat: prev_summaries[cat] for cat in targets if prev_summaries.get(cat)},
    }
    log.info("hitl_modification_router: round=%d targets=%s", next_round, targets)
    return {
        "modification_targets": targets,
        "modification_feedback": merged,
        "previous_options": previous_options,
        "hitl_round": next_round,
    }
