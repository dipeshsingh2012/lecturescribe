import { useCallback, useEffect, useState } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

export function useNotebookRevisions({ courseSlug, sessionId, onRestored }) {
  const [revisions, setRevisions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [restoringId, setRestoringId] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    setRevisions([]);
    setError(null);
  }, [courseSlug, sessionId]);

  const baseUrl =
    courseSlug && sessionId
      ? `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/revisions`
      : null;

  const loadRevisions = useCallback(async () => {
    if (!baseUrl) return [];
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(baseUrl, { headers: getAuthHeaders() });
      if (!res.ok) throw new Error(`Failed to load revisions (${res.status})`);
      const data = await res.json();
      const items = Array.isArray(data?.revisions) ? data.revisions : [];
      setRevisions(items);
      return items;
    } catch (err) {
      setError(err?.message || 'Failed to load notebook revisions');
      return [];
    } finally {
      setLoading(false);
    }
  }, [baseUrl]);

  const saveCheckpoint = useCallback(async (cells = [], label = 'Manual Checkpoint') => {
    if (!baseUrl) return null;
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(baseUrl, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          cells,
          label: (label || '').trim() || 'Manual Checkpoint',
          source: 'manual',
        }),
      });
      if (!res.ok) throw new Error(`Failed to save checkpoint (${res.status})`);
      const data = await res.json();
      if (Array.isArray(data?.revisions)) setRevisions(data.revisions);
      return data?.revision || null;
    } catch (err) {
      setError(err?.message || 'Failed to save checkpoint');
      return null;
    } finally {
      setSaving(false);
    }
  }, [baseUrl]);

  const restoreRevision = useCallback(async (revisionId, currentCells = []) => {
    if (!baseUrl || !revisionId) return null;
    setRestoringId(revisionId);
    setError(null);
    try {
      const res = await fetch(`${baseUrl}/${encodeURIComponent(revisionId)}/restore`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ current_cells: currentCells }),
      });
      if (!res.ok) throw new Error(`Failed to restore revision (${res.status})`);
      const data = await res.json();
      if (Array.isArray(data?.revisions)) setRevisions(data.revisions);
      if (typeof onRestored === 'function') {
        onRestored(data?.notebook_json, data?.draft_markdown, data?.restored_revision);
      }
      return data;
    } catch (err) {
      setError(err?.message || 'Failed to restore revision');
      return null;
    } finally {
      setRestoringId(null);
    }
  }, [baseUrl, onRestored]);

  return {
    revisions,
    loading,
    saving,
    restoringId,
    error,
    loadRevisions,
    saveCheckpoint,
    restoreRevision,
  };
}
