/**
 * Parse a CrewAI markdown itinerary string into structured TripData.
 *
 * @param {string} markdown
 * @returns {{ days: Day[], accommodation: Accommodation|null } | null}
 *
 * Day: { number, date, theme, weather, sections: Section[], totalCost, tips: [] }
 * Section: { label, sectionTime, activities: Activity[] }
 * Activity: { time, name, description, address, cost, travel }
 */
export function parseItinerary(markdown) {
  if (!markdown || typeof markdown !== 'string') return null;
  const md = markdown.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const days = extractDays(md);
  if (days.length === 0) return null;
  const accommodation = extractAccommodation(md);
  return { days, accommodation };
}

function extractDays(md) {
  const chunks = md.split(/(?=^### Day \d+:)/m);
  const days = [];
  for (const chunk of chunks) {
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

function extractWeather(chunk) {
  // Handles **Weather Note**: and **Weather Note:**
  const m = chunk.match(/\*\*Weather Note\*\*:\s*(.+)/) ||
            chunk.match(/\*\*Weather Note:\*\*\s*(.+)/);
  return m ? m[1].trim() : '';
}

function extractSections(chunk) {
  const sectionRe = /####\s+([^\n]+)\n([\s\S]+?)(?=\n####|\n###|\n## |$)/g;
  const sections = [];
  let m;
  while ((m = sectionRe.exec(chunk)) !== null) {
    const rawLabel = m[1].trim();
    if (/subtotal|cost summary|budget/i.test(rawLabel)) continue;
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

// Time-like prefix: "9:00 AM", "9:00 AM – 12:00 PM", "12:30 PM"
const TIME_RE = /^(\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*[-–]\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)?)\s*[-–:]\s*(.+)$/i;

function splitTimeName(raw, fallback) {
  const m = raw.match(TIME_RE);
  if (m) return { time: m[1].trim(), name: m[2].trim() };
  return { time: fallback || '', name: raw.trim() };
}

function blank(time, name) {
  return { time, name, description: '', address: '', cost: '', travel: '' };
}

// Sub-property key → field mapping. Handles **Key**: and **Key:**
const PROP_RE = /^- \*\*([^*]+?)\*\*:?\s*(.*)/;

function applyProp(obj, key, val) {
  const k = key.toLowerCase().trim();
  if (/^address/.test(k))                                  obj.address     = val;
  else if (/estimated cost|entry fee/.test(k))             obj.cost        = val;
  else if (/^travel/.test(k))                              obj.travel      = val;
  else if (/cuisine|explore|must-try|note|description|why|highlight|rationale/.test(k))
                                                            obj.description = val;
}

function parseActivities(sectionText, sectionTime) {
  const lines = sectionText.split('\n');
  const activities = [];
  let current = null;

  for (const raw of lines) {
    const line = raw.trimEnd();
    const isIndented = line.startsWith('  ') || line.startsWith('\t');

    // ── Numbered activity: "1. **Name**" ────────────────────────────────────
    if (!isIndented && /^\d+\.\s+\*\*/.test(line)) {
      const nm = line.match(/^\d+\.\s+\*\*(.+?)\*\*/);
      if (nm) {
        if (current) activities.push(current);
        const { time, name } = splitTimeName(nm[1].trim(), sectionTime);
        current = blank(time, name);
        continue;
      }
    }

    // ── Top-level bold bullet (not indented) ─────────────────────────────────
    if (!isIndented && line.startsWith('- **')) {
      // "- **Key**: value" or "- **Key:** value"
      const pm = line.match(/^- \*\*([^*]+?)\*\*:?\s*(.*)/);
      if (pm) {
        const key = pm[1].trim();
        const val = pm[2].trim();

        // Known sub-property? Attach to current.
        const k = key.toLowerCase();
        if (current && /^(address|entry fee|estimated cost|travel|cuisine|explore|must-try|description|note|why|highlight|estimated visit|nightly|total for)/.test(k)) {
          applyProp(current, key, val);
          continue;
        }

        // Restaurant/Activity/named shorthand
        if (/^(restaurant|activity|place|stop|option)$/i.test(key)) {
          if (current) activities.push(current);
          current = blank('', val);
          continue;
        }

        // Could be "- **9:00 AM - Name**" with no trailing value
        const { time, name } = splitTimeName(key, sectionTime);
        if (time) {
          if (current) activities.push(current);
          current = blank(time, name || val);
          continue;
        }

        // Val present and looks like content: "- **Restaurant Name**: ..."
        if (val) {
          if (current) activities.push(current);
          // key is the label, val is description/name
          const { time: t, name: n } = splitTimeName(val, sectionTime);
          current = blank(t, n || val);
          current.description = '';
          continue;
        }

        // Plain "- **Name**" with no value
        if (current) activities.push(current);
        current = blank(sectionTime, key);
        continue;
      }
    }

    // ── Indented sub-properties ───────────────────────────────────────────────
    if (current && isIndented) {
      const pm = line.trimStart().match(PROP_RE);
      if (pm) applyProp(current, pm[1].trim(), pm[2].trim());
    }
  }

  if (current) activities.push(current);
  return activities.filter(a => a.name);
}

function extractDailyCost(chunk) {
  const m = chunk.match(/\*\*Total(?:[^*]{0,30}?):\s*([^*\n]+?)\*\*/) ||
            chunk.match(/Total(?:\s+Daily)?\s+Cost[:\s]+([^\n*]+)/i);
  return m ? m[1].trim() : '';
}

function extractAccommodation(md) {
  const headM = md.match(/^##\s+Accommodation(?:\s*[-–:]\s*(?:Recommended hotel:\s*)?(.+))?\s*$/im);
  if (!headM) return null;
  const blockStart = md.indexOf(headM[0]);
  const nextH2 = md.indexOf('\n## ', blockStart + 1);
  const block = nextH2 === -1 ? md.slice(blockStart) : md.slice(blockStart, nextH2);

  // Name: from heading or first **bold** line in block
  let name = headM[1]?.trim() || '';
  if (!name) {
    const nm = block.match(/\*\*Hotel Name\*\*:?\s*(.+)/) ||
               block.match(/\*\*Hotel Name:\*\*\s*(.+)/) ||
               block.match(/^\*\*([^*\n]+)\*\*\s*$/m);
    name = nm ? nm[1].trim() : '';
  }
  if (!name) return null;

  const get = (...res) => { for (const re of res) { const m = block.match(re); if (m) return m[1].trim(); } return ''; };
  return {
    name,
    price:       get(/\*\*Nightly (?:Rate|Price)\*\*:?\s*(.+)/, /\*\*Nightly (?:Rate|Price):\*\*\s*(.+)/),
    address:     get(/\*\*(?:Location|Address)\*\*:?\s*(.+)/, /\*\*(?:Location|Address):\*\*\s*(.+)/),
    description: get(/\*\*Why (?:Chosen|chosen)\*\*:?\s*(.+)/, /\*\*Why (?:Chosen|chosen):\*\*\s*(.+)/),
    total:       get(/\*\*Total for[^*]+\*\*:?\s*(.+)/, /\*\*Total for[^*]+:\*\*\s*(.+)/),
  };
}