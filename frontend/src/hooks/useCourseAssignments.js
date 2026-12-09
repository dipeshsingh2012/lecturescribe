import { useState, useCallback, useEffect, useRef } from 'react';
import { API_BASE } from '../utils/constants';
import { normalizeCourseSlug } from '../utils/routing';
import { getAuthHeaders } from '../utils/authHeaders';

export function useCourseAssignments(courseName, userEmail = null) {
  const cleanCourse = (courseName || '').trim();
  const courseSlug = normalizeCourseSlug(cleanCourse);

  const [assignments, setAssignments] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);

  const pollingRef = useRef(null);
  const fetchAbortRef = useRef(null);
  const activeCourseRef = useRef(courseSlug);
  activeCourseRef.current = courseSlug;

  const hasActiveJobs = assignments.some(
    (a) => a.status === 'pending' || a.status === 'processing' || a.status === 'generating'
  );

  const fetchAssignments = useCallback(async () => {
    if (!courseSlug) return;
    if (fetchAbortRef.current) {
      fetchAbortRef.current.abort();
    }
    const controller = new AbortController();
    fetchAbortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments`, {
        headers: getAuthHeaders(),
        signal: controller.signal,
      });
      if (!res.ok) {
        throw new Error(`Failed to load assignments: ${res.statusText}`);
      }
      const data = await res.json();
      if (activeCourseRef.current === courseSlug) {
        setAssignments(data.assignments || []);
      }
    } catch (err) {
      if (err?.name === 'AbortError') return;
      console.error('[useCourseAssignments] fetch error:', err);
      setError(err.message || 'Could not load assignments.');
    } finally {
      if (activeCourseRef.current === courseSlug) {
        setLoading(false);
      }
    }
  }, [courseSlug, userEmail]);

  // Initial fetch on course/user change + re-fetch whenever Bearer session token is minted/refreshed
  useEffect(() => {
    fetchAssignments();
    const handleAuthTokenUpdated = () => {
      fetchAssignments();
    };
    const handleStorage = (e) => {
      if (e.key === 'lecturescribe_session_token') {
        fetchAssignments();
      }
    };
    if (typeof window !== 'undefined') {
      window.addEventListener('lecturescribe:auth-token-updated', handleAuthTokenUpdated);
      window.addEventListener('storage', handleStorage);
    }
    return () => {
      if (typeof window !== 'undefined') {
        window.removeEventListener('lecturescribe:auth-token-updated', handleAuthTokenUpdated);
        window.removeEventListener('storage', handleStorage);
      }
      if (fetchAbortRef.current) {
        fetchAbortRef.current.abort();
      }
    };
  }, [fetchAssignments]);

  // Poll active assignments only while jobs are active (stable deps avoid interval churn)
  useEffect(() => {
    if (!hasActiveJobs || !courseSlug) {
      if (pollingRef.current) {
        clearInterval(pollingRef.current);
        pollingRef.current = null;
      }
      return undefined;
    }

    const pollController = new AbortController();
    pollingRef.current = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments`, {
          headers: getAuthHeaders(),
          signal: pollController.signal,
        });
        if (res.ok && activeCourseRef.current === courseSlug) {
          const data = await res.json();
          setAssignments(data.assignments || []);
        }
      } catch (e) {
        if (e?.name !== 'AbortError') {
          console.warn('[useCourseAssignments] Polling update error:', e);
        }
      }
    }, 3500);

    return () => {
      pollController.abort();
      if (pollingRef.current) {
        clearInterval(pollingRef.current);
        pollingRef.current = null;
      }
    };
  }, [hasActiveJobs, courseSlug]);

  // Upload Assignment PDF with optional initial dataset
  const uploadAssignment = useCallback(async (file, customTitle = '', datasetFile = null) => {
    if (!file || !courseSlug) return null;
    setUploading(true);
    setUploadError(null);

    const formData = new FormData();
    formData.append('file', file);
    if (customTitle.trim()) {
      formData.append('title', customTitle.trim());
    }
    if (datasetFile) {
      formData.append('dataset_file', datasetFile);
    }
    if (userEmail) {
      formData.append('user_email', userEmail);
    }

    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/upload`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: formData
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Upload failed with status ${res.status}`);
      }

      const data = await res.json();
      if (data.record) {
        setAssignments((prev) => [data.record, ...prev.filter((x) => x.assignment_id !== data.record.assignment_id)]);
      } else {
        await fetchAssignments();
      }
      return data;
    } catch (err) {
      console.error('[useCourseAssignments] upload error:', err);
      setUploadError(err.message || 'Upload failed.');
      throw err;
    } finally {
      setUploading(false);
    }
  }, [courseSlug, userEmail, fetchAssignments]);

  // Provide missing dataset file to resume execution (Interactive Pause and Prompt)
  const provideDataset = useCallback(async (assignmentId, datasetFile) => {
    if (!assignmentId || !datasetFile || !courseSlug) return null;
    const formData = new FormData();
    formData.append('file', datasetFile);

    // Optimistically update assignment card to processing
    setAssignments((prev) =>
      prev.map((a) => (a.assignment_id === assignmentId ? { ...a, status: 'processing', error_message: null } : a))
    );

    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}/provide-dataset`,
        {
          method: 'POST',
          headers: getAuthHeaders(),
          body: formData
        }
      );

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Dataset upload failed (${res.status})`);
      }

      const data = await res.json();
      await fetchAssignments();
      return data;
    } catch (err) {
      console.error('[useCourseAssignments] provideDataset error:', err);
      await fetchAssignments();
      throw err;
    }
  }, [courseSlug, fetchAssignments]);

  // Approve assignment execution after reviewing extracted problems and analysis (Co-Pilot Acknowledgement)
  const approveAssignment = useCallback(async (assignmentId, customInstructions = '') => {
    if (!assignmentId || !courseSlug) return null;
    setAssignments((prev) =>
      prev.map((a) => (a.assignment_id === assignmentId ? { ...a, status: 'generating', error_message: null } : a))
    );
    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}/approve`,
        {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            custom_instructions: customInstructions || undefined
          })
        }
      );
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Approval failed (${res.status})`);
      }
      const data = await res.json();
      await fetchAssignments();
      return data;
    } catch (err) {
      console.error('[useCourseAssignments] approveAssignment error:', err);
      await fetchAssignments();
      throw err;
    }
  }, [courseSlug, userEmail, fetchAssignments]);

  // Fetch detailed analysis transparency (raw extracted text, problem breakdown, citations)
  const fetchAssignmentAnalysis = useCallback(async (assignmentId) => {
    if (!assignmentId || !courseSlug) return null;
    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}/analysis`,
        { headers: getAuthHeaders() }
      );
      if (res.ok) {
        return await res.json();
      }
    } catch (err) {
      console.error('[useCourseAssignments] fetchAssignmentAnalysis error:', err);
    }
    return null;
  }, [courseSlug]);

  // Delete Assignment
  const deleteAssignment = useCallback(async (assignmentId) => {
    if (!assignmentId || !courseSlug) return;
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}`, {
        method: 'DELETE',
        headers: getAuthHeaders(),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Delete failed (${res.status})`);
      }
      setAssignments((prev) => prev.filter((a) => a.assignment_id !== assignmentId));
    } catch (err) {
      console.error('[useCourseAssignments] delete error:', err);
      setError(err.message || 'Could not delete assignment.');
    }
  }, [courseSlug]);

  // Skip missing dataset prompt and proceed with synthetic/in-code data
  const skipDataset = useCallback(async (assignmentId) => {
    if (!assignmentId || !courseSlug) return null;
    setError(null);
    setAssignments((prev) =>
      prev.map((a) => (a.assignment_id === assignmentId ? { ...a, status: 'processing', error_message: null } : a))
    );
    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}/skip-dataset`,
        { method: 'POST', headers: getAuthHeaders() }
      );
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Skip dataset failed (${res.status})`);
      }
      const data = await res.json();
      await fetchAssignments();
      return data;
    } catch (err) {
      console.error('[useCourseAssignments] skipDataset error:', err);
      setError(err.message || 'Could not skip dataset.');
      await fetchAssignments();
    }
    return null;
  }, [courseSlug, fetchAssignments]);

  // Regenerate Assignment
  const regenerateAssignment = useCallback(async (assignmentId) => {
    if (!assignmentId || !courseSlug) return;
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(assignmentId)}/regenerate`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        const message = errData.detail || `Regeneration failed (${res.status})`;
        setError(message);
        console.error('[useCourseAssignments] regenerate request failed:', message);
        return;
      }

      setAssignments((prev) =>
        prev.map((a) => (a.assignment_id === assignmentId ? { ...a, status: 'pending', error_message: null } : a))
      );
    } catch (err) {
      console.error('[useCourseAssignments] regenerate error:', err);
      setError(err.message || 'Could not regenerate assignment.');
    }
  }, [courseSlug]);

  return {
    assignments,
    loading,
    error,
    uploading,
    uploadError,
    uploadAssignment,
    provideDataset,
    skipDataset,
    approveAssignment,
    fetchAssignmentAnalysis,
    regenerateAssignment,
    deleteAssignment,
    fetchAssignments,
    refetchAssignments: fetchAssignments
  };
}

