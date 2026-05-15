import { getStoredToken } from '../hooks/useAuth';

function authHeaders() {
  const token = getStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function sendChatMessage(messages, itinerary = null, sessionId = null) {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ messages, itinerary, session_id: sessionId }),
  });
  if (!res.ok) throw new Error(`Chat API error ${res.status}`);
  return res.json();
}

export async function startPlanning(tripId, tripInfo) {
  const res = await fetch('/api/plan/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ trip_id: tripId, trip_info: tripInfo }),
  });
  if (!res.ok) throw new Error(`Plan API error ${res.status}`);
  return res.json();
}

/**
 * Subscribe to SSE planning events. Returns a cleanup function.
 */
export function streamPlanning(tripId, onEvent) {
  const es = new EventSource(`/api/plan/${tripId}/stream`);
  es.onmessage = (e) => {
    const data = JSON.parse(e.data);
    onEvent(data);
    if (data.type === 'complete' || data.type === 'error') {
      es.close();
    }
  };
  es.onerror = () => {
    onEvent({ type: 'error', message: 'Connection to server lost' });
    es.close();
  };
  return () => es.close();
}

export function getDownloadUrl(tripId) {
  return `/api/plan/${tripId}/download/zip`;
}

export function getPdfUrl(tripId) {
  return `/api/plan/${tripId}/download/pdf`;
}

export async function getPlacePhoto(name) {
  try {
    const res = await fetch(`/api/photos?q=${encodeURIComponent(name)}`);
    if (!res.ok) return null;
    const data = await res.json();
    return data.url || null;
  } catch {
    return null;
  }
}

/**
 * Start a modification job for an existing plan.
 */
export async function startModification(tripId, currentItineraryJson, modification, tripContext = null) {
  const res = await fetch(`/api/plan/${tripId}/modify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({
      current_itinerary_json: currentItineraryJson,
      modification,
      trip_context: tripContext,
    }),
  });
  if (!res.ok) throw new Error(`Modify API error ${res.status}`);
  return res.json();
}

/**
 * Subscribe to SSE modification events. Returns a cleanup function.
 */
export function streamModification(tripId, modifyId, onEvent) {
  const es = new EventSource(`/api/plan/${tripId}/modify/${modifyId}/stream`);
  es.onmessage = (e) => {
    const data = JSON.parse(e.data);
    onEvent(data);
    if (data.type === 'complete' || data.type === 'error') es.close();
  };
  es.onerror = () => {
    onEvent({ type: 'error', message: 'Connection lost during modification' });
    es.close();
  };
  return () => es.close();
}
