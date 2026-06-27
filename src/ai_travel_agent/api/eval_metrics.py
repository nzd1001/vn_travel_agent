import re

def compute_structural_metrics(itinerary_json: dict) -> dict:
    """Compute structural deterministic metrics from the itinerary JSON."""
    days = itinerary_json.get("days", [])

    # Coverage: ratio of days that have at least one section with at least one activity
    coverage = sum(
        1 for d in days
        if any(len(s.get("activities", [])) > 0 for s in d.get("sections", []))
    ) / max(len(days), 1)

    # Activity density: average total activities per day
    total_acts = sum(
        len(s.get("activities", [])) for d in days for s in d.get("sections", [])
    )
    density = total_acts / max(len(days), 1)

    # Gather all activities across the entire trip
    all_acts = [
        act for d in days
        for s in d.get("sections", [])
        for act in s.get("activities", [])
    ]
    
    # Information completeness: % of activities resolving address, cost, and description
    complete = sum(
        1 for a in all_acts
        if a.get("address") and a.get("cost") and a.get("description")
    )
    completeness = complete / max(len(all_acts), 1)

    # Average travel time and distance
    times = []
    distances = []
    
    for act in all_acts:
        # Some systems might map it to 'travel', others to 'transit_note'
        travel_str = act.get("travel") or act.get("transit_note") or ""
        
        # Parse minutes, usually looking like "XX phút" or "XX min"
        m_time = re.search(r"(\d+)\s*(?:phút|min)", str(travel_str), re.IGNORECASE)
        if m_time:
            times.append(int(m_time.group(1)))
            
        # Parse km, usually looking like "X.X km" or "XX km"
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
    
    # Check how many items successfully resolved key metadata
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
