import { useState, useRef, useCallback } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

function upsertStepList(prevSteps, nextStep) {
  if (!nextStep || !nextStep.id) return prevSteps;
  const existingIdx = prevSteps.findIndex((s) => s.id === nextStep.id);
  if (existingIdx === -1) return [...prevSteps, nextStep];
  return prevSteps.map((s, idx) => (idx === existingIdx ? { ...s, ...nextStep } : s));
}

export function useNotebookAgentStream({ courseSlug, sessionId, onNotebookUpdate }) {
  // Agent Mode defaults to ON (Google Colab Data Science Agent style): multi-turn
  // context-aware thinking model decides 'discuss' vs 'execute'; OFF = Chat Only.
  const [agentPreference, setAgentPreference] = useState(true);
  const [agentSteps, setAgentSteps] = useState([]);
  const [streamingReply, setStreamingReply] = useState('');
  const [isTraceExpanded, setIsTraceExpanded] = useState(true);
  const abortRef = useRef(null);

  const isAgentMode = agentPreference === true;
  const toggleAgentMode = useCallback(() => {
    setAgentPreference((prev) => (prev === true ? false : true));
  }, []);

  const shouldRunAgentForPrompt = useCallback(
    () => agentPreference === true,
    [agentPreference]
  );

  const cancelAgentRun = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  const runNotebookAgent = useCallback(
    async ({ message, chatHistory, cells, modelName, replaceHistory = false }) => {
      cancelAgentRun();
      const controller = new AbortController();
      abortRef.current = controller;
      const liveSteps = [];
      let streamedText = '';
      setAgentSteps([]);
      setStreamingReply('');
      setIsTraceExpanded(true);

      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/agent-stream`;
      const res = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          message,
          chat_history: (chatHistory || []).slice(-12),
          cells: cells || [],
          model_name: modelName || undefined,
          replace_history: Boolean(replaceHistory)
        }),
        signal: controller.signal
      });

      if (!res.ok) {
        throw new Error(`Notebook Agent request failed (${res.status})`);
      }

      const reader = res.body?.getReader?.();
      if (!reader) {
        const fallbackData = await res.json();
        return { donePayload: fallbackData, steps: liveSteps };
      }

      const decoder = new TextDecoder();
      let buffer = '';
      let donePayload = null;

      const processFrame = (frame) => {
        const dataLine = frame
          .split('\n')
          .find((ln) => ln.startsWith('data:'));
        if (!dataLine) return;
        try {
          const evt = JSON.parse(dataLine.slice(5).trim());
          if (evt.type === 'step' && evt.step) {
            const updated = upsertStepList(liveSteps, evt.step);
            liveSteps.splice(0, liveSteps.length, ...updated);
            setAgentSteps([...liveSteps]);
          } else if (evt.type === 'token' && typeof evt.delta === 'string') {
            streamedText += evt.delta;
            setStreamingReply(streamedText);
          } else if (evt.type === 'notebook_update' && evt.notebook_json) {
            if (onNotebookUpdate) {
              onNotebookUpdate(evt.notebook_json, evt.draft_markdown);
            }
          } else if (evt.type === 'done') {
            donePayload = evt;
            setStreamingReply('');
            if (evt.notebook_json && onNotebookUpdate) {
              onNotebookUpdate(evt.notebook_json, evt.draft_markdown);
            }
          }
        } catch {
          // Ignore malformed keepalive frames
        }
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() || '';
        for (const frame of frames) {
          processFrame(frame);
        }
        if (donePayload) {
          if (typeof reader.cancel === 'function') {
            reader.cancel().catch(() => {});
          }
          break;
        }
      }
      if (!donePayload && buffer.trim()) {
        processFrame(buffer);
      }
      return { donePayload, steps: [...liveSteps] };
    },
    [cancelAgentRun, courseSlug, onNotebookUpdate, sessionId]
  );

  return {
    agentPreference,
    isAgentMode,
    toggleAgentMode,
    shouldRunAgentForPrompt,
    agentSteps,
    streamingReply,
    isTraceExpanded,
    setIsTraceExpanded,
    runNotebookAgent,
    cancelAgentRun
  };
}
