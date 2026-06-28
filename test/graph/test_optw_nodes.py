import pytest

from ai_travel_agent.graph.nodes.planners import _build_optw_candidates


def _state():
    return {
        "task_packet": {"destination": "Đà Nẵng", "days": 1},
        "activity_context": {"interests": ["history", "museum"]},
        "preference_packet": {
            "hotels": [], "attractions": [],
            "activities": [
                {"id": "1", "name": "Museum", "preference": "must_have", "notes": ""},
                {"id": "3", "name": "TrapZone", "preference": "rejected", "notes": ""},
            ],
        },
        "discovery_result": {
            "activities": [
                {"id": "1", "name": "Museum", "lat": 16.07, "lng": 108.22, "rating": 4.5,
                 "tags": ["museum"], "duration_hours": 1.5, "time_restriction": "Day"},
                {"id": "2", "name": "Park", "lat": 16.08, "lng": 108.23, "rating": 4.0,
                 "tags": ["nature"], "duration_hours": 1.0, "time_restriction": "Day"},
                {"id": "3", "name": "TrapZone", "lat": 16.09, "lng": 108.24, "rating": 2.0,
                 "tags": [], "duration_hours": 2.0, "time_restriction": "Day"},
            ],
            "attractions": [],
        },
    }


def test_rejected_excluded_must_have_mandatory():
    cands = _build_optw_candidates(_state())
    names = {c["name"]: c for c in cands}
    assert "TrapZone" not in names
    assert names["Museum"]["mandatory"] is True
    assert names["Park"]["mandatory"] is False
    assert names["Museum"]["utility"] > names["Park"]["utility"]

def test_full_pool_included_not_just_accepted():
    cands = _build_optw_candidates(_state())
    assert any(c["name"] == "Park" for c in cands)  # no HITL reaction, still a candidate


# ── ablation: llm_route_optimizer_node (mocked LLM) ───────────────────────────

def _ablation_state():
    st = _state()
    st["hotel_name"] = "Test Hotel"
    st["hotel_lat"] = 16.06
    st["hotel_lng"] = 108.22
    st["meal_candidates"] = {
        "lunch": [{"id": "lunch:L1", "name": "L1", "lat": 16.07, "lng": 108.23, "utility": 20.0}],
        "dinner": [{"id": "dinner:D1", "name": "D1", "lat": 16.062, "lng": 108.221, "utility": 25.0}],
    }
    return st


def test_llm_route_optimizer_builds_backbone_and_diagnostics(monkeypatch):
    from ai_travel_agent.graph.nodes import planners as p

    # The LLM returns a backbone that omits lat/lng for the attractions (to verify
    # the node restores coords from the candidate pool).
    fixed = p._LLMBackbone(days=[p._BackboneDay(day=1, stops=[
        p._BackboneStop(name="Test Hotel", arrival_clock="09:00", duration_mins=0, type="depot"),
        p._BackboneStop(name="Museum", arrival_clock="09:30", duration_mins=90),
        p._BackboneStop(name="L1", arrival_clock="12:00", duration_mins=60, type="lunch"),
        p._BackboneStop(name="Park", arrival_clock="14:00", duration_mins=60),
        p._BackboneStop(name="D1", arrival_clock="18:30", duration_mins=75, type="dinner"),
        p._BackboneStop(name="Test Hotel", arrival_clock="19:30", duration_mins=0, type="hotel_return"),
    ])])

    class _FakeStructured:
        async def ainvoke(self, _msgs):
            return fixed

    class _FakeLLM:
        def with_structured_output(self, _schema):
            return _FakeStructured()

    monkeypatch.setattr(p, "ChatOpenAI", lambda *a, **k: _FakeLLM())

    import asyncio
    out = asyncio.run(p.llm_route_optimizer_node(_ablation_state()))

    assert "Day_1" in out["route_backbone"]
    diag = out["optw_diagnostics"]
    # both attractions selected; meals counted; utility summed from candidate pool
    assert set(diag["selected"]) == {"Museum", "Park"}
    assert diag["meals_selected"] == 2
    assert diag["total_utility"] > 0
    # coords restored for the attraction stop the LLM left blank
    museum = next(s for s in out["route_backbone"]["Day_1"] if s["name"] == "Museum")
    assert museum["lat"] == pytest.approx(16.07) and museum["lng"] == pytest.approx(108.22)


def test_build_travel_graph_llm_optimizer_compiles():
    from ai_travel_agent.graph.graphs import build_travel_graph
    g = build_travel_graph(optimizer="llm")
    assert "route_optimizer" in set(g.nodes)
    # default still builds
    assert "route_optimizer" in set(build_travel_graph().nodes)
