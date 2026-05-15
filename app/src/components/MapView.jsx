import { useEffect, useRef } from 'react';
import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';

const MAPBOX_TOKEN = process.env.REACT_APP_MAPBOX_TOKEN;
const GOONG_MAP_KEY = process.env.REACT_APP_GOONG_MAP_KEY;
const GOONG_API_KEY = process.env.REACT_APP_GOONG_API_KEY;

// Only keywords that unambiguously indicate a physical place.
// Time strings, cost ranges, and generic headings contain none of these.
const PLACE_KEYWORDS = /\b(lake|temple|museum|market|bay|beach|park|palace|tower|square|cathedral|church|pagoda|waterfall|falls|street|district|quarter|bridge|garden|cave|mountain|island|village|resort|monastery|shrine|port|station|gate|fort|castle|valley|forest|national\s+park|botanical|hot\s+spring|night\s+market|old\s+town|old\s+quarter|hotel|inn|hostel|homestay|restaurant|café|cafe|bistro|eatery|grill|hồ|chùa|đình|phố|làng|đảo|vịnh|núi|bãi|cầu|vườn|thác|hang|suối|biển|rừng|thành|khách\s+sạn|nhà\s+hàng|quán)\b/i;

// Patterns that look like times, costs, ordinals or generic headings — reject these even if
// they accidentally contain a place keyword (e.g. "Day 1: Market Overview" — we'd want it,
// but the day-header filter below catches it first).
const REJECT_PATTERNS = [
  /\d+[:.]\d+/,                              // time: 8:00, 8.30
  /\d+\s*(am|pm)/i,                          // time: 8am, 11 PM
  /^(morning|afternoon|evening|night|noon|midnight)$/i, // generic time-of-day
  /^day\s+\d+/i,                             // day headers: Day 1, Day 2
  /[$€£¥~]/,                                 // cost ranges
  /\d+\s*[-–]\s*\d+/,                        // numeric ranges: 8-11, 100-200
  /^(breakfast|lunch|dinner|meal|food|drink|beverage)$/i, // meal labels
  /^(arrival|departure|check.?in|check.?out|transfer|overview|highlights?|summary|note|tip|budget|total|itinerary|activities)$/i,
];

function extractLocationNames(markdown) {
  const boldPattern = /\*\*([^*]{3,70})\*\*/g;
  const seen = new Set();
  const results = [];

  for (const match of markdown.matchAll(boldPattern)) {
    const text = match[1].trim();

    // Must contain at least one unambiguous place-type keyword
    if (!PLACE_KEYWORDS.test(text)) continue;

    // Reject anything that looks like a time, cost, or generic heading
    if (REJECT_PATTERNS.some(re => re.test(text))) continue;

    if (!seen.has(text)) {
      seen.add(text);
      results.push(text);
    }
  }

  return results.slice(0, 15);
}

// Append the destination city so the geocoder has context:
// "Xuan Huong Lake" → "Xuan Huong Lake, Da Lat" → correct pin.
async function geocodeLocation(name, destination) {
  if (!GOONG_API_KEY) return null;
  const query = destination ? `${name}, ${destination}` : name;
  try {
    const url = `https://rsapi.goong.io/geocode?address=${encodeURIComponent(query)}&api_key=${GOONG_API_KEY}`;
    const res = await fetch(url);
    if (!res.ok) return null;
    const data = await res.json();
    const loc = data.results?.[0]?.geometry?.location;
    return loc ? [loc.lng, loc.lat] : null;
  } catch {
    return null;
  }
}

export default function MapView({ itinerary, destination }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || !MAPBOX_TOKEN || !GOONG_MAP_KEY) return;

    mapboxgl.accessToken = MAPBOX_TOKEN;
    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: `https://tiles.goong.io/assets/goong_map_web.json?api_key=${GOONG_MAP_KEY}`,
      zoom: 11,
      center: [108.4382, 11.9465], // Da Lat as neutral Vietnam default (more central)
    });
    map.addControl(new mapboxgl.NavigationControl(), 'top-right');
    mapRef.current = map;

    map.on('styleimagemissing', (e) => {
      // Goong tile style references sprite icons not in their sheet — add a
      // transparent 1×1 placeholder so MapLibre stops logging warnings.
      map.addImage(e.id, { width: 1, height: 1, data: new Uint8Array(4) });
    });

    map.on('load', async () => {
      if (!itinerary) return;

      const names = extractLocationNames(itinerary);

      if (names.length === 0) return;

      const results = await Promise.allSettled(
        names.map(name => geocodeLocation(name, destination))
      );

      const validMarkers = results
        .map((r, i) => ({
          coords: r.status === 'fulfilled' ? r.value : null,
          name: names[i],
        }))
        .filter(({ coords }) => coords !== null);

      validMarkers.forEach(({ coords, name }, idx) => {
        const el = document.createElement('div');
        el.className = 'map-marker';
        el.style.cssText = `
          width: 28px; height: 28px;
          background: var(--gold, #c9983e);
          border: 2px solid rgba(255,255,255,0.25);
          border-radius: 50% 50% 50% 0;
          transform: rotate(-45deg);
          cursor: pointer;
          box-shadow: 0 2px 8px rgba(0,0,0,0.4);
        `;

        new mapboxgl.Marker({ element: el, anchor: 'bottom-left' })
          .setLngLat(coords)
          .setPopup(
            new mapboxgl.Popup({ offset: 25, closeButton: false })
              .setHTML(`<strong style="font-size:0.85rem">${name}</strong>`)
          )
          .addTo(map);
      });

      if (validMarkers.length > 1) {
        const bounds = validMarkers.reduce(
          (b, { coords }) => b.extend(coords),
          new mapboxgl.LngLatBounds(validMarkers[0].coords, validMarkers[0].coords)
        );
        map.fitBounds(bounds, { padding: 52, maxZoom: 14 });
      } else if (validMarkers.length === 1) {
        map.flyTo({ center: validMarkers[0].coords, zoom: 14 });
      }
    });

    return () => { map.remove(); mapRef.current = null; };
  }, [itinerary, destination]);

  if (!MAPBOX_TOKEN || !GOONG_MAP_KEY) {
    return (
      <div className="map-placeholder">
        Map unavailable.<br />Set REACT_APP_MAPBOX_TOKEN and REACT_APP_GOONG_MAP_KEY in app/.env
      </div>
    );
  }

  return <div ref={containerRef} className="map-container" style={{ height: '380px' }} />;
}
