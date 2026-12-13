"""Pydantic models for the Orchestrator layer."""

from typing import Literal, Optional
from pydantic import BaseModel


class TaskPacket(BaseModel):
    """Structured input from chat agent to orchestrator."""
    destination: str
    days: int
    start_date: str  # YYYY-MM-DD
    budget: str
    people: Optional[int] = None
    travel_with: Optional[str] = None  # solo | couple | family_with_kids | friends | business
    interests: Optional[str] = None
    accommodation: Optional[str] = None
    special_requests: Optional[str] = None
    language: str = "vi"
    origin_city: Optional[str] = None  # set only when traveler needs a flight
    transport: Optional[str] = None    # preferred transport mode: flight | car | bus | train | taxi | motorbike
    trip_type: Optional[str] = None   # "full_days" | "days_nights"


class HitlCard(BaseModel):
    """Single option card shown to user during HITL checkpoint."""
    id: str
    type: str  # hotel | activity | attraction
    name: str
    description: str
    price: Optional[str] = None
    rating: Optional[float] = None
    area: Optional[str] = None
    address: Optional[str] = None  # full street address — used for hotel geocoding
    tags: list[str] = []
    duration_hours: Optional[float] = None
    season_note: Optional[str] = None
    url: Optional[str] = None
    photo_url: Optional[str] = None        # Google Maps thumbnail from SerpAPI
    google_maps_url: Optional[str] = None  # Google Maps place link
    time_restriction: Optional[str] = None  # Day | Night | Anytime
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_must_have: bool = False  # True when researcher flagged as user-explicitly-requested


class RestaurantCard(BaseModel):
    """Single restaurant option from discovery research."""
    id: str
    type: str = "restaurant"
    meal_slot: str = ""          # Breakfast | Lunch | Dinner
    name: str
    cuisine: str = ""
    must_try_dish: str = ""
    price_range: str = ""
    area: str = ""
    url: str = ""
    photo_url: Optional[str] = None      # lh3.googleusercontent.com thumbnail from SerpAPI
    google_maps_url: Optional[str] = None  # google.com/maps/place/?q=place_id:...


class FlightCard(BaseModel):
    """Single flight leg from discovery research."""
    id: str
    direction: str               # outbound | return | connection
    airline: str
    flight_number: str
    origin_city: str
    origin_time: str             # HH:MM
    destination_city: str
    destination_time: str        # HH:MM
    duration: str
    stops: int = 0
    price: str = ""
    logo_url: str = ""
    booking_url: str = ""


class DiscoveryResult(BaseModel):
    """Round 1 output — options for HITL cards + structured restaurant/transport data."""
    destination: str
    hotels: list[HitlCard] = []
    activities: list[HitlCard] = []
    attractions: list[HitlCard] = []
    restaurants: list[RestaurantCard] = []
    flights: list[FlightCard] = []
    flight_recommendation: str = ""
    transport_mode: str = ""    # flight | car | bus | train | taxi | motorbike
    transport_summary: str = "" # human-readable ground transport summary (non-flight modes)


class PreferenceEntry(BaseModel):
    """User's verdict on a single HITL card."""
    id: str
    name: str
    preference: str  # must_have | interested | rejected


class PreferencePacket(BaseModel):
    """Structured HITL output — all user verdicts."""
    hotels: list[PreferenceEntry] = []
    activities: list[PreferenceEntry] = []
    attractions: list[PreferenceEntry] = []
    general_notes: str = ""
    action: Literal["proceed", "modify"] = "proceed"
    modification_request: str = ""  # change request text when action == "modify"

