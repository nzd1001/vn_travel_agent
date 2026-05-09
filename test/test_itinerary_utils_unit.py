import pytest
from ai_travel_agent.api.models import ModificationRequest, ModifyPlanRequest, ChatResponse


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
