/**
 * Shared helper for fetching and storing detailed AI explanations across course & lecture quizzes.
 */
export async function requestDetailedQuizExplanation({
  url,
  payload,
  questionId,
  setExplanationLoading,
  setDetailedExplanations,
  setExplanationResponseTimes,
  setExplanationMeta,
  logLabel = 'Failed to fetch detailed explanation:'
}) {
  const loadingKey = `${questionId}`;
  setExplanationLoading(prev => ({ ...prev, [loadingKey]: true }));

  const t0 = performance.now();
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.detail || `Server returned ${res.status}`);
    }

    const data = await res.json();
    const elapsedMs =
      data.response_time_ms ?? (!data.cached ? Math.max(1, Math.round(performance.now() - t0)) : null);

    setDetailedExplanations(prev => ({
      ...prev,
      [questionId]: data.detailed_explanation
    }));
    if (elapsedMs && setExplanationResponseTimes) {
      setExplanationResponseTimes(prev => ({
        ...prev,
        [questionId]: elapsedMs
      }));
    }
    if (setExplanationMeta) {
      setExplanationMeta(prev => ({
        ...prev,
        [questionId]: {
          model: data.model || null,
          generated_at: data.generated_at || (!data.cached ? new Date().toISOString() : null),
          response_time_ms: elapsedMs,
          cached: Boolean(data.cached),
          request_id: data.request_id || null
        }
      }));
    }
  } catch (err) {
    console.error(logLabel, err);
  } finally {
    setExplanationLoading(prev => ({ ...prev, [loadingKey]: false }));
  }
}
