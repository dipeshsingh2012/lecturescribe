import { useState, useRef, useCallback } from 'react';
import { getAuthHeaders } from '../utils/authHeaders';

export function upsertThinkingStep(prevSteps, nextStep) {
  if (!nextStep || !nextStep.id) return prevSteps;
  const filtered = nextStep.id === 'init'
    ? prevSteps
    : prevSteps.filter((s) => s.id !== 'init');
  const existingIdx = filtered.findIndex((s) => s.id === nextStep.id);
  if (existingIdx === -1) return [...filtered, nextStep];
  return filtered.map((s, idx) => (idx === existingIdx ? { ...s, ...nextStep } : s));
}

async function parseErrorMessage(res, defaultMessage) {
  const errData = await res.json().catch(() => ({}));
  return errData?.detail || errData?.error || `${defaultMessage} (${res.status})`;
}

export function useCopilotChatStream() {
  const [liveSteps, setLiveSteps] = useState([]);
  const [streamingReply, setStreamingReply] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef(null);

  const cancelStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsStreaming(false);
  }, []);

  const resetSteps = useCallback(() => {
    setLiveSteps([]);
  }, []);

  const streamTurn = useCallback(async ({
    streamUrl,
    fallbackUrl = null,
    body,
    initialStep = null,
    errorPrefix = 'Co-pilot reply failed'
  }) => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    const seeded = initialStep ? [initialStep] : [];
    const collectedSteps = [...seeded];
    let streamedText = '';
    setLiveSteps(seeded);
    setStreamingReply('');
    setIsStreaming(true);

    try {
      const headers = getAuthHeaders({ 'Content-Type': 'application/json' });
      let res = await fetch(streamUrl, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
        signal: controller.signal
      });

      if (!res.ok && fallbackUrl && (res.status === 404 || res.status === 405)) {
        res = await fetch(fallbackUrl, {
          method: 'POST',
          headers,
          body: JSON.stringify(body),
          signal: controller.signal
        });
      }

      if (!res.ok) {
        throw new Error(await parseErrorMessage(res, errorPrefix));
      }

      const contentType = String(res.headers?.get?.('content-type') || '').toLowerCase();
      const reader = res.body?.getReader?.();

      if (!reader || !contentType.includes('text/event-stream')) {
        const data = await res.json();
        const finalSteps = Array.isArray(data?.thinking_steps) && data.thinking_steps.length > 0
          ? data.thinking_steps
          : collectedSteps.filter((s) => s.id !== 'init');
        return { data, steps: finalSteps };
      }

      const decoder = new TextDecoder();
      let buffer = '';
      let resultData = null;

      const processFrame = (frame) => {
        const dataLine = frame
          .split('\n')
          .find((ln) => ln.startsWith('data:'));
        if (!dataLine) return;
        let evt;
        try {
          evt = JSON.parse(dataLine.slice(5).trim());
        } catch {
          return;
        }
        if (evt.type === 'step' && evt.step) {
          const updated = upsertThinkingStep(collectedSteps, evt.step);
          collectedSteps.splice(0, collectedSteps.length, ...updated);
          setLiveSteps([...collectedSteps]);
        } else if (evt.type === 'token' && typeof evt.delta === 'string') {
          streamedText += evt.delta;
          setStreamingReply(streamedText);
        } else if (evt.type === 'result' && evt.data) {
          resultData = evt.data;
          setStreamingReply('');
        } else if (evt.type === 'done') {
          resultData = evt;
          setStreamingReply('');
        } else if (evt.type === 'error') {
          throw new Error(evt.error || `${errorPrefix}.`);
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
      }
      if (buffer.trim()) {
        processFrame(buffer);
      }

      if (!resultData) {
        throw new Error(`${errorPrefix}: stream ended before a response was received.`);
      }

      const finalSteps = Array.isArray(resultData?.thinking_steps) && resultData.thinking_steps.length > 0
        ? resultData.thinking_steps
        : collectedSteps.filter((s) => s.id !== 'init');
      return { data: resultData, steps: finalSteps };
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setIsStreaming(false);
      setStreamingReply('');
    }
  }, []);

  return {
    liveSteps,
    streamingReply,
    isStreaming,
    streamTurn,
    cancelStream,
    resetSteps
  };
}
