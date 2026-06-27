// app/src/components/ItineraryView.jsx
import { useState, useMemo, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import { parseItinerary } from '../utils/parseItinerary';
import { getPlacePhoto } from '../utils/api';
import './ItineraryView.css';

export default function ItineraryView({ itinerary, itineraryJson, destination }) {
  const trip = useMemo(() => {
    if (itineraryJson && itineraryJson.days?.length) return itineraryJson;
    return parseItinerary(itinerary);
  }, [itineraryJson, itinerary]);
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
  const tripTotal = trip.cost_summary?.grand_total || estimateTotal(trip.days);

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
              referrerPolicy="no-referrer"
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
            {accommodation.url && (
              <a
                href={accommodation.url}
                target="_blank"
                rel="noopener noreferrer"
                className="itin-hotel-card__link"
              >
                Book on Booking.com ↗
              </a>
            )}
          </div>
        </div>
      )}

      {/* Day tab row */}
      <div className="itin-tab-row">
        {trip.days.map((d, i) => (
          <button
            key={d.number}
            className={`itin-tab${i === safeDay ? ' itin-tab--active' : ''}`}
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

        {day.sections.map((sec, secIdx) => (
          <div key={secIdx} className="itin-section">
            <div className="itin-section-label">
              {sec.label}{(sec.section_time || sec.sectionTime) ? ` · ${sec.section_time || sec.sectionTime}` : ''}
            </div>
            {sec.activities.map((act, i) => (
              <ActivityCard key={i} activity={act} />
            ))}
          </div>
        ))}

        {(day.total_cost || day.totalCost) && (
          <div className="itin-day-footer">
            <span className="itin-day-footer__label">Daily Total</span>
            <span className="itin-day-footer__cost">{day.total_cost || day.totalCost}</span>
          </div>
        )}
      </div>
    </div>
  );
}

/** Returns true if the URL is an image/logo (CDN asset, not a bookable page) */
function isLogoUrl(url) {
  if (!url) return false;
  return /\.(png|jpg|jpeg|svg|webp)(\?|$)/i.test(url) || /\/logo[s]?\//i.test(url);
}

function ActivityCard({ activity }) {
  const logoUrl  = isLogoUrl(activity.url) ? activity.url : null;
  const linkUrl  = !logoUrl && (activity.google_maps_url || activity.url) ? (activity.google_maps_url || activity.url) : null;

  const [imgUrl, setImgUrl] = useState(undefined); // undefined = loading, null = not found
  const isFree = /^free$/i.test((activity.cost ?? '').trim());

  useEffect(() => {
    // All activities now have photo_url pre-populated from Google Maps (SerpAPI).
    // No runtime TripAdvisor fetch needed.
    if (activity.photo_url) { setImgUrl(activity.photo_url); return; }
    if (logoUrl) { setImgUrl(null); return; }
    setImgUrl(null);
  }, [activity.photo_url, logoUrl]);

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
          {activity.transit_note && (
            <span className="itin-meta-item itin-meta-item--transit">
              <span className="meta-icon">🚗</span>
              {activity.transit_note}
            </span>
          )}
          {linkUrl && (
            <a
              href={linkUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="itin-card__link"
            >
              {activity.google_maps_url ? '📍 Google Maps' : 'View ↗'}
            </a>
          )}
          {!linkUrl && (activity.lat && activity.lng ? (
            <a
              href={`https://www.google.com/maps?q=${activity.lat},${activity.lng}`}
              target="_blank"
              rel="noopener noreferrer"
              className="itin-card__link"
            >
              📍 Maps
            </a>
          ) : activity.address ? (
            <a
              href={`https://www.google.com/maps/search/${encodeURIComponent(activity.address)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="itin-card__link"
            >
              📍 Maps
            </a>
          ) : null)}
        </div>
      </div>
      {/* Airline logo — shown instead of TripAdvisor photo for flight cards */}
      {logoUrl && (
        <img
          className="itin-card__img itin-card__img--logo"
          src={logoUrl}
          alt={activity.name}
          referrerPolicy="no-referrer"
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}
      {/* TripAdvisor photo for non-flight cards */}
      {!logoUrl && imgUrl === undefined && <div className="itin-card__img-placeholder" />}
      {!logoUrl && imgUrl && (
        <img
          className="itin-card__img"
          src={imgUrl}
          alt={activity.name}
          referrerPolicy="no-referrer"
          onLoad={e => e.currentTarget.classList.add('itin-card__img--loaded')}
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}
    </div>
  );
}

function shortDate(dateStr) {
  if (!dateStr) return '';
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

function estimateTotal(days) {
  let total = 0;
  let hasCost = false;
  for (const d of days) {
    const tc = d.total_cost || d.totalCost || '';
    if (!tc) continue;
    const usdM = tc.match(/\(~?([\d.]+)\s*USD\)/i);
    if (usdM) { total += parseFloat(usdM[1]); hasCost = true; continue; }
    const dolM = tc.match(/\$?([\d,]+)/);
    if (dolM) { total += parseInt(dolM[1].replace(/,/g, ''), 10); hasCost = true; }
  }
  return hasCost ? `$${Math.round(total)}` : '';
}
