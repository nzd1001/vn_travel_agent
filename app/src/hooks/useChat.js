import { useState, useCallback, useRef, useEffect } from 'react';
import {
  sendChatMessage, getSession,
  startOrchestratedPlanning, streamOrchestratedPlanning, submitPreferences,
  startModification, streamModification,
} from '../utils/api';
import { saveConversation } from '../utils/storage';

const INITIAL_MSG = {
  role: 'assistant',
  content: "Xin chào! 👋 Tôi là **Hành Trình AI**, trợ lý du lịch Việt Nam của bạn. Tôi lên kế hoạch cho các chuyến đi **trong nước Việt Nam** — từ Hà Nội và Hạ Long đến Đà Nẵng, Hội An, Đà Lạt và Phú Quốc.\n\nBạn muốn đi đâu ở Việt Nam? 🇻🇳",
};

export function useChat(tripId, initialMessages, initialItinerary, initialItineraryJson, initialPhase, userId, initialCheckpointData = null, initialSessionId = null, initialOrchestratedTripId = null, initialHitlRound = 0, initialLastPreferences = null) {
  const [messages, setMessages]           = useState(initialMessages ?? [INITIAL_MSG]);
  const [phase, setPhase]                 = useState(() => initialPhase ?? (initialMessages ? 'complete' : 'collecting'));
  const [tripInfo, setTripInfo]           = useState(null);
  const [itinerary, setItinerary]         = useState(initialItinerary ?? null);
  const [itineraryJson, setItineraryJson] = useState(initialItineraryJson ?? null);
  const [isLoading, setIsLoading]         = useState(false);
  const [planStatus, setPlanStatus]       = useState('');
  const [isModifying, setIsModifying]     = useState(false);
  const [modifyStatus, setModifyStatus]   = useState('');
  const [sessionId, setSessionId]         = useState(initialSessionId);
  // Orchestrated planning state
  const [orchestratedTripId, setOrchestratedTripId] = useState(initialOrchestratedTripId);
  const [checkpointData, setCheckpointData]         = useState(initialCheckpointData);
  const [isSubmittingPrefs, setIsSubmittingPrefs]   = useState(false);
  // HITL modification loop state
  const [hitlRound, setHitlRound]           = useState(initialHitlRound);
  const [lastPreferences, setLastPreferences] = useState(initialLastPreferences);
  // Modification mini-checkpoint state
  const [modifyCheckpointData, setModifyCheckpointData]     = useState(null);
  const [isSubmittingModifyPick, setIsSubmittingModifyPick] = useState(false);

  const cleanupRef       = useRef(null);
  const modifyCleanupRef = useRef(null);

  useEffect(() => () => {
    cleanupRef.current?.();
    modifyCleanupRef.current?.();
  }, []);

  // Session restore: if no localStorage messages but have sessionId, fetch from DB
  useEffect(() => {
    if (initialMessages || !initialSessionId) return;
    getSession(initialSessionId).then(data => {
      if (data?.messages?.length) {
        setMessages(data.messages);
      }
    }).catch(() => {});
  // Only runs once on mount — intentional
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // HITL restore heal: when reloading into HITL with cards missing photos
  // (e.g. enrichment was rate-limited when the checkpoint was created),
  // reconnect the stream once — the server replays the pending checkpoint
  // with photos re-enriched. Skipped when every card already has a photo.
  useEffect(() => {
    if (initialPhase !== 'hitl' || !initialOrchestratedTripId) return;
    const cards = [
      ...(initialCheckpointData?.hotels ?? []),
      ...(initialCheckpointData?.activities ?? []),
      ...(initialCheckpointData?.attractions ?? []),
    ];
    if (cards.length === 0 || cards.every(c => c.photo_url)) return;
    if (cleanupRef.current) cleanupRef.current();
    cleanupRef.current = streamOrchestratedPlanning(initialOrchestratedTripId, (event) => {
      if (event.type !== 'hitl_checkpoint') return;
      let cpData = event.discovery_result ?? {};
      if (typeof cpData === 'string') { try { cpData = JSON.parse(cpData); } catch { cpData = {}; } }
      setCheckpointData(cpData);
      saveConversation(userId, tripId, {
        messages, checkpointData: cpData, phase: 'hitl', sessionId,
        orchestratedTripId: initialOrchestratedTripId,
        hitlRound, lastPreferences,
      });
    });
  // Only runs once on mount — intentional
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const _tripContext = useCallback(() => {
    if (!tripInfo) return null;
    return `${tripInfo.destination}, ${tripInfo.days} days, budget ${tripInfo.budget}`;
  }, [tripInfo]);

  // ── Chat ──────────────────────────────────────────────────────────────────

  const sendMessage = useCallback(async (content) => {
    if (isModifying) return;
    const newMessages = [...messages, { role: 'user', content }];
    setMessages(newMessages);
    setIsLoading(true);

    try {
      const postPlanTripId = phase === 'complete' ? (orchestratedTripId ?? null) : null;
      const response = await sendChatMessage(newMessages, phase === 'complete' ? itinerary : null, sessionId, postPlanTripId);
      if (response.session_id) setSessionId(response.session_id);

      const allMessages = [...newMessages, { role: 'assistant', content: response.message }];
      setMessages(allMessages);
      saveConversation(userId, tripId, { messages: allMessages, itinerary, phase, sessionId, orchestratedTripId });

      if (response.ready_to_plan && response.trip_info) {
        setTripInfo(response.trip_info);
        setPhase('confirming');
        return;
      }

      if (response.modification_requested && response.modification_request && itinerary) {
        setIsLoading(false);
        setIsModifying(true);
        setModifyStatus('Researching alternatives…');

        try {
          const modTripId = orchestratedTripId ?? tripId;
          const { modify_id } = await startModification(modTripId, itineraryJson, response.modification_request, _tripContext());

          if (modifyCleanupRef.current) modifyCleanupRef.current();
          modifyCleanupRef.current = streamModification(modTripId, modify_id, (event) => {
            if (event.type === 'status') {
              setModifyStatus(event.message);
            } else if (event.type === 'modify_checkpoint') {
              setModifyCheckpointData(event.checkpoint ?? {});
              setIsModifying(false);
              setModifyStatus('');
            } else if (event.type === 'complete') {
              const updatedJson = event.itinerary_json ?? null;
              const updatedMd   = event.itinerary ?? null;
              if (updatedJson) setItineraryJson(updatedJson);
              if (updatedMd)   setItinerary(updatedMd);
              setIsModifying(false);
              setModifyStatus('');
              const doneMsg = `Done! Your **${response.modification_request.what}** has been updated`
                + (response.modification_request.day ? ` on Day ${response.modification_request.day}` : '')
                + `. Check the plan panel to see the changes. 🎉`;
              const doneMessage = { role: 'assistant', content: doneMsg };
              setMessages(prev => [...prev, doneMessage]);
              saveConversation(userId, tripId, {
                messages: [...allMessages, doneMessage],
                itinerary: updatedMd ?? itinerary,
                itinerary_json: updatedJson ?? itineraryJson,
                phase: 'complete',
                sessionId,
                orchestratedTripId,
              });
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
  }, [messages, phase, tripId, itinerary, itineraryJson, isModifying, _tripContext, sessionId, userId, orchestratedTripId]);

  const cancelConfirm = useCallback(() => {
    setPhase('collecting');
    setMessages(prev => [
      ...prev,
      { role: 'assistant', content: "No problem! What would you like to change? 😊" },
    ]);
  }, []);

  // ── Orchestrated planning ─────────────────────────────────────────────────

  const confirmPlanning = useCallback(async () => {
    if (!tripInfo) return;
    setPhase('researching_r1');
    setPlanStatus(`Discovering options for ${tripInfo.destination}…`);
    if (cleanupRef.current) cleanupRef.current();

    let orchTripId;
    try {
      const result = await startOrchestratedPlanning(tripId, tripInfo, sessionId);
      orchTripId = result.trip_id;
      setOrchestratedTripId(orchTripId);
    } catch (err) {
      setPhase('collecting');
      setMessages(prev => [...prev, { role: 'assistant', content: `Failed to start planning: ${err.message}` }]);
      return;
    }

    cleanupRef.current = streamOrchestratedPlanning(orchTripId, (event) => {
      if (event.type === 'status') {
        const statusLabel = {
          context_extractor:    `Analyzing your preferences…`,
          hotel_researcher:     `Discovering hotels in ${tripInfo?.destination}…`,
          activity_researcher:  `Finding things to do…`,
          flight_researcher:    `Searching flights…`,
          synthesizer:          `Processing results…`,
          hitl_checkpoint:      `Preparing options…`,
        }[event.node] ?? event.node ?? event.message ?? '';
        setPlanStatus(statusLabel);

      } else if (event.type === 'hitl_checkpoint') {
        let cpData = event.discovery_result ?? {};
        if (typeof cpData === 'string') { try { cpData = JSON.parse(cpData); } catch { cpData = {}; } }
        setCheckpointData(cpData);
        setPhase('hitl');
        setPlanStatus('');
        saveConversation(userId, tripId, { messages, checkpointData: cpData, phase: 'hitl', sessionId, orchestratedTripId: orchTripId });

      } else if (event.type === 'complete') {
        if (event.itinerary_json) setItineraryJson(event.itinerary_json);
        if (event.itinerary)      setItinerary(event.itinerary);
        setCheckpointData(null);
        setPhase('complete');
        const doneMsg = `Your **${tripInfo.days}-day itinerary** for **${tripInfo.destination}** is ready! 🎉\n\nSwitch to the **Itinerary Plan** tab to view it. You can also ask me any questions about your trip here!`;
        setMessages(prev => {
          const newMsgs = [...prev, { role: 'assistant', content: doneMsg }];
          saveConversation(userId, tripId, {
            messages: newMsgs,
            itinerary: event.itinerary,
            itinerary_json: event.itinerary_json,
            phase: 'complete',
            sessionId,
            orchestratedTripId: orchTripId,
          });
          return newMsgs;
        });

      } else if (event.type === 'error') {
        setPhase('collecting');
        setCheckpointData(null);
        setMessages(prev => [...prev, { role: 'assistant', content: `Planning failed: ${event.error ?? event.message}. Please try again.` }]);
      }
    });
  }, [tripId, tripInfo, userId, sessionId, messages]);

  // ── HITL preferences ──────────────────────────────────────────────────────

  const confirmPreferences = useCallback(async (preferencePacket) => {
    if (!orchestratedTripId) return;
    setIsSubmittingPrefs(true);
    const isModifyRequest = preferencePacket.action === 'modify';
    setLastPreferences(preferencePacket);
    try {
      await submitPreferences(orchestratedTripId, preferencePacket);
      // 'updating_options' is intentionally never persisted to localStorage —
      // a refresh mid-re-research degrades to the previous 'hitl' cards.
      setPhase(isModifyRequest ? 'updating_options' : 'planning');
      setPlanStatus(isModifyRequest ? 'Updating your options…' : 'Deep researching your picks…');

      // Re-open SSE stream to track planning → complete (or → hitl on a modify round)
      if (cleanupRef.current) cleanupRef.current();
      const orchTripId = orchestratedTripId;
      cleanupRef.current = streamOrchestratedPlanning(orchTripId, (event) => {
        if (event.type === 'status') {
          const label = {
            hitl_modification_router: 'Understanding your request…',
            hotel_researcher:      'Re-discovering hotels…',
            activity_researcher:   'Re-discovering things to do…',
            synthesizer:           'Processing results…',
            hitl_checkpoint:       'Preparing options…',
            restaurant: 'Finding restaurants…',
            planner:    'Building your itinerary…',
            finalize:   'Finalizing…',
          }[event.node] ?? event.node ?? event.message ?? '';
          setPlanStatus(label);
        } else if (event.type === 'hitl_checkpoint') {
          // Modification round complete — updated cards arrive, back to HITL
          let cpData = event.discovery_result ?? {};
          if (typeof cpData === 'string') { try { cpData = JSON.parse(cpData); } catch { cpData = {}; } }
          setCheckpointData(cpData);
          setPhase('hitl');
          setPlanStatus('');
          setHitlRound(r => {
            const next = r + 1;
            saveConversation(userId, tripId, {
              messages, checkpointData: cpData, phase: 'hitl', sessionId,
              orchestratedTripId: orchTripId, hitlRound: next, lastPreferences: preferencePacket,
            });
            return next;
          });
        } else if (event.type === 'complete') {
          if (event.itinerary_json) setItineraryJson(event.itinerary_json);
          if (event.itinerary)      setItinerary(event.itinerary);
          setCheckpointData(null);
          setPhase('complete');
          const doneMsg = `Your itinerary is ready! 🎉\n\nSwitch to the **Itinerary Plan** tab to view it.`;
          setMessages(prev => {
            const newMsgs = [...prev, { role: 'assistant', content: doneMsg }];
            saveConversation(userId, tripId, {
              messages: newMsgs,
              itinerary: event.itinerary,
              itinerary_json: event.itinerary_json,
              phase: 'complete',
              sessionId,
              orchestratedTripId: orchTripId,
            });
            return newMsgs;
          });
        } else if (event.type === 'error') {
          setPhase('collecting');
          setCheckpointData(null);
          setMessages(prev => [...prev, { role: 'assistant', content: `Planning failed: ${event.error ?? event.message}. Please try again.` }]);
        }
      });
    } catch (err) {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `Failed to submit preferences: ${err.message}. Please try again.` },
      ]);
    } finally {
      setIsSubmittingPrefs(false);
    }
  }, [orchestratedTripId, userId, tripId, sessionId, messages]);

  // ── Modification mini-checkpoint ─────────────────────────────────────────

  const confirmModifyOption = useCallback(async (selectedOption) => {
    if (!selectedOption) return;
    setIsSubmittingModifyPick(true);
    try {
      // Resume the modification with the chosen option injected as a preference hint.
      // Backend will emit 'complete' after applying it.
      const modTripId = orchestratedTripId ?? tripId;
      const { modify_id } = await startModification(
        modTripId,
        itineraryJson,
        { what: modifyCheckpointData?.change_type ?? 'activity', details: selectedOption.name, day: modifyCheckpointData?.day },
        null,
      );
      setModifyCheckpointData(null);
      setIsModifying(true);
      setModifyStatus('Applying your pick…');
      if (modifyCleanupRef.current) modifyCleanupRef.current();
      modifyCleanupRef.current = streamModification(modTripId, modify_id, (event) => {
        if (event.type === 'status') {
          setModifyStatus(event.message);
        } else if (event.type === 'complete') {
          const updatedJson = event.itinerary_json ?? null;
          const updatedMd   = event.itinerary ?? null;
          if (updatedJson) setItineraryJson(updatedJson);
          if (updatedMd)   setItinerary(updatedMd);
          setIsModifying(false);
          setModifyStatus('');
          const doneMsg = `Done! **${selectedOption.name}** has been added to your itinerary. 🎉`;
          const doneMessage = { role: 'assistant', content: doneMsg };
          setMessages(prev => {
            const next = [...prev, doneMessage];
            saveConversation(userId, tripId, {
              messages: next,
              itinerary: updatedMd ?? itinerary,
              itinerary_json: updatedJson ?? itineraryJson,
              phase: 'complete',
              sessionId,
              orchestratedTripId,
            });
            return next;
          });
        } else if (event.type === 'error') {
          setIsModifying(false);
          setModifyStatus('');
          setMessages(prev => [
            ...prev,
            { role: 'assistant', content: `Couldn't apply that change: ${event.message}. Please try again.` },
          ]);
        }
      });
    } catch (err) {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `Failed to apply change: ${err.message}. Please try again.` },
      ]);
    } finally {
      setIsSubmittingModifyPick(false);
    }
  }, [orchestratedTripId, tripId, itineraryJson, itinerary, modifyCheckpointData, userId, sessionId]);

  const cancelModifyCheckpoint = useCallback(() => {
    setModifyCheckpointData(null);
    setMessages(prev => [
      ...prev,
      { role: 'assistant', content: "No problem, keeping your current itinerary. 👍" },
    ]);
  }, []);

  return {
    messages, phase, tripInfo, itinerary, itineraryJson,
    isLoading, planStatus,
    isModifying, modifyStatus,
    sessionId,
    checkpointData, isSubmittingPrefs, hitlRound, lastPreferences,
    modifyCheckpointData, isSubmittingModifyPick,
    sendMessage, cancelConfirm, confirmPlanning, confirmPreferences,
    confirmModifyOption, cancelModifyCheckpoint,
  };
}
