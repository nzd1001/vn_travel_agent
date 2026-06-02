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
    "ilp_skeleton": {},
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
async def test_ilp_optimizer_node_returns_skeleton():
    from ai_travel_agent.graph.nodes.planners import ilp_optimizer_node

    state_with_coords = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara Hoi An",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "preference_packet": {
            "hotels": [{"id": "h1", "name": "Anantara Hoi An", "preference": "must_have", "notes": ""}],
            "activities": [
                {"id": "a1", "name": "Cooking Class", "preference": "must_have", "notes": ""},
                {"id": "a2", "name": "Cyclo Tour", "preference": "must_have", "notes": ""},
            ],
            "attractions": [
                {"id": "t1", "name": "Hoi An Old Town", "preference": "must_have", "notes": ""},
                {"id": "t2", "name": "My Son Sanctuary", "preference": "must_have", "notes": ""},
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
            ],
        },
    }

    result = await ilp_optimizer_node(state_with_coords)

    assert "ilp_skeleton" in result
    assert "evening_pool" in result
    assert "Day_1" in result["ilp_skeleton"]
    assert "Day_2" in result["ilp_skeleton"]


# Append to test/graph/test_planners.py

@pytest.mark.asyncio
async def test_restaurant_node_returns_restaurant_result():
    from unittest.mock import AsyncMock, MagicMock, patch
    from langchain_core.messages import AIMessage
    from ai_travel_agent.graph.nodes.planners import restaurant_node

    mock_response = AIMessage(content='{"day_1": {"Lunch": {"name": "Cơm Gà Bà Buội"}}}')
    mock_response.tool_calls = []
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=mock_response)
    mock_llm.bind_tools = MagicMock(return_value=mock_llm)

    state = {
        **BASE_PLANNING_STATE,
        "hotel_name": "Anantara",
        "hotel_lat": 15.8801,
        "hotel_lng": 108.3380,
        "ilp_skeleton": {"Day_1": {"Morning": {"attraction_name": "Old Town", "coordinates": [15.8793, 108.3358]}}},
        "evening_pool": [],
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI", return_value=mock_llm):
        result = await restaurant_node(state)

    assert "restaurant_result" in result
    assert "Cơm Gà" in result["restaurant_result"]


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
        "ilp_skeleton": {},
        "evening_pool": [],
        "restaurant_result": "{}",
    }

    with patch("ai_travel_agent.graph.nodes.planners.ChatOpenAI") as mock_cls:
        mock_cls.return_value.with_structured_output = MagicMock(return_value=mock_llm)
        result = await planner_node(state)

    assert "itinerary_json" in result
    assert result["itinerary_json"]["destination"] == "Hội An"
