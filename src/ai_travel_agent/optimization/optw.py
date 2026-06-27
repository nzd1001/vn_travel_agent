"""
OR-Tools VRPTW solver for multi-day travel scheduling.

Replaces the previous MIP slot-assignment approach with a time-windowed VRP
that produces per-day ordered routes with exact arrival timestamps.
One "vehicle" per trip day; depot = hotel (node 0).
"""

from __future__ import annotations

import logging
import math

log = logging.getLogger(__name__)

BASELINE_HOUR = 9       # 09:00 AM = offset minute 0
DAY_HORIZON_MINS = 480  # 09:00 + 480 min = 17:00 standard end
UTILITY_PENALTY_SCALE = 1000  # drop-penalty = int(utility * scale); mandatory = no disjunction


def _haversine_mins(lat1: float, lng1: float, lat2: float, lng2: float, speed_kmh: float = 30) -> int:
    """Estimated travel time in minutes between two GPS points (urban speed)."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlng / 2) ** 2
    km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return max(1, int(km / (speed_kmh / 60)))


def solve_travel_itinerary(agent_state: dict) -> dict:
    """
    OR-Tools VRPTW solver. One vehicle per day, depot = hotel (node 0).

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

    hotel = agent_state["hotel_info"]
    attractions = agent_state["raw_attractions"]
    day_1 = agent_state["day_1_arrival"]
    final_day = agent_state["final_day_departure"]
    num_days = int(agent_state["total_days"])

    # Day 1 earliest start offset from 09:00 baseline
    day1_offset = (day_1["hour"] * 60 + day_1["minute"]) - (BASELINE_HOUR * 60)
    day1_start = max(0, day1_offset + day_1["friction_buffer_mins"])
    if day1_start > DAY_HORIZON_MINS:
        log.warning(
            "Day 1 arrival offset %d min exceeds horizon %d — clamping (no time for attractions Day 1)",
            day1_start, DAY_HORIZON_MINS,
        )
        day1_start = DAY_HORIZON_MINS

    # Final day latest return offset from 09:00 baseline
    final_offset = (final_day["hour"] * 60 + final_day["minute"]) - (BASELINE_HOUR * 60)
    final_cutoff = max(60, final_offset - final_day["friction_buffer_mins"])

    if not attractions:
        return {"status": "FAILED", "error": "No attractions to schedule.", "backbone": {}}

    # Node list: node 0 = hotel depot, nodes 1..N = attractions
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
    num_nodes = len(nodes)

    # Travel time matrix (haversine, minutes)
    time_matrix = [
        [
            0 if i == j
            else _haversine_mins(nodes[i]["lat"], nodes[i]["lng"],
                                 nodes[j]["lat"], nodes[j]["lng"])
            for j in range(num_nodes)
        ]
        for i in range(num_nodes)
    ]

    manager = pywrapcp.RoutingIndexManager(num_nodes, num_days, 0)
    routing = pywrapcp.RoutingModel(manager)

    def _transit(from_idx: int, to_idx: int) -> int:
        fn = manager.IndexToNode(from_idx)
        tn = manager.IndexToNode(to_idx)
        return nodes[fn]["duration"] + time_matrix[fn][tn]

    transit_cb = routing.RegisterTransitCallback(_transit)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb)

    # Time dimension: allow 60-min wait, DAY_HORIZON_MINS max, don't fix start=0
    routing.AddDimension(transit_cb, 60, DAY_HORIZON_MINS, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    # Attraction time windows (node 0 = hotel has no window constraint)
    for node_idx in range(1, num_nodes):
        idx = manager.NodeToIndex(node_idx)
        tw = nodes[node_idx]["window"]
        time_dim.CumulVar(idx).SetRange(tw[0], tw[1])

    # Day 1: delayed start due to arrival
    if day1_start > 0:
        time_dim.CumulVar(routing.Start(0)).SetRange(day1_start, DAY_HORIZON_MINS)

    # Final day: hard return cutoff
    if final_cutoff < DAY_HORIZON_MINS:
        time_dim.CumulVar(routing.End(num_days - 1)).SetRange(0, final_cutoff)

    # Optional nodes: drop-penalty ∝ utility (orienteering prize-collecting).
    # Mandatory nodes get NO disjunction → solver must visit them.
    for node_idx in range(1, num_nodes):
        if nodes[node_idx].get("mandatory"):
            continue
        penalty = max(1, int(nodes[node_idx]["utility"] * UTILITY_PENALTY_SCALE))
        routing.AddDisjunction([manager.NodeToIndex(node_idx)], penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )
    params.time_limit.seconds = 30

    solution = routing.SolveWithParameters(params)

    if not solution:
        log.error("VRP solver returned no solution even with disjunctions — infeasible")
        return {"status": "FAILED", "error": "Infeasible.", "backbone": {}}

    def _offset_to_clock(offset_mins: int) -> str:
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
            stops.append(stop)
            idx = solution.Value(routing.NextVar(idx))

        # Hotel return stop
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

    # Log any dropped attractions
    for node_idx in range(1, num_nodes):
        try:
            idx = manager.NodeToIndex(node_idx)
            if solution.Value(routing.ActiveVar(idx)) == 0:
                dropped.append(nodes[node_idx]["name"])
        except Exception:
            pass
    if dropped:
        log.warning("VRP: %d attractions not scheduled (dropped): %s", len(dropped), dropped)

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
        },
    }
