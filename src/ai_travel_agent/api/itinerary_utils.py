import re


def extract_day_section(itinerary: str, day: int) -> tuple[str, int, int]:
    """Extract a single ## Day N section from an itinerary markdown string.

    Returns (section_text, start_index, end_index).
    If the day heading is not found, returns the full itinerary with (0, len).
    """
    pattern = rf"(## Day {day}\b.*?)(?=\n## Day \d+|\Z)"
    match = re.search(pattern, itinerary, re.DOTALL | re.IGNORECASE)
    if not match:
        return itinerary, 0, len(itinerary)
    return match.group(0), match.start(), match.end()
