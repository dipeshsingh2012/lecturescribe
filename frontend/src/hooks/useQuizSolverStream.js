import { useState, useRef, useCallback } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

function upsertStepList(prevSteps, nextStep) {
  if (!nextStep || !nextStep.id) return prevSteps;
  const existingIdx = prevSteps.findIndex((s) => s.id === nextStep.id);
  if (existingIdx === -1) return [...prevSteps, nextStep];
  return prevSteps.map((s, idx) => (idx === existingIdx ? { ...s, ...nextStep } : s));
}

export function useQuizSolverStream({ courseSlug, onQuestionSolved, onSolveDone }) {
  const [solvingQuiz, setSolvingQuiz] = useState(false);
  const [solvingQuestionId, setSolvingQuestionId] = useState(null);
  const [solverSteps, setSolverSteps] = useState([]);
  const [isTraceExpanded, setIsTraceExpanded] = useState(true);
  const [solverError, setSolverError] = useState(null);
  const abortRef = useRef(null);

  const clearSolverError = useCallback(() => {
    setSolverError(null);
  }, []);

  const cancelSolve = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setSolvingQuiz(false);
    setSolvingQuestionId(null);
  }, []);

  const runSolveStream = useCallback(
    async (quizId, payload = {}, singleQuestionId = null) => {
      if (!courseSlug || !quizId) return null;
      if (abortRef.current) {
        abortRef.current.abort();
      }
      const controller = new AbortController();
      abortRef.current = controller;

      setSolvingQuiz(true);
      setSolvingQuestionId(singleQuestionId);
      setSolverError(null);
      setSolverSteps([]);
      setIsTraceExpanded(true);

      let donePayload = null;
      const liveSteps = [];
      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/quiz/history/${encodeURIComponent(quizId)}/solve`;

      try {
        const res = await fetch(url, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify(payload),
          signal: controller.signal
        });

        if (!res.ok) {
          const errJson = await res.json().catch(() => ({}));
          const detail = errJson.detail || `AI solver request failed (${res.status})`;
          setSolverError(detail);
          return null;
        }

        const reader = res.body?.getReader?.();
        if (!reader) {
          const fallback = await res.json().catch(() => null);
          if (fallback && typeof onSolveDone === 'function') {
            onSolveDone(fallback);
          }
          return fallback;
        }

        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split('\n\n');
          buffer = frames.pop() || '';
          for (const frame of frames) {
            const dataLine = frame
              .split('\n')
              .find((ln) => ln.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const evt = JSON.parse(dataLine.slice(5).trim());
              if (evt.type === 'step' && evt.step) {
                const updated = upsertStepList(liveSteps, evt.step);
                liveSteps.splice(0, liveSteps.length, ...updated);
                setSolverSteps([...liveSteps]);
              } else if (evt.type === 'question_solved' && evt.question_id != null && evt.ai_solution) {
                if (typeof onQuestionSolved === 'function') {
                  onQuestionSolved(evt.question_id, evt.ai_solution);
                }
              } else if (evt.type === 'done') {
                donePayload = evt;
                if (typeof onSolveDone === 'function') {
                  onSolveDone(evt);
                }
              } else if (evt.type === 'error' && evt.error) {
                setSolverError(evt.error);
              }
            } catch {
              // Ignore malformed keepalive frames
            }
          }
        }
        return donePayload;
      } catch (err) {
        if (err?.name !== 'AbortError') {
          setSolverError(err?.message || 'Unable to solve quiz questions.');
        }
        return null;
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
        setSolvingQuiz(false);
        setSolvingQuestionId(null);
      }
    },
    [courseSlug, onQuestionSolved, onSolveDone]
  );

  const solveAllQuestions = useCallback(
    (quizId, { forceResolve = false, preferredModel = null, includeSlides = true } = {}) => {
      return runSolveStream(
        quizId,
        {
          force_resolve: Boolean(forceResolve),
          include_slides: Boolean(includeSlides),
          ...(preferredModel ? { preferred_model: preferredModel } : {})
        },
        null
      );
    },
    [runSolveStream]
  );

  const solveSingleQuestion = useCallback(
    (quizId, questionId, { forceResolve = true, preferredModel = null, includeSlides = true } = {}) => {
      if (questionId == null) return Promise.resolve(null);
      return runSolveStream(
        quizId,
        {
          question_ids: [Number(questionId)],
          force_resolve: Boolean(forceResolve),
          include_slides: Boolean(includeSlides),
          ...(preferredModel ? { preferred_model: preferredModel } : {})
        },
        Number(questionId)
      );
    },
    [runSolveStream]
  );

  return {
    solvingQuiz,
    solvingQuestionId,
    solverSteps,
    isTraceExpanded,
    setIsTraceExpanded,
    solverError,
    clearSolverError,
    solveAllQuestions,
    solveSingleQuestion,
    cancelSolve
  };
}
