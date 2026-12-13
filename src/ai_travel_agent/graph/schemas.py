# src/ai_travel_agent/graph/schemas.py
"""Pydantic output schemas for researcher nodes.

Each researcher runs a ReAct tool loop, then passes raw output through
with_structured_output() using these models to enforce a clean schema.
"""

from typing import Optional
from pydantic import BaseModel, Field


# ── Hotel researcher ──────────────────────────────────────────────────────────

class HotelOutput(BaseModel):
    """One hotel option collected by the hotel researcher."""

    id: str = Field(description="Short unique ID, e.g. 'h1', 'h2'")
    name: str
    price: Optional[str] = Field(None, description="Nightly price with currency, e.g. '180 USD'")
    rating: Optional[float] = Field(None, ge=0, le=10)
    area: str = ""
    address: str = Field("", description="Full street address — copy verbatim from Hotel Details tool 'Address:' line")
    description: str = ""
    url: Optional[str] = Field(None, description="Direct Booking.com URL")

class HotelResearchResult(BaseModel):
    """Structured output of the hotel researcher node."""

    hotels: list[HotelOutput] = Field(description="Top 3-5 hotels found")


# ── Things-to-do researcher ───────────────────────────────────────────────────

class PlaceOutput(BaseModel):
    """One thing-to-do (place or experience) collected by the activity researcher."""

    id: str = Field(description="Short unique ID: 'a1', 'a2', ...")
    name: str
    description: str = ""
    lat: Optional[float] = Field(None, description="GPS latitude — copy exact from tool output")
    lng: Optional[float] = Field(None, description="GPS longitude — copy exact from tool output")
    photo_url: Optional[str] = Field(None, description="lh3.googleusercontent.com thumbnail URL from tool")
    google_maps_url: Optional[str] = Field(None, description="Google Maps URL from tool output")
    time_restriction: str = Field("Day", description="Day | Night | Anytime")
    rating: Optional[float] = Field(None, ge=0, le=5)
    price: Optional[str] = None
    area: str = ""
    duration_hours: Optional[float] = None
    season_note: Optional[str] = None
    is_must_have: bool = Field(False, description="True when this place was explicitly named by the user in their request")

class ActivityResearchResult(BaseModel):
    """Structured output of the things-to-do researcher node."""

    activities: list[PlaceOutput] = Field(
        description="10-16 things to do — mix of places to see and experiences to do"
    )


# ── Transport researcher ──────────────────────────────────────────────────────

class FlightOutput(BaseModel):
    """One flight offer collected by the transport researcher."""

    id: str = Field(description="Short unique ID, e.g. 'f1', 'f2'")
    direction: str = Field("outbound", description="outbound | return | connection")
    airline: str
    flight_number: str
    origin_city: str
    origin_time: str = Field(description="Departure time HH:MM")
    destination_city: str
    destination_time: str = Field(description="Arrival time HH:MM")
    duration: str
    stops: int = 0
    price: str = ""
    logo_url: str = ""
    booking_url: str = ""

class TransportResearchResult(BaseModel):
    """Structured output of the transport researcher node (flight or ground)."""

    transport_mode: str = Field("flight", description="flight | car | bus | train | taxi | motorbike")
    origin_city: str = ""
    destination_city: str = ""
    distance_km: Optional[float] = Field(None, description="Road distance in km from Directions API")
    duration_str: str = Field("", description="Human-readable travel time, e.g. '45 min' or '3 hr 20 min'")
    duration_s: Optional[int] = Field(None, description="Travel time in seconds from Directions API")
    via: str = Field("", description="Route description, e.g. 'via QL1A'")
    flights: list[FlightOutput] = Field(default_factory=list, description="Populated only for flight mode")
    recommendation: str = Field("", description="Brief recommendation or ground transport advice")


# ── Restaurant researcher ─────────────────────────────────────────────────────

class MealOutput(BaseModel):
    """One restaurant/meal option for a day slot."""

    name: str
    cuisine: str = ""
    must_try_dish: str = ""
    price_range: str = ""
    area: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None
    google_maps_url: Optional[str] = Field(None, description="Google Maps URL from tool output")
    photo_url: Optional[str] = None

class DayMeals(BaseModel):
    """Lunch + dinner picks for one trip day."""

    Lunch: Optional[MealOutput] = None
    Dinner: Optional[MealOutput] = None

class RestaurantResearchResult(BaseModel):
    """Structured output of the restaurant researcher (per-day meals)."""

    days: dict[str, DayMeals] = Field(
        description="Keys: 'day_1', 'day_2', ... one per trip day. Each has Lunch and Dinner."
    )
