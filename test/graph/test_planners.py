import pytest
from unittest.mock import MagicMock, patch


BASE_PLANNING_STATE = {
    "task_packet": {
        "destination": "Hội An",
        "days": 2,
        "budget": "medium",
        "start_date": "2026-08-01",
        "language": "vi",
        "origin_city": None,
    },
    "user_id": None,
    "trip_id": "test-plan-1",
    "hotel_result": "",
    "activity_result": "",
    "attraction_result": "",
    "flight_result": "",
    "discovery_result": {
        "destination": "Hội An",
        "hotels": [{"id": "h1", "name": "Anantara Hoi An", "type": "hotel",
                    "description": "", "price": "150", "rating": 9.0,
                    "area": "Old Town", "tags": [], "url": None,
                    "photo_url": None, "google_maps_url": None,
                    "time_restriction": None, "lat": 15.8801, "lng": 108.3380}],
        "activities": [],
        "attractions": [],
        "restaurants": [],
        "flights": [],
        "flight_recommendation": "",
    },
    "preference_packet": {
        "hotels": [{"id": "h1", "name": "Anantara Hoi An", "preference": "must_have", "notes": ""}],
        "activities": [],
        "attractions": [],
        "general_notes": "",
    },
    "hotel_name": "",
    "hotel_lat": 0.0,
    "hotel_lng": 0.0,
    "route_backbone": {},
    "evening_pool": [],
    "restaurant_result": "",
    "itinerary_json": {},
    "itinerary_md": "",
}


@pytest.mark.asyncio
async def test_geocode_hotel_node_returns_coords():
    from ai_travel_agent.graph.nodes.planners import geocode_hotel_node

    with patch("ai_travel_agent.graph.nodes.planners._geocode_hotel", return_value=(15.8801, 108.3380)):
        result = await geocode_hotel_node(BASE_PLANNING_STATE)

    assert result["hotel_name"] == "Anantara Hoi An"
    assert abs(result["hotel_lat"] - 15.8801) < 0.001
    assert abs(result["hotel_lng"] - 108.3380) < 0.001


@pytest.mark.asyncio
async def test_route_optimizer_node_returns_backbone():
    """New OP-TW contract: route_optimizer_node consumes the FULL discovery pool
    (not just accepted cards) — must_have cards become mandatory, cards with no
    HITL reaction are still candidates (may be selected or dropped by utility),
    and rejected cards are excluded. Diagnostics from the solver are returned."""
    from ai_travel_agent.graph.nodes.planners import route_optimizer_node

    state_with_coords = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara Hoi An",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "activity_context": {"interests": ["food", "culture"]},
        "preference_packet": {
            "hotels": [{"id": "h1", "name": "Anantara Hoi An", "preference": "must_have", "notes": ""}],
            "activities": [
                {"id": "a1", "name": "Cooking Class", "preference": "must_have", "notes": ""},
                {"id": "a2", "name": "Cyclo Tour", "preference": "must_have", "notes": ""},
            ],
            "attractions": [
                {"id": "t1", "name": "Hoi An Old Town", "preference": "must_have", "notes": ""},
                {"id": "t2", "name": "My Son Sanctuary", "preference": "must_have", "notes": ""},
                {"id": "t3", "name": "Tourist Trap", "preference": "rejected", "notes": ""},
            ],
            "general_notes": "",
        },
        "discovery_result": {
            **BASE_PLANNING_STATE["discovery_result"],
            "activities": [
                {"id": "a1", "name": "Cooking Class", "type": "activity", "description": "",
                 "price": "30", "rating": 4.8, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8775, "lng": 108.3350},
                {"id": "a2", "name": "Cyclo Tour", "type": "activity", "description": "",
                 "price": "10", "rating": 4.5, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8800, "lng": 108.3370},
                # No HITL reaction at all — must still be a candidate (full-pool contract).
                {"id": "a3", "name": "Lantern Workshop", "type": "activity", "description": "",
                 "price": "5", "rating": 4.2, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8790, "lng": 108.3360},
            ],
            "attractions": [
                {"id": "t1", "name": "Hoi An Old Town", "type": "attraction", "description": "",
                 "price": "0", "rating": 4.9, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8793, "lng": 108.3358},
                {"id": "t2", "name": "My Son Sanctuary", "type": "attraction", "description": "",
                 "price": "15", "rating": 4.7, "area": "Duy Xuyen", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.7762, "lng": 108.1228},
                # Rejected — must be excluded entirely from the candidate pool.
                {"id": "t3", "name": "Tourist Trap", "type": "attraction", "description": "",
                 "price": "20", "rating": 2.0, "area": "Old Town", "tags": [],
                 "url": None, "photo_url": None, "google_maps_url": None,
                 "time_restriction": "Day", "lat": 15.8000, "lng": 108.3000},
            ],
        },
    }

    result = await route_optimizer_node(state_with_coords)

    assert "route_backbone" in result
    assert "evening_pool" in result
    assert "optw_diagnostics" in result
    assert "Day_1" in result["route_backbone"]
    assert "Day_2" in result["route_backbone"]

    all_names = {
        s["name"]
        for stops in result["route_backbone"].values()
        for s in stops
    } | set(result["optw_diagnostics"]["dropped"])
    # Rejected card never enters the candidate pool — can't appear as selected OR dropped.
    assert "Tourist Trap" not in all_names
    # Mandatory (must_have) cards are never dropped.
    for must_have_name in ("Cooking Class", "Cyclo Tour", "Hoi An Old Town", "My Son Sanctuary"):
        assert must_have_name not in result["optw_diagnostics"]["dropped"]
    diag = result["optw_diagnostics"]
    assert "total_utility" in diag and "selected" in diag


