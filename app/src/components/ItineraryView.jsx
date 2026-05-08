// app/src/components/ItineraryView.jsx
import { useState, useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import { parseItinerary } from '../utils/parseItinerary';
import './ItineraryView.css';

export default function ItineraryView({ itinerary }) {
  const trip = useMemo(() => parseItinerary(itinerary), [itinerary]);
  const [activeDay, setActiveDay] = useState(0);

  // Fallback: if parse failed, render plain markdown
  if (!trip) {
    return (
      <div className="itin-fallback plan-markdown">
        <ReactMarkdown>{itinerary}</ReactMarkdown>
      </div>
    );
  }

  const safeDay = Math.min(activeDay, trip.days.length - 1);
  const day = trip.days[safeDay];
  const totalActivities = trip.days.reduce(
    (sum, d) => sum + d.sections.reduce((s, sec) => s + sec.activities.length, 0),
    0
  );
  const tripTotal = estimateTotal(trip.days);

  return (
    <div className="itin-view">
      {/* Stats bar */}
      <div className="itin-stats">
        <span className="itin-stat-chip">
          <span className="chip-icon">📅</span>
          {trip.days.length} {trip.days.length === 1 ? 'Day' : 'Days'}
        </span>
        <span className="itin-stat-chip">
          <span className="chip-icon">✦</span>
          {totalActivities} Activities
        </span>
        {tripTotal && (
          <span className="itin-stat-chip">
            <span className="chip-icon">💰</span>
            ~{tripTotal} Total
          </span>
        )}
      </div>

      {/* Day tab row */}
      <div className="itin-tab-row">
        {trip.days.map((d, i) => (
          <button
            key={d.number}
            className={`itin-tab${i === activeDay ? ' itin-tab--active' : ''}`}
            onClick={() => setActiveDay(i)}
          >
            Day {d.number}
            {d.date && (
              <span style={{ fontWeight: 400, marginLeft: 5, opacity: 0.7 }}>
                · {shortDate(d.date)}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Day content */}
      <div className="itin-day-content">
        {/* Header */}
        <div className="itin-day-header">
          <div className="itin-day-title">
            <span>Day {day.number}</span> — {day.date}
          </div>
          {day.weather && (
            <div className="itin-weather-note">
              <span className="weather-icon">🌤</span>
              {day.weather}
            </div>
          )}
        </div>

        {/* Activity sections */}
        {day.sections.map((sec, secIdx) => (
          <div key={secIdx} className="itin-section">
            <div className="itin-section-label">{sec.label}</div>
            {sec.activities.map((act, i) => (
              <ActivityCard key={i} activity={act} />
            ))}
          </div>
        ))}

        {/* Daily cost footer */}
        {day.totalCost && (
          <div className="itin-day-footer">
            <span className="itin-day-footer__label">Daily Total</span>
            <span className="itin-day-footer__cost">{day.totalCost}</span>
          </div>
        )}

        {/* Tips — only on last day's tab */}
        {safeDay === trip.days.length - 1 && day.tips.length > 0 && (
          <div className="itin-section">
            <div className="itin-section-label">Practical Tips</div>
            <div className="itin-tips">
              {day.tips.map((tip, i) => (
                <div key={i} className="itin-tip">
                  <span className="itin-tip__label">{tip.label}</span>
                  <span>{tip.text}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function ActivityCard({ activity }) {
  const isFree = /^free$/i.test((activity.cost ?? '').trim());
  return (
    <div className="itin-card">
      <div className="itin-card__time">
        {activity.time && (
          <span className="itin-card__time-badge">{formatTime(activity.time)}</span>
        )}
      </div>
      <div className="itin-card__body">
        <div className="itin-card__name">{activity.name}</div>
        {activity.description && (
          <div className="itin-card__desc">{activity.description}</div>
        )}
        <div className="itin-card__meta">
          {activity.address && (
            <span className="itin-meta-item">
              <span className="meta-icon">📍</span>
              {activity.address}
            </span>
          )}
          {activity.cost && (
            <span className={`itin-cost-badge${isFree ? ' itin-cost-badge--free' : ''}`}>
              {isFree ? 'Free' : activity.cost}
            </span>
          )}
          {activity.travel && (
            <span className="itin-meta-item">
              <span className="meta-icon">🚶</span>
              {activity.travel}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

/** Shorten "May 20, 2026" → "May 20" */
function shortDate(dateStr) {
  const m = dateStr.match(/^([A-Za-z]+\s+\d+)/);
  return m ? m[1] : dateStr;
}

/** Abbreviate "9:00 AM - 11:00 AM" → "9:00–11:00 AM" */
function formatTime(time) {
  const rangeM = time.match(/(\d+:\d+)\s*(AM|PM)\s*[-–]\s*(\d+:\d+)\s*(AM|PM)/i);
  if (rangeM) {
    const [, t1, p1, t2, p2] = rangeM;
    if (p1.toUpperCase() === p2.toUpperCase()) return `${t1}–${t2} ${p1.toUpperCase()}`;
    return `${t1} ${p1.toUpperCase()}–${t2} ${p2.toUpperCase()}`;
  }
  return time;
}

/** Sum daily costs; returns empty string if no costs found */
function estimateTotal(days) {
  let total = 0;
  let hasCost = false;
  for (const d of days) {
    const m = d.totalCost.match(/\$?([\d,]+)/);
    if (m) { total += parseInt(m[1].replace(/,/g, ''), 10); hasCost = true; }
  }
  return hasCost ? `$${total.toLocaleString()}` : '';
}
