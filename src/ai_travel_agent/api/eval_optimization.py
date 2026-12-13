"""Deterministic metrics for the OP-TW optimizer (no LLM, no network)."""
from __future__ import annotations

import math
import re
import unicodedata

LUNCH_WINDOW = (11 * 60, 13 * 60 + 30)
DINNER_WINDOW = (18 * 60, 20 * 60 + 30)
DAY_END_FULL = 21 * 60       # full_days daily cutoff (21:00)
DAY_END_CHECKOUT = 12 * 60   # days_nights final-day checkout cutoff (12:00)
_CONSISTENCY_GRACE_MIN = 1   # tolerate 1 min of rounding when checking timelines


def _norm(t: str) -> str:
    """Diacritic-strip and lowercase text for name/label matching."""
    nfd = unicodedata.normalize("NFD", str(t))
    s = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").casefold().strip()


def _to_min(clock: str) -> int | None:
    """Parse the first 'HH:MM' in a string to minutes since midnight, else None."""
    m = re.search(r"(\d{1,2}):(\d{2})", str(clock))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _all_activities(itin: dict):
    """Yield (normalized section label, activity dict) for every activity in the itinerary."""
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


# ── Backbone-based feasibility (the optimizer-strength composite) ──────────────
#
# These operate on the solver/LLM `route_backbone`:
#   {"Day_1": [{name, arrival_clock "HH:MM", duration_mins, lat, lng,
#               type in {depot, hotel_return, lunch, dinner} or absent}, ...]}
# All deterministic, no network. `constraint_satisfaction` is the reported metric;
# the violation helpers below feed it and are also exposed individually.


def _haversine_mins(lat1: float, lng1: float, lat2: float, lng2: float,
                    speed_kmh: float = 30) -> int:
    """Travel-time estimate in minutes — same assumption the OP-TW solver uses."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return max(1, int(km / (speed_kmh / 60)))


def _day_stops(backbone: dict) -> list[tuple[int, str, list]]:
    """Return [(day_number, day_key, stops), ...] sorted by day number."""
    out = []
    for key, stops in (backbone or {}).items():
        m = re.search(r"(\d+)", str(key))
        out.append((int(m.group(1)) if m else 0, key, stops or []))
    out.sort(key=lambda x: x[0])
    return out


def _has_coords(stop: dict) -> bool:
    """True when a backbone stop carries both lat and lng."""
    return stop.get("lat") is not None and stop.get("lng") is not None


def _leg_required_gap(prev: dict, curr: dict) -> int:
    """Minimum minutes that must elapse from prev's arrival to curr's arrival:
    prev dwell + travel (haversine when both have coords, else dwell only)."""
    dwell = int(prev.get("duration_mins", 0) or 0)
    travel = 0
    if _has_coords(prev) and _has_coords(curr):
        travel = _haversine_mins(prev["lat"], prev["lng"], curr["lat"], curr["lng"])
    return dwell + travel


def schedule_consistency_violations(backbone: dict) -> tuple[int, int]:
    """Count physically-impossible legs across all days: an arrival earlier than
    the previous stop's arrival + dwell + travel. Returns (violations, checked)."""
    violations = checked = 0
    for _, _, stops in _day_stops(backbone):
        for prev, curr in zip(stops, stops[1:]):
            a_prev, a_curr = _to_min(prev.get("arrival_clock", "")), _to_min(curr.get("arrival_clock", ""))
            if a_prev is None or a_curr is None:
                continue
            checked += 1
            if a_curr + _CONSISTENCY_GRACE_MIN < a_prev + _leg_required_gap(prev, curr):
                violations += 1
    return violations, checked


def _meal_window_ok(stop: dict) -> bool:
    t = stop.get("type")
    if t not in ("lunch", "dinner"):
        return True
    m = _to_min(stop.get("arrival_clock", ""))
    window = LUNCH_WINDOW if t == "lunch" else DINNER_WINDOW
    return m is not None and window[0] <= m <= window[1]


def budget_overflow(backbone: dict, trip_type: str = "full_days") -> tuple[int, int]:
    """Count days whose latest stop arrives after the day's cutoff
    (full_days 21:00; days_nights final day 12:00). Returns (overflow_days, total_days)."""
    days = _day_stops(backbone)
    n = len(days)
    over = 0
    for i, (_, _, stops) in enumerate(days):
        is_final = (i == n - 1)
        cutoff = DAY_END_CHECKOUT if (trip_type == "days_nights" and is_final) else DAY_END_FULL
        arrivals = [_to_min(s.get("arrival_clock", "")) for s in stops]
        arrivals = [a for a in arrivals if a is not None]
        if arrivals and max(arrivals) > cutoff:
            over += 1
    return over, n


def constraint_satisfaction(backbone: dict, trip_type: str = "full_days") -> float:
    """Fraction of days that are fully valid: every meal in-window AND no
    impossible leg AND no day-budget overflow. Reported optimizer-feasibility metric."""
    days = _day_stops(backbone)
    if not days:
        return 0.0
    valid = 0
    n = len(days)
    for i, (_, _, stops) in enumerate(days):
        ok = all(_meal_window_ok(s) for s in stops)
        if ok:
            for prev, curr in zip(stops, stops[1:]):
                a_prev, a_curr = _to_min(prev.get("arrival_clock", "")), _to_min(curr.get("arrival_clock", ""))
                if a_prev is None or a_curr is None:
                    continue
                if a_curr + _CONSISTENCY_GRACE_MIN < a_prev + _leg_required_gap(prev, curr):
                    ok = False
                    break
        if ok:
            is_final = (i == n - 1)
            cutoff = DAY_END_CHECKOUT if (trip_type == "days_nights" and is_final) else DAY_END_FULL
            arrivals = [_to_min(s.get("arrival_clock", "")) for s in stops]
            arrivals = [a for a in arrivals if a is not None]
            if arrivals and max(arrivals) > cutoff:
                ok = False
        valid += int(ok)
    return valid / n


def travel_efficiency(backbone: dict) -> float:
    """Transit share: fraction of productive time spent travelling rather than
    visiting, over the whole itinerary.

        transit_share = total_travel / (total_travel + total_dwell)

    Travel between consecutive stops is the haversine estimate at 30 km/h (the same
    yardstick for every condition). Dwell is the sum of stop durations. Lower is
    better — a compact route spends less of the day in transit; a zig-zag route
    spends more. Scale-free (independent of trip length / number of stops).
    Returns 0.0 for a degenerate backbone (no measurable time)."""
    total_travel = 0.0
    total_dwell = 0.0
    for _, _, stops in _day_stops(backbone):
        for prev, curr in zip(stops, stops[1:]):
            if _has_coords(prev) and _has_coords(curr):
                total_travel += _haversine_mins(prev["lat"], prev["lng"], curr["lat"], curr["lng"])
        for s in stops:
            total_dwell += int(s.get("duration_mins", 0) or 0)
    denom = total_travel + total_dwell
    return (total_travel / denom) if denom > 0 else 0.0
