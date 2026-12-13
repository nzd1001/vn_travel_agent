"""Pydantic schema for the structured itinerary the planner emits."""
from typing import Optional
from pydantic import BaseModel


class Activity(BaseModel):
    """A single scheduled activity within a day section."""

    time: str = ""
    name: str
    description: str = ""
    address: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None
    cost: str = ""
    url: str = ""
    photo_url: Optional[str] = None
    google_maps_url: Optional[str] = None
    transit_note: Optional[str] = None


class Section(BaseModel):
    """A part of a day (e.g. Morning, Lunch) holding ordered activities."""

    label: str
    section_time: str = ""
    activities: list[Activity]


class Day(BaseModel):
    """One trip day with themed sections."""

    number: int
    date: str
    theme: str = ""
    weather: str = ""
    sections: list[Section]
    total_cost: str = ""


class Accommodation(BaseModel):
    """The chosen hotel for the trip."""

    name: str
    price: str = ""
    address: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None
    description: str = ""
    total: str = ""
    url: str = ""


class CostSummary(BaseModel):
    """Trip cost breakdown and budget comparison."""

    accommodation_total: str = ""
    daily_totals: list[str] = []
    grand_total: str = ""
    budget: str = ""
    notes: str = ""


class ItineraryJSON(BaseModel):
    """Full itinerary: days, accommodation, and cost summary."""

    destination: str
    start_date: str = ""
    days: list[Day]
    accommodation: Optional[Accommodation] = None
    cost_summary: Optional[CostSummary] = None
