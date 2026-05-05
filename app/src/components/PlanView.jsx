import ReactMarkdown from 'react-markdown';
import MapView from './MapView';
import { getDownloadUrl } from '../utils/api';

export default function PlanView({ itinerary, planStatus, tripId, destination, days }) {
  if (planStatus) {
    return (
      <div className="plan-view">
        <div className="plan-loading">
          <div className="plan-loading-ring">
            <div className="plan-loading-dot" />
          </div>
          <p className="plan-status">
            Crafting your {days}-day journey<br />
            <em>through {destination}</em>
          </p>
          <div className="plan-loading-bar" />
          <p className="plan-status-detail">{planStatus}</p>
        </div>
      </div>
    );
  }

  if (!itinerary) return null;

  return (
    <div className="plan-view">
      <div className="plan-toolbar">
        <h2>
          <strong>{destination}</strong>
          {days && <span style={{ color: 'var(--text-muted)', fontStyle: 'normal', fontSize: '0.85rem', marginLeft: 8 }}>· {days} days</span>}
        </h2>
        <a
          href={getDownloadUrl(tripId)}
          download="travel_package.zip"
          className="btn-primary"
          style={{ fontSize: '0.8rem', padding: '8px 18px' }}
        >
          ↓ Download
        </a>
      </div>
      <div className="plan-content">
        <div className="plan-markdown">
          <ReactMarkdown>{itinerary}</ReactMarkdown>
        </div>
        <div className="plan-map-panel">
          <h3>Locations</h3>
          <MapView itinerary={itinerary} destination={destination} />
        </div>
      </div>
    </div>
  );
}
