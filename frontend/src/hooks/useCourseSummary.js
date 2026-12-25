import { useState, useCallback, useEffect, useRef } from 'react';
import { API_BASE } from '../utils/constants';
import { normalizeCourseSlug } from '../utils/routing';
import { getAuthHeaders } from '../utils/authHeaders';

function upsertThinkingStep(prevSteps, incomingStep) {
  if (!incomingStep || !incomingStep.id) return prevSteps;
  const idx = prevSteps.findIndex((s) => s.id === incomingStep.id);
  if (idx === -1) {
    return [...prevSteps, incomingStep];
  }
  const next = [...prevSteps];
  next[idx] = { ...next[idx], ...incomingStep };
  return next;
}

export default function useCourseSummary(courseName, options = {}) {
  const { enabled = true } = options || {};
  const cleanCourse = (courseName || '').trim();
  const courseSlug = normalizeCourseSlug(cleanCourse);

  const [summaryData, setSummaryData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [hasFetched, setHasFetched] = useState(false);
  const [thinkingSteps, setThinkingSteps] = useState([]);
  const [elapsedMs, setElapsedMs] = useState(0);
  const lastSlugRef = useRef('');
  const fetchedSlugRef = useRef('');

  const fetchSummary = useCallback(async (regenerate = false) => {
    if (!courseSlug) return;
    setLoading(true);
    setError(null);
    setThinkingSteps([]);
    setElapsedMs(0);

    const t0 = performance.now();
    const timer = setInterval(() => {
      setElapsedMs(Math.max(1, Math.round(performance.now() - t0)));
    }, 150);

    try {
      const streamUrl = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/summary/stream`;
      let res;
      if (regenerate) {
        res = await fetch(streamUrl, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ regenerate: true })
        });
      } else {
        const authHeaders = getAuthHeaders();
        res = Object.keys(authHeaders).length > 0
          ? await fetch(streamUrl, { headers: authHeaders })
          : await fetch(streamUrl);
      }

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Server returned ${res.status}`);
      }

      const contentType = res.headers?.get?.('content-type') || '';
      const isSSE = contentType.includes('text/event-stream') && res.body && typeof res.body.getReader === 'function';

      let data = null;
      if (isSSE) {
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split('\n\n');
          buffer = frames.pop() || '';

          for (const frame of frames) {
            const trimmed = frame.trim();
            if (!trimmed || trimmed.startsWith(':')) continue;
            const dataLines = trimmed
              .split('\n')
              .filter((line) => line.startsWith('data:'))
              .map((line) => line.slice(5).trim());
            if (!dataLines.length) continue;

            let evt;
            try {
              evt = JSON.parse(dataLines.join('\n'));
            } catch {
              continue;
            }

            if (evt.type === 'step' && evt.step) {
              setThinkingSteps((prev) => upsertThinkingStep(prev, evt.step));
            } else if (evt.type === 'result') {
              data = evt.data;
              if (Array.isArray(evt.data?.generation_trace) && evt.data.generation_trace.length > 0) {
                setThinkingSteps(evt.data.generation_trace);
              }
            } else if (evt.type === 'error') {
              throw new Error(evt.error || 'Unable to generate course summary.');
            }
          }
        }
      } else {
        data = await res.json();
        if (Array.isArray(data?.generation_trace) && data.generation_trace.length > 0) {
          setThinkingSteps(data.generation_trace);
        }
      }

      const resolved = data?.summary || (data?.executive_summary ? data : null);
      const totalElapsed = Math.max(1, Math.round(performance.now() - t0));
      setElapsedMs(totalElapsed);
      if (resolved) {
        const finalMs =
          resolved.response_time_ms ??
          data?.response_time_ms ??
          (regenerate ? totalElapsed : null);
        setSummaryData(finalMs ? { ...resolved, response_time_ms: finalMs } : resolved);
      } else {
        setSummaryData(null);
      }
    } catch (err) {
      console.error('Failed to load course summary:', err);
      setElapsedMs(Math.max(1, Math.round(performance.now() - t0)));
      setError(err.message || 'Unable to load course summary.');
    } finally {
      clearInterval(timer);
      setLoading(false);
      setHasFetched(true);
    }
  }, [courseSlug]);

  useEffect(() => {
    if (lastSlugRef.current !== courseSlug) {
      lastSlugRef.current = courseSlug;
      fetchedSlugRef.current = '';
      setSummaryData(null);
      setError(null);
      setHasFetched(false);
      setThinkingSteps([]);
      setElapsedMs(0);
    }
    if (courseSlug && enabled && fetchedSlugRef.current !== courseSlug) {
      fetchedSlugRef.current = courseSlug;
      fetchSummary(false);
    }
  }, [courseSlug, enabled, fetchSummary]);

  return {
    summaryData,
    loading,
    error,
    hasFetched,
    thinkingSteps,
    elapsedMs,
    fetchSummary,
    regenerateSummary: () => fetchSummary(true)
  };
}
