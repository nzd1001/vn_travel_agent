import { useState, useCallback, useRef } from 'react';
import { sendChatMessage, startPlanning, streamPlanning } from '../utils/api';
import { saveConversation } from '../utils/storage';

const INITIAL_MSG = {
  role: 'assistant',
  content: "Xin chào! 👋 I'm **Hành Trình AI**, your Vietnamese travel assistant. I'm excited to help you plan an amazing trip!\n\nWhere would you like to go? 🌍",
};

// phase: 'collecting' | 'confirming' | 'planning' | 'complete' | 'error'
export function useChat(tripId, initialMessages, initialItinerary, initialPhase) {
  const [messages, setMessages] = useState(initialMessages ?? [INITIAL_MSG]);
  const [phase, setPhase] = useState(() => initialPhase ?? (initialMessages ? 'complete' : 'collecting'));
  const [tripInfo, setTripInfo] = useState(null);
  const [itinerary, setItinerary] = useState(initialItinerary ?? null);
  const [isLoading, setIsLoading] = useState(false);
  const [planStatus, setPlanStatus] = useState('');
  const cleanupRef = useRef(null);

  const sendMessage = useCallback(async (content) => {
    const newMessages = [...messages, { role: 'user', content }];
    setMessages(newMessages);
    setIsLoading(true);

    try {
      const response = await sendChatMessage(
        newMessages,
        phase === 'complete' ? itinerary : null
      );
      const allMessages = [...newMessages, { role: 'assistant', content: response.message }];
      setMessages(allMessages);
      saveConversation(tripId, { messages: allMessages });

      if (response.ready_to_plan && response.trip_info) {
        setTripInfo(response.trip_info);
        setPhase('confirming');
      }
    } catch (err) {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `Sorry, something went wrong: ${err.message}. Please try again.` },
      ]);
    } finally {
      setIsLoading(false);
    }
  }, [messages, phase, tripId, itinerary]);

  const cancelConfirm = useCallback(() => {
    setPhase('collecting');
    setMessages(prev => [
      ...prev,
      { role: 'assistant', content: "No problem! What would you like to change? 😊" },
    ]);
  }, []);

  const confirmPlanning = useCallback(async () => {
    if (!tripInfo) return;
    setPhase('planning');
    setPlanStatus(`Starting trip planner for ${tripInfo.destination}...`);
    if (cleanupRef.current) cleanupRef.current();

    try {
      await startPlanning(tripId, tripInfo);
    } catch (err) {
      setPhase('error');
      setMessages(prev => [...prev, { role: 'assistant', content: `Failed to start planning: ${err.message}` }]);
      return;
    }

    cleanupRef.current = streamPlanning(tripId, (event) => {
      if (event.type === 'status') {
        setPlanStatus(event.message);
      } else if (event.type === 'complete') {
        setItinerary(event.itinerary);
        setPhase('complete');
        const doneMsg = `Your **${tripInfo.days}-day itinerary** for **${tripInfo.destination}** is ready! 🎉\n\nSwitch to the **Itinerary Plan** tab to view it. You can also ask me any questions about your trip here!`;
        setMessages(prev => {
          const newMsgs = [...prev, { role: 'assistant', content: doneMsg }];
          saveConversation(tripId, { messages: newMsgs, itinerary: event.itinerary, phase: 'complete' });
          return newMsgs;
        });
      } else if (event.type === 'error') {
        setPhase('error');
        setMessages(prev => [...prev, { role: 'assistant', content: `Planning failed: ${event.message}. Please try again.` }]);
      }
    });
  }, [tripId, tripInfo]);

  return {
    messages,
    phase,
    tripInfo,
    itinerary,
    isLoading,
    planStatus,
    sendMessage,
    cancelConfirm,
    confirmPlanning,
  };
}
