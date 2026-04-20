import { useNavigate } from 'react-router-dom';

export default function TripCard({ trip }) {
  const navigate = useNavigate();
  const date = new Date(trip.createdAt).toLocaleDateString('en-US', {
    year: 'numeric', month: 'short', day: 'numeric',
  });

  return (
    <div className="trip-card" onClick={() => navigate(`/chat/${trip.id}`)}>
      <span className="trip-card__icon">🗺️</span>
      <div className="trip-card__content">
        <h3 className="trip-card__title">{trip.destination}</h3>
        <p className="trip-card__meta">{trip.days} days · {date}</p>
      </div>
      <span className="trip-card__arrow">→</span>
    </div>
  );
}
