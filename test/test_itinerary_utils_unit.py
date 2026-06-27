import pytest
from ai_travel_agent.api.models import ModificationRequest, ModifyPlanRequest, ChatResponse
from ai_travel_agent.api.itinerary_utils import extract_day_section


def test_modification_request_required_fields():
    mod = ModificationRequest(what="hotel", details="find cheaper option for day 2")
    assert mod.what == "hotel"
    assert mod.details == "find cheaper option for day 2"
    assert mod.day is None


def test_modification_request_with_day():
    mod = ModificationRequest(what="restaurant", details="replace dinner", day=3)
    assert mod.day == 3


def test_modify_plan_request():
    mod = ModificationRequest(what="activity", details="add a beach visit")
    req = ModifyPlanRequest(current_itinerary="# Day 1\n...", modification=mod)
    assert req.trip_context is None


def test_chat_response_modification_fields():
    resp = ChatResponse(
        message="I'll update that for you!",
        modification_requested=True,
        modification_request=ModificationRequest(what="hotel", details="cheaper hotel"),
    )
    assert resp.modification_requested is True
    assert resp.modification_request.what == "hotel"
    assert resp.ready_to_plan is False


SAMPLE_ITINERARY = """# 3-Day Hanoi Itinerary

## Day 1
- 09:00 Check in to **Hoan Kiem Hotel** (~$60/night)
- 10:00 Visit **Hoan Kiem Lake**

## Day 2
- 09:00 **Old Quarter** walk
- 12:00 Lunch at **Bun Cha Huong Lien**

## Day 3
- 09:00 **Temple of Literature**
"""


def test_extract_day_1_section():
    section, start, end = extract_day_section(SAMPLE_ITINERARY, 1)
    assert "Hoan Kiem Hotel" in section
    assert "Old Quarter" not in section


def test_extract_middle_day_section():
    section, start, end = extract_day_section(SAMPLE_ITINERARY, 2)
    assert "Old Quarter" in section
    assert "Temple of Literature" not in section
    assert "Hoan Kiem Hotel" not in section


def test_extract_last_day_section():
    section, start, end = extract_day_section(SAMPLE_ITINERARY, 3)
    assert "Temple of Literature" in section
    assert "Old Quarter" not in section


def test_extract_nonexistent_day_returns_full_itinerary():
    section, start, end = extract_day_section(SAMPLE_ITINERARY, 99)
    assert section == SAMPLE_ITINERARY
    assert start == 0
    assert end == len(SAMPLE_ITINERARY)


def test_splice_preserves_surrounding_days():
    """After extraction and splice, other days must be unchanged."""
    section, start, end = extract_day_section(SAMPLE_ITINERARY, 1)
    updated_section = "## Day 1\n- 09:00 Check in to **Budget Inn** (~$35/night)\n"
    result = SAMPLE_ITINERARY[:start] + updated_section + SAMPLE_ITINERARY[end:]
    assert "Budget Inn" in result
    assert "Old Quarter" in result
    assert "Temple of Literature" in result
    assert "Hoan Kiem Hotel" not in result
