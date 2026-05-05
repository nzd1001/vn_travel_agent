const TRIPS_KEY = 'vn_travel_trips';

export function getTrips() {
  try {
    return JSON.parse(localStorage.getItem(TRIPS_KEY) || '[]');
  } catch {
    return [];
  }
}

export function saveTrip(trip) {
  const trips = getTrips();
  const updated = [trip, ...trips.filter(t => t.id !== trip.id)];
  localStorage.setItem(TRIPS_KEY, JSON.stringify(updated.slice(0, 50)));
}

export function saveConversation(tripId, data) {
  try {
    localStorage.setItem(`conv_${tripId}`, JSON.stringify(data));
  } catch {
    // localStorage full — ignore
  }
}

export function getConversation(tripId) {
  try {
    const raw = localStorage.getItem(`conv_${tripId}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function deleteTrip(tripId) {
  const trips = getTrips();
  localStorage.setItem(TRIPS_KEY, JSON.stringify(trips.filter(t => t.id !== tripId)));
  localStorage.removeItem(`conv_${tripId}`);
}
