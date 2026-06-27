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
          referrerPolicy="no-referrer"
          loading="lazy"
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
          referrerPolicy="no-referrer"
          loading="lazy"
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

function HitlPanel({ title, icon, cards, selections, onReact, onNote, twoRows = false }) {
  const selCount = cards.filter(c => selections[c.id]?.preference).length;
  return (
    <section className="hitl-panel">
      <div className="hitl-panel__header">
        <span className="hitl-panel__icon">{icon}</span>
        <h3 className="hitl-panel__title">{title}</h3>
        <span className="hitl-panel__count">{selCount}/{cards.length} selected</span>
      </div>
      <div className={`hitl-panel__cards${twoRows ? ' hitl-panel__cards--two-rows' : ''}`}>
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

export default function HITLCheckpoint({ discoveryResult, onSubmit, isSubmitting, previousPreferences = null, modifyRoundsLeft = 3 }) {
  const { destination = '', hotels = [], activities = [], attractions = [] } = discoveryResult ?? {};
  // Single merged "Things to do" category — attractions kept in the spread only for
  // resilience with older discovery payloads (backend now always sends it empty).
  const thingsToDo = useMemo(() => [...activities, ...attractions], [activities, attractions]);

  // Card IDs shift between modification rounds — restore prior reactions by name match.
  const prevByName = useMemo(() => {
    const map = {};
    [...(previousPreferences?.activities ?? []), ...(previousPreferences?.attractions ?? [])].forEach(e => {
      map[e.name.trim().toLowerCase()] = { preference: e.preference, notes: e.notes ?? '' };
    });
    return map;
  }, [previousPreferences]);

  const [selectedHotelId, setSelectedHotelId] = useState(() => {
    const prevHotel = previousPreferences?.hotels?.[0];
    if (!prevHotel) return null;
    const match = hotels.find(h => h.name.trim().toLowerCase() === prevHotel.name.trim().toLowerCase());
    return match?.id ?? null;
  });
  const [hotelNotes, setHotelNotes] = useState(() => {
    const prevHotel = previousPreferences?.hotels?.[0];
    if (!prevHotel?.notes) return {};
    const match = hotels.find(h => h.name.trim().toLowerCase() === prevHotel.name.trim().toLowerCase());
    return match ? { [match.id]: prevHotel.notes } : {};
  });
  const [generalNotes, setGeneralNotes] = useState('');

  const initialSelections = useMemo(() => {
    const init = {};
    thingsToDo.forEach(card => {
      const prev = prevByName[card.name.trim().toLowerCase()];
      if (prev?.preference) {
        init[card.id] = { preference: prev.preference, notes: prev.notes };
      } else if (card.is_must_have) {
        init[card.id] = { preference: 'must_have', notes: '' };
      }
    });
    return init;
  }, [thingsToDo, prevByName]);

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

  const hotelMet  = hotels.length === 0 || selectedHotelId !== null;
  const thingsMet = thingsToDo.length === 0 || thingsToDo.some(c => selections[c.id]?.preference);
  const canConfirm = hotelMet && thingsMet && !isSubmitting;

  const buildPacket = () => {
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

    return {
      hotels:      hotelEntries,
      activities:  buildEntries(thingsToDo),
      attractions: [],
    };
  };

  const handleConfirm = () => {
    onSubmit({
      ...buildPacket(),
      general_notes: generalNotes,
      action: 'proceed',
      modification_request: '',
    });
  };

  // Change-request text travels in modification_request, NOT general_notes,
  // so it never leaks into the planner prompt later.
  const handleRequestChanges = () => {
    onSubmit({
      ...buildPacket(),
      general_notes: '',
      action: 'modify',
      modification_request: generalNotes.trim(),
    });
  };

  const canRequestChanges = generalNotes.trim().length > 0 && !isSubmitting && modifyRoundsLeft > 0;

  return (
    <div className="hitl-checkpoint">
      <div className="hitl-checkpoint__hero">
        <h2 className="hitl-checkpoint__title">Your {destination} Options</h2>
        <p className="hitl-checkpoint__subtitle">
          Pick your hotel, then react to the things to do.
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
        title="Things to do"
        icon="🎯"
        cards={thingsToDo}
        selections={selections}
        onReact={handleReact}
        onNote={handleNote}
        twoRows
      />

      <div className="hitl-checkpoint__footer">
        <div className="hitl-footer__notes">
          <label className="hitl-footer__notes-label">Anything else?</label>
          <textarea
            className="hitl-footer__notes-input"
            placeholder="Notes for the planner — or a change request, e.g. 'these hotels are too expensive, find cheaper ones'…"
            value={generalNotes}
            onChange={e => setGeneralNotes(e.target.value)}
            rows={2}
          />
        </div>

        {!canConfirm && (
          <p className="hitl-footer__hint">
            {!hotelMet ? 'Choose a hotel to continue.' : 'React to at least one thing to do.'}
          </p>
        )}
        {modifyRoundsLeft <= 0 && (
          <p className="hitl-footer__hint">Change limit reached — confirm to continue.</p>
        )}

        <div className="hitl-footer__actions">
          <button
            className="btn-secondary btn-large hitl-footer__modify"
            onClick={handleRequestChanges}
            disabled={!canRequestChanges}
            title={modifyRoundsLeft > 0 ? `${modifyRoundsLeft} change request(s) left` : 'Change limit reached'}
          >
            {isSubmitting ? 'Working…' : 'Request changes 🔁'}
          </button>
          <button
            className="btn-primary btn-large hitl-footer__confirm"
            onClick={handleConfirm}
            disabled={!canConfirm}
          >
            {isSubmitting ? 'Starting deep research…' : 'Confirm & Plan →'}
          </button>
        </div>
      </div>
    </div>
  );
}
