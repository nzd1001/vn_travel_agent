from typing import List, Optional
from pydantic import BaseModel, field_validator


class Message(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    messages: List[Message]
    itinerary: Optional[str] = None
    session_id: Optional[str] = None
    trip_id: Optional[str] = None  # set post-plan; enables agent trace loading


class TripInfo(BaseModel):
    destination: str
    days: int
    start_date: str  # YYYY-MM-DD
    budget: str
    people: Optional[int] = None
    travel_with: Optional[str] = None  # solo | couple | family_with_kids | friends | business
    interests: Optional[str] = None
    accommodation: Optional[str] = None
    special_requests: Optional[str] = None
    language: str = "vi"  # "vi" = Vietnamese, "en" = English; detected from chat language
    origin_city: Optional[str] = None  # departure city; set only when flight is needed
    transport: Optional[str] = None   # preferred transport mode: flight | car | bus | train | taxi | motorbike


class ModificationRequest(BaseModel):
    what: str  # "hotel" | "restaurant" | "activity" | "schedule" | "general"
    details: str
    day: Optional[int] = None  # must be >= 1 if set

    @field_validator("day")
    @classmethod
    def day_must_be_positive(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 1:
            raise ValueError("day must be >= 1")
        return v


class ChatResponse(BaseModel):
    message: str
    ready_to_plan: bool = False
    trip_info: Optional[TripInfo] = None
    modification_requested: bool = False
    modification_request: Optional[ModificationRequest] = None
    session_id: Optional[str] = None


class PlanRequest(BaseModel):
    trip_id: str
    trip_info: TripInfo
    session_id: Optional[str] = None


class ModifyPlanRequest(BaseModel):
    current_itinerary_json: dict
    modification: ModificationRequest
    trip_context: Optional[str] = None
