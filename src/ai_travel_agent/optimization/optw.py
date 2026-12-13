"""
OR-Tools VRPTW solver for multi-day travel scheduling.

Models the trip as a time-windowed vehicle routing problem: one "vehicle" per
trip day, depot = hotel (node 0). Produces per-day ordered routes with exact
arrival timestamps. Optional attractions are prize-collecting (drop-penalty
proportional to utility); meals are soft per-day time-windowed nodes.
"""

from __future__ import annotations

import logging
import math

log = logging.getLogger(__name__)

BASELINE_HOUR = 9       # 09:00 AM = offset minute 0
DAY_HORIZON_MINS = 720  # 09:00 + 720 min = 21:00 — extended so dinner (18:00-20:30) fits
UTILITY_PENALTY_SCALE = 1000  # drop-penalty = int(utility * scale); mandatory = no disjunction
MEAL_PENALTY = 300_000  # soft: high-but-finite drop-penalty per meal slot (skippable if no window fit)


def _haversine_mins(lat1: float, lng1: float, lat2: float, lng2: float, speed_kmh: float = 30) -> int:
    """Estimate travel time in minutes between two GPS points at urban speed."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlng / 2) ** 2
    km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return max(1, int(km / (speed_kmh / 60)))


def solve_travel_itinerary(agent_state: dict) -> dict:
    """
    Solve the multi-day itinerary as an OR-Tools VRPTW. One vehicle per day,
    depot = hotel (node 0).

    agent_state keys:
        hotel_info          : {name, lat, lng}
        raw_attractions     : list of {id, name, lat, lng, duration_mins,
                              time_window_mins: (earliest_offset, latest_offset)
                              from 09:00 baseline in minutes}
        day_1_arrival       : {hour, minute, friction_buffer_mins}
        final_day_departure : {hour, minute, friction_buffer_mins}
        total_days          : int

    Returns:
        {
            "status"  : "SUCCESS" | "FAILED",
            "backbone": {
                "Day_1": [
                    {"name": ..., "arrival_clock": "HH:MM", "duration_mins": N,
                     "lat": ..., "lng": ..., "type": "depot"|"hotel_return"|None,
                     "photo_url": ..., "google_maps_url": ..., ...},
                    ...
                ],
                "Day_2": [...],
            }
        }
    """
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    # ── 1. Unpack trip state ──────────────────────────────────────────────────
    hotel = agent_state["hotel_info"]
    attractions = agent_state["raw_attractions"]
    day_1 = agent_state["day_1_arrival"]
    final_day = agent_state["final_day_departure"]
    num_days = int(agent_state["total_days"])

    # ── 2. Trip-edge offsets: Day-1 arrival delay + final-day cutoff ─────────
    # Day 1 cannot start before the traveller arrives (+ transfer friction).
    day1_offset = (day_1["hour"] * 60 + day_1["minute"]) - (BASELINE_HOUR * 60)
    day1_start = max(0, day1_offset + day_1["friction_buffer_mins"])
    if day1_start > DAY_HORIZON_MINS:
        log.warning(
            "Day 1 arrival offset %d min exceeds horizon %d — clamping (no time for attractions Day 1)",
            day1_start, DAY_HORIZON_MINS,
        )
        day1_start = DAY_HORIZON_MINS

    # The final day must end before departure (- transfer friction).
    final_offset = (final_day["hour"] * 60 + final_day["minute"]) - (BASELINE_HOUR * 60)
    final_cutoff = max(60, final_offset - final_day["friction_buffer_mins"])

    if not attractions:
        return {"status": "FAILED", "error": "No attractions to schedule.", "backbone": {}}

    # ── 3. Node list: node 0 = hotel depot, nodes 1..N = attractions ─────────
    nodes: list[dict] = [{
        "name": hotel["name"],
        "lat": hotel["lat"],
        "lng": hotel["lng"],
        "duration": 0,
    }]
    for attr in attractions:
        tw = attr.get("time_window_mins") or (0, DAY_HORIZON_MINS)
        nodes.append({
            "name": attr["name"],
            "lat": attr["lat"],
            "lng": attr["lng"],
            "duration": int(attr.get("duration_mins", 120)),
            "window": (max(0, int(tw[0])), min(DAY_HORIZON_MINS, int(tw[1]))),
            "utility": float(attr.get("utility", 1.0)),
            "mandatory": bool(attr.get("mandatory", False)),
            "photo_url": attr.get("photo_url"),
            "google_maps_url": attr.get("google_maps_url"),
            "description": attr.get("description", ""),
            "rating": attr.get("rating"),
            "area": attr.get("area", ""),
            "url": attr.get("url", ""),
        })

    # ── 4. Meal nodes: per-day candidate duplicates with lunch/dinner windows ─
    # Each restaurant candidate becomes one node per (day, slot); the group is
    # later pinned to that day's vehicle so "lunch on Day 2" is a distinct choice.
    LUNCH_WINDOW = (120, 270)    # 11:00–13:30 from 09:00 baseline
    DINNER_WINDOW = (540, 660)   # 18:00–20:30
    meal_specs = agent_state.get("meal_candidates") or {"lunch": [], "dinner": []}
    meal_pol = agent_state.get("meal_policy") or {"min_lunch": 1, "min_dinner": 1}

    # meal_groups: list of (vehicle_day, want, [node_indices])
    meal_groups: list[tuple[int, int, list[int]]] = []
    for day in range(num_days):
        for slot, window, want in (
            ("lunch", LUNCH_WINDOW, meal_pol.get("min_lunch", 1)),
            ("dinner", DINNER_WINDOW, meal_pol.get("min_dinner", 1)),
        ):
            if want <= 0:
                continue
            group_indices: list[int] = []
            for cand in meal_specs.get(slot, []):
                nodes.append({
                    "name": cand["name"],
                    "lat": cand["lat"],
                    "lng": cand["lng"],
                    "duration": int(cand.get("duration_mins", 60 if slot == "lunch" else 75)),
                    "window": window,
                    "utility": float(cand.get("utility", 1.0)),
                    "mandatory": False,
                    "meal_type": slot,
                    "photo_url": cand.get("photo_url"),
                    "google_maps_url": cand.get("google_maps_url"),
                    "cuisine": cand.get("cuisine", ""),
                    "description": "",
                    "rating": cand.get("rating"),
                    "area": cand.get("area", ""),
                    "url": cand.get("google_maps_url", ""),
                })
                group_indices.append(len(nodes) - 1)
            if group_indices:
                meal_groups.append((day, want, group_indices))
    num_nodes = len(nodes)

    # ── 5. Travel-time matrix (haversine estimate, minutes) ──────────────────
    time_matrix = [
        [
            0 if i == j
            else _haversine_mins(nodes[i]["lat"], nodes[i]["lng"],
                                 nodes[j]["lat"], nodes[j]["lng"])
            for j in range(num_nodes)
        ]
        for i in range(num_nodes)
    ]

    # ── 6. Routing model: arc cost = dwell time at origin + travel to target ─
    manager = pywrapcp.RoutingIndexManager(num_nodes, num_days, 0)
    routing = pywrapcp.RoutingModel(manager)

    def _transit(from_idx: int, to_idx: int) -> int:
        """Arc cost: time spent at the origin node plus travel to the target."""
        fn = manager.IndexToNode(from_idx)
        tn = manager.IndexToNode(to_idx)
        return nodes[fn]["duration"] + time_matrix[fn][tn]

    transit_cb = routing.RegisterTransitCallback(_transit)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb)

    # ── 7. Time dimension over the daily horizon ──────────────────────────────
    # slack_max = full horizon: vehicle Ends are anchored into the evening
    # (section 9), so a short day must be free to wait between lunch and dinner;
    # a tight slack cap would make that wait infeasible and force meal drops.
    routing.AddDimension(transit_cb, DAY_HORIZON_MINS, DAY_HORIZON_MINS, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    # ── 8. Attraction time windows (node 0 = hotel has no window) ────────────
    for node_idx in range(1, num_nodes):
        idx = manager.NodeToIndex(node_idx)
        tw = nodes[node_idx]["window"]
        time_dim.CumulVar(idx).SetRange(tw[0], tw[1])

    # ── 9. Anchor vehicle Ends into the evening ──────────────────────────────
    # All vehicles share one Time dimension. Left free, the cost-minimizing
    # solver truncates a day early (route "done" by afternoon), which puts
    # evening windows like dinner out of reach and compresses the next day's
    # start — cross-day meal starvation. Anchor only when dinner is requested.
    dinner_anchor = meal_pol.get("min_dinner", 1) > 0 and bool(meal_specs.get("dinner"))

    # Every non-final day ends after the dinner window closes.
    if dinner_anchor:
        for day_id in range(num_days - 1):
            time_dim.CumulVar(routing.End(day_id)).SetRange(DINNER_WINDOW[1], DAY_HORIZON_MINS)

    # Day 1: delayed start due to arrival.
    if day1_start > 0:
        time_dim.CumulVar(routing.Start(0)).SetRange(day1_start, DAY_HORIZON_MINS)

    # Final day: an early checkout (days_nights) caps the day instead of
    # anchoring — that day's dinner is soft and simply gets skipped. A full
    # final day is anchored into the evening like every other day.
    if final_cutoff < DAY_HORIZON_MINS:
        time_dim.CumulVar(routing.End(num_days - 1)).SetRange(0, final_cutoff)
    elif dinner_anchor:
        time_dim.CumulVar(routing.End(num_days - 1)).SetRange(DINNER_WINDOW[1], DAY_HORIZON_MINS)

    # ── 10. Soft meal groups: at most one candidate per (day, slot) ──────────
    # High-but-finite penalty + max_cardinality=1: the solver seats one meal
    # whenever a candidate fits the window, and skips the slot (paying the
    # penalty) instead of going infeasible, e.g. on a late Day-1 arrival.
    for (day, _want, group_indices) in meal_groups:
        for n_idx in group_indices:
            idx = manager.NodeToIndex(n_idx)
            time_dim.CumulVar(idx).SetRange(nodes[n_idx]["window"][0], nodes[n_idx]["window"][1])
            # Pin the node to its day's vehicle via VehicleVar.SetValues
            # (SetAllowedVehiclesForIndex is broken in this ortools build's SWIG
            # bindings). -1 must stay in the domain: it is the "unperformed"
            # sentinel that lets the soft disjunction skip the node.
            routing.VehicleVar(idx).SetValues([day, -1])
        routing.AddDisjunction(
            [manager.NodeToIndex(n) for n in group_indices], MEAL_PENALTY, 1
        )

    # ── 11. Prize-collecting attractions ──────────────────────────────────────
    # Optional nodes get a drop-penalty proportional to utility (orienteering).
    # Mandatory nodes get NO disjunction → the solver must visit them.
    # Meal nodes already carry their per-day group disjunction (section 10).
    for node_idx in range(1, num_nodes):
        if nodes[node_idx].get("mandatory") or nodes[node_idx].get("meal_type"):
            continue
        penalty = max(1, int(nodes[node_idx]["utility"] * UTILITY_PENALTY_SCALE))
        routing.AddDisjunction([manager.NodeToIndex(node_idx)], penalty)

    # ── 12. Search parameters + solve ─────────────────────────────────────────
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )
    params.time_limit.seconds = 30

    solution = routing.SolveWithParameters(params)

    if not solution:
        log.error("VRP solver returned no solution even with disjunctions — infeasible")
        return {"status": "FAILED", "error": "Infeasible.", "backbone": {}}

    # ── 13. Extract solution into the per-day backbone ────────────────────────
    def _offset_to_clock(offset_mins: int) -> str:
        """Convert a minute offset from the 09:00 baseline to an HH:MM string."""
        total = offset_mins + BASELINE_HOUR * 60
        h, m = divmod(total, 60)
        return f"{h:02d}:{m:02d}"

    backbone: dict[str, list] = {}
    dropped: list[str] = []

    for day_id in range(num_days):
        stops: list[dict] = []
        idx = routing.Start(day_id)

        while not routing.IsEnd(idx):
            node_idx = manager.IndexToNode(idx)
            arr_offset = solution.Min(time_dim.CumulVar(idx))
            node = nodes[node_idx]
            stop: dict = {
                "name": node["name"],
                "arrival_clock": _offset_to_clock(arr_offset),
                "duration_mins": node.get("duration", 0),
                "lat": node["lat"],
                "lng": node["lng"],
            }
            if node_idx == 0:
                stop["type"] = "depot"
            else:
                for k in ("photo_url", "google_maps_url", "description", "rating", "area", "url"):
                    stop[k] = node.get(k)
                if node.get("meal_type"):
                    stop["type"] = node["meal_type"]
                    stop["cuisine"] = node.get("cuisine", "")
            stops.append(stop)
            idx = solution.Value(routing.NextVar(idx))

        # Close each day with a return-to-hotel stop.
        end_offset = solution.Min(time_dim.CumulVar(idx))
        stops.append({
            "name": hotel["name"],
            "arrival_clock": _offset_to_clock(end_offset),
            "duration_mins": 0,
            "lat": hotel["lat"],
            "lng": hotel["lng"],
            "type": "hotel_return",
        })
        backbone[f"Day_{day_id + 1}"] = stops
        attraction_count = len(stops) - 2  # exclude depot + hotel_return
        log.info("VRP Day_%d: %d attraction stops, return at %s",
                 day_id + 1, attraction_count, stops[-1]["arrival_clock"])

    # ── 14. Log attractions the solver chose to drop ──────────────────────────
    for node_idx in range(1, num_nodes):
        try:
            idx = manager.NodeToIndex(node_idx)
            if solution.Value(routing.ActiveVar(idx)) == 0:
                dropped.append(nodes[node_idx]["name"])
        except Exception:
            pass
    if dropped:
        log.warning("VRP: %d attractions not scheduled (dropped): %s", len(dropped), dropped)

    # ── 15. Diagnostics: selected stops, dropped list, collected utility ──────
    selected_names: list[str] = []
    for day_stops in backbone.values():
        for s in day_stops:
            if s.get("type") in ("depot", "hotel_return"):
                continue
            selected_names.append(s["name"])
    util_by_name = {n["name"]: n.get("utility", 0.0) for n in nodes[1:]}
    total_utility = sum(util_by_name.get(n, 0.0) for n in selected_names)

    return {
        "status": "SUCCESS",
        "backbone": backbone,
        "diagnostics": {
            "selected": selected_names,
            "dropped": dropped,
            "total_utility": round(total_utility, 2),
            "meals_selected": sum(
                1 for stops in backbone.values() for s in stops
                if s.get("type") in ("lunch", "dinner")
            ),
        },
    }
