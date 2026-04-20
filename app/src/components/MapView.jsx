import { useEffect, useRef } from 'react';
import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';

const MAPBOX_TOKEN = process.env.REACT_APP_MAPBOX_TOKEN;
const GOONG_MAP_KEY = process.env.REACT_APP_GOONG_MAP_KEY;
const GOONG_API_KEY = process.env.REACT_APP_GOONG_API_KEY;

function extractLocationNames(markdown) {
  const pattern = /\*\*([^*]{4,60})\*\*/g;
  const candidates = [...markdown.matchAll(pattern)].map(m => m[1]);
  const placeWords = /lake|temple|museum|market|bay|beach|park|palace|tower|square|cathedral|church|pagoda|falls|street|district|quarter|bridge|garden|đình|chùa|hồ|phố|làng|đảo|vịnh|núi|bãi|cầu|vườn/i;
  const unique = [...new Set(candidates)];
  return unique.filter(n => placeWords.test(n) || n.split(' ').length >= 2).slice(0, 12);
}

async function geocodeLocation(name) {
  if (!GOONG_API_KEY) return null;
  try {
    const url = `https://rsapi.goong.io/geocode?address=${encodeURIComponent(name)}&api_key=${GOONG_API_KEY}`;
    const res = await fetch(url);
    if (!res.ok) return null;
    const data = await res.json();
    const loc = data.results?.[0]?.geometry?.location;
    return loc ? [loc.lng, loc.lat] : null;
  } catch {
    return null;
  }
}

export default function MapView({ itinerary }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || !MAPBOX_TOKEN || !GOONG_MAP_KEY) return;

    mapboxgl.accessToken = MAPBOX_TOKEN;
    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: `https://tiles.goong.io/assets/goong_map_web.json?api_key=${GOONG_MAP_KEY}`,
      zoom: 11,
      center: [105.8542, 21.0285],
    });
    map.addControl(new mapboxgl.NavigationControl(), 'top-right');
    mapRef.current = map;

    map.on('load', async () => {
      if (!itinerary) return;
      const names = extractLocationNames(itinerary);
      const results = await Promise.allSettled(names.map(name => geocodeLocation(name)));

      const validMarkers = results
        .map((r, i) => ({ coords: r.status === 'fulfilled' ? r.value : null, name: names[i] }))
        .filter(({ coords }) => coords !== null);

      validMarkers.forEach(({ coords, name }) => {
        new mapboxgl.Marker({ color: '#2E7D32' })
          .setLngLat(coords)
          .setPopup(new mapboxgl.Popup({ offset: 25 }).setText(name))
          .addTo(map);
      });

      if (validMarkers.length > 1) {
        const bounds = validMarkers.reduce(
          (b, { coords }) => b.extend(coords),
          new mapboxgl.LngLatBounds(validMarkers[0].coords, validMarkers[0].coords)
        );
        map.fitBounds(bounds, { padding: 48 });
      } else if (validMarkers.length === 1) {
        map.flyTo({ center: validMarkers[0].coords, zoom: 13 });
      }
    });

    return () => { map.remove(); mapRef.current = null; };
  }, [itinerary]);

  if (!MAPBOX_TOKEN || !GOONG_MAP_KEY) {
    return (
      <div className="map-placeholder">
        Map unavailable.<br />Set REACT_APP_MAPBOX_TOKEN and REACT_APP_GOONG_MAP_KEY in app/.env
      </div>
    );
  }

  return <div ref={containerRef} className="map-container" style={{ height: '380px' }} />;
}
