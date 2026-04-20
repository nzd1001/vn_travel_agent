import { useNavigate } from 'react-router-dom';
import { v4 as uuidv4 } from 'uuid';
import { useTrips } from '../hooks/useTrips';
import TripCard from '../components/TripCard';

export default function HomePage() {
  const navigate = useNavigate();
  const { trips } = useTrips();

  const startNewTrip = () => navigate(`/chat/${uuidv4()}`);

  return (
    <div className="home-page">
      <header className="home-header">
        <h1>Hành Trình</h1>
        <p>Your AI-powered Vietnamese travel companion</p>
      </header>

      <div className="home-cta">
        <button className="btn-primary btn-large" onClick={startNewTrip}>
          Start a New Trip
        </button>
      </div>

      {trips.length > 0 && (
        <section className="trips-section">
          <h2>Previous Trips</h2>
          <div className="trips-list">
            {trips.map(trip => (
              <TripCard key={trip.id} trip={trip} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
