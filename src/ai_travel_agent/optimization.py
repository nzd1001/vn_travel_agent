"""
OR-Tools MIP solver for daily attraction scheduling.

Assigns attractions to (day, slot) pairs — Morning=0, Afternoon=1 — minimizing
total routing cost per day: hotel→morning + morning↔afternoon + afternoon→hotel.
This objective clusters geographically close attractions on the same day.
EVENING_ONLY attractions are excluded from MIP and returned in evening_pool.
"""

from __future__ import annotations

import logging
import math
from ortools.linear_solver import pywraplp

log = logging.getLogger(__name__)

DAY = "Day"        # temples, museums, parks, beaches, historical sites — daytime only
NIGHT = "Night"    # night markets, clubs, walking streets — evening pool
ANYTIME = "Anytime"  # malls, lakes — flexible

SLOT_MORNING = 0
SLOT_AFTERNOON = 1


def _normalize_restriction(label: str | None) -> str:
    label = (label or "Day").strip().lower()
    if label in ("night", "evening"):
        return NIGHT
    if label in ("anytime", "flexible", "morning/afternoon"):
        return ANYTIME
    # Day / Morning / Afternoon / anything else → daytime slot
    return DAY


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def optimize_daily_schedule(
    num_days: int,
    hotel_coords: tuple[float, float],
    attractions: list[dict],
) -> dict:
    """
    Assign attractions to day/slot slots via MIP, minimizing daily routing cost.

    Objective: hotel→morning + morning↔afternoon + afternoon→hotel per day.
    Nearby attractions cluster on the same day rather than scattering by
    individual hotel-distance.

    Args:
        num_days: Number of trip days (D).
        hotel_coords: (lat, lng) of the chosen hotel.
        attractions: List of dicts with keys:
            - name (str)
            - lat (float)
            - lng (float)
            - time_restriction (str): Morning | Afternoon | Morning/Afternoon | Evening | Anytime

    Returns:
        {
            "schedule": {
                "Day_1": {
                    "Morning":   {attraction_name, coordinates, photo_url, ..., search_lunch_here: True},
                    "Afternoon": {attraction_name, coordinates, photo_url, ..., search_lunch_here: False},
                    "Evening":   {status, anchor_coordinates}
                },
                ...
            },
            "evening_pool": [{name, lat, lng, ...}]
        }

    Raises:
        ValueError("insufficient_attractions") if even 1 slot per day cannot be filled.
    """
    hotel_lat, hotel_lng = hotel_coords

    ilp_candidates: list[dict] = []
    evening_pool: list[dict] = []
    for attr in attractions:
        restriction = _normalize_restriction(attr.get("time_restriction"))
        if restriction == NIGHT:
            evening_pool.append(attr)
        else:
            ilp_candidates.append({**attr, "_restriction": restriction})

    N = len(ilp_candidates)
    D = num_days
    slots_needed = D * 2

    if N < math.ceil(D / 2):
        raise ValueError("insufficient_attractions")

    tier1_relaxed = N < slots_needed
    if tier1_relaxed:
        log.warning("Tier-1 relaxation: only %d attractions for %d slots — some will be FREE_TIME", N, slots_needed)

    dist_to_hotel = [
        _haversine_km(c["lat"], c["lng"], hotel_lat, hotel_lng)
        for c in ilp_candidates
    ]
    dist_between = [
        [
            _haversine_km(ilp_candidates[i]["lat"], ilp_candidates[i]["lng"],
                          ilp_candidates[j]["lat"], ilp_candidates[j]["lng"])
            for j in range(N)
        ]
        for i in range(N)
    ]

    solver = pywraplp.Solver.CreateSolver("SCIP")
    if solver is None:
        solver = pywraplp.Solver.CreateSolver("CBC")
    if solver is None:
        raise RuntimeError("No MIP solver available (SCIP/CBC).")

    # x[i][d][s] = 1 iff attraction i assigned to day d slot s
    x = [
        [[solver.IntVar(0, 1, f"x_{i}_{d}_{s}") for s in range(2)] for d in range(D)]
        for i in range(N)
    ]
    # z[d][i][j] = 1 iff day d: morning=i, afternoon=j — linearizes morning↔afternoon distance
    z = [
        [[solver.IntVar(0, 1, f"z_{d}_{i}_{j}") for j in range(N)] for i in range(N)]
        for d in range(D)
    ]

    # C1: Each (day, slot) gets exactly 1 attraction (≤1 under Tier-1 relaxation)
    for d in range(D):
        for s in range(2):
            ct = solver.Constraint(0 if tier1_relaxed else 1, 1, f"slot_{d}_{s}")
            for i in range(N):
                ct.SetCoefficient(x[i][d][s], 1)

    # C2: Each attraction used at most once
    for i in range(N):
        ct = solver.Constraint(0, 1, f"unique_{i}")
        for d in range(D):
            for s in range(2):
                ct.SetCoefficient(x[i][d][s], 1)

    # C3: z[d][i][j] = x[i][d][0] AND x[j][d][1]  (McCormick linearization)
    for d in range(D):
        for i in range(N):
            for j in range(N):
                if i == j:
                    solver.Add(z[d][i][j] == 0)
                    continue
                solver.Add(z[d][i][j] <= x[i][d][SLOT_MORNING])
                solver.Add(z[d][i][j] <= x[j][d][SLOT_AFTERNOON])
                solver.Add(z[d][i][j] >= x[i][d][SLOT_MORNING] + x[j][d][SLOT_AFTERNOON] - 1)

    obj = solver.Objective()

    if tier1_relaxed:
        # Maximize coverage first (BIG_M per assigned slot) then minimize travel
        BIG_M = 10_000.0
        for d in range(D):
            for i in range(N):
                obj.SetCoefficient(x[i][d][SLOT_MORNING],   BIG_M - dist_to_hotel[i])
                obj.SetCoefficient(x[i][d][SLOT_AFTERNOON], BIG_M - dist_to_hotel[i])
            for i in range(N):
                for j in range(N):
                    if i != j:
                        obj.SetCoefficient(z[d][i][j], -dist_between[i][j])
        obj.SetMaximization()
    else:
        # Minimize total routing: hotel→morning(i) + i↔j + afternoon(j)→hotel
        for d in range(D):
            for i in range(N):
                obj.SetCoefficient(x[i][d][SLOT_MORNING],   dist_to_hotel[i])
                obj.SetCoefficient(x[i][d][SLOT_AFTERNOON], dist_to_hotel[i])
            for i in range(N):
                for j in range(N):
                    if i != j:
                        obj.SetCoefficient(z[d][i][j], dist_between[i][j])
        obj.SetMinimization()

    status = solver.Solve()
    if status not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        raise ValueError("insufficient_attractions")

    SLOT_NAMES = {SLOT_MORNING: "Morning", SLOT_AFTERNOON: "Afternoon"}
    schedule: dict = {}

    for d in range(D):
        day_key = f"Day_{d + 1}"
        day_entry: dict = {}

        for s in range(2):
            slot_name = SLOT_NAMES[s]
            chosen = None
            for i in range(N):
                if x[i][d][s].solution_value() > 0.5:
                    chosen = ilp_candidates[i]
                    break

            if chosen is not None:
                day_entry[slot_name] = {
                    "attraction_name": chosen["name"],
                    "coordinates": [chosen["lat"], chosen["lng"]],
                    "photo_url": chosen.get("photo_url"),
                    "google_maps_url": chosen.get("google_maps_url"),
                    "description": chosen.get("description", ""),
                    "rating": chosen.get("rating"),
                    "area": chosen.get("area", ""),
                    "url": chosen.get("url", ""),
                    "search_lunch_here": s == SLOT_MORNING,
                }
            else:
                day_entry[slot_name] = {
                    "status": "FREE_TIME",
                    "anchor_coordinates": [hotel_lat, hotel_lng],
                    "search_lunch_here": s == SLOT_MORNING,
                }

        day_entry["Evening"] = {
            "status": "DYNAMIC_NIGHT_SLOT",
            "anchor_coordinates": [hotel_lat, hotel_lng],
        }
        schedule[day_key] = day_entry

    return {"schedule": schedule, "evening_pool": evening_pool}
