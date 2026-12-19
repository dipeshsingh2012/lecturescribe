import { useCallback, useState } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

export function useNotebookStyleCheck({ courseSlug, sessionId }) {
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [fixingKey, setFixingKey] = useState(null);
  const [error, setError] = useState(null);

  const baseUrl =
    courseSlug && sessionId
      ? `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook`
      : '';

  const runStyleCheck = useCallback(
    async ({ cells, includeCourseCritic = true, modelName } = {}) => {
      if (!baseUrl) return null;
      setLoading(true);
      setError(null);
      try {
        const res = await fetch(`${baseUrl}/style-check`, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            cells: cells || [],
            include_course_critic: Boolean(includeCourseCritic),
            model_name: modelName || undefined,
          }),
        });
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || `Style check failed (HTTP ${res.status})`);
        }
        const data = await res.json();
        setResult(data);
        return data;
      } catch (err) {
        setError(err?.message || 'Failed to run AI style check.');
        return null;
      } finally {
        setLoading(false);
      }
    },
    [baseUrl]
  );

  const runQuickClean = useCallback(
    async ({ cells }) => {
      if (!baseUrl) return null;
      setFixingKey('quick_clean');
      setError(null);
      try {
        const res = await fetch(`${baseUrl}/style-fix`, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ mode: 'quick_clean', cells: cells || [] }),
        });
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || `Quick clean failed (HTTP ${res.status})`);
        }
        return await res.json();
      } catch (err) {
        setError(err?.message || 'Failed to quick clean cells.');
        return null;
      } finally {
        setFixingKey(null);
      }
    },
    [baseUrl]
  );

  const runNaturalizeCell = useCallback(
    async ({ cells, cellIndex, cellId, findings, modelName }) => {
      if (!baseUrl) return null;
      const key = `cell-${cellIndex}`;
      setFixingKey(key);
      setError(null);
      try {
        const res = await fetch(`${baseUrl}/style-fix`, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            mode: 'naturalize_cell',
            cells: cells || [],
            cell_index: cellIndex,
            cell_id: cellId || undefined,
            findings: findings || [],
            model_name: modelName || undefined,
          }),
        });
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || `Cell rewrite failed (HTTP ${res.status})`);
        }
        return await res.json();
      } catch (err) {
        setError(err?.message || 'Failed to naturalize cell.');
        return null;
      } finally {
        setFixingKey(null);
      }
    },
    [baseUrl]
  );

  return { result, loading, fixingKey, error, runStyleCheck, runQuickClean, runNaturalizeCell };
}
