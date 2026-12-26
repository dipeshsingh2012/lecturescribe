import React, { useState, useEffect, useRef, forwardRef, useImperativeHandle } from 'react';
import {
  Box,
  Typography,
  Button,
  IconButton,
  Paper,
  Chip,
  Tooltip,
  CircularProgress,
  Alert,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogContentText,
  DialogActions
} from '@mui/material';
import {
  Play,
  Square,
  RotateCcw,
  Trash2,
  Plus,
  ArrowUp,
  ArrowDown,
  Copy,
  Check,
  Sparkles,
  FolderOpen,
  Upload,
  Download,
  Eye,
  Edit3,
  Undo2,
  Terminal,
  Eraser
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import DOMPurify from 'dompurify';
import PythonCodeCellEditor from './PythonCodeCellEditor';
import RunAllProgressBanner from './RunAllProgressBanner';
import ResponseTimeBadge from '../common/ResponseTimeBadge';
import { getAuthHeaders, SAFE_DOMPURIFY_CONFIG } from '../../utils/authHeaders';
import { sanitizeMarkdownMath } from '../common/MarkdownWithTimestamps';
import { API_BASE } from '../../utils/constants';
import {
  parseDraftToNotebookCells,
  notebookCellsToMarkdown
} from '../../utils/notebookUtils';
import { applyMarkdownPaste } from '../../utils/markdownPaste';
import { collapseCarriageReturns } from '../../utils/notebookOutputUtils';
import { CellOutputActionsMenu, CellOutputFullscreenDialog } from './CellOutputToolbar';
import WorkspaceFileViewerModal from './WorkspaceFileViewerModal';
import NotebookChangesBar from './NotebookChangesBar';
import InlineCellDiffView from './InlineCellDiffView';
import { downloadWorkspaceFile } from '../../hooks/useWorkspaceFilePreview';

function sourceToString(src) {
  if (Array.isArray(src)) return src.join('');
  return String(src || '');
}

function stringToSourceLines(str) {
  const lines = String(str || '').split('\n');
  if (!lines.length) return [];
  return lines.map((ln, idx) => (idx < lines.length - 1 ? `${ln}\n` : ln));
}

function generateCellId() {
  return `cell_${Math.random().toString(16).slice(2, 10)}`;
}

function normalizeCells(notebookJson, draftMarkdown) {
  if (notebookJson && Array.isArray(notebookJson.cells) && notebookJson.cells.length > 0) {
    return notebookJson.cells.map((c) => ({
      id: (c.id && String(c.id).trim()) || generateCellId(),
      cell_type: c.cell_type === 'code' ? 'code' : 'markdown',
      source: sourceToString(c.source),
      execution_count: c.execution_count ?? null,
      outputs: Array.isArray(c.outputs) ? c.outputs : [],
      metadata: c.metadata || {}
    }));
  }
  return parseDraftToNotebookCells(draftMarkdown).map((c) => ({
    id: (c.id && String(c.id).trim()) || generateCellId(),
    cell_type: c.cell_type === 'code' ? 'code' : 'markdown',
    source: sourceToString(c.source),
    execution_count: null,
    outputs: [],
    metadata: {}
  }));
}

function buildNbPayload(cells) {
  return {
    cells: cells.map((c) => {
      const id = (c.id && String(c.id).trim()) || generateCellId();
      return c.cell_type === 'code'
        ? {
            id,
            cell_type: 'code',
            execution_count: c.execution_count ?? null,
            metadata: c.metadata || {},
            outputs: c.outputs || [],
            source: stringToSourceLines(c.source)
          }
        : {
            id,
            cell_type: 'markdown',
            metadata: c.metadata || {},
            source: stringToSourceLines(c.source)
          };
    }),
    metadata: {
      kernelspec: { display_name: 'Python 3', language: 'python', name: 'python3' },
      language_info: { name: 'python', version: '3.10.0' }
    },
    nbformat: 4,
    nbformat_minor: 5
  };
}

const ColabNotebookEditor = forwardRef(function ColabNotebookEditor({
  courseSlug,
  sessionId,
  title = 'Assignment_Notebook',
  draftMarkdown = '',
  notebookJson = null,
  selectedModel = '',
  userEmail = '',
  userName = '',
  compact = false,
  colabDark = false,
  hideToolbar = false,
  palette = {
    cardBg: '#ffffff',
    cardBorder: '#e2e8f0',
    primary: '#2563eb',
    textPrimary: '#0f172a',
    textSecondary: '#475569'
  },
  onNotebookChange,
  onSubmittedToLms,
  onRunAllStateChange,
  pendingDiff = null
}, ref) {
  const [cells, setCells] = useState(() => normalizeCells(notebookJson, draftMarkdown));
  const [confirmClearAllOpen, setConfirmClearAllOpen] = useState(false);
  const [fullscreenOutputIdx, setFullscreenOutputIdx] = useState(() => {
    try {
      const raw = new URLSearchParams(window.location.search).get('outputCell');
      if (raw !== null && raw !== '') {
        const parsed = Number(raw);
        if (Number.isInteger(parsed) && parsed >= 0) return parsed;
      }
    } catch {}
    return null;
  });
  const [activeCellIdx, setActiveCellIdx] = useState(null);
  const [runningCellIdx, setRunningCellIdx] = useState(null);
  const [runningAll, setRunningAll] = useState(false);
  const [runAllState, setRunAllState] = useState({
    active: false,
    currentStep: 0,
    totalSteps: 0,
    completedCount: 0,
    queuedIndices: [],
    startedAt: null,
    summary: null,
  });
  const [kernelState, setKernelState] = useState('idle');
  const [editingMdIdx, setEditingMdIdx] = useState(null);
  const [copiedIdx, setCopiedIdx] = useState(null);
  const [copiedCellId, setCopiedCellId] = useState(null);
  const [cellElapsedMs, setCellElapsedMs] = useState({});

  // Cell-aware Co-Pilot state
  const [assistingIdx, setAssistingIdx] = useState(null);
  const [cellSuggestions, setCellSuggestions] = useState({});
  const [undoHistory, setUndoHistory] = useState({});

  // Workspace Files drawer
  const [filesOpen, setFilesOpen] = useState(false);
  const [workspaceFiles, setWorkspaceFiles] = useState([]);
  const [previewFilename, setPreviewFilename] = useState(null);
  const [uploadingFile, setUploadingFile] = useState(false);
  const fileInputRef = useRef(null);

  const [colabError, setColabError] = useState(null);

  const lastSyncedMdRef = useRef(draftMarkdown);
  const lastSyncedNbRef = useRef(notebookJson);
  const cellsRef = useRef(cells);
  cellsRef.current = cells;
  const activeRunAbortRef = useRef(null);
  const runAllCancelRef = useRef(false);

  const updateRunAllState = (next) => {
    setRunAllState(next);
    if (typeof onRunAllStateChange === 'function') {
      onRunAllStateChange(next);
    }
  };

  // Sync when external draftMarkdown or notebookJson changes (e.g., from Co-Pilot chat)
  useEffect(() => {
    if (draftMarkdown !== lastSyncedMdRef.current || notebookJson !== lastSyncedNbRef.current) {
      lastSyncedMdRef.current = draftMarkdown;
      lastSyncedNbRef.current = notebookJson;
      setCells(normalizeCells(notebookJson, draftMarkdown));
    }
  }, [draftMarkdown, notebookJson]);

  const baseStudioUrl =
    courseSlug && sessionId
      ? `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook`
      : null;

  const baseStudioUrlRef = useRef(baseStudioUrl);
  baseStudioUrlRef.current = baseStudioUrl;
  const autoSaveTimerRef = useRef(null);
  const pendingSavePayloadRef = useRef(null);
  const cellUndoStackRef = useRef([]);
  const cellRedoStackRef = useRef([]);

  const flushPendingSave = (keepalive = false) => {
    if (autoSaveTimerRef.current) {
      clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
    const payload = pendingSavePayloadRef.current;
    const url = baseStudioUrlRef.current;
    if (!payload || !url) return;
    pendingSavePayloadRef.current = null;
    try {
      fetch(`${url}/state`, {
        method: 'PUT',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
        ...(keepalive ? { keepalive: true } : {})
      }).catch(() => {});
    } catch {
      // Non-fatal
    }
  };

  const scheduleAutoSave = (nbObj, syncedMd) => {
    if (!baseStudioUrlRef.current) return;
    pendingSavePayloadRef.current = { notebook_json: nbObj, draft_markdown: syncedMd };
    if (autoSaveTimerRef.current) {
      clearTimeout(autoSaveTimerRef.current);
    }
    autoSaveTimerRef.current = setTimeout(() => {
      flushPendingSave(false);
    }, 800);
  };

  useEffect(() => {
    const handleBeforeUnload = () => flushPendingSave(true);
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
      if (activeRunAbortRef.current) {
        activeRunAbortRef.current.abort();
      }
      flushPendingSave(true);
    };
  }, []);

  useEffect(() => {
    const handleGlobalUndoRedo = (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const tag = String(document.activeElement?.tagName || '').toLowerCase();
      const isEditable = tag === 'input' || tag === 'textarea' || Boolean(document.activeElement?.isContentEditable);
      if (isEditable) return;
      const key = e.key.toLowerCase();
      if (key === 'z' && !e.shiftKey) {
        if (cellUndoStackRef.current.length === 0) return;
        e.preventDefault();
        const prev = cellUndoStackRef.current.pop();
        cellRedoStackRef.current = [...cellRedoStackRef.current.slice(-29), cellsRef.current];
        commitCells(prev, true, false, true);
      } else if ((key === 'z' && e.shiftKey) || key === 'y') {
        if (cellRedoStackRef.current.length === 0) return;
        e.preventDefault();
        const next = cellRedoStackRef.current.pop();
        cellUndoStackRef.current = [...cellUndoStackRef.current.slice(-29), cellsRef.current];
        commitCells(next, true, false, true);
      }
    };
    window.addEventListener('keydown', handleGlobalUndoRedo);
    return () => window.removeEventListener('keydown', handleGlobalUndoRedo);
  }, [baseStudioUrl]);

  // Fetch workspace files when Files drawer opens or session changes
  const refreshFiles = async () => {
    if (!baseStudioUrl) return;
    try {
      const res = await fetch(`${baseStudioUrl}/files`, { headers: getAuthHeaders() });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.files)) setWorkspaceFiles(data.files);
      }
    } catch {
      // Non-fatal
    }
  };

  useEffect(() => {
    if (filesOpen) refreshFiles();
  }, [filesOpen, baseStudioUrl]);

  const commitCells = (nextCells, persistToBackend = false, debouncePersist = false, skipUndoPush = false) => {
    if (!skipUndoPush && Array.isArray(cellsRef.current) && cellsRef.current !== nextCells) {
      cellUndoStackRef.current = [...cellUndoStackRef.current.slice(-29), cellsRef.current];
      cellRedoStackRef.current = [];
    }
    cellsRef.current = nextCells;
    setCells(nextCells);
    const nbObj = buildNbPayload(nextCells);
    const syncedMd = notebookCellsToMarkdown(nextCells);
    lastSyncedMdRef.current = syncedMd;
    lastSyncedNbRef.current = nbObj;
    if (onNotebookChange) {
      onNotebookChange(nbObj, syncedMd);
    }
    if (persistToBackend && baseStudioUrl) {
      if (autoSaveTimerRef.current) {
        clearTimeout(autoSaveTimerRef.current);
        autoSaveTimerRef.current = null;
      }
      pendingSavePayloadRef.current = null;
      fetch(`${baseStudioUrl}/state`, {
        method: 'PUT',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ notebook_json: nbObj, draft_markdown: syncedMd })
      }).catch(() => {});
    } else if (debouncePersist && baseStudioUrl) {
      scheduleAutoSave(nbObj, syncedMd);
    }
  };

  const handleCellSourceChange = (idx, newSource) => {
    const next = cells.map((c, i) => (i === idx ? { ...c, source: newSource } : c));
    commitCells(next, false, true);
  };

  const handleCopyCellId = async (cellId) => {
    if (!cellId) return;
    try {
      await navigator.clipboard.writeText(cellId);
      setCopiedCellId(cellId);
      setTimeout(() => setCopiedCellId((prev) => (prev === cellId ? null : prev)), 1500);
    } catch {}
  };

  const handleAddCell = (cellType, afterIdx = cells.length - 1, initialSource = null) => {
    const newCell = {
      id: generateCellId(),
      cell_type: cellType,
      source: initialSource !== null
        ? initialSource
        : (cellType === 'code' ? '# New Python cell\n' : '### New Note\n'),
      execution_count: null,
      outputs: [],
      metadata: {}
    };
    const next = [...cells];
    next.splice(afterIdx + 1, 0, newCell);
    commitCells(next, true);
    if (cellType === 'markdown' && initialSource === null) {
      setEditingMdIdx(afterIdx + 1);
    }
  };

  const handleDeleteCell = (idx) => {
    const next = cells.filter((_, i) => i !== idx);
    commitCells(next, true);
  };

  const handleMoveCell = (idx, delta) => {
    const target = idx + delta;
    if (target < 0 || target >= cells.length) return;
    const next = [...cells];
    const [moved] = next.splice(idx, 1);
    next.splice(target, 0, moved);
    commitCells(next, true);
  };

  const handleClearOutputs = () => {
    const next = cells.map((c) =>
      c.cell_type === 'code' ? { ...c, execution_count: null, outputs: [] } : c
    );
    commitCells(next, true);
  };

  const handleClearSingleCellOutput = (idx) => {
    const next = cells.map((c, i) =>
      i === idx && c.cell_type === 'code' ? { ...c, execution_count: null, outputs: [] } : c
    );
    if (fullscreenOutputIdx === idx) setFullscreenOutputIdx(null);
    commitCells(next, true);
  };

  const handleRequestClearAllCells = () => {
    if (cells.length === 0) return;
    setConfirmClearAllOpen(true);
  };

  const handleConfirmClearAllCells = () => {
    setConfirmClearAllOpen(false);
    setEditingMdIdx(null);
    setColabError(null);
    commitCells([], true);
  };

  const handleRunCell = async (idx, overrideCells = null) => {
    const activeCells = Array.isArray(overrideCells) ? overrideCells : cellsRef.current;
    const cell = activeCells[idx];
    if (!cell || cell.cell_type !== 'code' || !baseStudioUrl) return;
    if (activeRunAbortRef.current) {
      activeRunAbortRef.current.abort();
    }
    const controller = new AbortController();
    activeRunAbortRef.current = controller;

    setRunningCellIdx(idx);
    setKernelState('running');
    setColabError(null);

    const applyFinalResult = (data) => {
      // Merge against the latest cellsRef so concurrent edits to other cells are never overwritten
      const latest = Array.isArray(cellsRef.current) && cellsRef.current.length ? cellsRef.current : activeCells;
      const next = latest.map((c, i) =>
        i === idx
          ? {
              ...c,
              execution_count: data.execution_count ?? c.execution_count,
              outputs: Array.isArray(data.outputs) ? data.outputs : []
            }
          : c
      );
      setCellElapsedMs((prev) => ({ ...prev, [idx]: data.elapsed_ms }));
      if (Array.isArray(data.files)) setWorkspaceFiles(data.files);
      setKernelState(data.kernel?.state || 'idle');
      commitCells(next, false);
      const outputs = Array.isArray(data.outputs) ? data.outputs : [];
      const hasError =
        data.status === 'error' ||
        data.status === 'timeout' ||
        outputs.some((o) => o?.output_type === 'error');
      return { status: data.status || (hasError ? 'error' : 'ok'), hasError, aborted: false };
    };

    try {
      const nbObj = buildNbPayload(activeCells);
      const bodyPayload = JSON.stringify({
        cell_index: idx,
        code: cell.source,
        notebook_json: nbObj
      });

      let res = await fetch(`${baseStudioUrl}/execute-cell-stream`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: bodyPayload,
        signal: controller.signal,
      });

      if (res.status === 404) {
        res = await fetch(`${baseStudioUrl}/execute-cell`, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: bodyPayload,
          signal: controller.signal,
        });
      }

      if (!res.ok) throw new Error(`Cell execution failed (${res.status})`);

      const contentType = res.headers?.get?.('content-type') || '';
      if (contentType.includes('text/event-stream') && res.body && typeof res.body.getReader === 'function') {
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let liveStdout = '';
        let liveStderr = '';
        let doneData = null;

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split('\n\n');
          buffer = frames.pop() || '';
          for (const frame of frames) {
            const dataLine = frame
              .split('\n')
              .find((l) => l.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const evt = JSON.parse(dataLine.slice(5).trim());
              if (evt.type === 'stream') {
                if (evt.name === 'stderr') {
                  liveStderr += evt.text || '';
                } else {
                  liveStdout += evt.text || '';
                }
                const liveOutputs = [];
                if (liveStdout) {
                  liveOutputs.push({ output_type: 'stream', name: 'stdout', text: [collapseCarriageReturns(liveStdout)] });
                }
                if (liveStderr) {
                  liveOutputs.push({ output_type: 'stream', name: 'stderr', text: [collapseCarriageReturns(liveStderr)] });
                }
                setCells((prev) => {
                  const updated = prev.map((c, i) =>
                    i === idx
                      ? { ...c, execution_count: evt.execution_count ?? c.execution_count, outputs: liveOutputs }
                      : c
                  );
                  cellsRef.current = updated;
                  return updated;
                });
              } else if (evt.type === 'done') {
                doneData = evt;
              }
            } catch {
              // Ignore malformed partial frame
            }
          }
        }

        if (doneData) {
          return applyFinalResult(doneData);
        }
        // Stream ended cleanly without a 'done' frame: do NOT call res.json() on consumed body
        const fallbackOutputs = [];
        if (liveStdout) fallbackOutputs.push({ output_type: 'stream', name: 'stdout', text: [collapseCarriageReturns(liveStdout)] });
        if (liveStderr) fallbackOutputs.push({ output_type: 'stream', name: 'stderr', text: [collapseCarriageReturns(liveStderr)] });
        return applyFinalResult({ outputs: fallbackOutputs, kernel: { state: 'idle' } });
      }

      const data = await res.json();
      return applyFinalResult(data);
    } catch (err) {
      if (err?.name === 'AbortError') {
        setKernelState('idle');
        return { status: 'aborted', hasError: false, aborted: true };
      }
      setColabError(err.message || 'Execution failed');
      setKernelState('idle');
      return { status: 'error', hasError: true, aborted: false };
    } finally {
      if (activeRunAbortRef.current === controller) {
        activeRunAbortRef.current = null;
      }
      setRunningCellIdx(null);
    }
  };

  const handleStopRunAll = async () => {
    runAllCancelRef.current = true;
    if (activeRunAbortRef.current) {
      activeRunAbortRef.current.abort();
      activeRunAbortRef.current = null;
    }
    await handleInterruptKernel();
  };

  const handleRunAll = async () => {
    if (!baseStudioUrl || runningAll) return;
    const codeIndices = (cellsRef.current || [])
      .map((c, i) => (c.cell_type === 'code' ? i : -1))
      .filter((i) => i >= 0);
    if (codeIndices.length === 0) return;

    runAllCancelRef.current = false;
    const startedAt = Date.now();
    let completedCount = 0;
    let stoppedSummary = null;

    setRunningAll(true);
    setKernelState('running');
    setColabError(null);
    updateRunAllState({
      active: true,
      currentStep: 1,
      totalSteps: codeIndices.length,
      completedCount: 0,
      queuedIndices: codeIndices.slice(1),
      startedAt,
      summary: null,
    });

    try {
      for (let step = 0; step < codeIndices.length; step += 1) {
        if (runAllCancelRef.current) {
          stoppedSummary = {
            status: 'cancelled',
            message: `Run All stopped at Cell ${step + 1} of ${codeIndices.length}`,
            elapsedMs: Date.now() - startedAt,
          };
          break;
        }
        const cellIdx = codeIndices[step];
        updateRunAllState({
          active: true,
          currentStep: step + 1,
          totalSteps: codeIndices.length,
          completedCount,
          queuedIndices: codeIndices.slice(step + 1),
          startedAt,
          summary: null,
        });
        const result = await handleRunCell(cellIdx);
        if (runAllCancelRef.current || result?.aborted) {
          stoppedSummary = {
            status: 'cancelled',
            message: `Run All stopped at Cell ${step + 1} of ${codeIndices.length}`,
            elapsedMs: Date.now() - startedAt,
          };
          break;
        }
        if (result?.hasError) {
          stoppedSummary = {
            status: 'error',
            message: `Run All stopped at Cell ${step + 1} of ${codeIndices.length} (error)`,
            elapsedMs: Date.now() - startedAt,
          };
          break;
        }
        completedCount += 1;
      }

      if (!stoppedSummary) {
        let syncedMdCount = 0;
        const latestCells = cellsRef.current || [];
        let seenCode = false;
        const hasProseMdAfterCode = latestCells.some((c) => {
          if (c.cell_type === 'code') {
            seenCode = true;
            return false;
          }
          if (!seenCode || c.cell_type !== 'markdown') return false;
          const nonHeading = String(c.source || '')
            .split('\n')
            .map((ln) => ln.trim())
            .filter((ln) => ln && !/^#{1,6}\s+/.test(ln));
          return nonHeading.length > 0;
        });

        if (hasProseMdAfterCode && !runAllCancelRef.current) {
          try {
            const syncRes = await fetch(`${baseStudioUrl}/sync-markdown`, {
              method: 'POST',
              headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
              body: JSON.stringify({
                cells: latestCells,
                model_name: selectedModel || undefined,
              }),
            });
            if (syncRes.ok) {
              const syncData = await syncRes.json();
              const mdUpdates = Array.isArray(syncData?.updates) ? syncData.updates : [];
              if (mdUpdates.length > 0) {
                const updatedMap = new Map(mdUpdates.map((u) => [u.cell_index, u.updated_source]));
                const nextSynced = (cellsRef.current || []).map((c, i) =>
                  updatedMap.has(i) ? { ...c, source: updatedMap.get(i) } : c
                );
                commitCells(nextSynced, true);
                syncedMdCount = mdUpdates.length;
              }
            }
          } catch {}
        }

        stoppedSummary = {
          status: 'ok',
          message:
            syncedMdCount > 0
              ? `Completed all ${codeIndices.length} code cells · synced ${syncedMdCount} Markdown ${syncedMdCount === 1 ? 'cell' : 'cells'}`
              : `Completed all ${codeIndices.length} cells`,
          elapsedMs: Date.now() - startedAt,
        };
      }
    } catch (err) {
      setColabError(err.message || 'Run All failed');
      stoppedSummary = {
        status: 'error',
        message: err.message || 'Run All failed',
        elapsedMs: Date.now() - startedAt,
      };
    } finally {
      setRunningAll(false);
      setKernelState('idle');
      updateRunAllState({
        active: false,
        currentStep: completedCount,
        totalSteps: codeIndices.length,
        completedCount,
        queuedIndices: [],
        startedAt: null,
        summary: stoppedSummary,
      });
    }
  };

  const handleRestartKernel = async () => {
    if (!baseStudioUrl) return;
    setColabError(null);
    try {
      const res = await fetch(`${baseStudioUrl}/kernel/restart`, { method: 'POST', headers: getAuthHeaders() });
      if (res.ok) {
        setKernelState('idle');
      }
    } catch (err) {
      setColabError(err.message || 'Kernel restart failed');
    }
  };

  const handleInterruptKernel = async () => {
    if (!baseStudioUrl) return;
    try {
      await fetch(`${baseStudioUrl}/kernel/interrupt`, { method: 'POST', headers: getAuthHeaders() });
    } catch {
      // Ignore
    }
  };

  const handleCellAssist = async (idx, action, errorTraceback = '') => {
    const cell = cellsRef.current[idx];
    if (!cell || !baseStudioUrl) return;
    setAssistingIdx(idx);
    setColabError(null);
    const t0 = performance.now();
    try {
      const surrounding = cellsRef.current.slice(Math.max(0, idx - 2), Math.min(cellsRef.current.length, idx + 3));
      const res = await fetch(`${baseStudioUrl}/cell-assist`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          cell_source: cell.source,
          action,
          error_traceback: errorTraceback,
          surrounding_cells: surrounding,
          model_name: selectedModel || undefined
        })
      });
      if (!res.ok) throw new Error(`Co-Pilot assist failed (${res.status})`);
      const data = await res.json();
      const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
      setCellSuggestions((prev) => ({
        ...prev,
        [idx]: {
          action,
          explanation: data.explanation || '',
          updated_source: data.updated_source || cell.source,
          response_time_ms: elapsedMs,
          request_id: data.request_id || undefined,
          model_used: data.model_used || undefined
        }
      }));
    } catch (err) {
      setColabError(err.message || 'Cell Co-Pilot failed');
    } finally {
      setAssistingIdx(null);
    }
  };

  const clearCellErrorOutputs = (cell) => {
    const existing = Array.isArray(cell?.outputs) ? cell.outputs : [];
    const remaining = existing.filter((o) => o?.output_type !== 'error');
    const hadError = remaining.length !== existing.length;
    if (!hadError) return cell;
    return {
      ...cell,
      outputs: remaining,
      execution_count: remaining.length === 0 ? null : cell.execution_count
    };
  };

  const handleApplySuggestion = (idx, runAfter = false) => {
    const sug = cellSuggestions[idx];
    if (!sug) return;
    setUndoHistory((prev) => ({ ...prev, [idx]: cells[idx]?.source || '' }));
    const next = cells.map((c, i) => (
      i === idx ? clearCellErrorOutputs({ ...c, source: sug.updated_source }) : c
    ));
    setColabError(null);
    commitCells(next, true);
    setCellSuggestions((prev) => {
      const copy = { ...prev };
      delete copy[idx];
      return copy;
    });
    if (runAfter && next[idx]?.cell_type === 'code') {
      void handleRunCell(idx, next);
    }
  };

  const handleUndoCell = (idx) => {
    if (undoHistory[idx] === undefined) return;
    const prevSource = undoHistory[idx];
    const next = cells.map((c, i) => (i === idx ? { ...c, source: prevSource } : c));
    commitCells(next, true);
    setUndoHistory((prev) => {
      const copy = { ...prev };
      delete copy[idx];
      return copy;
    });
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file || !baseStudioUrl) return;
    setUploadingFile(true);
    setColabError(null);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch(`${baseStudioUrl}/files`, { method: 'POST', headers: getAuthHeaders(), body: formData });
      if (!res.ok) throw new Error(`File upload failed (${res.status})`);
      const data = await res.json();
      if (Array.isArray(data.files)) setWorkspaceFiles(data.files);
    } catch (err) {
      setColabError(err.message || 'File upload failed');
    } finally {
      setUploadingFile(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDeleteFile = async (filename) => {
    if (!baseStudioUrl) return;
    try {
      const res = await fetch(`${baseStudioUrl}/files/${encodeURIComponent(filename)}`, { method: 'DELETE', headers: getAuthHeaders() });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.files)) setWorkspaceFiles(data.files);
      }
    } catch {
      // Ignore
    }
  };

  const resolveInsertAfterIndex = (listLen, insertAfterIdx) => {
    if (insertAfterIdx === -1) return -1;
    if (typeof insertAfterIdx === 'number' && insertAfterIdx >= 0 && insertAfterIdx < listLen) {
      return insertAfterIdx;
    }
    return listLen - 1;
  };

  useImperativeHandle(ref, () => ({
    runAll: () => handleRunAll(),
    stopRunAll: () => handleStopRunAll(),
    addCell: (type, initialSource = null, insertAfterIdx = undefined) => {
      const afterIdx = resolveInsertAfterIndex(cells.length, insertAfterIdx);
      handleAddCell(type, afterIdx, initialSource);
    },
    addAndRunCell: (type, initialSource = '', insertAfterIdx = undefined) => {
      const cType = type || 'code';
      const newCell = {
        id: generateCellId(),
        cell_type: cType,
        source: initialSource ?? '',
        execution_count: null,
        outputs: [],
        metadata: {}
      };
      const isSingleEmptyCodeCell =
        cells.length === 1 &&
        cells[0]?.cell_type === 'code' &&
        !(cells[0]?.source || '').trim() &&
        (insertAfterIdx === null || insertAfterIdx === undefined) &&
        cType === 'code';

      let next;
      let targetIdx;
      if (isSingleEmptyCodeCell) {
        next = [newCell];
        targetIdx = 0;
      } else {
        const afterIdx = resolveInsertAfterIndex(cells.length, insertAfterIdx);
        targetIdx = afterIdx + 1;
        next = [...cells];
        next.splice(targetIdx, 0, newCell);
      }
      setActiveCellIdx(targetIdx);
      commitCells(next, true);
      if (cType === 'code') {
        void handleRunCell(targetIdx, next);
      }
    },
    replaceCell: (idx, newSource) => {
      if (idx < 0 || idx >= cells.length) return;
      const next = cells.map((c, i) => (
        i === idx ? clearCellErrorOutputs({ ...c, source: newSource }) : c
      ));
      setColabError(null);
      commitCells(next, true);
    },
    replaceAndRunCell: (idx, newSource) => {
      if (idx < 0 || idx >= cells.length) return;
      const next = cells.map((c, i) => (
        i === idx ? clearCellErrorOutputs({ ...c, source: newSource }) : c
      ));
      setColabError(null);
      commitCells(next, true);
      if (next[idx]?.cell_type === 'code') {
        void handleRunCell(idx, next);
      }
    },
    applyActionsBatch: async (actionsList = [], runCodeCells = false) => {
      if (!Array.isArray(actionsList) || actionsList.length === 0) return;
      const working = cells.map((c, i) => ({ origIdx: i, cell: c }));
      const insertedAfterCount = new Map();
      const codeCellsToRun = [];

      for (const act of actionsList) {
        if (!act || !act.content) continue;
        if (act.type === 'replace_cell' && typeof act.cell_index === 'number') {
          const targetPos = working.findIndex((entry) => entry.origIdx === act.cell_index);
          if (targetPos !== -1) {
            const updatedCell = clearCellErrorOutputs({ ...working[targetPos].cell, source: act.content });
            working[targetPos] = { ...working[targetPos], cell: updatedCell };
            if (updatedCell.cell_type === 'code') {
              codeCellsToRun.push(updatedCell);
            }
            continue;
          }
        }

        const cType = act.type === 'insert_markdown' ? 'markdown' : 'code';
        const newCell = {
          id: generateCellId(),
          cell_type: cType,
          source: act.content,
          execution_count: null,
          outputs: [],
          metadata: {}
        };
        const anchor = typeof act.insert_after === 'number' ? act.insert_after : null;

        // Smart blank-cell replacement when notebook only has one empty starter code cell
        // (applies to either markdown or code first-insert regardless of anchor -1 / 0 / null)
        const isSingleEmptyStarter =
          working.length === 1 &&
          working[0].origIdx === 0 &&
          working[0].cell?.cell_type === 'code' &&
          !(working[0].cell?.source || '').trim() &&
          (anchor === null || anchor === -1 || anchor === 0);

        if (isSingleEmptyStarter) {
          working[0] = { origIdx: 0, cell: newCell };
        } else if (anchor === -1) {
          const offset = insertedAfterCount.get(-1) || 0;
          working.splice(offset, 0, { origIdx: null, cell: newCell });
          insertedAfterCount.set(-1, offset + 1);
        } else if (anchor !== null && anchor >= 0) {
          const anchorPos = working.findIndex((entry) => entry.origIdx === anchor);
          if (anchorPos !== -1) {
            const offset = insertedAfterCount.get(anchor) || 0;
            working.splice(anchorPos + 1 + offset, 0, { origIdx: null, cell: newCell });
            insertedAfterCount.set(anchor, offset + 1);
          } else {
            working.push({ origIdx: null, cell: newCell });
          }
        } else {
          working.push({ origIdx: null, cell: newCell });
        }

        if (cType === 'code') {
          codeCellsToRun.push(newCell);
        }
      }

      const next = working.map((entry) => entry.cell);
      setColabError(null);
      commitCells(next, true);
      if (runCodeCells && codeCellsToRun.length > 0) {
        const seen = new Set();
        for (const targetCell of codeCellsToRun) {
          const finalIdx = next.indexOf(targetCell);
          if (finalIdx !== -1 && !seen.has(finalIdx)) {
            seen.add(finalIdx);
            // Pass cellsRef.current so outputs of prior executed cells are preserved
            await handleRunCell(finalIdx, cellsRef.current);
          }
        }
      }
    },
    clearOutputs: () => handleClearOutputs(),
    clearAllCells: () => handleRequestClearAllCells(),
    restartKernel: () => handleRestartKernel(),
    interruptKernel: () => handleInterruptKernel(),
    toggleFiles: () => setFilesOpen((v) => !v),
    flushSave: () => flushPendingSave(false),
    getNotebookJson: () => buildNbPayload(cells),
    getMarkdown: () => notebookCellsToMarkdown(cells),
    getCells: () => cells,
    getWorkspaceFiles: () => workspaceFiles,
    replaceAllCells: (nextCells) => {
      if (!Array.isArray(nextCells)) return;
      commitCells(normalizeCells({ cells: nextCells }, ''), true);
    },
    scrollToCell: (cellId) => {
      if (!cellId) return;
      const idx = cells.findIndex((c) => c.id === cellId);
      if (idx !== -1) setActiveCellIdx(idx);
      const el = document.querySelector(`[data-cell-id="${CSS?.escape ? CSS.escape(cellId) : cellId}"]`);
      if (el && typeof el.scrollIntoView === 'function') {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    },
    getActiveCellIndex: () => activeCellIdx
  }));

  const renderCellOutputs = (cell, idx, { hideMenu = false } = {}) => {
    const outputs = cell.outputs || [];
    if (!outputs.length) return null;

    return (
      <Box
        data-testid="notebook-cell-outputs"
        sx={{
          bgcolor: '#f8fafc',
          color: '#0f172a',
          borderTop: hideMenu ? 'none' : '1px solid #cbd5e1',
          p: 1.5,
          display: 'flex',
          flexDirection: 'column',
          gap: 1
        }}
      >
        {!hideMenu && (
          <CellOutputActionsMenu
            cellIdx={idx}
            outputs={outputs}
            onClearOutput={handleClearSingleCellOutput}
            onOpenFullscreen={(targetIdx) => setFullscreenOutputIdx(targetIdx)}
          />
        )}
        {outputs.map((out, oIdx) => {
          if (out.output_type === 'stream') {
            const rawText = Array.isArray(out.text) ? out.text.join('') : String(out.text || '');
            const text = collapseCarriageReturns(rawText);
            const isStderr = out.name === 'stderr';
            return (
              <Box
                key={oIdx}
                component="pre"
                sx={{
                  m: 0,
                  p: 1,
                  borderRadius: 1,
                  bgcolor: isStderr ? 'rgba(245, 158, 11, 0.1)' : '#ffffff',
                  border: isStderr ? '1px solid rgba(245, 158, 11, 0.35)' : '1px solid #e2e8f0',
                  color: isStderr ? '#92400e' : '#0f172a',
                  fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                  fontSize: '0.78rem',
                  whiteSpace: 'pre-wrap',
                  overflowX: 'auto'
                }}
              >
                {text}
              </Box>
            );
          }

          if (out.output_type === 'display_data' || out.output_type === 'execute_result') {
            const data = out.data || {};
            const imgMime = data['image/png'] ? 'image/png' : (data['image/jpeg'] ? 'image/jpeg' : null);
            if (imgMime) {
              const rawImg = String(data[imgMime] || '');
              if (rawImg.startsWith('<omitted_')) {
                return (
                  <Box
                    key={oIdx}
                    data-testid="omitted-revision-plot"
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: 1,
                      px: 1.5,
                      py: 1,
                      borderRadius: 1,
                      bgcolor: colabDark ? 'rgba(245, 158, 11, 0.1)' : '#fffbeb',
                      border: colabDark ? '1px dashed rgba(245, 158, 11, 0.45)' : '1px dashed #f59e0b'
                    }}
                  >
                    <Typography variant="caption" sx={{ color: colabDark ? '#fde68a' : '#92400e', fontWeight: 600 }}>
                      Plot omitted in older revision snapshot — run this cell to regenerate.
                    </Typography>
                    <Button
                      size="small"
                      variant="outlined"
                      disabled={runningCellIdx === idx || runningAll || !baseStudioUrl}
                      startIcon={<Play size={11} />}
                      onClick={() => handleRunCell(idx)}
                      sx={{
                        textTransform: 'none',
                        fontSize: '0.72rem',
                        fontWeight: 700,
                        py: 0.2,
                        color: colabDark ? '#fbbf24' : '#b45309',
                        borderColor: colabDark ? 'rgba(251, 191, 36, 0.5)' : '#f59e0b'
                      }}
                    >
                      Run Cell
                    </Button>
                  </Box>
                );
              }
              return (
                <Box key={oIdx} sx={{ textAlign: 'center', bgcolor: '#ffffff', p: 1, borderRadius: 1, border: '1px solid #e2e8f0' }}>
                  <img
                    src={`data:${imgMime};base64,${rawImg}`}
                    alt={`Cell ${idx + 1} plot output`}
                    style={{ maxWidth: '100%', height: 'auto', borderRadius: 4 }}
                  />
                </Box>
              );
            }
            if (data['text/html']) {
              const htmlStr = Array.isArray(data['text/html']) ? data['text/html'].join('') : String(data['text/html']);
              const safeHtml = DOMPurify.sanitize(htmlStr, SAFE_DOMPURIFY_CONFIG);
              return (
                <Box
                  key={oIdx}
                  sx={{
                    overflowX: 'auto',
                    bgcolor: '#ffffff',
                    color: '#0f172a',
                    p: 1,
                    borderRadius: 1,
                    border: '1px solid #e2e8f0',
                    fontSize: '0.78rem',
                    '& table': { borderCollapse: 'collapse', width: '100%', color: '#0f172a' },
                    '& th, & td': { border: '1px solid #cbd5e1', p: '4px 8px', textAlign: 'left', color: '#0f172a' },
                    '& th': { bgcolor: '#f1f5f9', color: '#0f172a', fontWeight: 700 }
                  }}
                  dangerouslySetInnerHTML={{ __html: safeHtml }}
                />
              );
            }
            if (data['text/plain']) {
              const plain = Array.isArray(data['text/plain']) ? data['text/plain'].join('') : String(data['text/plain']);
              return (
                <Box
                  key={oIdx}
                  component="pre"
                  sx={{
                    m: 0,
                    p: 1,
                    borderRadius: 1,
                    bgcolor: '#ffffff',
                    border: '1px solid #e2e8f0',
                    color: '#1e293b',
                    fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                    fontSize: '0.78rem',
                    whiteSpace: 'pre-wrap',
                    overflowX: 'auto'
                  }}
                >
                  {out.execution_count ? `Out[${out.execution_count}]: ` : ''}
                  {plain}
                </Box>
              );
            }
          }

          if (out.output_type === 'error') {
            const tb = Array.isArray(out.traceback) ? out.traceback.join('\n') : `${out.ename || 'Error'}: ${out.evalue || ''}`;
            return (
              <Box
                key={oIdx}
                sx={{
                  p: 1.25,
                  borderRadius: 1.5,
                  bgcolor: 'rgba(239, 68, 68, 0.08)',
                  border: '1px solid rgba(239, 68, 68, 0.35)'
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.8 }}>
                  <Typography variant="caption" sx={{ fontWeight: 800, color: '#b91c1c' }}>
                    {out.ename || 'Error'}: {out.evalue || ''}
                  </Typography>
                  <Button
                    size="small"
                    variant="contained"
                    disabled={assistingIdx === idx}
                    startIcon={assistingIdx === idx ? <CircularProgress size={12} color="inherit" /> : <Sparkles size={12} />}
                    onClick={() => handleCellAssist(idx, 'fix', tb)}
                    aria-label="Fix with Co-Pilot"
                    sx={{
                      textTransform: 'none',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      py: 0.25,
                      px: 1.2,
                      bgcolor: '#dc2626',
                      color: '#ffffff',
                      '&:hover': { bgcolor: '#b91c1c' },
                      '&.Mui-disabled': { bgcolor: '#dc2626', color: '#ffffff', opacity: 0.72 }
                    }}
                  >
                    {assistingIdx === idx ? 'Diagnosing...' : 'Fix with Co-Pilot'}
                  </Button>
                </Box>
                <Box
                  component="pre"
                  sx={{
                    m: 0,
                    fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                    fontSize: '0.74rem',
                    color: '#991b1b',
                    whiteSpace: 'pre-wrap',
                    overflowX: 'auto'
                  }}
                >
                  {tb}
                </Box>
              </Box>
            );
          }
          return null;
        })}
      </Box>
    );
  };

  let codeCellCounter = 0;

  return (
    <Box data-testid="jupyter-notebook-preview" sx={{ width: '100%', maxWidth: compact ? '100%' : 1240, mx: 'auto', display: 'flex', flexDirection: 'column', gap: 2 }}>
      {/* COLAB RUNTIME TOOLBAR */}
      {!hideToolbar && (
      <Paper
        elevation={0}
        data-testid="colab-runtime-toolbar"
        sx={{
          px: 1.5,
          py: 1,
          borderRadius: 2,
          border: `1px solid ${colabDark ? '#3c4043' : palette.cardBorder}`,
          bgcolor: colabDark ? '#282a2c' : palette.cardBg,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 1
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8, flexWrap: 'wrap' }}>
          <Button
            size="small"
            variant="contained"
            disabled={runningAll || runningCellIdx !== null || !baseStudioUrl}
            onClick={handleRunAll}
            startIcon={runningAll ? <CircularProgress size={13} color="inherit" /> : <Play size={13} />}
            aria-label="Run All Cells"
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              fontSize: '0.74rem',
              py: 0.35,
              color: '#ffffff',
              bgcolor: '#059669',
              '&:hover': { bgcolor: '#047857' },
              '&.Mui-disabled': { bgcolor: '#059669', color: '#ffffff', opacity: 0.72 }
            }}
          >
            {runningAll ? 'Running All...' : 'Run All'}
          </Button>
          <Button
            size="small"
            variant="outlined"
            onClick={() => handleAddCell('code')}
            startIcon={<Plus size={13} />}
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.73rem',
              py: 0.3,
              ...(colabDark ? { color: '#e8eaed', borderColor: '#5f6368', '&:hover': { bgcolor: '#303134', borderColor: '#9aa0a6' } } : {})
            }}
          >
            Code
          </Button>
          <Button
            size="small"
            variant="outlined"
            onClick={() => handleAddCell('markdown')}
            startIcon={<Plus size={13} />}
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.73rem',
              py: 0.3,
              ...(colabDark ? { color: '#e8eaed', borderColor: '#5f6368', '&:hover': { bgcolor: '#303134', borderColor: '#9aa0a6' } } : {})
            }}
          >
            Markdown
          </Button>
          <Tooltip title="Restart Python Kernel">
            <IconButton size="small" onClick={handleRestartKernel} aria-label="Restart Kernel" sx={{ color: palette.textSecondary }}>
              <RotateCcw size={14} />
            </IconButton>
          </Tooltip>
          {(runningAll || runningCellIdx !== null) && (
            <Tooltip title="Interrupt Execution">
              <IconButton size="small" onClick={handleInterruptKernel} aria-label="Interrupt Kernel" sx={{ color: '#dc2626' }}>
                <Square size={14} />
              </IconButton>
            </Tooltip>
          )}
          <Tooltip title="Clear All Outputs">
            <IconButton size="small" onClick={handleClearOutputs} aria-label="Clear Outputs" sx={{ color: palette.textSecondary }}>
              <Eraser size={14} />
            </IconButton>
          </Tooltip>
          <Tooltip title="Clear All Cells">
            <span>
              <IconButton
                size="small"
                disabled={cells.length === 0 || runningAll || runningCellIdx !== null}
                onClick={handleRequestClearAllCells}
                aria-label="Clear All Cells"
                sx={{ color: palette.textSecondary, '&:hover': { color: '#ef4444' } }}
              >
                <Trash2 size={14} />
              </IconButton>
            </span>
          </Tooltip>
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Chip
            size="small"
            icon={<Terminal size={12} />}
            label={`Python 3 • ${kernelState}`}
            sx={{
              height: 24,
              fontSize: '0.7rem',
              fontWeight: 700,
              bgcolor: kernelState === 'running' ? 'rgba(245,158,11,0.14)' : 'rgba(16,185,129,0.12)',
              color: kernelState === 'running' ? '#b45309' : '#047857'
            }}
          />
          <Button
            size="small"
            variant={filesOpen ? 'contained' : 'outlined'}
            startIcon={<FolderOpen size={13} />}
            onClick={() => setFilesOpen((v) => !v)}
            aria-label="Toggle Workspace Files"
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.73rem',
              py: 0.3,
              ...(filesOpen
                ? { bgcolor: '#1a73e8', color: '#ffffff', '&:hover': { bgcolor: '#1b66c9' } }
                : colabDark
                  ? { color: '#e8eaed', borderColor: '#5f6368', '&:hover': { bgcolor: '#303134', borderColor: '#9aa0a6' } }
                  : {})
            }}
          >
            Files{workspaceFiles.length > 0 ? ` (${workspaceFiles.length})` : ''}
          </Button>
        </Box>
      </Paper>
      )}

      {colabError && (
        <Alert severity="error" onClose={() => setColabError(null)} sx={{ py: 0.4, fontSize: '0.8rem' }}>
          {colabError}
        </Alert>
      )}

      <RunAllProgressBanner
        runAllState={runAllState}
        onStop={handleStopRunAll}
        onDismissSummary={() => updateRunAllState({ ...runAllState, summary: null })}
        colabDark={colabDark}
      />

      {/* COLLAPSIBLE WORKSPACE FILES DRAWER */}
      {filesOpen && (
        <Paper
          elevation={0}
          data-testid="colab-files-drawer"
          sx={{
            p: 1.5,
            borderRadius: 2,
            border: `1px solid ${palette.cardBorder}`,
            bgcolor: '#f8fafc',
            color: '#0f172a'
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
            <Typography variant="caption" sx={{ fontWeight: 800, color: palette.textPrimary }}>
              SESSION WORKSPACE FILES (mounted in kernel working directory)
            </Typography>
            <Box>
              <input
                ref={fileInputRef}
                type="file"
                style={{ display: 'none' }}
                onChange={handleFileUpload}
              />
              <Button
                size="small"
                variant="contained"
                disabled={uploadingFile}
                startIcon={uploadingFile ? <CircularProgress size={12} color="inherit" /> : <Upload size={12} />}
                onClick={() => fileInputRef.current?.click()}
                sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.72rem', py: 0.25 }}
              >
                {uploadingFile ? 'Uploading...' : 'Upload File'}
              </Button>
            </Box>
          </Box>
          {workspaceFiles.length === 0 ? (
            <Typography variant="caption" sx={{ color: palette.textSecondary }}>
              No files uploaded yet. Upload PDFs, docs, notes, or CSV/Excel datasets—or run code that saves files—to view and reference them here.
            </Typography>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75 }}>
              {workspaceFiles.map((f) => (
                <Box
                  key={f.filename}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    px: 1.2,
                    py: 0.6,
                    bgcolor: '#ffffff',
                    borderRadius: 1,
                    border: '1px solid #e2e8f0'
                  }}
                >
                  <Box
                    onClick={() => baseStudioUrl && setPreviewFilename(f.filename)}
                    sx={{ cursor: baseStudioUrl ? 'pointer' : 'default', minWidth: 0, flex: 1 }}
                  >
                    <Typography variant="caption" sx={{ fontWeight: 700, color: '#0f172a', display: 'block', '&:hover': baseStudioUrl ? { color: '#2563eb', textDecoration: 'underline' } : {} }}>
                      {f.filename} <span style={{ color: '#64748b', fontWeight: 500 }}>({(f.size_bytes / 1024).toFixed(1)} KB)</span>
                    </Typography>
                    {Array.isArray(f.columns) && f.columns.length > 0 && (
                      <Typography variant="caption" sx={{ color: '#475569', fontSize: '0.68rem' }}>
                        Columns: {f.columns.slice(0, 8).join(', ')}{f.columns.length > 8 ? '…' : ''}
                      </Typography>
                    )}
                  </Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    {baseStudioUrl && (
                      <Tooltip title="View file">
                        <IconButton
                          size="small"
                          aria-label={`View ${f.filename}`}
                          onClick={() => setPreviewFilename(f.filename)}
                          sx={{ color: '#2563eb' }}
                        >
                          <Eye size={13} />
                        </IconButton>
                      </Tooltip>
                    )}
                    {baseStudioUrl && (
                      <Tooltip title="Download file">
                        <IconButton
                          size="small"
                          aria-label={`Download ${f.filename}`}
                          onClick={() => downloadWorkspaceFile(baseStudioUrl, f.filename).catch((err) => setColabError(err.message))}
                        >
                          <Download size={13} />
                        </IconButton>
                      </Tooltip>
                    )}
                    <Tooltip title="Delete file">
                      <IconButton size="small" aria-label={`Delete ${f.filename}`} onClick={() => handleDeleteFile(f.filename)} sx={{ color: '#dc2626' }}>
                        <Trash2 size={13} />
                      </IconButton>
                    </Tooltip>
                  </Box>
                </Box>
              ))}
            </Box>
          )}
        </Paper>
      )}

      {/* GIT-STYLE CO-PILOT CHANGES BAR */}
      <NotebookChangesBar
        pendingDiff={pendingDiff}
        showDiffs={pendingDiff?.showDiffs ?? true}
        onToggleShowDiffs={pendingDiff?.onToggleShowDiffs}
        onKeepAll={pendingDiff?.onKeepAll}
        onRevertAll={pendingDiff?.onRevertAll}
        onRestoreRemovedCell={pendingDiff?.onRestoreRemovedCell}
      />

      {/* NOTEBOOK CELLS */}
      {cells.map((cell, idx) => {
        const diffKey = pendingDiff?.cellChangesById?.[cell.id]
          ? cell.id
          : (pendingDiff?.cellChangesById?.[`idx_${idx}`] ? `idx_${idx}` : null);
        const cellDiff = (pendingDiff?.showDiffs !== false && diffKey)
          ? pendingDiff.cellChangesById[diffKey]
          : null;
        if (cell.cell_type === 'code') {
          codeCellCounter += 1;
          const displayNum = cell.execution_count ?? codeCellCounter;
          const isThisRunning = runningCellIdx === idx;
          const isThisQueued = runningAll && runAllState.queuedIndices.includes(idx);
          const lineCount = Math.max(5, (cell.source || '').split('\n').length + 1);
          const suggestion = cellSuggestions[idx];

          return (
            <Box
              key={cell.id || `code-${idx}`}
              data-testid="notebook-code-cell"
              data-cell-id={cell.id}
              onClick={() => setActiveCellIdx(idx)}
              onFocus={() => setActiveCellIdx(idx)}
              sx={{
                position: 'relative',
                display: 'flex',
                alignItems: 'flex-start',
                gap: colabDark ? 1 : 0,
                flexDirection: colabDark ? 'row' : 'column'
              }}
            >
              {colabDark && (
                <Box sx={{ width: 32, pt: 1.4, textAlign: 'right', flexShrink: 0 }}>
                  <Typography
                    variant="caption"
                    sx={{
                      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                      color: isThisRunning ? '#8ab4f8' : isThisQueued ? '#f59e0b' : '#9aa0a6',
                      fontWeight: isThisRunning ? 700 : 400,
                      fontSize: '0.72rem'
                    }}
                  >
                    [{isThisRunning ? '*' : isThisQueued ? '…' : (cell.execution_count ?? ' ')}]
                  </Typography>
                </Box>
              )}

              <Paper
                elevation={0}
                sx={{
                  flex: 1,
                  width: '100%',
                  position: 'relative',
                  borderRadius: colabDark ? '10px' : 2,
                  border: isThisRunning
                    ? `1.5px solid ${colabDark ? '#8ab4f8' : '#3b82f6'}`
                    : cellDiff?.status === 'added'
                      ? '1.5px solid #4ade80'
                      : cellDiff?.status === 'modified'
                        ? '1.5px solid #fbbf24'
                        : isThisQueued
                          ? `1px dashed ${colabDark ? '#f59e0b' : '#d97706'}`
                          : colabDark ? '1px solid #5f6368' : '1px solid #cbd5e1',
                  boxShadow: isThisRunning
                    ? (colabDark ? '0 0 0 2px rgba(138,180,248,0.22)' : '0 0 0 2px rgba(59,130,246,0.18)')
                    : 'none',
                  '&:focus-within': colabDark ? { borderColor: '#8ab4f8', boxShadow: '0 0 0 1px rgba(138,180,248,0.4)' } : {},
                  overflow: 'visible',
                  bgcolor: colabDark ? '#282a2c' : '#0f172a'
                }}
              >
                {/* Floating Colab Top-Right Cell Action Pill (in colabDark) OR Full Header Bar */}
                {colabDark ? (
                  <Box
                    sx={{
                      position: 'absolute',
                      top: -14,
                      right: 12,
                      zIndex: 2,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 0.25,
                      px: 0.75,
                      py: 0.2,
                      borderRadius: '8px',
                      bgcolor: '#202124',
                      border: '1px solid #3c4043',
                      boxShadow: '0 2px 8px rgba(0,0,0,0.4)'
                    }}
                  >
                    <Tooltip title={copiedCellId === cell.id ? 'Copied cell ID' : `Copy cell ID (Cell #${idx})`}>
                      <Button
                        size="small"
                        data-testid="notebook-cell-id"
                        aria-label={`Copy cell ID ${cell.id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleCopyCellId(cell.id);
                        }}
                        sx={{
                          textTransform: 'none',
                          fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                          fontSize: '0.66rem',
                          py: 0,
                          px: 0.6,
                          minWidth: 0,
                          color: copiedCellId === cell.id ? '#81c995' : '#9aa0a6',
                          '&:hover': { bgcolor: 'rgba(148,163,184,0.14)', color: '#e8eaed' }
                        }}
                      >
                        {copiedCellId === cell.id ? 'Copied' : `#${idx} · ${cell.id}`}
                      </Button>
                    </Tooltip>
                    <Tooltip title="Move cell up">
                      <IconButton size="small" onClick={() => handleMoveCell(idx, -1)} disabled={idx === 0} sx={{ color: '#e8eaed', p: 0.35 }}>
                        <ArrowUp size={13} />
                      </IconButton>
                    </Tooltip>
                    <Tooltip title="Move cell down">
                      <IconButton size="small" onClick={() => handleMoveCell(idx, 1)} disabled={idx === cells.length - 1} sx={{ color: '#e8eaed', p: 0.35 }}>
                        <ArrowDown size={13} />
                      </IconButton>
                    </Tooltip>
                    <Tooltip title="Explain cell with AI">
                      <IconButton size="small" disabled={assistingIdx === idx || !baseStudioUrl} onClick={() => handleCellAssist(idx, 'explain')} sx={{ color: '#8ab4f8', p: 0.35 }}>
                        <Sparkles size={13} />
                      </IconButton>
                    </Tooltip>
                    {undoHistory[idx] !== undefined && (
                      <Tooltip title="Undo Co-Pilot edit">
                        <IconButton size="small" onClick={() => handleUndoCell(idx)} sx={{ color: '#fbbf24', p: 0.35 }}>
                          <Undo2 size={13} />
                        </IconButton>
                      </Tooltip>
                    )}
                    <Tooltip title="Copy code cell">
                      <IconButton
                        size="small"
                        aria-label={`Copy code cell ${codeCellCounter}`}
                        onClick={() => {
                          navigator.clipboard.writeText(cell.source || '');
                          setCopiedIdx(idx);
                          setTimeout(() => setCopiedIdx(null), 1600);
                        }}
                        sx={{ color: copiedIdx === idx ? '#34d399' : '#e8eaed', p: 0.35 }}
                      >
                        {copiedIdx === idx ? <Check size={13} /> : <Copy size={13} />}
                      </IconButton>
                    </Tooltip>
                    <Tooltip title="Delete cell">
                      <IconButton size="small" onClick={() => handleDeleteCell(idx)} sx={{ color: '#e8eaed', p: 0.35, '&:hover': { color: '#f28b82' } }}>
                        <Trash2 size={13} />
                      </IconButton>
                    </Tooltip>
                  </Box>
                ) : (
                  <Box
                    sx={{
                      px: 1.5,
                      py: 0.6,
                      bgcolor: '#1e293b',
                      borderBottom: '1px solid #334155',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: 0.5
                    }}
                  >
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Tooltip title="Run cell (Shift+Enter or Ctrl+Enter)">
                        <IconButton
                          size="small"
                          disabled={isThisRunning || runningAll || !baseStudioUrl}
                          onClick={() => handleRunCell(idx)}
                          aria-label={`Run code cell ${codeCellCounter}`}
                          sx={{
                            bgcolor: 'rgba(16,185,129,0.2)',
                            color: '#34d399',
                            p: 0.45,
                            '&:hover': { bgcolor: 'rgba(16,185,129,0.35)' },
                            '&.Mui-disabled': { bgcolor: 'rgba(16,185,129,0.18)', color: '#34d399' }
                          }}
                        >
                          {isThisRunning ? <CircularProgress size={13} sx={{ color: '#34d399' }} /> : <Play size={12} />}
                        </IconButton>
                      </Tooltip>
                      <Typography
                        variant="caption"
                        sx={{
                          fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                          color: '#38bdf8',
                          fontWeight: 700,
                          fontSize: '0.74rem'
                        }}
                      >
                        In [{isThisRunning ? '*' : displayNum}]: &nbsp;Python
                      </Typography>
                      <Tooltip title={copiedCellId === cell.id ? 'Copied cell ID' : `Copy cell ID (Cell #${idx})`}>
                        <Button
                          size="small"
                          data-testid="notebook-cell-id"
                          aria-label={`Copy cell ID ${cell.id}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            handleCopyCellId(cell.id);
                          }}
                          sx={{
                            textTransform: 'none',
                            fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                            fontSize: '0.68rem',
                            py: 0,
                            px: 0.6,
                            minWidth: 0,
                            color: copiedCellId === cell.id ? '#34d399' : '#94a3b8',
                            bgcolor: 'rgba(148,163,184,0.12)',
                            borderRadius: '4px',
                            '&:hover': { bgcolor: 'rgba(148,163,184,0.22)', color: '#e2e8f0' }
                          }}
                        >
                          {copiedCellId === cell.id ? 'Copied' : `#${idx} · ${cell.id}`}
                        </Button>
                      </Tooltip>
                      {isThisRunning && (
                        <Chip
                          size="small"
                          label="Running..."
                          sx={{ height: 18, fontSize: '0.65rem', fontWeight: 700, bgcolor: 'rgba(59,130,246,0.22)', color: '#93c5fd' }}
                        />
                      )}
                      {isThisQueued && (
                        <Chip
                          size="small"
                          label="Queued"
                          sx={{ height: 18, fontSize: '0.65rem', fontWeight: 700, bgcolor: 'rgba(245,158,11,0.18)', color: '#fbbf24' }}
                        />
                      )}
                      {cellElapsedMs[idx] && (
                        <Typography variant="caption" sx={{ color: '#94a3b8', fontSize: '0.68rem' }}>
                          {cellElapsedMs[idx]} ms
                        </Typography>
                      )}
                    </Box>

                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.3 }}>
                      <Button
                        size="small"
                        disabled={assistingIdx === idx || !baseStudioUrl}
                        onClick={() => handleCellAssist(idx, 'explain')}
                        sx={{ minWidth: 0, px: 0.8, py: 0.1, color: '#cbd5e1', fontSize: '0.68rem', textTransform: 'none' }}
                      >
                        Explain
                      </Button>
                      <Button
                        size="small"
                        disabled={assistingIdx === idx || !baseStudioUrl}
                        onClick={() => handleCellAssist(idx, 'visualize')}
                        sx={{ minWidth: 0, px: 0.8, py: 0.1, color: '#cbd5e1', fontSize: '0.68rem', textTransform: 'none' }}
                      >
                        Plot
                      </Button>
                      {undoHistory[idx] !== undefined && (
                        <Tooltip title="Undo Co-Pilot edit">
                          <IconButton size="small" onClick={() => handleUndoCell(idx)} sx={{ color: '#fbbf24', p: 0.35 }}>
                            <Undo2 size={12} />
                          </IconButton>
                        </Tooltip>
                      )}
                      <Tooltip title="Move up">
                        <IconButton size="small" onClick={() => handleMoveCell(idx, -1)} disabled={idx === 0} sx={{ color: '#94a3b8', p: 0.35 }}>
                          <ArrowUp size={12} />
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Move down">
                        <IconButton size="small" onClick={() => handleMoveCell(idx, 1)} disabled={idx === cells.length - 1} sx={{ color: '#94a3b8', p: 0.35 }}>
                          <ArrowDown size={12} />
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Copy code cell">
                        <IconButton
                          size="small"
                          aria-label={`Copy code cell ${codeCellCounter}`}
                          onClick={() => {
                            navigator.clipboard.writeText(cell.source || '');
                            setCopiedIdx(idx);
                            setTimeout(() => setCopiedIdx(null), 1600);
                          }}
                          sx={{ color: copiedIdx === idx ? '#34d399' : '#94a3b8', p: 0.35 }}
                        >
                          {copiedIdx === idx ? <Check size={12} /> : <Copy size={12} />}
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Delete cell">
                        <IconButton size="small" onClick={() => handleDeleteCell(idx)} sx={{ color: '#f87171', p: 0.35 }}>
                          <Trash2 size={12} />
                        </IconButton>
                      </Tooltip>
                    </Box>
                  </Box>
                )}

                {/* Git-style Inline Diff Banner for Co-Pilot code edits */}
                {cellDiff && (
                  <Box sx={{ p: 1, pb: 0 }}>
                    <InlineCellDiffView
                      oldText={cellDiff.oldSource}
                      newText={cellDiff.newSource}
                      onAccept={() => pendingDiff?.onKeepCell?.(diffKey)}
                      onReject={() => pendingDiff?.onRevertCell?.(diffKey, cellDiff, cell.id)}
                      testId={`cell-git-diff-${cell.id}`}
                    />
                  </Box>
                )}

                {/* Editable Code Input (with Colab left circular Play button when colabDark) */}
                <Box sx={{ p: colabDark ? '12px 14px' : (compact ? 1.5 : 2), display: 'flex', alignItems: 'flex-start', gap: 1.5 }}>
                  {colabDark && (
                    <Tooltip title="Run cell (Shift+Enter or Ctrl+Enter)">
                      <IconButton
                        size="small"
                        disabled={isThisRunning || runningAll || !baseStudioUrl}
                        onClick={() => handleRunCell(idx)}
                        aria-label={`Run code cell ${codeCellCounter}`}
                        sx={{
                          mt: 0.25,
                          width: 28,
                          height: 28,
                          bgcolor: '#e8eaed',
                          color: '#202124',
                          flexShrink: 0,
                          '&:hover': { bgcolor: '#ffffff' },
                          '&.Mui-disabled': {
                            bgcolor: isThisRunning ? 'rgba(138, 180, 248, 0.22)' : 'rgba(232, 234, 237, 0.2)',
                            color: '#8ab4f8'
                          }
                        }}
                      >
                        {isThisRunning ? <CircularProgress size={15} sx={{ color: '#8ab4f8' }} /> : <Play size={13} fill="#202124" />}
                      </IconButton>
                    </Tooltip>
                  )}
                  <PythonCodeCellEditor
                    value={cell.source}
                    onChange={(nextVal) => handleCellSourceChange(idx, nextVal)}
                    onRunCell={() => handleRunCell(idx)}
                    workspaceFiles={workspaceFiles}
                    allNotebookCode={cells.filter((c) => c.cell_type === 'code').map((c) => c.source).join('\n')}
                    colabDark={colabDark}
                    compact={compact}
                  />
                </Box>

                {/* Cell Co-Pilot Suggestion Banner */}
                {suggestion && (
                  <Box
                    sx={{
                      px: 1.5,
                      py: 1,
                      bgcolor: '#1e1b4b',
                      borderTop: '1px solid #4338ca',
                      color: '#e0e7ff'
                    }}
                  >
                    <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 0.5, flexWrap: 'wrap' }}>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                        <Typography variant="caption" sx={{ fontWeight: 700, color: '#a5b4fc' }}>
                          Co-Pilot ({suggestion.action})
                        </Typography>
                        <ResponseTimeBadge
                          model={suggestion.model || suggestion.model_used}
                          generatedAt={suggestion.generated_at || suggestion.timestamp}
                          ms={suggestion.response_time_ms}
                          requestId={suggestion.request_id}
                          style={{
                            color: '#c7d2fe',
                            background: 'rgba(165, 180, 252, 0.14)',
                            borderColor: 'rgba(165, 180, 252, 0.3)'
                          }}
                        />
                      </Box>
                      <Box sx={{ display: 'flex', gap: 0.75 }}>
                        {suggestion.action !== 'explain' && (
                          <>
                            <Button
                              size="small"
                              variant="contained"
                              disabled={runningAll || runningCellIdx !== null || !baseStudioUrl}
                              startIcon={<Play size={11} />}
                              onClick={() => handleApplySuggestion(idx, true)}
                              sx={{ textTransform: 'none', fontSize: '0.7rem', py: 0.2, bgcolor: '#059669', '&:hover': { bgcolor: '#047857' } }}
                            >
                              Apply &amp; Run
                            </Button>
                            <Button
                              size="small"
                              variant="contained"
                              onClick={() => handleApplySuggestion(idx, false)}
                              sx={{ textTransform: 'none', fontSize: '0.7rem', py: 0.2, bgcolor: '#4f46e5' }}
                            >
                              Apply Code
                            </Button>
                          </>
                        )}
                        <Button
                          size="small"
                          onClick={() =>
                            setCellSuggestions((prev) => {
                              const copy = { ...prev };
                              delete copy[idx];
                              return copy;
                            })
                          }
                          sx={{ textTransform: 'none', fontSize: '0.7rem', py: 0.2, color: '#c7d2fe' }}
                        >
                          Dismiss
                        </Button>
                      </Box>
                    </Box>
                    <Typography variant="caption" sx={{ display: 'block', color: '#e0e7ff', fontSize: '0.76rem' }}>
                      {suggestion.explanation}
                    </Typography>
                    {suggestion.action !== 'explain' && typeof suggestion.updated_source === 'string' && (
                      <Box sx={{ mt: 1 }}>
                        <InlineCellDiffView
                          oldText={sourceToString(cell.source)}
                          newText={suggestion.updated_source}
                          testId={`cell-suggestion-diff-${cell.id || idx}`}
                        />
                      </Box>
                    )}
                  </Box>
                )}

                {/* Inline Cell Outputs */}
                {renderCellOutputs(cell, idx)}
              </Paper>
            </Box>
          );
        }

        // Markdown Cell
        const isEditingMd = editingMdIdx === idx;
        return (
          <Paper
            key={cell.id || `md-${idx}`}
            elevation={0}
            data-testid="notebook-markdown-cell"
            data-cell-id={cell.id}
            onDoubleClick={() => setEditingMdIdx(idx)}
            sx={{
              p: compact ? 2 : 2.5,
              minHeight: compact ? 72 : 84,
              ml: colabDark ? '40px' : 0,
              borderRadius: colabDark ? '10px' : 2,
              border: cellDiff?.status === 'added'
                ? '1.5px solid #4ade80'
                : cellDiff?.status === 'modified'
                  ? '1.5px solid #fbbf24'
                  : `1px solid ${colabDark ? '#3c4043' : palette.cardBorder}`,
              borderLeft: cellDiff?.status === 'added'
                ? '3px solid #4ade80'
                : cellDiff?.status === 'modified'
                  ? '3px solid #fbbf24'
                  : (colabDark ? '1px solid #3c4043' : '3px solid #3b82f6'),
              bgcolor: colabDark ? '#282a2c' : palette.cardBg,
              fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
              color: colabDark ? '#e8eaed' : '#0f172a',
              lineHeight: 1.7
            }}
          >
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 0.5, mb: 0.5 }}>
              <Tooltip title={copiedCellId === cell.id ? 'Copied cell ID' : `Copy cell ID (Cell #${idx})`}>
                <Button
                  size="small"
                  data-testid="notebook-cell-id"
                  aria-label={`Copy cell ID ${cell.id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleCopyCellId(cell.id);
                  }}
                  sx={{
                    textTransform: 'none',
                    fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                    fontSize: '0.66rem',
                    py: 0,
                    px: 0.6,
                    minWidth: 0,
                    color: copiedCellId === cell.id ? '#34d399' : (colabDark ? '#9aa0a6' : '#64748b'),
                    bgcolor: colabDark ? 'rgba(148,163,184,0.1)' : 'rgba(148,163,184,0.14)',
                    borderRadius: '4px',
                    '&:hover': { bgcolor: 'rgba(148,163,184,0.2)' }
                  }}
                >
                  {copiedCellId === cell.id ? 'Copied' : `#${idx} · ${cell.id}`}
                </Button>
              </Tooltip>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.3 }}>
                <Tooltip title={isEditingMd ? 'Render Markdown' : 'Edit Markdown'}>
                  <IconButton size="small" onClick={() => setEditingMdIdx(isEditingMd ? null : idx)} sx={{ p: 0.3, color: palette.textSecondary }}>
                    <Edit3 size={12} />
                  </IconButton>
                </Tooltip>
                <IconButton size="small" onClick={() => handleMoveCell(idx, -1)} disabled={idx === 0} sx={{ p: 0.3, color: palette.textSecondary }}>
                  <ArrowUp size={12} />
                </IconButton>
                <IconButton size="small" onClick={() => handleMoveCell(idx, 1)} disabled={idx === cells.length - 1} sx={{ p: 0.3, color: palette.textSecondary }}>
                  <ArrowDown size={12} />
                </IconButton>
                <IconButton size="small" onClick={() => handleDeleteCell(idx)} sx={{ p: 0.3, color: '#dc2626' }}>
                  <Trash2 size={12} />
                </IconButton>
              </Box>
            </Box>

            {cellDiff && (
              <Box sx={{ mb: 1.25 }}>
                <InlineCellDiffView
                  oldText={cellDiff.oldSource}
                  newText={cellDiff.newSource}
                  onAccept={() => pendingDiff?.onKeepCell?.(diffKey)}
                  onReject={() => pendingDiff?.onRevertCell?.(diffKey, cellDiff, cell.id)}
                  testId={`cell-git-diff-${cell.id}`}
                />
              </Box>
            )}

            {isEditingMd ? (
              <textarea
                autoFocus
                value={cell.source}
                onChange={(e) => handleCellSourceChange(idx, e.target.value)}
                onPaste={(e) => applyMarkdownPaste(e, cell.source, (next) => handleCellSourceChange(idx, next))}
                onBlur={() => {
                  setEditingMdIdx(null);
                  commitCells(cells, true);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.shiftKey || e.ctrlKey || e.metaKey)) {
                    e.preventDefault();
                    setEditingMdIdx(null);
                    commitCells(cells, true);
                  }
                }}
                rows={Math.max(5, (cell.source || '').split('\n').length + 2)}
                style={{
                  width: '100%',
                  minHeight: '110px',
                  fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                  fontSize: '0.92rem',
                  lineHeight: 1.6,
                  border: '1px solid #cbd5e1',
                  borderRadius: 6,
                  padding: 12,
                  outline: 'none'
                }}
              />
            ) : (
              <Box
                sx={{
                  color: colabDark ? '#e8eaed' : '#1e293b',
                  '& h1': { fontSize: compact ? '1.3rem' : '1.5rem', fontWeight: 800, mt: 0.5, mb: 1.2, color: colabDark ? '#f8fafc' : '#0f172a' },
                  '& h2': { fontSize: compact ? '1.08rem' : '1.2rem', fontWeight: 700, mt: 1.5, mb: 0.8, color: colabDark ? '#8ab4f8' : '#1e40af' },
                  '& h3': { fontSize: '0.98rem', fontWeight: 700, mt: 1.2, mb: 0.6, color: colabDark ? '#f1f5f9' : '#0f172a' },
                  '& h4, & strong': { color: colabDark ? '#f8fafc' : '#0f172a' },
                  '& p': { fontSize: compact ? '0.88rem' : '0.94rem', mb: 1.2, color: colabDark ? '#e8eaed' : '#1e293b' },
                  '& li': { color: colabDark ? '#e8eaed' : '#1e293b' },
                  '& ul, & ol': { pl: 2.5, mb: 1.2 },
                  '& a': { color: colabDark ? '#8ab4f8' : '#2563eb' },
                  '& table': { width: '100%', borderCollapse: 'collapse', my: 1.5, fontSize: '0.82rem' },
                  '& th, & td': { border: `1px solid ${colabDark ? '#3c4043' : '#cbd5e1'}`, p: '6px 10px', textAlign: 'left', color: colabDark ? '#e8eaed' : '#1e293b' },
                  '& th': { bgcolor: colabDark ? '#282a2c' : '#f8fafc', fontWeight: 700 },
                  '& code': { bgcolor: colabDark ? '#282a2c' : '#f1f5f9', color: colabDark ? '#f8fafc' : '#0f172a', px: 0.6, py: 0.2, borderRadius: 0.8, fontSize: '0.84em' }
                }}
              >
                <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                  {sanitizeMarkdownMath(cell.source)}
                </ReactMarkdown>
              </Box>
            )}
          </Paper>
        );
      })}

      {/* Google Colab-style Bottom Add Cell Bar */}
      <Box
        data-testid="notebook-bottom-add-cell-bar"
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 1.5,
          pt: 1.5,
          pb: 2,
          mt: 0.5
        }}
      >
        <Button
          size="small"
          variant="outlined"
          startIcon={<Plus size={14} />}
          aria-label="Add Code Cell Below"
          onClick={() => handleAddCell('code', cells.length - 1)}
          sx={{
            textTransform: 'none',
            fontWeight: 700,
            fontSize: '0.8rem',
            borderRadius: '8px',
            px: 2,
            py: 0.6,
            color: colabDark ? '#e8eaed' : '#1e293b',
            borderColor: colabDark ? '#3c4043' : '#cbd5e1',
            bgcolor: colabDark ? '#282a2c' : '#ffffff',
            '&:hover': {
              bgcolor: colabDark ? '#303134' : '#f1f5f9',
              borderColor: colabDark ? '#8ab4f8' : '#3b82f6'
            }
          }}
        >
          + Code
        </Button>
        <Button
          size="small"
          variant="outlined"
          startIcon={<Plus size={14} />}
          aria-label="Add Text Cell Below"
          onClick={() => handleAddCell('markdown', cells.length - 1)}
          sx={{
            textTransform: 'none',
            fontWeight: 700,
            fontSize: '0.8rem',
            borderRadius: '8px',
            px: 2,
            py: 0.6,
            color: colabDark ? '#e8eaed' : '#1e293b',
            borderColor: colabDark ? '#3c4043' : '#cbd5e1',
            bgcolor: colabDark ? '#282a2c' : '#ffffff',
            '&:hover': {
              bgcolor: colabDark ? '#303134' : '#f1f5f9',
              borderColor: colabDark ? '#8ab4f8' : '#3b82f6'
            }
          }}
        >
          + Text
        </Button>
      </Box>

      {/* Clear All Cells Confirmation Dialog */}
      <Dialog
        open={confirmClearAllOpen}
        onClose={() => setConfirmClearAllOpen(false)}
        aria-labelledby="clear-all-cells-dialog-title"
        slotProps={{
          paper: {
            sx: {
              bgcolor: colabDark ? '#202124' : '#ffffff',
              color: colabDark ? '#e8eaed' : '#0f172a',
              border: colabDark ? '1px solid #3c4043' : '1px solid #e2e8f0',
              borderRadius: '12px'
            }
          }
        }}
      >
        <DialogTitle id="clear-all-cells-dialog-title" sx={{ fontWeight: 700, fontSize: '1rem' }}>
          Clear all cells?
        </DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ color: colabDark ? '#9aa0a6' : '#475569', fontSize: '0.88rem' }}>
            This will remove all {cells.length} {cells.length === 1 ? 'cell' : 'cells'} and their outputs from this notebook. You can add new Code or Text cells afterward.
          </DialogContentText>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button
            size="small"
            onClick={() => setConfirmClearAllOpen(false)}
            sx={{ textTransform: 'none', color: colabDark ? '#e8eaed' : '#475569' }}
          >
            Cancel
          </Button>
          <Button
            size="small"
            variant="contained"
            color="error"
            onClick={handleConfirmClearAllCells}
            sx={{ textTransform: 'none', fontWeight: 700 }}
          >
            Clear All Cells
          </Button>
        </DialogActions>
      </Dialog>

      <CellOutputFullscreenDialog
        open={fullscreenOutputIdx !== null && Boolean(cells[fullscreenOutputIdx]?.outputs?.length)}
        cellIdx={fullscreenOutputIdx}
        onClose={() => setFullscreenOutputIdx(null)}
      >
        {fullscreenOutputIdx !== null && cells[fullscreenOutputIdx]
          ? renderCellOutputs(cells[fullscreenOutputIdx], fullscreenOutputIdx, { hideMenu: true })
          : null}
      </CellOutputFullscreenDialog>

      <WorkspaceFileViewerModal
        open={Boolean(previewFilename)}
        filename={previewFilename || ''}
        baseStudioUrl={baseStudioUrl}
        colabDark={colabDark}
        onClose={() => setPreviewFilename(null)}
      />
    </Box>
  );
});

export default ColabNotebookEditor;
