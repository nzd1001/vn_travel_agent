"""Pydantic models for the Orchestrator layer."""

from typing import Optional
from pydantic import BaseModel


class TaskPacket(BaseModel):
    """Structured input from chat agent to orchestrator."""
    destination: str
    days: int
    start_date: str  # YYYY-MM-DD
    budget: str
    people: Optional[int] = None
    interests: Optional[str] = None
    accommodation: Optional[str] = None
    special_requests: Optional[str] = None
    language: str = "vi"
    origin_city: Optional[str] = None  # set only when traveler needs a flight


class HitlCard(BaseModel):
    """Single option card shown to user during HITL checkpoint."""
    id: str
    type: str  # hotel | activity | attraction
    name: str
    description: str
    price: Optional[str] = None
    rating: Optional[float] = None
    area: Optional[str] = None
    tags: list[str] = []
    duration_hours: Optional[float] = None
    season_note: Optional[str] = None
    url: Optional[str] = None


class DiscoveryResult(BaseModel):
    """Round 1 output — options for HITL cards + restaurant/flight briefs for planner."""
    destination: str
    hotels: list[HitlCard] = []
    activities: list[HitlCard] = []
    attractions: list[HitlCard] = []
    restaurant_brief: str = ""
    flight_brief: str = ""


class PreferenceEntry(BaseModel):
    """User's verdict on a single HITL card."""
    id: str
    name: str
    preference: str  # must_have | interested | rejected
    notes: str = ""


class PreferencePacket(BaseModel):
    """Structured HITL output — all user verdicts."""
    hotels: list[PreferenceEntry] = []
    activities: list[PreferenceEntry] = []
    attractions: list[PreferenceEntry] = []
    general_notes: str = ""

    def to_prompt_str(self) -> str:
        """Format for injection into crew task descriptions."""
        lines = ["=== User Preferences from HITL Checkpoint ==="]

        must_h = [e for e in self.hotels if e.preference == "must_have"]
        want_h = [e for e in self.hotels if e.preference == "interested"]
        no_h   = [e for e in self.hotels if e.preference == "rejected"]
        if must_h:
            lines.append(f"CHOSEN HOTEL: {must_h[0].name}")
        if want_h:
            lines.append(f"Alternative hotels (if chosen unavailable): {', '.join(e.name for e in want_h)}")
        if no_h:
            lines.append(f"Hotels to AVOID: {', '.join(e.name for e in no_h)}")
        for e in self.hotels:
            if e.notes:
                lines.append(f"  Note on {e.name}: {e.notes}")

        must_a = [e for e in self.activities if e.preference == "must_have"]
        want_a = [e for e in self.activities if e.preference == "interested"]
        no_a   = [e for e in self.activities if e.preference == "rejected"]
        if must_a:
            lines.append(f"Activities MUST include: {', '.join(e.name for e in must_a)}")
        if want_a:
            lines.append(f"Activities also interested in: {', '.join(e.name for e in want_a)}")
        if no_a:
            lines.append(f"Activities to SKIP: {', '.join(e.name for e in no_a)}")
        for e in self.activities:
            if e.notes:
                lines.append(f"  Note on {e.name}: {e.notes}")

        must_atr = [e for e in self.attractions if e.preference == "must_have"]
        want_atr = [e for e in self.attractions if e.preference == "interested"]
        no_atr   = [e for e in self.attractions if e.preference == "rejected"]
        if must_atr:
            lines.append(f"Attractions MUST visit: {', '.join(e.name for e in must_atr)}")
        if want_atr:
            lines.append(f"Attractions also interested in: {', '.join(e.name for e in want_atr)}")
        if no_atr:
            lines.append(f"Attractions to SKIP: {', '.join(e.name for e in no_atr)}")
        for e in self.attractions:
            if e.notes:
                lines.append(f"  Note on {e.name}: {e.notes}")

        if self.general_notes:
            lines.append(f"General notes: {self.general_notes}")

        return "\n".join(lines)


class OrchestrateStartRequest(BaseModel):
    trip_id: str
    task_packet: TaskPacket
    session_id: Optional[str] = None


class OrchestratePreferencesRequest(BaseModel):
    preference_packet: PreferencePacket
