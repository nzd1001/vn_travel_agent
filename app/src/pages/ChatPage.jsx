import { useEffect, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { getConversation } from '../utils/storage';
import { useAuth } from '../hooks/useAuth';
import { useChat } from '../hooks/useChat';
import { useTrips } from '../hooks/useTrips';
import ChatMessage from '../components/ChatMessage';
import ChatInput from '../components/ChatInput';
import PlanView from '../components/PlanView';

export default function ChatPage() {
  const { tripId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const { addTrip, trips } = useTrips(userId);
  const messagesEndRef = useRef(null);

  const saved = getConversation(userId, tripId);
  const initialMessages      = saved?.messages?.length ? saved.messages : null;
  const initialItinerary     = saved?.itinerary ?? null;
  const initialItineraryJson = saved?.itinerary_json ?? null;
  const initialPhase         = saved?.phase ?? null;

  const {
    messages, phase, tripInfo, itinerary, itineraryJson,
    isLoading, planStatus,
    isModifying, modifyStatus,
    sendMessage, cancelConfirm, confirmPlanning,
  } = useChat(tripId, initialMessages, initialItinerary, initialItineraryJson, initialPhase, userId);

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
      addTrip({ id: tripId, destination: tripInfo.destination, days: tripInfo.days, createdAt: new Date().toISOString() });
    }
  }, [phase, tripInfo, tripId, addTrip]);

  /* Layout: split when planning or complete */
  const isSplit = phase === 'planning' || phase === 'complete';
  const canChat = phase === 'collecting' || phase === 'complete';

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
        {phase === 'planning' && <span className="planning-badge">Planning</span>}
      </nav>

      {/* ── Body: single column → split panel ── */}
      <div className={`chat-body${isSplit ? ' chat-body--split' : ''}`}>

        {/* Chat panel — always visible */}
        <div className="chat-panel">
          <div className="messages-list">
            {messages.map((msg, i) => (
              <ChatMessage key={i} message={msg} />
            ))}
            {isLoading && <ChatMessage message={{ role: 'assistant', content: '' }} isTyping />}
            <div ref={messagesEndRef} />
          </div>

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
