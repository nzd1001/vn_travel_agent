import json
import os
import uuid
from datetime import datetime, timezone

from openai import OpenAI

from ai_travel_agent.api.preference_tags import FLAT_TAG_STR

_INFERENCE_MODEL = "gpt-4o-mini"


def format_user_profile(name: str, prefs: dict) -> str:
    if not prefs:
        return f"User's name: {name}."
    lines = [f"User's name: {name}."]
    if prefs.get("travel_style"):
        lines.append(f"Travel style: {prefs['travel_style']}.")
    if prefs.get("interests"):
        lines.append(f"Interests: {prefs['interests']}.")
    if prefs.get("preferred_accommodation"):
        lines.append(f"Prefers: {prefs['preferred_accommodation']} accommodation.")
    if prefs.get("typical_budget_per_day"):
        lines.append(f"Typical budget: {prefs['typical_budget_per_day']} per day.")
    if prefs.get("past_destinations"):
        past = ", ".join(prefs["past_destinations"])
        lines.append(f"Has visited: {past}.")
    if prefs.get("special_preferences"):
        lines.append(f"Special needs: {prefs['special_preferences']}.")
    return " ".join(lines)


def extract_preferences_from_trip(
    messages: list[dict],
    destination: str,
    budget: str,
    days: int,
    interests: str = "",
    accommodation: str = "",
) -> dict:
    """Call GPT-4o to extract a structured preference profile from a completed planning session."""
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    conversation_text = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in messages[-20:]
    )
    prompt = f"""You are extracting a travel preference profile from a completed trip planning session.

Trip info:
- Destination: {destination}
- Duration: {days} days
- Budget: {budget}
- Interests stated: {interests or 'not specified'}
- Accommodation preference: {accommodation or 'not specified'}

Recent conversation:
{conversation_text}

Return ONLY a valid JSON object with these fields (omit fields you cannot confidently infer):
{{
  "travel_style": "budget|mid-range|luxury",
  "interests": "comma-separated list",
  "preferred_accommodation": "hostel|guesthouse|hotel|resort|apartment",
  "typical_budget_per_day": "e.g. 50 USD",
  "past_destinations": ["list of destination names"],
  "special_preferences": "dietary, accessibility, or other special needs"
}}"""

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    try:
        return json.loads(response.choices[0].message.content or "{}")
    except (json.JSONDecodeError, AttributeError):
        return {}


# ── PREFERENCE TAG EXTRACTION ────────────────────────────────────────────────


def _build_interaction_lines(interactions: list[dict]) -> tuple[list[str], list[str]]:
    """Split interactions into liked/disliked formatted lines for LLM prompt."""
    liked_lines, disliked_lines = [], []
    for row in interactions:
        attrs = row.get("place_attributes") or {}
        tags = attrs.get("tags") or []
        line = (
            f"- {row['place_name']} | {row.get('place_type', '')} "
            f"| tags:[{', '.join(tags)}] "
            f"| {attrs.get('price', '')} "
            f"| {attrs.get('rating', '')}★ "
            f"| area:{attrs.get('area', '')} "
            f"| desc:{attrs.get('description', '')[:80]} "
            f"| notes:\"{row.get('notes') or ''}\""
        )
        if row.get("reaction") == "must_have":
            liked_lines.append(line)
        elif row.get("reaction") == "rejected":
            disliked_lines.append(line)
    return liked_lines, disliked_lines


