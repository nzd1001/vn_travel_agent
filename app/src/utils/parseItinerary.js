/**
 * Parse a CrewAI markdown itinerary string into structured TripData.
 *
 * @param {string} markdown
 * @returns {{ destination: string, days: Day[] } | null} null if unparseable
 *
 * Day: { number, date, theme, weather, sections: Section[], totalCost, tips: Tip[] }
 * Section: { label, sectionTime, activities: Activity[] }
 * Activity: { time, name, description, address, cost, travel }
 * Tip: { label, text }
 */
export function parseItinerary(markdown) {
  if (!markdown || typeof markdown !== 'string') return null;
  const days = extractDays(markdown);
  if (days.length === 0) return null;
  const accommodation = extractAccommodation(markdown);
  return { days, accommodation };
}

function extractDays(md) {
  // Split on "### Day N:" markers
  const chunks = md.split(/(?=^### Day \d+:)/m);
  const days = [];

  for (const chunk of chunks) {
    // Match: ### Day 1: 2026-05-15 — Food & Culture Tour
    // OR:    ### Day 1: May 20, 2026
    const dayMatch = chunk.match(/^### Day (\d+):\s*([^\n—–]+?)(?:\s*[—–]\s*(.+?))?$/m);
    if (!dayMatch) continue;

    const number = parseInt(dayMatch[1], 10);
    const date = dayMatch[2].trim();
    const theme = dayMatch[3] ? dayMatch[3].trim() : '';
    const weather = extractWeather(chunk);
    const sections = extractSections(chunk);
    const totalCost = extractDailyCost(chunk);

    if (sections.length > 0 || totalCost) {
      days.push({ number, date, theme, weather, sections, totalCost, tips: [] });
    }
  }

  return days;
}

function extractAccommodation(md) {
  // Matches: ## Accommodation - Recommended hotel: Name
  const headingM = md.match(/^##\s+Accommodation\s*[-–:]\s*(?:Recommended hotel:\s*)?(.+)/im);
  if (!headingM) return null;
  const name = headingM[1].trim();
  // Grab the block until the next ## heading
  const blockStart = md.indexOf(headingM[0]);
  const nextH2 = md.indexOf('\n## ', blockStart + 1);
  const block = nextH2 === -1 ? md.slice(blockStart) : md.slice(blockStart, nextH2);

  const priceM   = block.match(/\*\*Nightly Price:\*\*\s*(.+)/i);
  const locationM = block.match(/\*\*(?:Location|Address):\*\*\s*(.+)/i);
  const whyM     = block.match(/\*\*Why Chosen:\*\*\s*(.+)/i);
  const totalM   = block.match(/\*\*Total for.+?:\*\*\s*(.+)/i);

  return {
    name,
    price: priceM ? priceM[1].trim() : '',
    address: locationM ? locationM[1].trim() : '',
    description: whyM ? whyM[1].trim() : '',
    total: totalM ? totalM[1].trim() : '',
  };
}

function extractWeather(chunk) {
  const m = chunk.match(/- \*\*Weather Note:\*\*\s*(.+)/);
  return m ? m[1].trim() : '';
}

function extractSections(chunk) {
  // Match "#### Section Label (optional time)\n...content..."
  const sectionRe = /####\s+([^\n]+)\n([\s\S]+?)(?=\n####|\n###|\n## |$)/g;
  const sections = [];
  let m;

  while ((m = sectionRe.exec(chunk)) !== null) {
    const rawLabel = m[1].trim();
    // Skip cost/subtotal sections
    if (/subtotal|cost summary|budget/i.test(rawLabel)) continue;

    // Extract time range from parentheses: "Morning Activities (9:00 AM – 12:00 PM)"
    const timeMatch = rawLabel.match(/\(([^)]+)\)/);
    const sectionTime = timeMatch ? timeMatch[1].trim() : '';
    const label = rawLabel.replace(/\s*\([^)]+\)/, '').trim();

    const activities = parseActivities(m[2], sectionTime);
    if (activities.length > 0) {
      const count = sections.filter(s => s.label === label).length;
      const uniqueLabel = count > 0 ? `${label} (${count + 1})` : label;
      sections.push({ label: uniqueLabel, sectionTime, activities });
    }
  }

  return sections;
}

function parseActivities(sectionText, sectionTime) {
  const lines = sectionText.split('\n');
  const activities = [];
  let current = null;

  for (const raw of lines) {
    const line = raw.trimEnd();

    // Numbered activity: "1. **Activity Name**"
    const numberedMatch = line.match(/^\d+\.\s+\*\*(.+?)\*\*\s*$/);
    if (numberedMatch) {
      if (current) activities.push(current);
      current = { time: sectionTime, name: numberedMatch[1].trim(), description: '', address: '', cost: '', travel: '' };
      continue;
    }

    // Numbered activity with trailing text (e.g. "1. **Name** — note")
    const numberedWithTextMatch = line.match(/^\d+\.\s+\*\*(.+?)\*\*/);
    if (numberedWithTextMatch && !line.startsWith('   ') && !line.startsWith('  ')) {
      if (current) activities.push(current);
      current = { time: sectionTime, name: numberedWithTextMatch[1].trim(), description: '', address: '', cost: '', travel: '' };
      continue;
    }

    // Restaurant bullet: "- **Restaurant Name:** Name" or "- **Restaurant:** Name"
    const restaurantMatch = line.match(/^- \*\*Restaurant(?:\s+Name)?:\*\*\s*(.+)/);
    if (restaurantMatch) {
      if (current) activities.push(current);
      current = { time: '', name: restaurantMatch[1].trim(), description: '', address: '', cost: '', travel: '' };
      continue;
    }

    // Simple activity bullet: "- **Activity:** text"
    const activityMatch = line.match(/^- \*\*Activity:\*\*\s*(.+)/);
    if (activityMatch) {
      if (current) activities.push(current);
      current = { time: '', name: activityMatch[1].trim(), description: '', address: '', cost: '', travel: '' };
      continue;
    }

    if (!current) continue;

    // Sub-properties (indented or same-level)
    const sub = line.replace(/^\s+/, '');
    const timeM = sub.match(/^- \*\*Time:\*\*\s*(.+)/i);
    const addrM = sub.match(/^- \*\*Address:\*\*\s*(.+)/);
    const costM = sub.match(/^- \*\*(?:Estimated Cost|Entry Fee):\*\*\s*(.+)/i);
    const travM = sub.match(/^- \*\*Travel:\*\*\s*(.+)/);
    const descM = sub.match(/^- \*\*(?:Cuisine|Explore|Must-Try Dish|Description|Note):\*\*\s*(.+)/i);

    if (timeM)      current.time        = timeM[1].trim();
    else if (addrM) current.address     = addrM[1].trim();
    else if (costM) current.cost        = costM[1].trim();
    else if (travM) current.travel      = travM[1].trim();
    else if (descM) current.description = descM[1].trim();
  }

  if (current) activities.push(current);
  return activities;
}

function extractDailyCost(chunk) {
  // Matches: **Total: 630,000 VND (~27.5 USD)**
  const m = chunk.match(/\*\*Total:\s*([^*]+?)\*\*/);
  return m ? m[1].trim() : '';
}
