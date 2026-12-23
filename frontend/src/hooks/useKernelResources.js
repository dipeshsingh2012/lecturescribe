import { useState, useEffect, useCallback, useRef } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

const DEFAULT_POLL_MS = 5000;

export function useKernelResources({ courseSlug, sessionId, enabled = true, pollIntervalMs = DEFAULT_POLL_MS }) {
  const [kernel, setKernel] = useState(null);
  const [resources, setResources] = useState(null);
  const [loading, setLoading] = useState(false);
  const mountedRef = useRef(true);

  const fetchResources = useCallback(async () => {
    if (!enabled || !courseSlug || !sessionId) return null;
    setLoading(true);
    try {
      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/kernel/status`;
      const res = await fetch(url, { headers: getAuthHeaders() });
      if (!res.ok) return null;
      const data = await res.json();
      if (!mountedRef.current) return null;
      if (data?.kernel) setKernel(data.kernel);
      if (data?.resources) setResources(data.resources);
      return data;
    } catch {
      return null;
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [courseSlug, enabled, sessionId]);

  useEffect(() => {
    mountedRef.current = true;
    if (!enabled || !courseSlug || !sessionId) return undefined;

    fetchResources();

    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      fetchResources();
    }, pollIntervalMs);

    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        fetchResources();
      }
    };
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibility);
    }

    return () => {
      mountedRef.current = false;
      clearInterval(timer);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onVisibility);
      }
    };
  }, [courseSlug, enabled, fetchResources, pollIntervalMs, sessionId]);

  return {
    kernel,
    resources,
    loading,
    refresh: fetchResources
  };
}
