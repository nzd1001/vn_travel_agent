import { useNavigate } from 'react-router-dom';

export default function TripCard({ trip, index, onDelete }) {
  const navigate = useNavigate();

  const date = new Date(trip.createdAt).toLocaleDateString('en-US', {
    year: 'numeric', month: 'short', day: 'numeric',
  });

  const handleDelete = (e) => {
    e.stopPropagation();
    onDelete(trip.id);
  };

  return (
    <div className="trip-card" onClick={() => navigate(`/chat/${trip.id}`)}>
      <span className="trip-card__index">{String(index + 1).padStart(2, '0')}</span>
      <div className="trip-card__content">
        <h3 className="trip-card__title">
          {trip.originCity
            ? <><span className="trip-card__origin">{trip.originCity}</span><span className="trip-card__flight-arrow">✈</span></>
            : null
          }
          {trip.destination}
        </h3>
        <p className="trip-card__meta">{date}</p>
      </div>
      <span className="trip-card__badge">{trip.days}d</span>
      <button
        className="trip-card__delete"
        onClick={handleDelete}
        title="Delete trip"
        aria-label="Delete trip"
      >
        ✕
      </button>
    </div>
  );
}
