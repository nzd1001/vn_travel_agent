import { useState, useCallback } from 'react';
import { getTrips, saveTrip } from '../utils/storage';

export function useTrips() {
  const [trips, setTrips] = useState(() => getTrips());

  const addTrip = useCallback((trip) => {
    saveTrip(trip);
    setTrips(getTrips());
  }, []);

  return { trips, addTrip };
}
