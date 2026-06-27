import threading
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class ModificationJob:
    modify_id: str
    trip_id: str
    status: str = "pending"  # pending → running → complete → error
    updated_itinerary_json: Optional[dict] = field(default=None)
    updated_itinerary: Optional[str] = field(default=None)  # markdown for MapView/download
    error: Optional[str] = field(default=None)


class TripStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._modifications: Dict[str, ModificationJob] = {}

    def add_modification(self, modify_id: str, trip_id: str) -> None:
        with self._lock:
            self._modifications[modify_id] = ModificationJob(modify_id=modify_id, trip_id=trip_id)

    def set_modification_running(self, modify_id: str) -> None:
        with self._lock:
            if modify_id in self._modifications:
                self._modifications[modify_id].status = "running"

    def set_modification_result(self, modify_id: str, updated_itinerary_json: dict, updated_itinerary: str) -> None:
        with self._lock:
            if modify_id in self._modifications:
                self._modifications[modify_id].status = "complete"
                self._modifications[modify_id].updated_itinerary_json = updated_itinerary_json
                self._modifications[modify_id].updated_itinerary = updated_itinerary

    def set_modification_error(self, modify_id: str, error: str) -> None:
        with self._lock:
            if modify_id in self._modifications:
                self._modifications[modify_id].status = "error"
                self._modifications[modify_id].error = error

    def get_modification(self, modify_id: str) -> Optional[ModificationJob]:
        with self._lock:
            return self._modifications.get(modify_id)


trip_store = TripStore()
