import { useState, useCallback, useEffect, useRef } from 'react';
import { API_BASE } from '../utils/constants';

function hasUsableSummary(summariesObj) {
  if (!summariesObj || typeof summariesObj !== 'object') return false;
  const candidate =
    summariesObj.comprehensive ||
    summariesObj['15_min'] ||
    Object.values(summariesObj)[0];
  return Boolean(
    candidate &&
    (candidate.markdownText?.trim() || candidate.submissionText?.trim())
  );
}

export default function useLectureSummary(activeData, userEmail = null) {
  const videoId = activeData?.videoId || activeData?.video_id || '';
  const email = userEmail || activeData?.user_email || null;

  const [summaries, setSummaries] = useState({});
  const [summaryResponseTimes, setSummaryResponseTimes] = useState({});
  const [activeSummaryType, setActiveSummaryType] = useState('comprehensive');
  const [viewMode, setViewMode] = useState('study'); // 'study' | 'submission'
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [generatingShortSubmission, setGeneratingShortSubmission] = useState(false);
  const [error, setError] = useState(null);
  const [copiedField, setCopiedField] = useState(null);

  const inFlightFetchRef = useRef(null);
  const inFlightGenerateRef = useRef(null);
  const inFlightShortRef = useRef(null);
  const currentVideoIdRef = useRef(null);
  const autoTriggeredKeyRef = useRef(null);

  const transcriptAvailable = activeData?.transcript_available !== false &&
    Array.isArray(activeData?.cues) &&
    activeData.cues.some(c => String(c?.text || '').trim().length > 0);
  const transcriptAvailableRef = useRef(transcriptAvailable);
  transcriptAvailableRef.current = transcriptAvailable;
  const prevTranscriptAvailableRef = useRef(transcriptAvailable);

  const generateSummary = useCallback(async (summaryType = activeSummaryType, bypassCache = true) => {
    if (!videoId || videoId === 'active') return;
    if (!transcriptAvailableRef.current) {
      setError('Transcript unavailable for this lecture');
      return;
    }

    const genKey = `${videoId}:${summaryType}`;
    if (inFlightGenerateRef.current === genKey) return;
    inFlightGenerateRef.current = genKey;

    setGenerating(true);
    setError(null);

    const t0 = performance.now();
    try {
      const payload = {
        video_id: videoId,
        summary_type: summaryType,
        video_title: activeData?.title || '',
        cues: activeData?.cues || [],
        user_email: email,
        bypass_cache: bypassCache
      };

      const res = await fetch(`${API_BASE}/api/summary/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Generation failed (status ${res.status})`);
      }

      const data = await res.json();
      if (data.summary) {
        const elapsedMs =
          data.summary.response_time_ms ??
          data.summary.responseTimeMs ??
          data.response_time_ms ??
          (!data.cached ? Math.max(1, Math.round(performance.now() - t0)) : null);
        if (elapsedMs) {
          setSummaryResponseTimes(prev => ({
            ...prev,
            [summaryType]: elapsedMs
          }));
        }
        setSummaries(prev => ({
          ...prev,
          [summaryType]: data.summary
        }));
        setIsOutdated(false);
      }
    } catch (err) {
      console.error('Error generating lecture summary:', err);
      setError(err.message || 'Failed to generate summary');
    } finally {
      if (inFlightGenerateRef.current === genKey) {
        inFlightGenerateRef.current = null;
      }
      setGenerating(false);
    }
  }, [videoId, activeSummaryType, activeData, email]);

  const generateSummaryRef = useRef(generateSummary);
  generateSummaryRef.current = generateSummary;

  const fetchSummaries = useCallback(async (vid = videoId, forceEmail = email) => {
    if (!vid || vid === 'active') {
      setSummaries({});
      return;
    }

    const inFlightKey = `${vid}:${forceEmail || ''}`;
    if (inFlightFetchRef.current === inFlightKey) return;
    inFlightFetchRef.current = inFlightKey;
    setLoading(true);
    setError(null);

    let shouldAutoGenerate = false;
    try {
      const emailParam = forceEmail ? `&user_email=${encodeURIComponent(forceEmail)}` : '';
      const res = await fetch(`${API_BASE}/api/summary/lecture?video_id=${encodeURIComponent(vid)}${emailParam}`);
      if (!res.ok) {
        throw new Error(`Failed to fetch summaries (status ${res.status})`);
      }
      const data = await res.json();
      const fetched = data.summaries || {};
      setSummaries(fetched);
      if (
        !hasUsableSummary(fetched) &&
        transcriptAvailableRef.current &&
        autoTriggeredKeyRef.current !== inFlightKey
      ) {
        autoTriggeredKeyRef.current = inFlightKey;
        shouldAutoGenerate = true;
      }
    } catch (err) {
      console.warn('Could not fetch lecture summaries:', err);
      setError(err.message || 'Failed to load summaries');
    } finally {
      if (inFlightFetchRef.current === inFlightKey) {
        inFlightFetchRef.current = null;
      }
      setLoading(false);
    }

    if (shouldAutoGenerate && currentVideoIdRef.current === inFlightKey) {
      void generateSummaryRef.current('comprehensive', false);
    }
  }, [videoId, email]);

  // Synchronize on video or email change
  useEffect(() => {
    if (videoId) {
      const fetchKey = `${videoId}:${email || ''}`;
      if (currentVideoIdRef.current !== fetchKey) {
        currentVideoIdRef.current = fetchKey;
        autoTriggeredKeyRef.current = null;
        fetchSummaries(videoId, email);
      }
    } else {
      currentVideoIdRef.current = null;
      autoTriggeredKeyRef.current = null;
      setSummaries({});
      setError(null);
    }
  }, [videoId, email, fetchSummaries]);

  // Re-fetch (and auto-generate if still missing) when transcript becomes available after Whisper transcription
  useEffect(() => {
    const becameAvailable = !prevTranscriptAvailableRef.current && transcriptAvailable;
    prevTranscriptAvailableRef.current = transcriptAvailable;
    if (becameAvailable && videoId && videoId !== 'active') {
      autoTriggeredKeyRef.current = null;
      fetchSummaries(videoId, email);
    }
  }, [transcriptAvailable, videoId, email, fetchSummaries]);

  const copyText = useCallback((text, field = 'submission') => {
    if (!text) return;
    try {
      if (navigator?.clipboard?.writeText) {
        navigator.clipboard.writeText(text);
      }
    } catch (e) {
      console.warn('Clipboard write error:', e);
    }
    setCopiedField(field);
    setTimeout(() => {
      setCopiedField(null);
    }, 2000);
  }, []);

  const [isOutdated, setIsOutdated] = useState(false);

  const rawSummary = summaries[activeSummaryType] || summaries['comprehensive'] || summaries['15_min'] || null;
  const currentSummary = (rawSummary && (rawSummary.markdownText?.trim() || rawSummary.submissionText?.trim()))
    ? rawSummary
    : null;

  useEffect(() => {
    if (activeData?.is_outdated || activeData?.summary_outdated || currentSummary?.isOutdated) {
      setIsOutdated(true);
    }
  }, [activeData?.is_outdated, activeData?.summary_outdated, currentSummary?.isOutdated]);

  const markOutdated = useCallback(() => {
    setIsOutdated(true);
  }, []);

  const clearOutdated = useCallback(async () => {
    setIsOutdated(false);
    if (activeData) {
      activeData.is_outdated = false;
      activeData.summary_outdated = false;
    }
    setSummaries(prev => {
      const updated = { ...prev };
      for (const k of Object.keys(updated)) {
        if (updated[k]) {
          updated[k] = { ...updated[k], isOutdated: false };
        }
      }
      return updated;
    });
    if (videoId && videoId !== 'active') {
      try {
        await fetch(`${API_BASE}/api/lecture/${encodeURIComponent(videoId)}/summary/clear-outdated`, {
          method: 'POST'
        });
      } catch (err) {
        console.warn('Failed to clear outdated summary flag on server:', err);
      }
    }
  }, [videoId, activeData]);

  const generateShortSubmission = useCallback(async (forceRefresh = false) => {
    if (!videoId || videoId === 'active') return null;

    const targetType = currentSummary?.summaryType || activeSummaryType || 'comprehensive';
    const shortKey = `${videoId}:${targetType}`;
    if (inFlightShortRef.current === shortKey) return null;
    inFlightShortRef.current = shortKey;

    setGeneratingShortSubmission(true);
    setError(null);

    try {
      const res = await fetch(`${API_BASE}/api/summary/submission-100`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: videoId,
          summary_type: targetType,
          user_email: email,
          force_refresh: Boolean(forceRefresh)
        })
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Failed to generate 100-word summary (status ${res.status})`);
      }

      const data = await res.json();
      const shortText = data.submission_summary_100 || data.summary?.submissionSummary100 || '';
      setSummaries(prev => {
        const existing = prev[targetType] || currentSummary || {};
        const updated = data.summary
          ? { ...existing, ...data.summary, submissionSummary100: shortText || data.summary.submissionSummary100 || '' }
          : { ...existing, submissionSummary100: shortText };
        return {
          ...prev,
          [targetType]: updated
        };
      });
      return shortText;
    } catch (err) {
      console.error('Error generating 100-word submission summary:', err);
      setError(err.message || 'Failed to generate 100-word summary');
      return null;
    } finally {
      if (inFlightShortRef.current === shortKey) {
        inFlightShortRef.current = null;
      }
      setGeneratingShortSubmission(false);
    }
  }, [videoId, activeSummaryType, currentSummary, email]);

  const saveCustomSummary = useCallback(async ({ markdownText, submissionText, summaryType = activeSummaryType }) => {
    if (!videoId || videoId === 'active') return;
    setError(null);
    setGenerating(true);
    try {
      const res = await fetch(`${API_BASE}/api/summary/custom`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: videoId,
          summary_type: summaryType,
          markdown_text: markdownText,
          submission_text: submissionText,
          user_email: email
        })
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to save custom summary (${res.status})`);
      }
      const data = await res.json();
      if (data?.summary) {
        setSummaries(prev => ({
          ...prev,
          [summaryType]: data.summary
        }));
        setIsOutdated(false);
        setError(null);
        return data.summary;
      }
    } catch (err) {
      console.error('Error saving custom summary:', err);
      setError(err.message || 'Failed to save custom summary');
      throw err;
    } finally {
      setGenerating(false);
    }
  }, [videoId, email, activeSummaryType]);

  return {
    summaries,
    currentSummary,
    currentSummaryResponseTimeMs:
      currentSummary?.responseTimeMs ??
      currentSummary?.response_time_ms ??
      (currentSummary ? summaryResponseTimes[currentSummary.summaryType || activeSummaryType] : null) ??
      null,
    activeSummaryType,
    setActiveSummaryType,
    viewMode,
    setViewMode,
    loading,
    generating,
    generatingShortSubmission,
    error,
    copiedField,
    copyText,
    fetchSummaries,
    generateSummary,
    generateShortSubmission,
    saveCustomSummary,
    transcriptAvailable,
    isOutdated,
    markOutdated,
    clearOutdated,
    setIsOutdated
  };
}

