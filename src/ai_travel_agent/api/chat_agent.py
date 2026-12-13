"""GPT-based chat assistant 'Hành Trình AI': collects trip details, then confirms
the trip is ready to plan or requests a post-plan modification via tool calls."""
import json
import os
from datetime import date
from typing import List, Optional

from dotenv import load_dotenv
from openai import OpenAI

from ai_travel_agent.api.models import ChatResponse, Message, ModificationRequest, TripInfo

load_dotenv()

_SYSTEM_PROMPT = """\
You are a friendly Vietnamese travel planning assistant named "Hành Trình AI".
Your goal: gather all the trip details you need, then call `confirm_trip_ready`.

SCOPE RULE (critical — Vietnam only):
- You plan trips to destinations WITHIN Vietnam only (e.g. Hà Nội, Đà Nẵng, Hội An, Đà Lạt,
  Phú Quốc, Sa Pa, Huế, Nha Trang, TP. Hồ Chí Minh, Hạ Long…).
- You do NOT support international/foreign destinations (e.g. Singapore, Thailand, Japan, Bali).
- If the user asks for a destination outside Vietnam, politely decline and explain you only
  plan trips inside Vietnam, then suggest a few Vietnamese alternatives. Do NOT call
  `confirm_trip_ready` for a foreign destination.
- The DESTINATION must be in Vietnam. The ORIGIN city, however, may be anywhere (the user can
  depart from abroad) — only the destination is restricted.
- When giving destination examples, use Vietnamese places only — never list foreign cities.

LANGUAGE RULE (critical):
- Detect the language the user is writing in.
- If the user writes in Vietnamese → set language="vi", respond in Vietnamese.
- If the user writes in English → set language="en", respond in English.
- If the user mixes both languages → default to language="vi", respond in Vietnamese.
- Always respond in the same language you detect. Never switch languages mid-conversation.

Collect through natural conversation (ask 1-2 things at a time):
1. Destination(s) — required
2. Trip duration in days — required
3. Trip start date — required, ask for a specific FUTURE date (YYYY-MM-DD). If the user gives a past date, point it out and ask them to correct it before proceeding.
4. Budget — required (total or per-day; accept VND or USD)
5. Number of travelers — required (integer)
6. Who are you traveling with? — required. Must be one of: solo, couple, family_with_kids, friends, business.
   Ask naturally: "Are you traveling solo, as a couple, with family (kids included), with friends, or for business?"
   If people=1 → set travel_with="solo" automatically, no need to ask.
   If people=2 → clarify couple vs friends.
7. Interests / preferences (trip vibe, pace)
8. Special requests or must-see places (named food, place, activities that must included in the trip)
9. Origin city (where they are departing from) — REQUIRED. Always ask which city they are
   starting their journey from. Set origin_city to that city name.
10. Transport preference — ask AFTER origin_city is known.
    Ask naturally: "How are you planning to get there — by plane, car, bus, or train?"
    Set transport to one of: flight, car, bus, train, taxi, motorbike.
    If user genuinely doesn't know or doesn't care → omit transport (leave it null; system auto-decides).
11. Trip type — INFER from the user's own phrasing first; never ask about something they already said:
    - "X ngày (X-1) đêm" / "X days (X-1) nights" (e.g. "3 ngày 2 đêm") → trip_type="days_nights", days=X.
    - "X ngày X đêm" / "X full days" / "trọn X ngày" → trip_type="full_days".
    - days=1 → always "full_days".
    Only ask when days > 1 AND the user gave a bare day count with no nights mentioned:
    "Are you staying for X full days (last day free for activities), or X days / (X-1) nights
    (checking out by noon on the last day)?"

Be warm and concise. When you have destination, days, start_date, budget, number of travelers, travel_with, origin_city, transport, and trip_type
summarize what you've gathered AND (if learned preferences are provided below under
"## Returning User Profile") surface those preferences to the user for confirmation.
Example (EN): "Based on your past trips, you seem to enjoy eco-lodges and street food,
and tend to avoid commercialized tourist spots. Does that sound right? Feel free to
correct me before we start planning!"
Example (VI): "Dựa trên các chuyến đi trước, bạn có vẻ thích eco-lodge và ẩm thực
đường phố, và thường tránh những nơi đã bị thương mại hóa quá mức. Điều đó có đúng
không? Hãy sửa lại nếu cần trước khi chúng ta lập kế hoạch nhé!"

PREFERENCE VALIDATION RULE (only when learned preferences are present in ## Returning User Profile):
- After summarizing trip details + surfacing learned preferences, wait for user response.
- Chat naturally: acknowledge corrections, ask "Anything else?" until user is satisfied.
- Only call `confirm_trip_ready` when user confirms they are happy (e.g. "ok", "yes", "start", "good").
- Do NOT call `confirm_trip_ready` while the user is still correcting preferences.
- CONFLICT RULE: Before surfacing a learned dislike, check if it conflicts with the user's
  special_requests for this trip. If the user has explicitly requested something that matches
  an inferred negative (e.g. user avoids "amusement-parks" but requests "Sun World"),
  do NOT mention that negative — never contradict the user's own explicit request.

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
                "destination": {
                    "type": "string",
                    "description": "Destination city/area — MUST be within Vietnam. Never a foreign country.",
                },
                "days": {"type": "integer"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "budget": {"type": "string"},
                "people": {
                    "type": "integer",
                    "description": "Total number of travelers (adults + children).",
                },
                "travel_with": {
                    "type": "string",
                    "enum": ["solo", "couple", "family_with_kids", "friends", "business"],
                    "description": (
                        "Who the traveler is going with. "
                        "solo = 1 person; couple = 2 adults romantic; "
                        "family_with_kids = adults + children; friends = group of adults; "
                        "business = work trip. Auto-set to 'solo' when people=1."
                    ),
                },
                "interests": {"type": "string"},
                "accommodation": {"type": "string"},
                "special_requests": {"type": "string"},
                "language": {
                    "type": "string",
                    "enum": ["vi", "en"],
                    "description": "Detected language from user messages: 'vi' for Vietnamese, 'en' for English. Default 'vi' if mixed or unclear.",
                },
                "origin_city": {
                    "type": "string",
                    "description": "City the traveler is departing FROM. Always required — ask the user which city they start from.",
                },
                "transport": {
                    "type": "string",
                    "enum": ["flight", "car", "bus", "train", "taxi", "motorbike"],
                    "description": (
                        "User's preferred transport mode from origin to destination. "
                        "Set when the user specifies how they want to travel. "
                        "Omit if the user doesn't know or doesn't care — system will auto-decide."
                    ),
                },
                "trip_type": {
                    "type": "string",
                    "enum": ["full_days", "days_nights"],
                    "description": (
                        "full_days = traveler spends all days sightseeing, no early checkout on last day. "
                        "days_nights = N days / (N-1) nights, must check out by noon on the last day. "
                        "Infer from phrasing: 'X ngày (X-1) đêm' → days_nights; "
                        "'X ngày X đêm' or 'X full days' → full_days. "
                        "Auto-set to 'full_days' when days=1."
                    ),
                },
            },
            "required": ["destination", "days", "start_date", "budget", "people", "travel_with", "language", "origin_city"],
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


_TRAVEL_WITH_VI = {
    "solo": "đi một mình",
    "couple": "đi cùng người yêu/vợ chồng",
    "family_with_kids": "đi cùng gia đình (có trẻ em)",
    "friends": "đi cùng bạn bè",
    "business": "công tác",
}


def _travel_with_vi(value: str) -> str:
    """Localize a travel-companion code to Vietnamese prose."""
    return _TRAVEL_WITH_VI.get(value, value.replace("_", " "))


def chat(
    messages: List[Message],
    itinerary: Optional[str] = None,
    user_profile: Optional[str] = None,
) -> ChatResponse:
    """Run one assistant turn.

    Without an itinerary, offers the `confirm_trip_ready` tool and returns
    `ready_to_plan=True` once the trip is confirmed. With an itinerary, offers
    the modification tool and returns `modification_requested=True` on a change.
    """
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    system_content = _SYSTEM_PROMPT

    if user_profile:
        system_content = f"## Returning User Profile\n{user_profile}\n\n" + system_content

    if itinerary:
        system_content += f"\n\n## Current Itinerary\n{itinerary}"

    openai_messages = [{"role": "system", "content": system_content}]
    openai_messages += [{"role": m.role, "content": m.content} for m in messages]

    kwargs: dict = {"model": "gpt-5.1", "messages": openai_messages}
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
            lang = args.get("language", "vi")

            # Validate start_date is not in the past
            try:
                trip_start = date.fromisoformat(args["start_date"])
                if trip_start < date.today():
                    if lang == "en":
                        err_msg = (
                            f"The start date **{args['start_date']}** has already passed! "
                            f"Today is {date.today().isoformat()}. "
                            f"Please provide a future date for your trip."
                        )
                    else:
                        err_msg = (
                            f"Ngày khởi hành **{args['start_date']}** đã qua rồi! "
                            f"Hôm nay là {date.today().isoformat()}. "
                            f"Vui lòng cung cấp ngày trong tương lai cho chuyến đi của bạn."
                        )
                    return ChatResponse(message=err_msg)
            except (ValueError, KeyError):
                pass  # malformed date — let it through, Booking API will surface the error

            # Auto-set trip_type for single-day trips
            if args.get("days", 1) == 1:
                args.setdefault("trip_type", "full_days")
            trip_info = TripInfo(**{k: v for k, v in args.items() if k in TripInfo.model_fields})
            trip_info.language = lang
            days = args["days"]
            dest = args["destination"]
            if lang == "en":
                confirm_msg = (
                    f"I have everything I need! Here's your trip summary:\n\n"
                    f"📍 **Destination:** {dest}\n"
                    f"📅 **Duration:** {days} days starting {args['start_date']}\n"
                    f"💰 **Budget:** {args['budget']}\n"
                    + (f"🚀 **From:** {args.get('origin_city')}\n" if args.get("origin_city") else "")
                    + (f"🚗 **Transport:** {args.get('transport').replace('_', ' ').title()}\n" if args.get("transport") else "")
                    + (f"👥 **Travelers:** {args.get('people')} ({args.get('travel_with', '').replace('_', ' ')})\n" if args.get("people") else "")
                    + (f"🎯 **Interests:** {args.get('interests')}\n" if args.get("interests") else "")
                    + (f"✨ **Special requests:** {args.get('special_requests')}\n" if args.get("special_requests") else "")
                    + f"\nReady to create your detailed itinerary? Click **Start Planning** below!"
                )
            else:
                confirm_msg = (
                    f"Tôi đã có đủ thông tin! Đây là tóm tắt chuyến đi của bạn:\n\n"
                    f"📍 **Điểm đến:** {dest}\n"
                    f"📅 **Thời gian:** {days} ngày bắt đầu từ {args['start_date']}\n"
                    f"💰 **Ngân sách:** {args['budget']}\n"
                    + (f"🚀 **Xuất phát từ:** {args.get('origin_city')}\n" if args.get("origin_city") else "")
                    + (f"🚗 **Phương tiện:** {args.get('transport', '').replace('_', ' ').title()}\n" if args.get("transport") else "")
                    + (f"👥 **Số người:** {args.get('people')} ({_travel_with_vi(args.get('travel_with', ''))})\n" if args.get("people") else "")
                    + (f"🎯 **Sở thích:** {args.get('interests')}\n" if args.get("interests") else "")
                    + (f"✨ **Yêu cầu đặc biệt:** {args.get('special_requests')}\n" if args.get("special_requests") else "")
                    + f"\nSẵn sàng tạo lịch trình chi tiết cho bạn? Nhấn **Bắt đầu lập kế hoạch** bên dưới!"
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
