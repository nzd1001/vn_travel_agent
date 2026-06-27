"""Tests for the graceful must_have demotion fallback in route_optimizer_node.

When the user marks too many attractions as HITL must_have, the OP-TW solver's
mandatory (no-disjunction) constraints can make the problem infeasible for the
trip length. `_solve_with_fallback` retries once with all candidates demoted to
soft/optional so the solver can drop whichever physically don't fit, instead of
crashing the whole graph.
"""
from ai_travel_agent.graph.nodes.planners import _solve_with_fallback


def _names(result):
    out = []
    for stops in result["backbone"].values():
        out += [s["name"] for s in stops if s.get("type") not in ("depot", "hotel_return")]
    return out


def _agent_state(attractions, days=1, horizon_hours=8):
    return {
        "hotel_info": {"name": "H", "lat": 16.06, "lng": 108.22},
        "raw_attractions": attractions,
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "final_day_departure": {"hour": 9 + horizon_hours, "minute": 0, "friction_buffer_mins": 0},
        "total_days": days,
    }


def test_infeasible_all_mandatory_demotes_and_succeeds():
    """5 mandatory attractions, ~40-80km apart, crammed into a 1-day / 8-hour
    horizon (final cutoff 17:00). At 30 km/h haversine speed plus visit
    durations, this cannot all be visited and returned from — the all-mandatory
    solve must FAIL. The fallback should demote everyone to soft and retry,
    producing a SUCCESS with at least one attraction dropped.
    """
    # Base hotel at (16.06, 108.22). Each subsequent point is offset to put
    # ~40-80km of travel between consecutive stops (lat 0.36-0.72 deg ~= 40-80km).
    attractions = [
        {"id": "a1", "name": "Spot1", "lat": 16.06, "lng": 108.60, "duration_mins": 120,
         "utility": 50.0, "mandatory": True},
        {"id": "a2", "name": "Spot2", "lat": 16.06, "lng": 109.00, "duration_mins": 120,
         "utility": 50.0, "mandatory": True},
        {"id": "a3", "name": "Spot3", "lat": 16.06, "lng": 109.40, "duration_mins": 120,
         "utility": 50.0, "mandatory": True},
        {"id": "a4", "name": "Spot4", "lat": 16.06, "lng": 109.80, "duration_mins": 120,
         "utility": 50.0, "mandatory": True},
        {"id": "a5", "name": "Spot5", "lat": 16.06, "lng": 110.20, "duration_mins": 120,
         "utility": 50.0, "mandatory": True},
    ]
    agent_state = _agent_state(attractions, days=1, horizon_hours=8)

    # Sanity check: prove the all-mandatory solve genuinely fails (this is the
    # premise of the test, not an assumption).
    from ai_travel_agent.optimization.optw import solve_travel_itinerary
    direct = solve_travel_itinerary(agent_state)
    assert direct["status"] == "FAILED", (
        "Expected the all-mandatory solve to be infeasible for this geometry/horizon; "
        "got SUCCESS instead, so the test does not actually exercise the fallback path."
    )

    result = _solve_with_fallback(agent_state)

    assert result["status"] == "SUCCESS"
    assert result["backbone"]
    selected = _names(result)
    assert len(selected) > 0
    assert len(selected) < len(attractions), (
        "Expected the fallback to drop at least one attraction that doesn't fit."
    )


def test_feasible_solve_does_not_demote():
    """When the first (all-mandatory) solve already succeeds, the fallback must
    return it as-is — no demotion, no retry — and mandatory attractions remain
    selected."""
    attractions = [
        {"id": "m1", "name": "MustA", "lat": 16.061, "lng": 108.221, "duration_mins": 60,
         "utility": 50.0, "mandatory": True},
        {"id": "m2", "name": "MustB", "lat": 16.062, "lng": 108.222, "duration_mins": 60,
         "utility": 50.0, "mandatory": True},
    ]
    agent_state = _agent_state(attractions, days=1, horizon_hours=12)

    result = _solve_with_fallback(agent_state)

    assert result["status"] == "SUCCESS"
    selected = _names(result)
    assert "MustA" in selected
    assert "MustB" in selected
    assert "MustA" not in result["diagnostics"]["dropped"]
    assert "MustB" not in result["diagnostics"]["dropped"]
