import json
import os

from openai import OpenAI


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
