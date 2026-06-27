import { useEffect, useRef, useState } from 'react';
import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';

const MAPBOX_TOKEN  = process.env.REACT_APP_MAPBOX_TOKEN;
const GOONG_MAP_KEY = process.env.REACT_APP_GOONG_MAP_KEY;
const GOONG_API_KEY = process.env.REACT_APP_GOONG_API_KEY;

// One color per day (cycles if > 7 days)
const DAY_COLORS = [
  '#e05c4b', '#4b8fe0', '#4bbf7a', '#e0a94b',
  '#9b59b6', '#1abc9c', '#e67e22',
];

// ── Data extraction ──────────────────────────────────────────────────────────

/**
 * Returns [ { dayNumber, label, places: [{name, coords, query}] }, ... ]
 * coords = [lng, lat] if backend wrote validated lat/lng → no geocoding needed.
 * coords = null       → must geocode via query string.
 * Accommodation prepended to day 1.
 */
function extractDays(itineraryJson, destination) {
  const toCoords = (lat, lng) =>
    lat != null && lng != null ? [lng, lat] : null;

  const fallbackQuery = (name, address) =>
    address?.trim() ? address.trim() : destination ? `${name}, ${destination}` : name;

  // Section labels that indicate transit descriptions, not mappable places
  const TRANSIT_LABELS = /transport|transit|di chuy[eể]n|ph[uư][oơ]ng ti[eệ]n/i;

  const days = (itineraryJson.days ?? []).map((day) => {
    const seen = new Set();
    const places = [];
    for (const section of day.sections ?? []) {
      const isTransitSection = TRANSIT_LABELS.test(section.label ?? '');
      for (const act of section.activities ?? []) {
        if (!act.name || seen.has(act.name)) continue;
        // Skip transit-section activities that have no specific place URL
        // (they're travel descriptions, not locations). Keep if google_maps_url
        // present (e.g. a specific airport terminal).
        if (isTransitSection && !act.google_maps_url) continue;
        seen.add(act.name);
        places.push({
          name: act.name,
          coords: toCoords(act.lat, act.lng),
          query: fallbackQuery(act.name, act.address),
          google_maps_url: act.google_maps_url || null,
          address: act.address || null,
        });
      }
    }
    return { dayNumber: day.number, label: `Day ${day.number}`, places };
  });

  // Prepend accommodation to day 1
  if (itineraryJson.accommodation?.name && days.length > 0) {
    const { name, address, lat, lng } = itineraryJson.accommodation;
    days[0].places.unshift({
      name,
      coords: toCoords(lat, lng),
      query: fallbackQuery(name, address),
      google_maps_url: itineraryJson.accommodation.google_maps_url || null,
      address: address || null,
      url: itineraryJson.accommodation.url || null,
      isHotel: true,
    });
  }

  return days.filter(d => d.places.length > 0);
}

// ── Geocoding ────────────────────────────────────────────────────────────────

async function geocodeQuery(query) {
  if (!GOONG_API_KEY) return null;
  try {
    const res = await fetch(
      `https://rsapi.goong.io/geocode?address=${encodeURIComponent(query)}&api_key=${GOONG_API_KEY}`
    );
    if (!res.ok) return null;
    const data = await res.json();
    const loc = data.results?.[0]?.geometry?.location;
    return loc ? [loc.lng, loc.lat] : null;
  } catch { return null; }
}

/**
 * Geocode with fallback: try full query first, then name-only + destination.
 * Returns { coords, usedFallback }.
 */
async function geocodeWithFallback(name, query, destination) {
  const coords = await geocodeQuery(query);
  if (coords) return { coords, usedFallback: false };

  // Fallback: strip address detail, try just name + destination
  if (query !== name) {
    const fallback = destination ? `${name}, ${destination}` : name;
    const coords2 = await geocodeQuery(fallback);
    if (coords2) return { coords: coords2, usedFallback: true };
  }
  return { coords: null, usedFallback: false };
}

// ── Routing ──────────────────────────────────────────────────────────────────

