import ReactMarkdown from 'react-markdown';
import MapView from './MapView';
import { getDownloadUrl } from '../utils/api';

export default function PlanView({ itinerary, planStatus, tripId, destination, days }) {
  if (planStatus) {
    return (
      <div className="plan-view">
        <div className="plan-loading">
          <div className="spinner" />
          <p className="plan-status">
            Creating a comprehensive plan for your {days}-day trip to {destination}…
          </p>
          <p className="plan-status-detail">{planStatus}</p>
        </div>
      </div>
    );
  }

  if (!itinerary) return null;

  return (
    <div className="plan-view">
      <div className="plan-toolbar">
        <h2>🗺️ {days}-Day Itinerary: {destination}</h2>
        <a
          href={getDownloadUrl(tripId)}
          download="travel_package.zip"
          className="btn-primary"
        >
          ⬇️ Download Itinerary
        </a>
      </div>
      <div className="plan-content">
        <div className="plan-markdown">
          <ReactMarkdown>{itinerary}</ReactMarkdown>
        </div>
        <div className="plan-map-panel">
          <h3>📍 Locations</h3>
          <MapView itinerary={itinerary} />
        </div>
      </div>
    </div>
  );
}
