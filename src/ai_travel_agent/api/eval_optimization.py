"""Deterministic metrics for the OP-TW optimizer (no LLM, no network)."""
from __future__ import annotations

import re
import unicodedata

LUNCH_WINDOW = (11 * 60, 13 * 60 + 30)
DINNER_WINDOW = (18 * 60, 20 * 60 + 30)


def _norm(t: str) -> str:
    nfd = unicodedata.normalize("NFD", str(t))
    s = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").casefold().strip()


def _to_min(clock: str) -> int | None:
    m = re.search(r"(\d{1,2}):(\d{2})", str(clock))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _all_activities(itin: dict):
    for d in itin.get("days", []):
        for s in d.get("sections", []):
            label = _norm(s.get("label", ""))
            for a in s.get("activities", []):
                yield label, a


def time_window_violations(itinerary_json: dict) -> tuple[int, int]:
    violations = checked = 0
    for label, act in _all_activities(itinerary_json):
        if "lunch" in label or "trua" in label:
            window = LUNCH_WINDOW
        elif "dinner" in label or "toi" in label:
            window = DINNER_WINDOW
        else:
            continue
        mins = _to_min(act.get("time", ""))
        if mins is None:
            continue
        checked += 1
        if not (window[0] <= mins <= window[1]):
            violations += 1
    return violations, checked


def preference_adherence(itinerary_json: dict, preference_packet: dict) -> float:
    present = {_norm(a.get("name", "")) for _, a in _all_activities(itinerary_json)}
    entries = (preference_packet.get("activities", []) or []) + \
              (preference_packet.get("attractions", []) or [])
    checks: list[bool] = []
    for e in entries:
        name = _norm(e.get("name", ""))
        if not name:
            continue
        in_itin = any(name in p or p in name for p in present)
        if e.get("preference") == "must_have":
            checks.append(in_itin)
        elif e.get("preference") == "rejected":
            checks.append(not in_itin)
    return sum(checks) / len(checks) if checks else 1.0


def compute_optimization_metrics(itinerary_json: dict, optw_diagnostics: dict) -> dict:
    v, checked = time_window_violations(itinerary_json)
    n_meals = sum(
        1 for label, _ in _all_activities(itinerary_json)
        if "lunch" in label or "dinner" in label or "trua" in label or "toi" in label
    )
    return {
        "total_utility": float((optw_diagnostics or {}).get("total_utility", 0.0)),
        "tw_violation_rate": (v / checked) if checked else 0.0,
        "n_meals": n_meals,
    }