/** Decode Google/Goong encoded polyline → [[lng, lat], ...] */
function decodePolyline(encoded) {
  const coords = [];
  let i = 0, lat = 0, lng = 0;
  while (i < encoded.length) {
    let shift = 0, result = 0, b;
    do { b = encoded.charCodeAt(i++) - 63; result |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
    lat += result & 1 ? ~(result >> 1) : result >> 1;
    shift = result = 0;
    do { b = encoded.charCodeAt(i++) - 63; result |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
    lng += result & 1 ? ~(result >> 1) : result >> 1;
    coords.push([lng / 1e5, lat / 1e5]); // [lng, lat] for mapboxgl
  }
  return coords;
}

/**
 * Fetch Goong Direction route for an ordered list of [lng, lat] coords.
 * Returns [[lng,lat],...] decoded polyline, or null on failure.
 */
async function fetchRoute(coords) {
  if (!GOONG_API_KEY || coords.length < 2) return null;
  try {
    const toLatLng = ([lng, lat]) => `${lat},${lng}`;
    const origin      = toLatLng(coords[0]);
    const destination = toLatLng(coords[coords.length - 1]);
    const waypoints   = coords.slice(1, -1).map(toLatLng).join('|');

    let url = `https://rsapi.goong.io/Direction?origin=${origin}&destination=${destination}&vehicle=car&api_key=${GOONG_API_KEY}`;
    if (waypoints) url += `&waypoints=${encodeURIComponent(waypoints)}`;

    const res = await fetch(url);
    if (!res.ok) return null;
    const data = await res.json();
    const encoded = data.routes?.[0]?.overview_polyline?.points;
    return encoded ? decodePolyline(encoded) : null;
  } catch { return null; }
}

// ── Component ────────────────────────────────────────────────────────────────

export default function MapView({ itineraryJson, destination }) {
  const containerRef  = useRef(null);
  const mapRef        = useRef(null);
  const [missingPlaces, setMissingPlaces] = useState([]);

  useEffect(() => {
    if (!containerRef.current || !MAPBOX_TOKEN || !GOONG_MAP_KEY) return;

    mapboxgl.accessToken = MAPBOX_TOKEN;
    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: `https://tiles.goong.io/assets/goong_map_web.json?api_key=${GOONG_MAP_KEY}`,
      zoom: 11,
      center: [108.4382, 11.9465],
    });
    map.addControl(new mapboxgl.NavigationControl(), 'top-right');
    mapRef.current = map;

    map.on('styleimagemissing', (e) => {
      map.addImage(e.id, { width: 1, height: 1, data: new Uint8Array(4) });
    });

    map.on('load', async () => {
      if (!itineraryJson) return;

      const days = extractDays(itineraryJson, destination);
      if (days.length === 0) return;

      // Only geocode places missing backend-validated coords
      const allPlaces = days.flatMap(d => d.places);
      const needsGeocode = allPlaces.map(p => !p.coords);
      const geoResults = await Promise.allSettled(
        allPlaces.map((p, i) => needsGeocode[i]
          ? geocodeWithFallback(p.name, p.query, destination)
          : Promise.resolve({ coords: p.coords, usedFallback: false })
        )
      );

      const prevalidated = allPlaces.filter(p => p.coords).length;
      if (prevalidated > 0) console.log(`[MapView] ${prevalidated}/${allPlaces.length} coords from backend (no geocoding needed)`);

      const failed = [];
      let idx = 0;
      const dayMarkers = days.map(day => ({
        ...day,
        markers: day.places.map(place => {
          const r = geoResults[idx++];
          const { coords, usedFallback } = r.status === 'fulfilled' ? r.value : { coords: null, usedFallback: false };
          if (coords) {
            if (usedFallback) console.warn(`⚠️ fallback geocode "${place.name}"`);
            else if (!place.coords) console.log(`✅ geocoded "${place.name}"`, coords);
          } else {
            console.warn(`❌ not found: "${place.name}" | query: "${place.query}"`);
            failed.push(place.name);
          }
          return { ...place, coords };
        }).filter(m => m.coords),
      })).filter(d => d.markers.length > 0);

      setMissingPlaces(failed);

      const allMarkers = dayMarkers.flatMap(d => d.markers);
      if (allMarkers.length === 0) return;

      // Draw route lines per day
      for (const [di, day] of dayMarkers.entries()) {
        const color   = DAY_COLORS[di % DAY_COLORS.length];
        const coords  = day.markers.map(m => m.coords);
        const sourceId = `route-${di}`;

        // Try actual road route, fall back to straight line
        const routeCoords = coords.length >= 2
          ? (await fetchRoute(coords)) ?? coords
          : coords;

        map.addSource(sourceId, {
          type: 'geojson',
          data: {
            type: 'Feature',
            geometry: { type: 'LineString', coordinates: routeCoords },
          },
        });
        map.addLayer({
          id: `route-line-${di}`,
          type: 'line',
          source: sourceId,
          layout: { 'line-join': 'round', 'line-cap': 'round' },
          paint: {
            'line-color': color,
            'line-width': 3,
            'line-opacity': 0.8,
          },
        });
      }

      // Draw numbered markers
      let globalIdx = 0;
      for (const [di, day] of dayMarkers.entries()) {
        const color = DAY_COLORS[di % DAY_COLORS.length];
        for (const marker of day.markers) {
          const el = document.createElement('div');

          const fallbackMapsUrl = marker.coords
            ? `https://www.google.com/maps?q=${marker.coords[1]},${marker.coords[0]}`
            : marker.address
              ? `https://www.google.com/maps/search/${encodeURIComponent(marker.address)}`
              : `https://www.google.com/maps/search/${encodeURIComponent(marker.name)}`;

          if (marker.isHotel) {
            // Hotel marker — rounded square, house icon, Booking link in popup
            const bookingUrl = marker.url || null;
            const mapsUrl = marker.google_maps_url || fallbackMapsUrl;
            el.style.cssText = `
              width: 30px; height: 30px;
              background: #fff;
              border: 2.5px solid ${color};
              border-radius: 4px;
              display: flex; align-items: center; justify-content: center;
              font-size: 15px;
              cursor: pointer;
              box-shadow: 0 2px 6px rgba(0,0,0,0.45);
            `;
            el.textContent = '🏨';
            el.title = marker.name;
            el.addEventListener('click', (e) => {
              e.stopPropagation();
              window.open(bookingUrl || mapsUrl, '_blank', 'noopener,noreferrer');
            });

            const linkHtml = bookingUrl
              ? `<a href="${bookingUrl}" target="_blank" rel="noopener noreferrer"
                   style="color:${color};font-weight:700;text-decoration:none;"
                   onmouseover="this.style.textDecoration='underline'"
                   onmouseout="this.style.textDecoration='none'">
                   Book on Booking.com ↗
                 </a>`
              : `<a href="${mapsUrl}" target="_blank" rel="noopener noreferrer"
                   style="color:${color};font-weight:700;text-decoration:none;">
                   ${marker.name} ↗
                 </a>`;

            new mapboxgl.Marker({ element: el })
              .setLngLat(marker.coords)
              .setPopup(
                new mapboxgl.Popup({ offset: 16, closeButton: false })
                  .setHTML(`
                    <div style="font-size:0.8rem;line-height:1.6">
                      <span style="color:${color};font-weight:600">🏨 Hotel</span><br/>
                      <strong>${marker.name}</strong>
                      ${marker.address ? `<br/><span style="opacity:0.7;font-size:0.72rem">${marker.address}</span>` : ''}
                      <br/>${linkHtml}
                    </div>
                  `)
              )
              .addTo(map);

          } else {
            // Activity marker — colored circle with number
            const num = ++globalIdx;
            const mapsUrl = marker.google_maps_url || fallbackMapsUrl;
            el.style.cssText = `
              width: 26px; height: 26px;
              background: ${color};
              border: 2px solid #fff;
              border-radius: 50%;
              display: flex; align-items: center; justify-content: center;
              font-size: 11px; font-weight: 700; color: #fff;
              cursor: pointer;
              box-shadow: 0 2px 6px rgba(0,0,0,0.45);
            `;
            el.textContent = num;
            el.title = marker.name;
            el.addEventListener('click', (e) => {
              e.stopPropagation();
              window.open(mapsUrl, '_blank', 'noopener,noreferrer');
            });

            new mapboxgl.Marker({ element: el })
              .setLngLat(marker.coords)
              .setPopup(
                new mapboxgl.Popup({ offset: 14, closeButton: false })
                  .setHTML(`
                    <div style="font-size:0.8rem;line-height:1.4">
                      <span style="color:${color};font-weight:600">${day.label}</span><br/>
                      <a href="${mapsUrl}" target="_blank" rel="noopener noreferrer"
                         style="color:inherit;font-weight:700;text-decoration:none;"
                         onmouseover="this.style.textDecoration='underline'"
                         onmouseout="this.style.textDecoration='none'">
                        ${marker.name} ↗
                      </a>
                      ${marker.address ? `<br/><span style="opacity:0.7;font-size:0.72rem">${marker.address}</span>` : ''}
                    </div>
                  `)
              )
              .addTo(map);
          }
        }
      }

      // Fit bounds to all markers
      if (allMarkers.length > 1) {
        const bounds = allMarkers.reduce(
          (b, m) => b.extend(m.coords),
          new mapboxgl.LngLatBounds(allMarkers[0].coords, allMarkers[0].coords)
        );
        map.fitBounds(bounds, { padding: 60, maxZoom: 14 });
      } else {
        map.flyTo({ center: allMarkers[0].coords, zoom: 14 });
      }
    });

    return () => { map.remove(); mapRef.current = null; };
  }, [itineraryJson, destination]);

  if (!MAPBOX_TOKEN || !GOONG_MAP_KEY) {
    return (
      <div className="map-placeholder">
        Map unavailable. Set REACT_APP_MAPBOX_TOKEN and REACT_APP_GOONG_MAP_KEY in app/.env
      </div>
    );
  }

  return (
    <div>
      <div ref={containerRef} className="map-container" style={{ height: '380px' }} />
      {missingPlaces.length > 0 && (
        <div style={{
          marginTop: 8,
          padding: '6px 10px',
          background: 'rgba(224,92,75,0.12)',
          border: '1px solid rgba(224,92,75,0.35)',
          borderRadius: 6,
          fontSize: '0.75rem',
          color: 'var(--text-muted, #aaa)',
        }}>
          ⚠️ Could not locate on map: {missingPlaces.join(' · ')}
        </div>
      )}
    </div>
  );
}