# Append to test/graph/test_planners.py

@pytest.mark.asyncio
async def test_restaurant_node_returns_enriched_backbone():
    from unittest.mock import AsyncMock, MagicMock, patch
    from langchain_core.messages import AIMessage
    from ai_travel_agent.graph.nodes.planners import restaurant_node

    mock_response = AIMessage(content="No restaurants found in mock.")
    mock_response.tool_calls = []
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_response)
    mock_llm.bind_tools = MagicMock(return_value=mock_llm)
    mock_llm.with_structured_output = MagicMock(return_value=mock_llm)

    backbone = {
        "Day_1": [
            {"name": "Anantara", "arrival_clock": "09:00", "duration_mins": 0,
             "lat": 15.8801, "lng": 108.3380, "type": "depot"},
            {"name": "Hoi An Old Town", "arrival_clock": "09:20", "duration_mins": 120,
             "lat": 15.8793, "lng": 108.3358},
            {"name": "Anantara", "arrival_clock": "11:50", "duration_mins": 0,
             "lat": 15.8801, "lng": 108.3380, "type": "hotel_return"},
        ]
    }

    state = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "route_backbone": backbone,
        "evening_pool": [],
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI", return_value=mock_llm):
        result = await restaurant_node(state)

    assert "route_backbone" in result
    assert "Day_1" in result["route_backbone"]


@pytest.mark.asyncio
async def test_planner_node_returns_itinerary_json():
    from unittest.mock import AsyncMock, MagicMock, patch
    from ai_travel_agent.graph.nodes.planners import planner_node
    from ai_travel_agent.api.itinerary_schema import ItineraryJSON, Day, Accommodation, CostSummary

    mock_itinerary = ItineraryJSON(
        destination="Hội An",
        start_date="2026-08-01",
        days=[Day(number=1, date="2026-08-01", theme="Old Town", weather="sunny",
                  sections=[], total_cost="500000 VND")],
        accommodation=Accommodation(name="Anantara", price="150", address="Old Town",
                                     description="Luxury", total="300"),
        cost_summary=CostSummary(accommodation_total="300", daily_totals=[],
                                  grand_total="300", budget="medium", notes=""),
    )

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_itinerary)

    state = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "route_backbone": {},
        "evening_pool": [],
        "restaurant_result": "{}",
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await planner_node(state)

    assert "itinerary_json" in result
    assert result["itinerary_json"]["destination"] == "Hội An"
