"""Deterministic structural metrics computed directly from itinerary/discovery JSON."""
import re

def compute_structural_metrics(itinerary_json: dict) -> dict:
    """Compute structural deterministic metrics from the itinerary JSON."""
    days = itinerary_json.get("days", [])

    coverage = sum(
        1 for d in days
        if any(len(s.get("activities", [])) > 0 for s in d.get("sections", []))
    ) / max(len(days), 1)

    total_acts = sum(
        len(s.get("activities", [])) for d in days for s in d.get("sections", [])
    )
    density = total_acts / max(len(days), 1)

    all_acts = [
        act for d in days
        for s in d.get("sections", [])
        for act in s.get("activities", [])
    ]

    complete = sum(
        1 for a in all_acts
        if a.get("address") and a.get("cost") and a.get("description")
    )
    completeness = complete / max(len(all_acts), 1)

    times = []
    distances = []

    for act in all_acts:
        # transit_note is the canonical field; 'travel' is an older/alternate key.
        travel_str = act.get("travel") or act.get("transit_note") or ""

        m_time = re.search(r"(\d+)\s*(?:phút|min)", str(travel_str), re.IGNORECASE)
        if m_time:
            times.append(int(m_time.group(1)))

        m_dist = re.search(r"(\d+(?:\.\d+)?)\s*km", str(travel_str), re.IGNORECASE)
        if m_dist:
            distances.append(float(m_dist.group(1)))

    avg_travel_minutes = sum(times) / len(times) if times else 0.0
    avg_travel_km = sum(distances) / len(distances) if distances else 0.0

    return {
        "coverage_score": coverage,
        "activity_density": density,
        "completeness_score": completeness,
        "avg_travel_minutes": avg_travel_minutes,
        "avg_travel_km": avg_travel_km,
    }


def compute_discovery_structural_metrics(discovery_json: dict) -> dict:
    """Compute structural metrics for the pre-HITL discovery result."""
    hotels = discovery_json.get("hotels", [])
    activities = discovery_json.get("activities", [])
    attractions = discovery_json.get("attractions", [])
    
    total_items = len(hotels) + len(activities) + len(attractions)

    complete_count = 0
    for item in hotels + activities + attractions:
        if item.get("google_maps_url") or item.get("lat"):
            complete_count += 1

    completeness = complete_count / total_items if total_items > 0 else 0.0

    return {
        "hotel_count": len(hotels),
        "activity_count": len(activities),
        "attraction_count": len(attractions),
        "discovery_completeness": completeness
    }
