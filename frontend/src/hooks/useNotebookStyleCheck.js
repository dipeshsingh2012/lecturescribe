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

  const [fixAllProgress, setFixAllProgress] = useState(null);

  const runFixAll = useCallback(
    async ({ cells, findings = [], modelName } = {}) => {
      if (!baseUrl) return null;
      setFixingKey('fix_all');
      setError(null);
      try {
        let workingCells = (cells || []).map((c) => ({ ...c }));
        let fixedCount = 0;

        if (findings.some((f) => f?.auto_cleanable)) {
          const cleanRes = await fetch(`${baseUrl}/style-fix`, {
            method: 'POST',
            headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ mode: 'quick_clean', cells: workingCells }),
          });
          if (cleanRes.ok) {
            const cleanData = await cleanRes.json();
            if (Array.isArray(cleanData.updated_cells) && cleanData.changes_count > 0) {
              workingCells = cleanData.updated_cells;
              fixedCount += cleanData.changes_count;
            }
          }
        }

        const uniqueIndices = Array.from(
          new Set(findings.map((f) => f?.cell_index).filter((i) => typeof i === 'number' && i >= 0 && i < workingCells.length))
        );
        let completed = 0;
        setFixAllProgress({ completed: 0, total: uniqueIndices.length });

        const results = await Promise.all(
          uniqueIndices.map(async (cellIndex) => {
            const cellFindings = findings.filter((f) => f?.cell_index === cellIndex);
            try {
              const res = await fetch(`${baseUrl}/style-fix`, {
                method: 'POST',
                headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({
                  mode: 'naturalize_cell',
                  cells: workingCells,
                  cell_index: cellIndex,
                  cell_id: workingCells[cellIndex]?.id || undefined,
                  findings: cellFindings,
                  model_name: modelName || undefined,
                }),
              });
              if (!res.ok) return null;
              const data = await res.json();
              return data?.updated_source && !data.reverted ? { cellIndex, updatedSource: data.updated_source } : null;
            } finally {
              completed += 1;
              setFixAllProgress({ completed, total: uniqueIndices.length });
            }
          })
        );

        for (const item of results) {
          if (item && workingCells[item.cellIndex]) {
            workingCells[item.cellIndex] = { ...workingCells[item.cellIndex], source: item.updatedSource };
            fixedCount += 1;
          }
        }
        return { status: 'success', updated_cells: workingCells, fixed_count: fixedCount };
      } catch (err) {
        setError(err?.message || 'Failed to fix all flagged sections.');
        return null;
      } finally {
        setFixingKey(null);
        setFixAllProgress(null);
      }
    },
    [baseUrl]
  );

  return { result, loading, fixingKey, fixAllProgress, error, runStyleCheck, runQuickClean, runNaturalizeCell, runFixAll };
}
