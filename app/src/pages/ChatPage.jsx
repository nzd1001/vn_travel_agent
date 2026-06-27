import { useEffect, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { getConversation } from '../utils/storage';
import { useAuth } from '../hooks/useAuth';
import { useChat } from '../hooks/useChat';
import { useTrips } from '../hooks/useTrips';
import ChatMessage from '../components/ChatMessage';
import ChatInput from '../components/ChatInput';
import PlanView from '../components/PlanView';
import HITLCheckpoint from '../components/HITLCheckpoint';
import ModifyCheckpoint from '../components/ModifyCheckpoint';

const PHASE_STATUS = {
  researching_r1:   { icon: '🔍', text: 'Discovering options…' },
  planning:         { icon: '✈️',  text: 'Building your itinerary…' },
  updating_options: { icon: '🔁', text: 'Updating options…' },
};

const MAX_HITL_ROUNDS = 3;

export default function ChatPage() {
  const { tripId } = useParams();
  const navigate   = useNavigate();
  const { user }   = useAuth();
  const userId     = user?.id ?? null;
  const { addTrip, trips } = useTrips(userId);
  const messagesEndRef = useRef(null);

  const saved                  = getConversation(userId, tripId);
  const initialMessages        = saved?.messages?.length ? saved.messages : null;
  const initialItinerary       = saved?.itinerary ?? null;
  const initialItJson          = saved?.itinerary_json ?? null;
  const initialPhase           = saved?.phase ?? null;
  const initialCheckpoint      = saved?.checkpointData ?? null;
  const initialSessionId       = saved?.sessionId ?? null;
  const initialOrchestratedId  = saved?.orchestratedTripId ?? null;
  const initialHitlRound       = saved?.hitlRound ?? 0;
  const initialLastPrefs       = saved?.lastPreferences ?? null;

  const {
    messages, phase, tripInfo, itinerary, itineraryJson,
    isLoading, planStatus,
    isModifying, modifyStatus,
    checkpointData, isSubmittingPrefs, hitlRound, lastPreferences,
    modifyCheckpointData, isSubmittingModifyPick,
    sendMessage, cancelConfirm, confirmPlanning, confirmPreferences,
    confirmModifyOption, cancelModifyCheckpoint,
  } = useChat(tripId, initialMessages, initialItinerary, initialItJson, initialPhase, userId, initialCheckpoint, initialSessionId, initialOrchestratedId, initialHitlRound, initialLastPrefs);

  const existingTrip = trips.find(t => t.id === tripId);
  const destination  = tripInfo?.destination ?? existingTrip?.destination;
  const days         = tripInfo?.days        ?? existingTrip?.days;

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  const savedTripRef = useRef(false);
  useEffect(() => {
    if (phase === 'complete' && tripInfo && !savedTripRef.current) {
      savedTripRef.current = true;
      addTrip({ id: tripId, destination: tripInfo.destination, days: tripInfo.days, originCity: tripInfo.origin_city ?? null, createdAt: new Date().toISOString() });
    }
  }, [phase, tripInfo, tripId, addTrip]);

  const isSplit  = phase === 'planning' || phase === 'complete';
  const isHitl   = phase === 'hitl';
  const isSearching = phase === 'researching_r1' || phase === 'planning' || phase === 'updating_options';
  const canChat  = phase === 'collecting' || phase === 'complete';

  const phaseInfo = PHASE_STATUS[phase] ?? null;

  return (
    <div className="chat-page">
      {/* ── Navigation bar ── */}
      <nav className="chat-nav">
        <button className="btn-ghost" onClick={() => navigate('/')}>← Home</button>
        {destination && (
          <span className="trip-title">
            <span>📍 </span>{destination}
            {days && <span style={{ color: 'var(--text-muted)', fontStyle: 'normal', fontSize: '0.85rem', marginLeft: 8 }}>· {days} days</span>}
          </span>
        )}
        <span className="nav-spacer" />
        {isSearching && phaseInfo && (
          <span className="planning-badge">{phaseInfo.icon} {phaseInfo.text}</span>
        )}
        {phase === 'hitl' && (
          <span className="planning-badge">🎯 Choose your preferences</span>
        )}
      </nav>

      {/* ── Body ── */}
      <div className={`chat-body${isSplit ? ' chat-body--split' : ''}${isHitl ? ' chat-body--hitl' : ''}`}>

        {/* Chat panel */}
        <div className="chat-panel">
          {/* Messages — always shown (hidden behind HITL overlay) */}
          {!isHitl && (
            <div className="messages-list">
              {messages.map((msg, i) => (
                <ChatMessage key={i} message={msg} />
              ))}
              {isLoading && <ChatMessage message={{ role: 'assistant', content: '' }} isTyping />}

              {/* Modification mini-checkpoint — inline in message stream */}
              {modifyCheckpointData && (
                <ModifyCheckpoint
                  checkpointData={modifyCheckpointData}
                  onConfirm={confirmModifyOption}
                  onCancel={cancelModifyCheckpoint}
                  isSubmitting={isSubmittingModifyPick}
                />
              )}

              {/* Searching progress indicator */}
              {isSearching && planStatus && (
                <div className="status-indicator">
                  <span className="status-indicator__dot" />
                  {planStatus}
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>
          )}

          {/* HITL checkpoint — replaces message list */}
          {isHitl && (
            <div className="messages-list" style={{ padding: 0 }}>
              <HITLCheckpoint
                key={hitlRound}
                discoveryResult={checkpointData ?? {}}
                onSubmit={confirmPreferences}
                isSubmitting={isSubmittingPrefs}
                previousPreferences={hitlRound > 0 ? lastPreferences : null}
                modifyRoundsLeft={MAX_HITL_ROUNDS - hitlRound}
              />
            </div>
          )}

          {/* Confirm bar */}
          {phase === 'confirming' && (
            <div className="confirm-bar">
              <p>Ready to create your itinerary?</p>
              <div className="confirm-bar__actions">
                <button className="btn-outline" onClick={cancelConfirm}>Change something</button>
                <button className="btn-primary" onClick={confirmPlanning}>✈️ Start Planning!</button>
              </div>
            </div>
          )}

          {canChat && <ChatInput onSend={sendMessage} disabled={isLoading || isModifying} />}
        </div>

        {/* Plan panel — slides in when isSplit */}
        {isSplit && (
          <div className="plan-panel">
            <PlanView
              itinerary={itinerary}
              itineraryJson={itineraryJson}
              planStatus={phase === 'planning' ? planStatus : null}
              modifyStatus={isModifying ? modifyStatus : null}
              tripId={tripId}
              destination={destination}
              days={days}
            />
          </div>
        )}
      </div>
    </div>
  );
}
