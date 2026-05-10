// app/src/components/ItineraryView.jsx
import { useState, useMemo, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import { parseItinerary } from '../utils/parseItinerary';
import { getPlacePhoto } from '../utils/api';
import './ItineraryView.css';

export default function ItineraryView({ itinerary, destination }) {
  const trip = useMemo(() => parseItinerary(itinerary), [itinerary]);
  const [activeDay, setActiveDay] = useState(0);
  const [hotelImg, setHotelImg] = useState(undefined);

  const accommodation = trip?.accommodation;
  useEffect(() => {
    if (!accommodation?.name) return;
    let cancelled = false;
    setHotelImg(undefined);
    getPlacePhoto(accommodation.name).then(url => {
      if (!cancelled) setHotelImg(url);
    });
    return () => { cancelled = true; };
  }, [accommodation?.name]);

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
        {destination && (
          <span className="itin-stat-chip">
            <span className="chip-icon">📍</span>
            {destination}
          </span>
        )}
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

      {/* Accommodation card */}
      {accommodation && (
        <div className="itin-hotel-card">
          {hotelImg && (
            <img className="itin-hotel-card__img" src={hotelImg} alt={accommodation.name}
              onError={e => { e.currentTarget.style.display = 'none'; }} />
          )}
          <div className="itin-hotel-card__body">
            <div className="itin-hotel-card__label">🏨 Accommodation</div>
            <div className="itin-hotel-card__name">{accommodation.name}</div>
            <div className="itin-hotel-card__meta">
              {accommodation.price && <span>💵 {accommodation.price}/night</span>}
              {accommodation.total && <span>· {accommodation.total} total</span>}
            </div>
            {accommodation.address && (
              <div className="itin-hotel-card__addr">📍 {accommodation.address}</div>
            )}
            {accommodation.description && (
              <div className="itin-hotel-card__desc">{accommodation.description}</div>
            )}
          </div>
        </div>
      )}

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
            <span>Day {day.number}</span> — {shortDate(day.date)}
            {day.theme && <span className="itin-day-theme"> · {day.theme}</span>}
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
  const [imgUrl, setImgUrl] = useState(undefined); // undefined = loading, null = not found
  const isFree = /^free$/i.test((activity.cost ?? '').trim());

  useEffect(() => {
    let cancelled = false;
    getPlacePhoto(activity.name).then(url => {
      if (!cancelled) setImgUrl(url);
    });
    return () => { cancelled = true; };
  }, [activity.name]);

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
      {imgUrl === undefined && <div className="itin-card__img-placeholder" />}
      {imgUrl && (
        <img
          className="itin-card__img"
          src={imgUrl}
          alt={activity.name}
          onLoad={e => e.currentTarget.classList.add('itin-card__img--loaded')}
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}
    </div>
  );
}

/** Format date for tab display. Handles "YYYY-MM-DD" and "May 20, 2026". */
function shortDate(dateStr) {
  const isoM = dateStr.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (isoM) {
    const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    return `${months[parseInt(isoM[2], 10) - 1]} ${parseInt(isoM[3], 10)}`;
  }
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

/** Sum daily costs across all days. Handles both "$65" and "630,000 VND (~27.5 USD)" formats. */
function estimateTotal(days) {
  let total = 0;
  let hasCost = false;
  for (const d of days) {
    if (!d.totalCost) continue;
    // Prefer USD amount in parentheses: "(~27.5 USD)"
    const usdM = d.totalCost.match(/\(~?([\d.]+)\s*USD\)/i);
    if (usdM) { total += parseFloat(usdM[1]); hasCost = true; continue; }
    // Fall back to plain dollar: "$65"
    const dolM = d.totalCost.match(/\$?([\d,]+)/);
    if (dolM) { total += parseInt(dolM[1].replace(/,/g, ''), 10); hasCost = true; }
  }
  return hasCost ? `$${Math.round(total)}` : '';
}
