import { useState, useCallback } from 'react';
import { getTrips, saveTrip, deleteTrip as deleteTripStorage } from '../utils/storage';

export function useTrips(userId) {
  const [trips, setTrips] = useState(() => getTrips(userId));

  const addTrip = useCallback((trip) => {
    saveTrip(userId, trip);
    setTrips(getTrips(userId));
  }, [userId]);

  const deleteTrip = useCallback((tripId) => {
    deleteTripStorage(userId, tripId);
    setTrips(getTrips(userId));
  }, [userId]);

  return { trips, addTrip, deleteTrip };
}
