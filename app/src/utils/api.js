import { getStoredToken } from '../hooks/useAuth';

function authHeaders() {
  const token = getStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function sendChatMessage(messages, itinerary = null, sessionId = null, tripId = null) {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ messages, itinerary, session_id: sessionId, trip_id: tripId }),
  });
  if (!res.ok) throw new Error(`Chat API error ${res.status}`);
  return res.json();
}

export async function getSession(sessionId) {
  const res = await fetch(`/api/sessions/${sessionId}`, {
    headers: { ...authHeaders() },
  });
  if (!res.ok) return null;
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
// ── Orchestrated planning (Phase 4+) ─────────────────────────────────────

export async function startOrchestratedPlanning(tripId, taskPacket, sessionId = null) {
  const res = await fetch('/api/orchestrate/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ trip_id: tripId, task_packet: taskPacket, session_id: sessionId }),
  });
  if (!res.ok) throw new Error(`Orchestrate API error ${res.status}`);
  return res.json(); // { trip_id, status }
}

export function streamOrchestratedPlanning(tripId, onEvent) {
  console.log('[SSE] opening stream for', tripId);
  const es = new EventSource(`/api/orchestrate/${tripId}/stream`);
  es.onopen = () => console.log('[SSE] connected');
  es.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      console.log('[SSE] event', data.type, data.message ?? '');
      onEvent(data);
      if (data.type === 'complete' || data.type === 'error' || data.type === 'hitl_checkpoint') es.close();
    } catch (err) {
      console.error('[SSE] parse error', err, e.data?.slice(0, 200));
    }
  };
  es.onerror = (e) => console.warn('[SSE] error/reconnect', e.type, es.readyState);
  return () => { console.log('[SSE] cleanup'); es.close(); };
}

export async function getOrchestrateStatus(tripId) {
  const res = await fetch(`/api/orchestrate/${tripId}/status`, {
    headers: { ...authHeaders() },
  });
  if (!res.ok) return null;
  return res.json();
}

export async function submitPreferences(tripId, preferencePacket) {
  const res = await fetch(`/api/orchestrate/${tripId}/preferences`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ preference_packet: preferencePacket }),
  });
  if (!res.ok) throw new Error(`Preferences API error ${res.status}`);
  return res.json();
}

// ── Modification ─────────────────────────────────────────────────────────

export async function startModification(tripId, currentItineraryJson, modification, tripContext = null) {
  const res = await fetch(`/api/orchestrate/${tripId}/modify`, {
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
  const es = new EventSource(`/api/orchestrate/${tripId}/modify/${modifyId}/stream`);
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
