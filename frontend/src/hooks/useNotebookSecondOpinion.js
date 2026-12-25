import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { API_BASE } from '../utils/constants';
import { getAuthHeaders } from '../utils/authHeaders';

export function formatSecondOpinionReportMarkdown(report) {
  if (!report) return '';
  const verdictLabels = {
    ready: 'Ready to Submit',
    minor_fixes: 'Needs Minor Fixes',
    major_issues: 'Major Issues Found',
  };
  const versionTag = report.version ? ` v${report.version}` : '';
  const lines = [
    `# Second Opinion Audit${versionTag} — ${verdictLabels[report.verdict] || report.verdict || 'Audit'} (${report.overall_score ?? 0}/100)`,
    '',
    `- **Reviewer Model:** ${report.reviewer_model || 'Unknown'}${report.independent_family ? ' (Independent Family)' : ''}`,
  ];
  if (report.author_model) lines.push(`- **Author Model:** ${report.author_model}`);
  if (report.created_at) lines.push(`- **Audited At:** ${report.created_at}`);
  if (report.fresh_run?.performed) {
    lines.push(`- **Fresh Kernel Run:** ${report.fresh_run.passed_cells}/${report.fresh_run.total_code_cells} code cells passed (${report.fresh_run.failed_cells} failed)`);
  }
  if (report.summary) {
    lines.push('', '## Summary', report.summary);
  }
  const checklist = Array.isArray(report.rubric_checklist) ? report.rubric_checklist : [];
  if (checklist.length > 0) {
    lines.push('', '## Rubric & Brief Checklist');
    checklist.forEach((c) => {
      const cellRef = c.cell_id ? ` (${c.cell_id})` : '';
      const note = c.note ? ` — ${c.note}` : '';
      lines.push(`- **[${String(c.status || 'partial').toUpperCase()}]** ${c.requirement}${cellRef}${note}`);
    });
  }
  const issues = Array.isArray(report.issues) ? report.issues : [];
  lines.push('', `## Findings (${issues.length})`);
  if (issues.length === 0) {
    lines.push('- No issues flagged.');
  } else {
    issues.forEach((iss, idx) => {
      const loc = iss.cell_id ? ` [Cell ${iss.cell_id}]` : (iss.cell_index ? ` [Cell #${iss.cell_index}]` : '');
      lines.push(`${idx + 1}. **[${String(iss.severity || 'warning').toUpperCase()}]** ${iss.title}${loc}`);
      if (iss.evidence) lines.push(`   - **Evidence:** ${iss.evidence}`);
      if (iss.suggested_fix) lines.push(`   - **Suggested Fix:** ${iss.suggested_fix}`);
    });
  }
  const strengths = Array.isArray(report.strengths) ? report.strengths : [];
  if (strengths.length > 0) {
    lines.push('', '## Verified Strengths');
    strengths.forEach((s) => lines.push(`- ${s}`));
  }
  return lines.join('\n');
}

export function buildSecondOpinionFixPrompt(report, issuesToFix = []) {
  const list = Array.isArray(issuesToFix) && issuesToFix.length > 0
    ? issuesToFix
    : (report?.issues || []).filter((i) => i.severity === 'critical' || i.severity === 'warning');

  if (list.length === 0) {
    return 'Please review the notebook and apply any remaining polish suggestions from the Second Opinion audit.';
  }

  const lines = [
    `An independent Second Opinion audit (${report?.reviewer_model || 'Reviewer'}) found ${list.length} issue(s) to fix in this notebook:`,
    '',
  ];
  list.forEach((iss, idx) => {
    const loc = iss.cell_id ? ` [Cell ${iss.cell_id}]` : (iss.cell_index ? ` [Cell #${iss.cell_index}]` : '');
    lines.push(`${idx + 1}. [${String(iss.severity || 'warning').toUpperCase()}] ${iss.title}${loc}`);
    if (iss.evidence) lines.push(`   - Finding: ${iss.evidence}`);
    if (iss.suggested_fix) lines.push(`   - Fix: ${iss.suggested_fix}`);
  });
  lines.push('');
  lines.push('Please fix these issues directly in the notebook, execute the updated/new code cells in the live kernel, and verify the outputs.');
  return lines.join('\n');
}

function upsertStep(prev, incoming) {
  if (!incoming || !incoming.id) return prev;
  const idx = prev.findIndex((s) => s.id === incoming.id);
  if (idx === -1) return [...prev, incoming];
  const next = [...prev];
  next[idx] = { ...next[idx], ...incoming };
  return next;
}

