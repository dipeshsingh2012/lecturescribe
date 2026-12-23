import { useState, useCallback } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

export function usePromptEnhancer({ courseSlug, sessionId, mode = 'notebook' }) {
  const [enhancing, setEnhancing] = useState(false);
  const [previousPrompt, setPreviousPrompt] = useState(null);

  const enhancePrompt = useCallback(async (rawPrompt, modelName = null) => {
    const clean = String(rawPrompt || '').trim();
    if (!clean || !courseSlug || !sessionId || enhancing) return null;
    setEnhancing(true);
    try {
      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/enhance-prompt`;
      const res = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          prompt: clean,
          mode,
          model_name: modelName || undefined
        })
      });
      if (!res.ok) return null;
      const data = await res.json();
      const enhanced = String(data?.enhanced_prompt || '').trim();
      if (!enhanced) return null;
      setPreviousPrompt(rawPrompt);
      return enhanced;
    } catch {
      return null;
    } finally {
      setEnhancing(false);
    }
  }, [courseSlug, enhancing, mode, sessionId]);

  const consumeUndo = useCallback(() => {
    const prev = previousPrompt;
    setPreviousPrompt(null);
    return prev;
  }, [previousPrompt]);

  const clearUndo = useCallback(() => {
    setPreviousPrompt(null);
  }, []);

  return {
    enhancing,
    canUndoEnhance: previousPrompt !== null,
    enhancePrompt,
    consumeUndo,
    clearUndo
  };
}
