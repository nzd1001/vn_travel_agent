/**
 * Parse a CrewAI markdown itinerary string into structured TripData.
 *
 * @param {string} markdown
 * @returns {{ destination: string, days: Day[] } | null} null if unparseable
 *
 * Day: { number, date, weather, sections: Section[], totalCost, tips: Tip[] }
 * Section: { label, activities: Activity[] }
 * Activity: { time, name, description, address, cost, travel }
 * Tip: { label, text }
 */
export function parseItinerary(markdown) {
  if (!markdown || typeof markdown !== 'string') return null;
  const destination = extractDestination(markdown);
  const days = extractDays(markdown);
  if (days.length === 0) return null;
  return { destination, days };
}

function extractDestination(md) {
  const m = md.match(/###\s+Detailed Itinerary for\s+(.+)/);
  return m ? m[1].trim() : '';
}

function extractDays(md) {
  const chunks = md.split(/(?=\*\*Day \d+:)/);
  const days = [];
  for (const chunk of chunks) {
    const dayMatch = chunk.match(/^\*\*Day (\d+):\s*([^*]+)\*\*/);
    if (!dayMatch) continue;
    const number = parseInt(dayMatch[1], 10);
    const date = dayMatch[2].trim();
    const weather = extractWeather(chunk);
    const sections = extractSections(chunk);
    const totalCost = extractDailyCost(chunk);
    const tips = extractTips(chunk);
    if (sections.length > 0 || totalCost || tips.length > 0) {
      days.push({ number, date, weather, sections, totalCost, tips });
    }
  }
  return days;
}

function extractWeather(chunk) {
  const m = chunk.match(/\*\*Weather Note:\*\*\s*(.+?)(?=\n####|\n\n)/s);
  return m ? m[1].replace(/\s+/g, ' ').trim() : '';
}

function extractSections(chunk) {
  const sectionRe = /####\s+([^\n:]+?):\s*\n([\s\S]+?)(?=\n####|\n###|$)/g;
  const sections = [];
  let m;
  while ((m = sectionRe.exec(chunk)) !== null) {
    const label = m[1].trim();
    if (/cost breakdown/i.test(label)) continue;
    const activities = parseActivities(m[2]);
    if (activities.length > 0) {
      const count = sections.filter(s => s.label === label).length;
      const uniqueLabel = count > 0 ? `${label} (${count + 1})` : label;
      sections.push({ label: uniqueLabel, activities });
    }
  }
  return sections;
}

function parseActivities(sectionText) {
  const lines = sectionText.split('\n');
  const activities = [];
  let current = null;

  for (const raw of lines) {
    const line = raw.trimEnd();
    // Top-level bullet (not indented): "- **TIME:** ... **Venue**"
    // Note: the colon is INSIDE the bold markers: **TIME:**
    const topMatch = line.match(/^- \*\*([^*]+):\*\*\s*([\s\S]*)/);
    if (topMatch && !line.startsWith('  ') && !line.startsWith('\t')) {
      if (current) activities.push(current);
      const time = topMatch[1].trim();
      const rest = topMatch[2].trim();
      const nameMatch = rest.match(/\*\*([^*]+)\*\*\s*$/);
      current = {
        time,
        name: nameMatch ? nameMatch[1].trim() : stripMarkdown(rest),
        description: '',
        address: '',
        cost: '',
        travel: '',
      };
      continue;
    }

    if (!current) continue;
    const sub = line.replace(/^\s+/, '');
    const descM  = sub.match(/^- (?:Description|Cuisine|Note):\s*(.+)/i);
    const addrM  = sub.match(/^- Address:\s*(.+)/i);
    const costM  = sub.match(/^- \*{0,2}Estimated Cost:?\*{0,2}\s*(.+)/i);
    const travM  = sub.match(/^- \*{0,2}Travel[^:]*:\*{0,2}\s*(.+)/i);
    if (descM)      current.description = descM[1].trim();
    else if (addrM) current.address     = addrM[1].trim();
    else if (costM) current.cost        = costM[1].trim();
    else if (travM) current.travel      = travM[1].trim();
  }

  if (current) activities.push(current);
  return activities;
}

function extractDailyCost(chunk) {
  const m = chunk.match(/\*\*Total Estimated Daily Cost:\*\*\s*(\S+)/);
  return m ? m[1].trim() : '';
}

function extractTips(chunk) {
  const block = chunk.match(/###\s+Practical Tips:([\s\S]+?)(?=###|$)/);
  if (!block) return [];
  const tips = [];
  const re = /- \*\*([^*]+):\*\*\s*(.+)/g;
  let m;
  while ((m = re.exec(block[1])) !== null) {
    tips.push({ label: m[1].trim(), text: m[2].trim() });
  }
  return tips;
}

function stripMarkdown(str) {
  return str.replace(/\*\*/g, '').replace(/\*/g, '').trim();
}
