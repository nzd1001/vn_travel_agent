import { useNavigate } from 'react-router-dom';
import { v4 as uuidv4 } from 'uuid';
import { useTrips } from '../hooks/useTrips';
import { useAuth } from '../hooks/useAuth';
import TripCard from '../components/TripCard';

export default function HomePage() {
  const navigate = useNavigate();
  const { isAuthenticated, user, logout } = useAuth();
  const { trips, deleteTrip } = useTrips(user?.id ?? null);

  const startNewTrip = () => {
    if (!isAuthenticated) {
      navigate('/login');
    } else {
      navigate(`/chat/${uuidv4()}`);
    }
  };

  return (
    <div className="home-page">
      {/* User profile chip — top right */}
      {isAuthenticated && user && (
        <div className="home-user">
          {user.avatar_url
            ? <img className="home-user__avatar" src={user.avatar_url} alt={user.name} referrerPolicy="no-referrer" />
            : <span className="home-user__initials">{user.name?.[0] ?? '?'}</span>
          }
          <span className="home-user__name">{user.name}</span>
          <button className="home-user__logout btn-ghost" onClick={logout}>Sign out</button>
        </div>
      )}

      <div className="home-hero">
        <p className="home-eyebrow">AI Travel Companion</p>
        <h1>Hành <em>Trình</em></h1>
        <p>Discover Vietnam through intelligent, personalised travel planning — crafted just for you.</p>
        <div className="home-cta">
          <button className="btn-primary btn-large" onClick={startNewTrip}>
            Begin Your Journey →
          </button>
          {!isAuthenticated && (
            <p className="home-cta__signin">
              <button className="home-cta__signin-link" onClick={() => navigate('/login')}>
                Sign in
              </button>
              {' '}to save your trips & get personalised recommendations
            </p>
          )}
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
