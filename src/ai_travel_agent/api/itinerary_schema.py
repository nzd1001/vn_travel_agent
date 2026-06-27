from typing import Optional
from pydantic import BaseModel


class Activity(BaseModel):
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
    label: str
    section_time: str = ""
    activities: list[Activity]


class Day(BaseModel):
    number: int
    date: str
    theme: str = ""
    weather: str = ""
    sections: list[Section]
    total_cost: str = ""


class Accommodation(BaseModel):
    name: str
    price: str = ""
    address: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None
    description: str = ""
    total: str = ""
    url: str = ""


class CostSummary(BaseModel):
    accommodation_total: str = ""
    daily_totals: list[str] = []
    grand_total: str = ""
    budget: str = ""
    notes: str = ""


class ItineraryJSON(BaseModel):
    destination: str
    start_date: str = ""
    days: list[Day]
    accommodation: Optional[Accommodation] = None
    cost_summary: Optional[CostSummary] = None
