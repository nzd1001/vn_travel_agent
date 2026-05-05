import { useNavigate } from 'react-router-dom';
import { v4 as uuidv4 } from 'uuid';
import { useTrips } from '../hooks/useTrips';
import TripCard from '../components/TripCard';

export default function HomePage() {
  const navigate = useNavigate();
  const { trips, deleteTrip } = useTrips();

  const startNewTrip = () => navigate(`/chat/${uuidv4()}`);

  return (
    <div className="home-page">
      <div className="home-hero">
        <p className="home-eyebrow">AI Travel Companion</p>
        <h1>Hành <em>Trình</em></h1>
        <p>Discover Vietnam through intelligent, personalised travel planning — crafted just for you.</p>
        <div className="home-cta">
          <button className="btn-primary btn-large" onClick={startNewTrip}>
            Begin Your Journey →
          </button>
        </div>
      </div>

      {trips.length > 0 && (
        <section className="trips-section">
          <div className="trips-section-header">
            <span className="trips-label">Previous Journeys</span>
            <span className="trips-divider" />
          </div>
          <div className="trips-list">
            {trips.map((trip, i) => (
              <TripCard key={trip.id} trip={trip} index={i} onDelete={deleteTrip} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
