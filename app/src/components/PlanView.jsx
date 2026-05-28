import ItineraryView from './ItineraryView';
import MapView from './MapView';
import { getDownloadUrl, getPdfUrl } from '../utils/api';

export default function PlanView({ itinerary, itineraryJson, planStatus, modifyStatus, tripId, destination, days }) {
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
        <div style={{ display: 'flex', gap: 8 }}>
          <a
            href={getPdfUrl(tripId)}
            download={`itinerary_${destination || 'trip'}.pdf`}
            className="btn-primary"
            style={{ fontSize: '0.8rem', padding: '8px 18px' }}
          >
            ↓ PDF
          </a>
          <a
            href={getDownloadUrl(tripId)}
            download="travel_package.zip"
            className="btn-secondary"
            style={{ fontSize: '0.8rem', padding: '8px 14px' }}
          >
            ↓ ZIP
          </a>
        </div>
      </div>
      <div className="plan-content">
        <ItineraryView itinerary={itinerary} itineraryJson={itineraryJson} destination={destination} />
        <div className="plan-map-panel" style={{ position: 'relative' }}>
          <h3>Locations</h3>
          <MapView itineraryJson={itineraryJson} destination={destination} />
          {modifyStatus && (
            <div className="map-modify-overlay">
              <span className="map-modify-spinner" />
              <span>{modifyStatus}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
