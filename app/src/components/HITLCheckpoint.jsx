import { useState, useCallback, useMemo } from 'react';
import './HITLCheckpoint.css';

const REACTIONS = [
  { key: 'must_have',  label: 'Must-have', icon: '⭐' },
  { key: 'interested', label: 'Interested', icon: '👍' },
  { key: 'rejected',   label: 'Skip',      icon: '✕'  },
];

// ── Hotel card — single-select (radio style) ─────────────────────────────────

function HotelCard({ card, selected, note, onSelect, onNote }) {
  const [notesOpen, setNotesOpen] = useState(false);

  return (
    <div
      className={`hitl-card hitl-card--hotel ${selected ? 'hitl-card--must_have' : ''}`}
      onClick={() => onSelect(card.id)}
      style={{ cursor: 'pointer' }}
    >
      {card.photo_url && (
        <img
          className="hitl-card__photo"
          src={card.photo_url}
          alt={card.name}
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}

      <div className="hitl-card__header">
        <span className="hitl-card__radio">{selected ? '🔵' : '⚪'}</span>
        <span className="hitl-card__name">{card.name}</span>
        {card.price && <span className="hitl-card__price">{card.price}</span>}
      </div>

      {card.description && <p className="hitl-card__desc">{card.description}</p>}

      <div className="hitl-card__meta">
        {card.area && <span className="hitl-card__tag">{card.area}</span>}
        {card.rating && <span className="hitl-card__tag hitl-card__tag--rating">★ {card.rating}</span>}
        {card.tags?.slice(0, 2).map(t => (
          <span key={t} className="hitl-card__tag">{t}</span>
        ))}
      </div>

      {card.url && (
        <a href={card.url} target="_blank" rel="noopener noreferrer"
          className="hitl-card__link" onClick={e => e.stopPropagation()}>
          View details ↗
        </a>
      )}

      <button
        className="hitl-card__notes-toggle"
        onClick={e => { e.stopPropagation(); setNotesOpen(o => !o); }}
      >
        {notesOpen ? '▾' : '▸'} {note ? 'Edit note' : 'Add note'}
      </button>

      {notesOpen && (
        <textarea
          className="hitl-card__notes"
          placeholder="Any specific preferences about this hotel…"
          value={note ?? ''}
          onChange={e => { e.stopPropagation(); onNote(card.id, e.target.value); }}
          onClick={e => e.stopPropagation()}
          rows={2}
        />
      )}
    </div>
  );
}

// ── Activity / Attraction card — multi-react ──────────────────────────────────

function HitlCard({ card, selection, onReact, onNote }) {
  const [notesOpen, setNotesOpen] = useState(false);

  return (
    <div className={`hitl-card ${selection?.preference ? `hitl-card--${selection.preference}` : ''}`}>
      {card.photo_url && (
        <img
          className="hitl-card__photo"
          src={card.photo_url}
          alt={card.name}
          onError={e => { e.currentTarget.style.display = 'none'; }}
        />
      )}

      <div className="hitl-card__header">
        <span className="hitl-card__name">{card.name}</span>
        {card.is_must_have && <span className="hitl-card__must-badge">⭐ Must Visit</span>}
        {card.price && <span className="hitl-card__price">{card.price}</span>}
      </div>

      {card.description && <p className="hitl-card__desc">{card.description}</p>}

      <div className="hitl-card__meta">
        {card.area && <span className="hitl-card__tag">{card.area}</span>}
        {card.rating && <span className="hitl-card__tag hitl-card__tag--rating">★ {card.rating}</span>}
        {card.duration_hours && <span className="hitl-card__tag">{card.duration_hours}h</span>}
        {card.season_note && <span className="hitl-card__tag hitl-card__tag--season">🌿 {card.season_note}</span>}
        {card.tags?.slice(0, 2).map(t => (
          <span key={t} className="hitl-card__tag">{t}</span>
        ))}
      </div>

      {card.url && (
        <a href={card.url} target="_blank" rel="noopener noreferrer" className="hitl-card__link">
          View details ↗
        </a>
      )}

      {!card.url && card.google_maps_url && (
        <a href={card.google_maps_url} target="_blank" rel="noopener noreferrer" className="hitl-card__maps-link">
          📍 Google Maps
        </a>
      )}

      <div className="hitl-card__reactions">
        {REACTIONS.map(r => (
          <button
            key={r.key}
            className={`hitl-reaction hitl-reaction--${r.key} ${selection?.preference === r.key ? 'hitl-reaction--active' : ''}`}
            onClick={() => onReact(card.id, r.key)}
            title={r.label}
          >
            {r.icon} {r.label}
          </button>
        ))}
      </div>

      <button className="hitl-card__notes-toggle" onClick={() => setNotesOpen(o => !o)}>
        {notesOpen ? '▾' : '▸'} {selection?.notes ? 'Edit note' : 'Add note'}
      </button>

      {notesOpen && (
        <textarea
          className="hitl-card__notes"
          placeholder="Any specific preferences…"
          value={selection?.notes ?? ''}
          onChange={e => onNote(card.id, e.target.value)}
          rows={2}
        />
      )}
    </div>
  );
}

// ── Hotel panel — single-select ───────────────────────────────────────────────

function HotelPanel({ hotels, selectedId, hotelNotes, onSelect, onNote }) {
  return (
    <section className="hitl-panel">
      <div className="hitl-panel__header">
        <span className="hitl-panel__icon">🏨</span>
        <h3 className="hitl-panel__title">Where to Stay</h3>
        <span className="hitl-panel__count">{selectedId ? '1 chosen' : 'choose 1'}</span>
      </div>
      <div className="hitl-panel__cards">
        {hotels.length === 0
          ? <p className="hitl-empty">No options found — preferences will be open.</p>
          : hotels.map(card => (
            <HotelCard
              key={card.id}
              card={card}
              selected={selectedId === card.id}
              note={hotelNotes[card.id]}
              onSelect={onSelect}
              onNote={onNote}
            />
          ))
        }
      </div>
    </section>
  );
}

// ── Activity / Attraction panel — multi-react ─────────────────────────────────

function HitlPanel({ title, icon, cards, selections, onReact, onNote }) {
  const selCount = cards.filter(c => selections[c.id]?.preference).length;
  return (
    <section className="hitl-panel">
      <div className="hitl-panel__header">
        <span className="hitl-panel__icon">{icon}</span>
        <h3 className="hitl-panel__title">{title}</h3>
        <span className="hitl-panel__count">{selCount}/{cards.length} selected</span>
      </div>
      <div className="hitl-panel__cards">
        {cards.length === 0
          ? <p className="hitl-empty">No options found — preferences will be open.</p>
          : cards.map(card => (
            <HitlCard
              key={card.id}
              card={card}
              selection={selections[card.id]}
              onReact={onReact}
              onNote={onNote}
            />
          ))
        }
      </div>
    </section>
  );
}

// ── Main checkpoint ───────────────────────────────────────────────────────────

export default function HITLCheckpoint({ discoveryResult, onSubmit, isSubmitting }) {
  const { destination = '', hotels = [], activities = [], attractions = [] } = discoveryResult ?? {};

  const [selectedHotelId, setSelectedHotelId] = useState(null);
  const [hotelNotes, setHotelNotes] = useState({});
  const [generalNotes, setGeneralNotes] = useState('');

  const initialSelections = useMemo(() => {
    const init = {};
    [...activities, ...attractions].forEach(card => {
      if (card.is_must_have) {
        init[card.id] = { preference: 'must_have', notes: '' };
      }
    });
    return init;
  }, [activities, attractions]);

  const [selections, setSelections] = useState(initialSelections);

  const handleHotelSelect = useCallback((id) => {
    setSelectedHotelId(prev => prev === id ? null : id);
  }, []);

  const handleHotelNote = useCallback((id, note) => {
    setHotelNotes(prev => ({ ...prev, [id]: note }));
  }, []);

  const handleReact = useCallback((cardId, reaction) => {
    setSelections(prev => {
      const current = prev[cardId]?.preference;
      const newPref = current === reaction ? null : reaction;
      return { ...prev, [cardId]: { ...prev[cardId], preference: newPref, notes: prev[cardId]?.notes ?? '' } };
    });
  }, []);

  const handleNote = useCallback((cardId, note) => {
    setSelections(prev => ({
      ...prev,
      [cardId]: { ...prev[cardId], notes: note, preference: prev[cardId]?.preference ?? null },
    }));
  }, []);

  const hotelMet    = hotels.length === 0 || selectedHotelId !== null;
  const activityMet = activities.length === 0 || activities.some(c => selections[c.id]?.preference);
  const attractMet  = attractions.length === 0 || attractions.some(c => selections[c.id]?.preference);
  const canConfirm  = hotelMet && activityMet && attractMet && !isSubmitting;

  const handleConfirm = () => {
    const chosenHotel = hotels.find(h => h.id === selectedHotelId);
    const hotelEntries = chosenHotel
      ? [{ id: chosenHotel.id, name: chosenHotel.name, preference: 'must_have', notes: hotelNotes[chosenHotel.id] ?? '' }]
      : [];

    const buildEntries = (cards) =>
      cards
        .filter(c => selections[c.id]?.preference)
        .map(c => ({
          id: c.id,
          name: c.name,
          preference: selections[c.id].preference,
          notes: selections[c.id]?.notes ?? '',
        }));

    onSubmit({
      hotels:        hotelEntries,
      activities:    buildEntries(activities),
      attractions:   buildEntries(attractions),
      general_notes: generalNotes,
    });
  };

  return (
    <div className="hitl-checkpoint">
      <div className="hitl-checkpoint__hero">
        <h2 className="hitl-checkpoint__title">Your {destination} Options</h2>
        <p className="hitl-checkpoint__subtitle">
          Pick your hotel, then react to activities and attractions.
        </p>
      </div>

      <HotelPanel
        hotels={hotels}
        selectedId={selectedHotelId}
        hotelNotes={hotelNotes}
        onSelect={handleHotelSelect}
        onNote={handleHotelNote}
      />
      <HitlPanel
        title="Activities"
        icon="🎯"
        cards={activities}
        selections={selections}
        onReact={handleReact}
        onNote={handleNote}
      />
      <HitlPanel
        title="Attractions"
        icon="🗺️"
        cards={attractions}
        selections={selections}
        onReact={handleReact}
        onNote={handleNote}
      />

      <div className="hitl-checkpoint__footer">
        <div className="hitl-footer__notes">
          <label className="hitl-footer__notes-label">Anything else?</label>
          <textarea
            className="hitl-footer__notes-input"
            placeholder="Dietary restrictions, travel pace, special requests…"
            value={generalNotes}
            onChange={e => setGeneralNotes(e.target.value)}
            rows={2}
          />
        </div>

        {!canConfirm && (
          <p className="hitl-footer__hint">
            {!hotelMet ? 'Choose a hotel to continue.' : 'React to at least one activity and attraction.'}
          </p>
        )}

        <button
          className="btn-primary btn-large hitl-footer__confirm"
          onClick={handleConfirm}
          disabled={!canConfirm}
        >
          {isSubmitting ? 'Starting deep research…' : 'Confirm & Plan →'}
        </button>
      </div>
    </div>
  );
}
