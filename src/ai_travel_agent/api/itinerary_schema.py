from typing import Optional
from pydantic import BaseModel


class Activity(BaseModel):
    time: str = ""
    name: str
    description: str = ""
    address: str = ""
    cost: str = ""
    travel: str = ""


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
    description: str = ""
    total: str = ""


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
