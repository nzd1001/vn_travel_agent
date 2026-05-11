import json
import os
from typing import List, Optional

from dotenv import load_dotenv
from openai import OpenAI

from ai_travel_agent.api.models import ChatResponse, Message, ModificationRequest, TripInfo

load_dotenv()

_SYSTEM_PROMPT = """\
You are a friendly Vietnamese travel planning assistant named "Hành Trình AI".
Your goal: gather all the trip details you need, then call `confirm_trip_ready`.

Collect through natural conversation (ask 1-2 things at a time):
1. Destination(s) — required
2. Trip duration in days — required
3. Trip start date — required, ask for a specific date (YYYY-MM-DD)
4. Budget — required (total or per-day; accept VND or USD)
5. Number of travelers
6. Interests / preferences (activities, food, accommodation type, pace)
7. Special requests or must-see places

Be warm and concise. When you have destination, days, start_date, and budget,
summarize what you've gathered and call `confirm_trip_ready`.
Do NOT call the tool until you have all 4 required fields.

After planning is complete, the full itinerary is provided below under "## Current Itinerary".
Use it to answer any question the user has about their trip (timings, costs, locations, tips, etc.).
If the user asks to change, adjust, update, swap, replace, or modify anything in the itinerary,
call `request_plan_modification` — do NOT try to answer modification requests with text alone.\
"""

_CONFIRM_TOOL = {
    "type": "function",
    "function": {
        "name": "confirm_trip_ready",
        "description": "Call when all required trip info is gathered and user is ready to plan",
        "parameters": {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "days": {"type": "integer"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "budget": {"type": "string"},
                "people": {"type": "integer"},
                "interests": {"type": "string"},
                "accommodation": {"type": "string"},
                "special_requests": {"type": "string"},
            },
            "required": ["destination", "days", "start_date", "budget"],
        },
    },
}

_MODIFICATION_TOOL = {
    "type": "function",
    "function": {
        "name": "request_plan_modification",
        "description": (
            "Call when the user asks to change, adjust, update, swap, replace, or modify "
            "any part of the existing itinerary (hotel, restaurant, activity, schedule, etc.)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "what": {
                    "type": "string",
                    "enum": ["hotel", "restaurant", "activity", "schedule", "general"],
                    "description": "Category of what to modify",
                },
                "details": {
                    "type": "string",
                    "description": "Detailed natural-language description of the requested change",
                },
                "day": {
                    "type": "integer",
                    "description": "Specific day number if the change is day-specific (optional)",
                },
            },
            "required": ["what", "details"],
        },
    },
}


def chat(messages: List[Message], itinerary: Optional[str] = None, user_profile: Optional[str] = None) -> ChatResponse:
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    system_content = _SYSTEM_PROMPT
    if user_profile:
        system_content = f"## Returning User Profile\n{user_profile}\n\n" + system_content
    if itinerary:
        system_content += f"\n\n## Current Itinerary\n{itinerary}"

    openai_messages = [{"role": "system", "content": system_content}]
    openai_messages += [{"role": m.role, "content": m.content} for m in messages]

    kwargs: dict = {"model": "gpt-4o", "messages": openai_messages}
    if not itinerary:
        kwargs["tools"] = [_CONFIRM_TOOL]
        kwargs["tool_choice"] = "auto"
    else:
        kwargs["tools"] = [_MODIFICATION_TOOL]
        kwargs["tool_choice"] = "auto"

    response = client.chat.completions.create(**kwargs)
    choice = response.choices[0]

    if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
        tool_call = choice.message.tool_calls[0]

        if tool_call.function.name == "confirm_trip_ready":
            args = json.loads(tool_call.function.arguments)
            trip_info = TripInfo(**args)
            days = args["days"]
            dest = args["destination"]
            confirm_msg = (
                f"I have everything I need! Here's your trip summary:\n\n"
                f"📍 **Destination:** {dest}\n"
                f"📅 **Duration:** {days} days starting {args['start_date']}\n"
                f"💰 **Budget:** {args['budget']}\n"
                + (f"👥 **Travelers:** {args.get('people')}\n" if args.get("people") else "")
                + (f"🎯 **Interests:** {args.get('interests')}\n" if args.get("interests") else "")
                + f"\nReady to create your detailed itinerary? Click **Start Planning** below!"
            )
            return ChatResponse(message=confirm_msg, ready_to_plan=True, trip_info=trip_info)

        elif tool_call.function.name == "request_plan_modification":
            args = json.loads(tool_call.function.arguments)
            mod = ModificationRequest(**args)
            what_label = mod.what if mod.what != "general" else "itinerary"
            ack_msg = (
                f"On it! I'll update your **{what_label}**"
                + (f" on Day {mod.day}" if mod.day else "")
                + f" and apply the changes. Give me a moment... ✏️"
            )
            return ChatResponse(
                message=ack_msg,
                modification_requested=True,
                modification_request=mod,
            )

    return ChatResponse(message=choice.message.content or "")
