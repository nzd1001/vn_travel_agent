import { useState } from 'react';
import './ModifyCheckpoint.css';

function OptionCard({ option, selected, onSelect }) {
  return (
    <button
      className={`mc-card ${selected ? 'mc-card--selected' : ''}`}
      onClick={() => onSelect(option.id)}
    >
      <div className="mc-card__header">
        <span className="mc-card__name">{option.name}</span>
        {option.price && <span className="mc-card__price">{option.price}</span>}
      </div>

      {option.description && (
        <p className="mc-card__desc">{option.description}</p>
      )}

      <div className="mc-card__meta">
        {option.area && <span className="mc-card__tag">{option.area}</span>}
        {option.rating && <span className="mc-card__tag mc-card__tag--rating">★ {option.rating}</span>}
        {option.duration_hours && <span className="mc-card__tag">{option.duration_hours}h</span>}
        {option.tags?.slice(0, 2).map(t => (
          <span key={t} className="mc-card__tag">{t}</span>
        ))}
      </div>

      <div className={`mc-card__pick ${selected ? 'mc-card__pick--active' : ''}`}>
        {selected ? '✓ Selected' : 'Pick this'}
      </div>
    </button>
  );
}

export default function ModifyCheckpoint({ checkpointData, onConfirm, onCancel, isSubmitting }) {
  const {
    change_type = '',
    day = null,
    options = [],
    prompt = 'Pick a replacement:',
  } = checkpointData ?? {};

  const [selectedId, setSelectedId] = useState(null);

  const label = change_type
    ? `${change_type.charAt(0).toUpperCase() + change_type.slice(1)} Options${day ? ` — Day ${day}` : ''}`
    : 'Choose a Replacement';

  return (
    <div className="modify-checkpoint">
      <div className="modify-checkpoint__hero">
        <h3 className="modify-checkpoint__title">{label}</h3>
        <p className="modify-checkpoint__subtitle">{prompt}</p>
      </div>

      <div className="modify-checkpoint__cards">
        {options.map(opt => (
          <OptionCard
            key={opt.id}
            option={opt}
            selected={selectedId === opt.id}
            onSelect={setSelectedId}
          />
        ))}
      </div>

      <div className="modify-checkpoint__footer">
        <button className="btn-ghost" onClick={onCancel} disabled={isSubmitting}>
          Keep current
        </button>
        <button
          className="btn-primary"
          onClick={() => onConfirm(options.find(o => o.id === selectedId))}
          disabled={!selectedId || isSubmitting}
        >
          {isSubmitting ? 'Applying…' : 'Apply Change →'}
        </button>
      </div>
    </div>
  );
}
