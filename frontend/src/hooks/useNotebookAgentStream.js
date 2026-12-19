import { useState, useRef, useCallback } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

const MULTIPART_SUBPART_TOKENS = ['1a', '1b', '2a', '2b', '3a', '4a', '5a', '6a', '7a', 'task 1', 'task 2', 'task 3'];
const DOC_SOLVE_INTENT_RE = /\b(solve|implement|code|build|complete|generate|write\s+(?:the\s+)?(?:code|solution|notebook|cells)|do\s+(?:all|the)\s+(?:tasks?|assignment|parts?)|run\s+(?:all|the)\s+(?:tests?|analysis))\b/i;
const DOC_EXT_RE = /\.(pdf|docx|pptx)$/i;

export function isMultiPartLabBrief(text, workspaceFiles = []) {
  const clean = String(text || '').trim();
  if (clean.length >= 900) return true;
  const lower = clean.toLowerCase();
  const hits = MULTIPART_SUBPART_TOKENS.filter((tok) => lower.includes(tok)).length;
  if (hits >= 3) return true;
  const hasUploadedDoc = Array.isArray(workspaceFiles)
    && workspaceFiles.some((f) => DOC_EXT_RE.test(String(f?.filename || '')));
  return hasUploadedDoc && DOC_SOLVE_INTENT_RE.test(clean);
}

function upsertStepList(prevSteps, nextStep) {
  if (!nextStep || !nextStep.id) return prevSteps;
  const existingIdx = prevSteps.findIndex((s) => s.id === nextStep.id);
  if (existingIdx === -1) return [...prevSteps, nextStep];
  return prevSteps.map((s, idx) => (idx === existingIdx ? { ...s, ...nextStep } : s));
}

export function useNotebookAgentStream({ courseSlug, sessionId, onNotebookUpdate }) {
  // 'auto' auto-engages Agent Run on multi-part assignment briefs while keeping short prompts fast;
  // clicking the chip cycles explicitly to true ('ON') or false ('OFF').
  const [agentPreference, setAgentPreference] = useState('auto');
  const [agentSteps, setAgentSteps] = useState([]);
  const [isTraceExpanded, setIsTraceExpanded] = useState(true);
  const abortRef = useRef(null);

  const isAgentMode = agentPreference === true;
  const toggleAgentMode = useCallback(() => {
    setAgentPreference((prev) => (prev === true ? false : true));
  }, []);

  const shouldRunAgentForPrompt = useCallback(
    (promptText, workspaceFiles = []) => {
      if (agentPreference === true) return true;
      if (agentPreference === false) return false;
      return isMultiPartLabBrief(promptText, workspaceFiles);
    },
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
      setAgentSteps([]);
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
              setAgentSteps([...liveSteps]);
            } else if (evt.type === 'notebook_update' && evt.notebook_json) {
              if (onNotebookUpdate) {
                onNotebookUpdate(evt.notebook_json, evt.draft_markdown);
              }
            } else if (evt.type === 'done') {
              donePayload = evt;
              if (evt.notebook_json && onNotebookUpdate) {
                onNotebookUpdate(evt.notebook_json, evt.draft_markdown);
              }
            }
          } catch {
            // Ignore malformed keepalive frames
          }
        }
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
    isTraceExpanded,
    setIsTraceExpanded,
    runNotebookAgent,
    cancelAgentRun
  };
}
