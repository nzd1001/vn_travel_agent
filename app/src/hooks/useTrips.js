import { useState, useCallback } from 'react';
import { getTrips, saveTrip, deleteTrip as deleteTripStorage } from '../utils/storage';

export function useTrips() {
  const [trips, setTrips] = useState(() => getTrips());

  const addTrip = useCallback((trip) => {
    saveTrip(trip);
    setTrips(getTrips());
  }, []);

  const deleteTrip = useCallback((tripId) => {
    deleteTripStorage(tripId);
    setTrips(getTrips());
  }, []);

  return { trips, addTrip, deleteTrip };
}
