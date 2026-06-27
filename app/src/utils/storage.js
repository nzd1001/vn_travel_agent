const tripsKey  = (uid) => `vn_travel_trips_${uid ?? 'anon'}`;
const convKey   = (uid, tripId) => `conv_${uid ?? 'anon'}_${tripId}`;

export function getTrips(userId) {
  try {
    return JSON.parse(localStorage.getItem(tripsKey(userId)) || '[]');
  } catch {
    return [];
  }
}

export function saveTrip(userId, trip) {
  const trips = getTrips(userId);
  const updated = [trip, ...trips.filter(t => t.id !== trip.id)];
  localStorage.setItem(tripsKey(userId), JSON.stringify(updated.slice(0, 50)));
}

export function saveConversation(userId, tripId, data) {
  try {
    localStorage.setItem(convKey(userId, tripId), JSON.stringify(data));
  } catch {
    // localStorage full — ignore
  }
}

export function getConversation(userId, tripId) {
  try {
    const raw = localStorage.getItem(convKey(userId, tripId));
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function deleteTrip(userId, tripId) {
  const trips = getTrips(userId);
  localStorage.setItem(tripsKey(userId), JSON.stringify(trips.filter(t => t.id !== tripId)));
  localStorage.removeItem(convKey(userId, tripId));
}
