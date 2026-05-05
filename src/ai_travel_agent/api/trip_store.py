# src/ai_travel_agent/api/trip_store.py  (stub — full implementation comes in Task 2)
import threading
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class PlanJob:
    trip_id: str
    destination: str
    status: str = "pending"
    result: Optional[dict] = field(default=None)
    error: Optional[str] = field(default=None)


class TripStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, PlanJob] = {}

    def add_job(self, trip_id: str, destination: str) -> None:
        with self._lock:
            self._jobs[trip_id] = PlanJob(trip_id=trip_id, destination=destination)

    def set_running(self, trip_id: str) -> None:
        with self._lock:
            if trip_id in self._jobs:
                self._jobs[trip_id].status = "running"

    def set_result(self, trip_id: str, result: dict) -> None:
        with self._lock:
            if trip_id in self._jobs:
                self._jobs[trip_id].status = "complete"
                self._jobs[trip_id].result = result

    def set_error(self, trip_id: str, error: str) -> None:
        with self._lock:
            if trip_id in self._jobs:
                self._jobs[trip_id].status = "error"
                self._jobs[trip_id].error = error

    def get_job(self, trip_id: str) -> Optional[PlanJob]:
        with self._lock:
            return self._jobs.get(trip_id)


trip_store = TripStore()
