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


def itinerary_json_to_markdown(data: dict) -> str:
    """Render a structured itinerary dict as a downloadable markdown document."""
    lines = [f"# Travel Itinerary: {data.get('destination', '')}", ""]
    acc = data.get("accommodation")
    if acc:
        lines += ["## Accommodation", f"**Hotel Name**: {acc.get('name', '')}"]
        if acc.get("address"):     lines.append(f"**Location**: {acc['address']}")
        if acc.get("price"):       lines.append(f"**Nightly Rate**: {acc['price']}")
        if acc.get("total"):       lines.append(f"**Total for stay**: {acc['total']}")
        if acc.get("description"): lines.append(f"**Why Chosen**: {acc['description']}")
        lines.append("")
    for day in data.get("days", []):
        lines.append(f"### Day {day['number']}: {day.get('date', '')} — {day.get('theme', '')}")
        if day.get("weather"):
            lines.append(f"**Weather Note**: {day['weather']}")
        lines.append("")
        for sec in day.get("sections", []):
            st = sec.get("section_time", "")
            lines.append(f"#### {sec.get('label', '')} ({st})" if st else f"#### {sec.get('label', '')}")
            for act in sec.get("activities", []):
                t, n = act.get("time", ""), act.get("name", "")
                lines.append(f"- **{t} - {n}**" if t else f"- **{n}**")
                if act.get("description"): lines.append(f"  - **Description**: {act['description']}")
                if act.get("address"):     lines.append(f"  - **Address**: {act['address']}")
                if act.get("cost"):        lines.append(f"  - **Estimated Cost**: {act['cost']}")
                if act.get("travel"):      lines.append(f"  - **Travel**: {act['travel']}")
            lines.append("")
        if day.get("total_cost"):
            lines.append(f"**Daily Total**: {day['total_cost']}")
        lines.append("")
    cs = data.get("cost_summary")
    if cs:
        lines.append("## Cost Summary")
        if cs.get("accommodation_total"): lines.append(f"- Accommodation: {cs['accommodation_total']}")
        for i, dt in enumerate(cs.get("daily_totals", []), 1):
            lines.append(f"- Day {i}: {dt}")
        if cs.get("grand_total"): lines.append(f"- **Grand Total**: {cs['grand_total']}")
        if cs.get("budget"):      lines.append(f"- Budget: {cs['budget']}")
        if cs.get("notes"):       lines.append(f"- {cs['notes']}")
    return "\n".join(lines)
