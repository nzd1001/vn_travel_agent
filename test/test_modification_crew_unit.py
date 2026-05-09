from crewai import Crew


def _make_crew(what: str) -> Crew:
    from ai_travel_agent.crew import AiTravelAgent
    mod = {"what": what, "details": "test change", "day": "1",
           "trip_context": "Hanoi, 3 days, $300", "current_section": "## Day 1\n..."}
    return AiTravelAgent().modification_crew(mod)


def test_hotel_modification_uses_hotel_researcher_and_planner():
    crew = _make_crew("hotel")
    agent_roles = [t.agent.role for t in crew.tasks]
    assert any("hotel" in r.lower() for r in agent_roles)
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)


def test_restaurant_modification_uses_restaurant_researcher_and_planner():
    crew = _make_crew("restaurant")
    agent_roles = [t.agent.role for t in crew.tasks]
    assert any("restaurant" in r.lower() for r in agent_roles)
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)


def test_activity_modification_uses_attractions_researcher_and_planner():
    crew = _make_crew("activity")
    agent_roles = [t.agent.role for t in crew.tasks]
    assert any("attraction" in r.lower() or "activity" in r.lower() for r in agent_roles)
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)


def test_schedule_modification_uses_only_planner():
    crew = _make_crew("schedule")
    agent_roles = [t.agent.role for t in crew.tasks]
    assert len(crew.tasks) == 1
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)


def test_general_modification_uses_only_planner():
    crew = _make_crew("general")
    assert len(crew.tasks) == 1
    agent_roles = [t.agent.role for t in crew.tasks]
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)


def test_unknown_what_falls_through_to_planner_only():
    crew = _make_crew("transport")
    assert len(crew.tasks) == 1
    agent_roles = [t.agent.role for t in crew.tasks]
    assert any("planner" in r.lower() or "itinerary" in r.lower() for r in agent_roles)