export function useNotebookSecondOpinion({ courseSlug, sessionId, onNotebookUpdate }) {
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [steps, setSteps] = useState([]);
  const [history, setHistory] = useState([]);
  const [selectedVersion, setSelectedVersion] = useState(null);
  const [error, setError] = useState(null);
  const abortRef = useRef(null);

  useEffect(() => {
    setHistory([]);
    setSelectedVersion(null);
    setSteps([]);
    setError(null);
  }, [courseSlug, sessionId]);

  const report = useMemo(() => {
    if (history.length === 0) return null;
    if (selectedVersion != null) {
      const match = history.find((item) => item.version === selectedVersion);
      if (match) return match;
    }
    return history[history.length - 1];
  }, [history, selectedVersion]);

  const loadHistory = useCallback(async () => {
    if (!courseSlug || !sessionId) return [];
    setHistoryLoading(true);
    try {
      const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/second-opinion/history`;
      const res = await fetch(url, { headers: getAuthHeaders() });
      if (!res.ok) return [];
      const data = await res.json();
      const items = Array.isArray(data?.history) ? data.history : [];
      setHistory(items);
      if (items.length > 0) {
        setSelectedVersion((prev) =>
          prev != null && items.some((i) => i.version === prev) ? prev : items[items.length - 1].version
        );
      }
      return items;
    } catch {
      return [];
    } finally {
      setHistoryLoading(false);
    }
  }, [courseSlug, sessionId]);

  const stopSecondOpinion = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setLoading(false);
  }, []);

  const clearReport = useCallback(() => {
    setSteps([]);
    setError(null);
  }, []);

  const runSecondOpinion = useCallback(async ({
    cells = [],
    freshKernelRerun = false,
    reviewerModel = null,
    authorModel = null,
    focusNotes = '',
  } = {}) => {
    if (!courseSlug || !sessionId) return null;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);
    setSteps([{
      id: 'init',
      label: 'Starting independent Second Opinion audit…',
      status: 'running',
      detail: freshKernelRerun ? 'Clean-room fresh kernel re-run enabled' : 'Auditing existing notebook cells & outputs',
    }]);

    let finalReport = null;
    const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/second-opinion/stream`;

    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          cells,
          fresh_kernel_rerun: Boolean(freshKernelRerun),
          reviewer_model: reviewerModel || null,
          author_model: authorModel || null,
          focus_notes: (focusNotes || '').trim() || null,
        }),
        signal: controller.signal,
      });

      if (!res.ok || !res.body) {
        const text = await res.text().catch(() => '');
        throw new Error(text || `Second Opinion request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      const processLine = (rawLine) => {
        const line = rawLine.trim();
        if (!line.startsWith('data:')) return;
        const payloadStr = line.slice(5).trim();
        if (!payloadStr) return;
        let evt;
        try {
          evt = JSON.parse(payloadStr);
        } catch {
          return;
        }
        if (evt.type === 'step' && evt.step) {
          setSteps((prev) => upsertStep(prev.filter((s) => s.id !== 'init'), evt.step));
        } else if (evt.type === 'notebook_update' && typeof onNotebookUpdate === 'function') {
          onNotebookUpdate(evt.notebook_json, evt.draft_markdown);
        } else if (evt.type === 'done' && evt.report) {
          finalReport = evt.report;
          if (Array.isArray(evt.history) && evt.history.length > 0) {
            setHistory(evt.history);
          } else {
            setHistory((prev) => [...prev, evt.report]);
          }
          if (evt.report.version != null) {
            setSelectedVersion(evt.report.version);
          }
        } else if (evt.type === 'error') {
          throw new Error(evt.error || 'Second Opinion audit failed');
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split('\n');
        buffer = parts.pop() || '';
        for (const part of parts) processLine(part);
      }
      if (buffer.trim()) processLine(buffer);

      if (!finalReport) {
        throw new Error('Audit stream ended without a final report.');
      }
      return finalReport;
    } catch (err) {
      if (err?.name !== 'AbortError') {
        setError(err?.message || 'Second Opinion audit failed');
      }
      return null;
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setLoading(false);
    }
  }, [courseSlug, sessionId, onNotebookUpdate]);

  return {
    loading,
    historyLoading,
    steps,
    history,
    selectedVersion: report?.version ?? selectedVersion,
    selectVersion: setSelectedVersion,
    loadHistory,
    report,
    error,
    runSecondOpinion,
    stopSecondOpinion,
    clearReport,
  };
}
