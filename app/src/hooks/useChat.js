import { useState, useCallback, useRef, useEffect } from 'react';
import { sendChatMessage, startPlanning, streamPlanning, startModification, streamModification } from '../utils/api';
import { saveConversation } from '../utils/storage';

const INITIAL_MSG = {
  role: 'assistant',
  content: "Xin chào! 👋 I'm **Hành Trình AI**, your Vietnamese travel assistant. I'm excited to help you plan an amazing trip!\n\nWhere would you like to go? 🌍",
};

export function useChat(tripId, initialMessages, initialItinerary, initialItineraryJson, initialPhase, userId) {
  const [messages, setMessages] = useState(initialMessages ?? [INITIAL_MSG]);
  const [phase, setPhase] = useState(() => initialPhase ?? (initialMessages ? 'complete' : 'collecting'));
  const [tripInfo, setTripInfo] = useState(null);
  const [itinerary, setItinerary] = useState(initialItinerary ?? null);
  const [itineraryJson, setItineraryJson] = useState(initialItineraryJson ?? null);
  const [isLoading, setIsLoading] = useState(false);
  const [planStatus, setPlanStatus] = useState('');
  const [isModifying, setIsModifying] = useState(false);
  const [modifyStatus, setModifyStatus] = useState('');
  const [sessionId, setSessionId] = useState(null);
  const cleanupRef = useRef(null);
  const modifyCleanupRef = useRef(null);

  useEffect(() => () => {
    cleanupRef.current?.();
    modifyCleanupRef.current?.();
  }, []);

  const _tripContext = useCallback(() => {
    if (!tripInfo) return null;
    return `${tripInfo.destination}, ${tripInfo.days} days, budget ${tripInfo.budget}`;
  }, [tripInfo]);

  const sendMessage = useCallback(async (content) => {
    if (isModifying) return;
    const newMessages = [...messages, { role: 'user', content }];
    setMessages(newMessages);
    setIsLoading(true);

    try {
      const response = await sendChatMessage(
        newMessages,
        phase === 'complete' ? itinerary : null,
        sessionId,
      );
      if (response.session_id) setSessionId(response.session_id);

      const allMessages = [...newMessages, { role: 'assistant', content: response.message }];
      setMessages(allMessages);
      saveConversation(userId, tripId, { messages: allMessages, itinerary, phase });

      if (response.ready_to_plan && response.trip_info) {
        setTripInfo(response.trip_info);
        setPhase('confirming');
        return;
      }

      if (response.modification_requested && response.modification_request && itinerary) {
        setIsLoading(false);
        setIsModifying(true);
        setModifyStatus('Researching alternatives...');

        try {
          const { modify_id } = await startModification(
            tripId,
            itineraryJson,
            response.modification_request,
            _tripContext(),
          );

          if (modifyCleanupRef.current) modifyCleanupRef.current();
          modifyCleanupRef.current = streamModification(tripId, modify_id, (event) => {
            if (event.type === 'status') {
              setModifyStatus(event.message);
            } else if (event.type === 'complete') {
              const updatedJson = event.itinerary_json ?? null;
              const updatedMd = event.itinerary ?? null;
              if (updatedJson) setItineraryJson(updatedJson);
              if (updatedMd) setItinerary(updatedMd);
              setIsModifying(false);
              setModifyStatus('');
              const doneMsg = `Done! Your **${response.modification_request.what}** has been updated`
                + (response.modification_request.day ? ` on Day ${response.modification_request.day}` : '')
                + `. Check the plan panel to see the changes. 🎉`;
              const doneMessage = { role: 'assistant', content: doneMsg };
              setMessages(prev => [...prev, doneMessage]);
              saveConversation(userId, tripId, { messages: [...allMessages, doneMessage], itinerary: updatedMd ?? itinerary, itinerary_json: updatedJson ?? itineraryJson, phase: 'complete' });
            } else if (event.type === 'error') {
              setIsModifying(false);
              setModifyStatus('');
              setMessages(prev => [
                ...prev,
                { role: 'assistant', content: `Sorry, I couldn't apply that change: ${event.message}. Please try again.` },
              ]);
            }
          });
        } catch (err) {
          setIsModifying(false);
          setModifyStatus('');
          setMessages(prev => [
            ...prev,
            { role: 'assistant', content: `Failed to start modification: ${err.message}. Please try again.` },
          ]);
        }
        return;
      }

    } catch (err) {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `Sorry, something went wrong: ${err.message}. Please try again.` },
      ]);
    } finally {
      setIsLoading(false);
    }
  }, [messages, phase, tripId, itinerary, isModifying, _tripContext, sessionId, userId]);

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
        if (event.itinerary_json) setItineraryJson(event.itinerary_json);
        if (event.itinerary) setItinerary(event.itinerary);
        setPhase('complete');
        const doneMsg = `Your **${tripInfo.days}-day itinerary** for **${tripInfo.destination}** is ready! 🎉\n\nSwitch to the **Itinerary Plan** tab to view it. You can also ask me any questions about your trip here!`;
        setMessages(prev => {
          const newMsgs = [...prev, { role: 'assistant', content: doneMsg }];
          saveConversation(userId, tripId, { messages: newMsgs, itinerary: event.itinerary, itinerary_json: event.itinerary_json, phase: 'complete' });
          return newMsgs;
        });
      } else if (event.type === 'error') {
        setPhase('error');
        setMessages(prev => [...prev, { role: 'assistant', content: `Planning failed: ${event.message}. Please try again.` }]);
      }
    });
  }, [tripId, tripInfo]);

  return {
    messages, phase, tripInfo, itinerary, itineraryJson,
    isLoading, planStatus,
    isModifying, modifyStatus,
    sessionId,
    sendMessage, cancelConfirm, confirmPlanning,
  };
}
