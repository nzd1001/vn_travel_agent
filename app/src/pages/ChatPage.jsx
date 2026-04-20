import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { getConversation } from '../utils/storage';
import { useChat } from '../hooks/useChat';
import { useTrips } from '../hooks/useTrips';
import ChatMessage from '../components/ChatMessage';
import ChatInput from '../components/ChatInput';
import PlanView from '../components/PlanView';

export default function ChatPage() {
  const { tripId } = useParams();
  const navigate = useNavigate();
  const { addTrip } = useTrips();
  const [activeTab, setActiveTab] = useState('chat');
  const messagesEndRef = useRef(null);

  const saved = getConversation(tripId);
  const initialMessages = saved?.messages?.length ? saved.messages : null;

  const {
    messages, phase, tripInfo, itinerary,
    isLoading, planStatus,
    sendMessage, cancelConfirm, confirmPlanning,
  } = useChat(tripId, initialMessages);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  const savedTripRef = useRef(false);
  useEffect(() => {
    if (phase === 'complete' && tripInfo && !savedTripRef.current) {
      savedTripRef.current = true;
      addTrip({
        id: tripId,
        destination: tripInfo.destination,
        days: tripInfo.days,
        createdAt: new Date().toISOString(),
      });
    }
  }, [phase, tripInfo, tripId, addTrip]);

  const showTabs = phase === 'planning' || phase === 'complete';
  const canChat = phase === 'collecting' || phase === 'complete';

  return (
    <div className="chat-page">
      <nav className="chat-nav">
        <button className="btn-ghost" onClick={() => navigate('/')}>← Home</button>
        {tripInfo && <span className="trip-title">📍 {tripInfo.destination}</span>}
      </nav>

      {showTabs && (
        <div className="tab-bar">
          <button
            className={`tab ${activeTab === 'chat' ? 'tab--active' : ''}`}
            onClick={() => setActiveTab('chat')}
          >
            💬 Chat
          </button>
          <button
            className={`tab ${activeTab === 'plan' ? 'tab--active' : ''}`}
            onClick={() => setActiveTab('plan')}
          >
            📋 Itinerary Plan
          </button>
        </div>
      )}

      <div className="chat-body">
        {(!showTabs || activeTab === 'chat') && (
          <div className="chat-panel">
            <div className="messages-list">
              {messages.map((msg, i) => (
                <ChatMessage key={i} message={msg} />
              ))}
              {isLoading && (
                <ChatMessage message={{ role: 'assistant', content: '' }} isTyping />
              )}
              <div ref={messagesEndRef} />
            </div>

            {phase === 'confirming' && (
              <div className="confirm-bar">
                <p>Ready to create your itinerary?</p>
                <div className="confirm-bar__actions">
                  <button className="btn-outline" onClick={cancelConfirm}>
                    Change something
                  </button>
                  <button className="btn-primary" onClick={confirmPlanning}>
                    ✈️ Start Planning!
                  </button>
                </div>
              </div>
            )}

            {canChat && (
              <ChatInput onSend={sendMessage} disabled={isLoading} />
            )}
          </div>
        )}

        {showTabs && activeTab === 'plan' && (
          <PlanView
            itinerary={itinerary}
            planStatus={phase === 'planning' ? planStatus : null}
            tripId={tripId}
            destination={tripInfo?.destination}
            days={tripInfo?.days}
          />
        )}
      </div>
    </div>
  );
}