def extract_initial_behavioral(interactions: list[dict]) -> dict:
    """
    First-time extraction: no prior profile. Derive behavioral from scratch.
    Returns behavioral dict with confidence-weighted tag lists + exemplars.
    """
    liked_lines, disliked_lines = _build_interaction_lines(interactions)
    if len(liked_lines) + len(disliked_lines) < 3:
        return {}

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    prompt = f"""You are extracting travel preference tags from a user's rated places in Vietnam.

LIKED places:
{chr(10).join(liked_lines) or "(none)"}

DISLIKED places:
{chr(10).join(disliked_lines) or "(none)"}

Map observations to tags from this EXACT vocabulary ONLY:
{FLAT_TAG_STR}

Do NOT invent synonyms. Pick the closest existing tag.
Assign confidence 0.4-0.9 based on how strongly the evidence supports the tag.

Return ONLY valid JSON:
{{
  "positives": [{{"tag": "eco-lodge", "confidence": 0.8, "trips": 1}}],
  "negatives": [{{"tag": "amusement-parks", "confidence": 0.8, "trips": 1}}]
}}"""

    response = client.chat.completions.create(
        model=_INFERENCE_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    try:
        result = json.loads(response.choices[0].message.content or "{}")
    except (json.JSONDecodeError, AttributeError):
        return {}

    now = datetime.now(timezone.utc).isoformat()
    liked_rows = [r for r in interactions if r.get("reaction") == "must_have"]
    disliked_rows = [r for r in interactions if r.get("reaction") == "rejected"]

    return {
        "positives": result.get("positives", []),
        "negatives": result.get("negatives", []),
        "exemplars_liked": [
            {"name": r["place_name"], "destination": r.get("destination", ""), "type": r.get("place_type", "")}
            for r in liked_rows[:5]
        ],
        "exemplars_disliked": [
            {"name": r["place_name"], "destination": r.get("destination", ""), "type": r.get("place_type", "")}
            for r in disliked_rows[:5]
        ],
        "interaction_count": len(interactions),
        "updated_at": now,
    }


def merge_behavioral(current_behavioral: dict, new_interactions: list[dict], special_requests: str = "") -> dict:
    """
    Delta update: merge new trip interactions into existing behavioral profile.
    Reinforces consistent patterns, weakens contradictions, adds emerging signals.
    """
    liked_lines, disliked_lines = _build_interaction_lines(new_interactions)
    if not liked_lines and not disliked_lines:
        return current_behavioral

    existing_positives = json.dumps(current_behavioral.get("positives", []))
    existing_negatives = json.dumps(current_behavioral.get("negatives", []))

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    prompt = f"""You are updating a user's travel preference profile with new trip data.

Current behavioral profile:
positives: {existing_positives}
negatives: {existing_negatives}

New trip observations:
LIKED:
{chr(10).join(liked_lines) or "(none)"}

DISLIKED:
{chr(10).join(disliked_lines) or "(none)"}

Tag vocabulary (use ONLY these tags, no synonyms):
{FLAT_TAG_STR}

Update rules:
- Existing tag confirmed again → confidence += 0.15 (max 1.0), trips += 1
- New tag not in profile → add at confidence=0.4, trips=1
- Tag contradicted (liked→now rejected or vice versa) → confidence -= 0.3
- confidence < 0.2 → remove tag entirely
- Do NOT rename or paraphrase existing tags
{f"- EXCEPTION: User's special_requests this trip: '{special_requests}'. Any positive interactions with places matching these special requests are one-time exceptions — do NOT reinforce positive signals for tags the user historically avoids, and do NOT weaken existing negative signals for those tags." if special_requests else ""}
Return ONLY valid JSON with updated arrays:
{{
  "positives": [{{"tag": "...", "confidence": 0.0, "trips": 0}}],
  "negatives": [{{"tag": "...", "confidence": 0.0, "trips": 0}}]
}}"""

    response = client.chat.completions.create(
        model=_INFERENCE_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    try:
        result = json.loads(response.choices[0].message.content or "{}")
    except (json.JSONDecodeError, AttributeError):
        return current_behavioral

    # Merge exemplars: new first, keep up to 5
    new_liked = [r for r in new_interactions if r.get("reaction") == "must_have"]
    new_disliked = [r for r in new_interactions if r.get("reaction") == "rejected"]
    new_exemplars_liked = [
        {"name": r["place_name"], "destination": r.get("destination", ""), "type": r.get("place_type", "")}
        for r in new_liked
    ]
    new_exemplars_disliked = [
        {"name": r["place_name"], "destination": r.get("destination", ""), "type": r.get("place_type", "")}
        for r in new_disliked
    ]
    existing_liked = current_behavioral.get("exemplars_liked", [])
    existing_disliked = current_behavioral.get("exemplars_disliked", [])

    # Dedupe by name, new takes priority
    def _merge_exemplars(new_list, existing_list, limit=5):
        seen = set()
        merged = []
        for e in new_list + existing_list:
            if e["name"] not in seen:
                seen.add(e["name"])
                merged.append(e)
        return merged[:limit]

    now = datetime.now(timezone.utc).isoformat()
    old_count = current_behavioral.get("interaction_count", 0)
    return {
        "positives": result.get("positives", current_behavioral.get("positives", [])),
        "negatives": result.get("negatives", current_behavioral.get("negatives", [])),
        "exemplars_liked": _merge_exemplars(new_exemplars_liked, existing_liked),
        "exemplars_disliked": _merge_exemplars(new_exemplars_disliked, existing_disliked),
        "interaction_count": old_count + len(new_interactions),
        "updated_at": now,
    }


def reconcile_profile(behavioral: dict, stated: dict) -> dict:
    """
    Pure logic merge of behavioral signal + stated corrections → resolved profile.
    No LLM call. Used for prompt injection.
    """
    positives = {
        e["tag"] for e in behavioral.get("positives", [])
        if e.get("confidence", 0) >= 0.5
    }
    negatives = {
        e["tag"] for e in behavioral.get("negatives", [])
        if e.get("confidence", 0) >= 0.5
    }
    positives |= set(stated.get("additions", []))
    negatives -= set(stated.get("removals", []))
    # stated removals take priority over behavioral
    positives -= negatives

    return {
        "positives": sorted(positives),
        "negatives": sorted(negatives),
        "exemplars_liked": behavioral.get("exemplars_liked", [])[:3],
        "exemplars_disliked": behavioral.get("exemplars_disliked", [])[:3],
    }


def update_stated_from_conversation(messages: list[dict], current_inferred: dict) -> dict:
    """
    Extract stated corrections from a chat conversation where user confirmed/adjusted
    their preference assumptions. Returns updated stated dict {additions, removals}.
    """
    resolved = current_inferred.get("resolved", {})
    current_positives = resolved.get("positives", [])
    current_negatives = resolved.get("negatives", [])

    conversation_text = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in messages[-12:]
    )

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    prompt = f"""A travel assistant showed a user their assumed preferences and asked for corrections.

Assumptions shown to user:
- Likes: {', '.join(current_positives) or '(none)'}
- Avoids: {', '.join(current_negatives) or '(none)'}

Conversation:
{conversation_text}

Extract what the user ADDED (new preferences confirmed) or REMOVED (denied/corrected).
Use ONLY tags from this vocabulary: {FLAT_TAG_STR}

Return ONLY valid JSON:
{{
  "additions": ["beach-relaxing", "island-hopping"],
  "removals": ["amusement-parks"]
}}
Return empty arrays if user made no corrections."""

    response = client.chat.completions.create(
        model=_INFERENCE_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    try:
        result = json.loads(response.choices[0].message.content or "{}")
        now = datetime.now(timezone.utc).isoformat()
        return {
            "additions": result.get("additions", []),
            "removals": result.get("removals", []),
            "updated_at": now,
        }
    except (json.JSONDecodeError, AttributeError):
        return {}
