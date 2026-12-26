import React, { useState, useEffect, useRef, useMemo } from 'react';
import { ThemeProvider } from '@mui/material/styles';
import {
  Box,
  Typography,
  Button,
  IconButton,
  Tooltip,
  Menu,
  MenuItem,
  Divider,
  CircularProgress,
  Alert,
  Chip,
  useMediaQuery
} from '@mui/material';
import notebookDarkTheme from '../../utils/notebookDarkTheme';
import {
  ArrowLeft,
  Download,
  FileText,
  FolderOpen,
  List,
  Plus,
  Play,
  RotateCcw,
  Square,
  Eraser,
  Trash2,
  CheckCircle2,
  Check,
  Copy,
  Code2,
  FilePlus2,
  Upload,
  Sparkles,
  ShieldCheck,
  Scale,
  History,
  Send,
  X,
  ChevronDown,
  ChevronUp
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { API_BASE } from '../../utils/constants';
import { normalizeCourseSlug } from '../../utils/routing';
import { downloadDraftAsIpynb, downloadIpynbObject } from '../../utils/notebookUtils';
import {
  computeNotebookCellDiff,
  loadPendingDiffFromStorage,
  savePendingDiffToStorage,
  clearPendingDiffFromStorage
} from '../../utils/notebookDiff';
import { formatPastedCode } from '../../utils/clipboardCodePaste';
import ColabNotebookEditor from './ColabNotebookEditor';
import ColabResourceMonitor from './ColabResourceMonitor';
import InlineCellDiffView from './InlineCellDiffView';
import NotebookReportModal from './NotebookReportModal';
import NotebookStyleCheckModal from './NotebookStyleCheckModal';
import NotebookSecondOpinionModal from './NotebookSecondOpinionModal';
import NotebookRevisionsModal from './NotebookRevisionsModal';
import ResponseTimeBadge from '../common/ResponseTimeBadge';
import ThinkingStepsTrace from '../common/ThinkingStepsTrace';
import { getAuthHeaders } from '../../utils/authHeaders';
import { sanitizeMarkdownMath } from '../common/MarkdownWithTimestamps';
import { useNotebookAgentStream } from '../../hooks/useNotebookAgentStream';
import { useNotebookStyleCheck } from '../../hooks/useNotebookStyleCheck';
import {
  useNotebookSecondOpinion,
  buildSecondOpinionFixPrompt
} from '../../hooks/useNotebookSecondOpinion';
import { useNotebookRevisions } from '../../hooks/useNotebookRevisions';
import { useCopilotChatStream } from '../../hooks/useCopilotChatStream';
import { useKernelResources } from '../../hooks/useKernelResources';
import { usePromptEnhancer } from '../../hooks/usePromptEnhancer';
import { downloadAuthenticatedUrl } from '../../hooks/useWorkspaceFilePreview';
import { useNotebookChromeStore } from '../../store/notebookChromeStore';

const inFlightBlankNotebookRequests = new Map();

export default function LectureScribeNotebook({
  courseName = 'Active Course',
  initialSessionId = null,
  onClose,
  onSessionChange,
  onAssignmentUpdated,
  currentTheme,
  userEmail = '',
  userName = ''
}) {
  const courseSlug = normalizeCourseSlug(courseName);
  const workspaceRef = useRef(null);
  const editorRef = useRef(null);
  const ipynbUploadRef = useRef(null);
  const canvasRef = useRef(null);
  const aiChatListRef = useRef(null);
  const aiChatBottomRef = useRef(null);
  const aiInputRef = useRef(null);
  const isChromeCollapsed = useNotebookChromeStore((s) => s.isOuterChromeCollapsed);
  const isNotebookHeaderCollapsed = useNotebookChromeStore((s) => s.isNotebookHeaderCollapsed);
  const enterNotebookMode = useNotebookChromeStore((s) => s.enterNotebookMode);
  const exitNotebookMode = useNotebookChromeStore((s) => s.exitNotebookMode);
  const toggleOuterHeader = useNotebookChromeStore((s) => s.toggleOuterChrome);
  const toggleNotebookHeader = useNotebookChromeStore((s) => s.toggleNotebookHeader);
  const [expandedHeight, setExpandedHeight] = useState('calc(100vh - 210px)');

  const [sessionId, setSessionId] = useState(initialSessionId);
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;
  const [authRefreshTick, setAuthRefreshTick] = useState(0);
  const [title, setTitle] = useState('Untitled_Notebook.ipynb');
  const [draftMarkdown, setDraftMarkdown] = useState('```python\n\n```');
  const [notebookJson, setNotebookJson] = useState(null);
  const [loading, setLoading] = useState(true);
  const [savingTitle, setSavingTitle] = useState(false);
  const [downloadingIpynb, setDownloadingIpynb] = useState(false);
  const [importingIpynb, setImportingIpynb] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [reportModalOpen, setReportModalOpen] = useState(false);
  const [styleModalOpen, setStyleModalOpen] = useState(false);
  const [secondOpinionOpen, setSecondOpinionOpen] = useState(false);
  const [revisionsOpen, setRevisionsOpen] = useState(false);
  const [pendingDiffState, setPendingDiffState] = useState(null);
  const preAgentCellsRef = useRef(null);
  const hydratedDiffSessionRef = useRef(null);
  const styleSnapshotRef = useRef(null);
  const [canRevertStyleFix, setCanRevertStyleFix] = useState(false);
  const [generatingReport, setGeneratingReport] = useState(false);
  const [reportError, setReportError] = useState(null);
  const [reportData, setReportData] = useState(null);
  const [runAllState, setRunAllState] = useState({ active: false, currentStep: 0, totalSteps: 0, completedCount: 0 });
  const isCompactViewport = useMediaQuery('(max-width:899px)');
  const [tocOpen, setTocOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(() => (typeof window !== 'undefined' ? window.innerWidth >= 900 : true));
  const [aiPanelWidth, setAiPanelWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem('lecturescribe_nb_ai_width'));
      if (Number.isFinite(saved) && saved >= 400 && saved <= 920) return saved;
    } catch {}
    return 560;
  });
  const [aiMessages, setAiMessages] = useState([]);
  const [copiedChatKey, setCopiedChatKey] = useState(null);
  const aiMessagesRef = useRef(aiMessages);
  aiMessagesRef.current = aiMessages;
  const [aiInput, setAiInput] = useState('');
  useEffect(() => {
    const el = aiInputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const nextHeight = Math.min(Math.max(el.scrollHeight, 84), 280);
    el.style.height = `${nextHeight}px`;
    el.style.overflowY = el.scrollHeight > 280 ? 'auto' : 'hidden';
  }, [aiInput]);
  const [aiSending, setAiSending] = useState(false);
  const [selectedModel, setSelectedModel] = useState('');
  const [lastFallbackUsed, setLastFallbackUsed] = useState(false);
  const [appliedActions, setAppliedActions] = useState({});
  const [errorMsg, setErrorMsg] = useState(null);
  const [statusNotice, setStatusNotice] = useState(null);
  const [isAgentStreaming, setIsAgentStreaming] = useState(false);

  const {
    result: styleCheckResult,
    loading: styleCheckLoading,
    fixingKey: styleFixingKey,
    error: styleCheckError,
    runStyleCheck,
    runQuickClean,
    runNaturalizeCell,
    runFixAll
  } = useNotebookStyleCheck({ courseSlug, sessionId });

  const {
    loading: secondOpinionLoading,
    steps: secondOpinionSteps,
    history: secondOpinionHistory,
    selectedVersion: secondOpinionVersion,
    selectVersion: setSecondOpinionVersion,
    loadHistory: loadSecondOpinionHistory,
    report: secondOpinionReport,
    error: secondOpinionError,
    runSecondOpinion,
    stopSecondOpinion
  } = useNotebookSecondOpinion({
    courseSlug,
    sessionId,
    onNotebookUpdate: (nbObj, syncedMd) => {
      if (nbObj) setNotebookJson(nbObj);
      if (typeof syncedMd === 'string') setDraftMarkdown(syncedMd);
    }
  });

  const handleOpenSecondOpinion = () => {
    setSecondOpinionOpen(true);
    loadSecondOpinionHistory();
  };

  const {
    revisions: notebookRevisions,
    loading: revisionsLoading,
    saving: revisionsSaving,
    restoringId: restoringRevisionId,
    error: revisionsError,
    loadRevisions: loadNotebookRevisions,
    saveCheckpoint: saveNotebookCheckpoint,
    restoreRevision: restoreNotebookRevision
  } = useNotebookRevisions({
    courseSlug,
    sessionId,
    onRestored: (nbObj, syncedMd, restoredRev) => {
      if (nbObj) setNotebookJson(nbObj);
      if (typeof syncedMd === 'string') setDraftMarkdown(syncedMd);
      setPendingDiffState(null);
      setRevisionsOpen(false);
      setStatusNotice(`Restored notebook to v${restoredRev?.version ?? '?'} (${restoredRev?.label || 'Checkpoint'}).`);
    }
  });

  const handleOpenRevisions = () => {
    setRevisionsOpen(true);
    loadNotebookRevisions();
  };

  const handleRunSecondOpinion = ({ freshKernelRerun = false, reviewerModel = null, focusNotes = '' } = {}) => {
    runSecondOpinion({
      cells: editorRef.current?.getCells() || [],
      freshKernelRerun,
      reviewerModel,
      authorModel: selectedModel || null,
      focusNotes
    });
  };

  const handleFixSecondOpinionIssues = (issuesToFix) => {
    const prompt = buildSecondOpinionFixPrompt(secondOpinionReport, issuesToFix);
    setSecondOpinionOpen(false);
    setAiOpen(true);
    handleSendAiPrompt(prompt);
  };

  const recalcPendingDiff = (nextMap, nextRemoved, showDiffs = true) => {
    const entries = Object.values(nextMap);
    const addedCount = entries.filter((e) => e.status === 'added').length;
    const modifiedCount = entries.filter((e) => e.status === 'modified').length;
    const removedCount = nextRemoved.length;
    if (addedCount === 0 && modifiedCount === 0 && removedCount === 0) return null;
    const totalAddedLines = entries.reduce((sum, e) => sum + (e.addedLines || 0), 0);
    const totalRemovedLines =
      entries.reduce((sum, e) => sum + (e.removedLines || 0), 0) +
      nextRemoved.reduce((sum, r) => sum + (r.removedLines || 0), 0);
    return {
      cellChangesById: nextMap,
      removedCells: nextRemoved,
      showDiffs,
      summary: { addedCount, modifiedCount, removedCount, totalAddedLines, totalRemovedLines, hasChanges: true }
    };
  };

  const handleKeepAllDiffs = () => {
    setPendingDiffState(null);
    clearPendingDiffFromStorage(sessionId);
  };

  const handleRevertAllDiffs = () => {
    if (Array.isArray(preAgentCellsRef.current)) {
      editorRef.current?.replaceAllCells?.(preAgentCellsRef.current);
    }
    setPendingDiffState(null);
    clearPendingDiffFromStorage(sessionId);
  };

  useEffect(() => {
    if (!sessionId) return;
    const saved = loadPendingDiffFromStorage(sessionId);
    if (saved?.pendingDiff) {
      preAgentCellsRef.current = saved.preAgentCells;
      setPendingDiffState(saved.pendingDiff);
    } else {
      setPendingDiffState(null);
    }
    hydratedDiffSessionRef.current = sessionId;
  }, [sessionId]);

  useEffect(() => {
    if (!sessionId || hydratedDiffSessionRef.current !== sessionId) return;
    if (pendingDiffState?.summary?.hasChanges) {
      savePendingDiffToStorage(sessionId, pendingDiffState, preAgentCellsRef.current);
    } else {
      clearPendingDiffFromStorage(sessionId);
    }
  }, [sessionId, pendingDiffState]);

  const handleKeepCellDiff = (cellId) => {
    setPendingDiffState((prev) => {
      if (!prev) return null;
      const nextMap = { ...prev.cellChangesById };
      delete nextMap[cellId];
      return recalcPendingDiff(nextMap, prev.removedCells || [], prev.showDiffs);
    });
  };

  const handleRevertCellDiff = (diffKey, cellDiff, actualCellId = null) => {
    const currentCells = editorRef.current?.getCells() || [];
    const targetId = actualCellId || diffKey;
    const idxMatch = /^idx_(\d+)$/.exec(String(diffKey || ''));
    const fallbackIdx = idxMatch ? Number(idxMatch[1]) : -1;
    const matchesTarget = (c, i) => (
      c.id === targetId || c.id === diffKey || (fallbackIdx >= 0 && i === fallbackIdx)
    );
    const nextCells = cellDiff?.status === 'added'
      ? currentCells.filter((c, i) => !matchesTarget(c, i))
      : currentCells.map((c, i) => (matchesTarget(c, i) ? { ...c, source: cellDiff?.oldSource ?? c.source } : c));
    editorRef.current?.replaceAllCells?.(nextCells);
    handleKeepCellDiff(diffKey);
  };

  const handleRestoreRemovedCell = (rem) => {
    const currentCells = editorRef.current?.getCells() || [];
    const insertAt = Math.min(Math.max(0, rem.originalIndex || 0), currentCells.length);
    const nextCells = [...currentCells];
    nextCells.splice(insertAt, 0, rem.cell);
    editorRef.current?.replaceAllCells?.(nextCells);
    setPendingDiffState((prev) => {
      if (!prev) return null;
      const nextRemoved = (prev.removedCells || []).filter((r) => r.cellId !== rem.cellId);
      return recalcPendingDiff(prev.cellChangesById || {}, nextRemoved, prev.showDiffs);
    });
  };

  const handleOpenStyleCheck = () => {
    setStyleModalOpen(true);
    runStyleCheck({
      cells: editorRef.current?.getCells() || [],
      includeCourseCritic: true,
      modelName: selectedModel || undefined
    });
  };

  const handleStyleQuickClean = async () => {
    const currentCells = editorRef.current?.getCells() || [];
    const res = await runQuickClean({ cells: currentCells });
    if (res?.updated_cells && res.changes_count > 0) {
      styleSnapshotRef.current = currentCells.map((c) => ({ ...c }));
      setCanRevertStyleFix(true);
      editorRef.current?.replaceAllCells?.(res.updated_cells);
      await runStyleCheck({
        cells: res.updated_cells,
        includeCourseCritic: true,
        modelName: selectedModel || undefined
      });
    }
  };

  const handleStyleNaturalizeCell = async (finding) => {
    const currentCells = editorRef.current?.getCells() || [];
    const cellFindings = (styleCheckResult?.findings || []).filter((f) => f.cell_index === finding.cell_index);
    const res = await runNaturalizeCell({
      cells: currentCells,
      cellIndex: finding.cell_index,
      cellId: finding.cell_id,
      findings: cellFindings,
      modelName: selectedModel || undefined
    });
    if (res?.updated_source && !res.reverted) {
      styleSnapshotRef.current = currentCells.map((c) => ({ ...c }));
      setCanRevertStyleFix(true);
      editorRef.current?.replaceCell?.(finding.cell_index, res.updated_source);
      const nextCells = currentCells.map((c, idx) =>
        idx === finding.cell_index ? { ...c, source: res.updated_source } : c
      );
      await runStyleCheck({
        cells: nextCells,
        includeCourseCritic: true,
        modelName: selectedModel || undefined
      });
    }
  };

  const handleStyleFixAll = async () => {
    const currentCells = editorRef.current?.getCells() || [];
    const res = await runFixAll({
      cells: currentCells,
      findings: styleCheckResult?.findings || [],
      modelName: selectedModel || undefined
    });
    if (res?.updated_cells && res.fixed_count > 0) {
      styleSnapshotRef.current = currentCells.map((c) => ({ ...c }));
      setCanRevertStyleFix(true);
      editorRef.current?.replaceAllCells?.(res.updated_cells);
      await runStyleCheck({
        cells: res.updated_cells,
        includeCourseCritic: true,
        modelName: selectedModel || undefined
      });
    }
  };

  const handleRevertStyleFix = async () => {
    const prev = styleSnapshotRef.current;
    if (!Array.isArray(prev)) return;
    editorRef.current?.replaceAllCells?.(prev);
    styleSnapshotRef.current = null;
    setCanRevertStyleFix(false);
    await runStyleCheck({
      cells: prev,
      includeCourseCritic: true,
      modelName: selectedModel || undefined
    });
  };

  const {
    agentPreference,
    isAgentMode,
    toggleAgentMode,
    shouldRunAgentForPrompt,
    agentSteps,
    streamingReply: agentStreamingReply,
    runNotebookAgent,
    cancelAgentRun
  } = useNotebookAgentStream({
    courseSlug,
    sessionId,
    onNotebookUpdate: (nextNb, nextMd) => {
      setNotebookJson(nextNb);
      if (typeof nextMd === 'string') setDraftMarkdown(nextMd);
      if (Array.isArray(preAgentCellsRef.current) && Array.isArray(nextNb?.cells)) {
        const computed = computeNotebookCellDiff(preAgentCellsRef.current, nextNb.cells);
        if (computed.summary.hasChanges) {
          setPendingDiffState((prev) => ({ ...computed, showDiffs: prev?.showDiffs ?? true }));
        }
      }
    }
  });

  const {
    liveSteps: notebookThinkingSteps,
    streamingReply: chatStreamingReply,
    streamTurn: streamNotebookChatTurn,
    cancelStream: cancelNotebookChatStream
  } = useCopilotChatStream();

  const {
    kernel: kernelStatus,
    resources: runtimeResources,
    loading: resourcesLoading,
    refresh: refreshKernelResources
  } = useKernelResources({
    courseSlug,
    sessionId,
    enabled: Boolean(sessionId && courseSlug)
  });

  const {
    enhancing: enhancingPrompt,
    canUndoEnhance,
    enhancePrompt,
    consumeUndo,
    clearUndo
  } = usePromptEnhancer({ courseSlug, sessionId, mode: 'notebook' });

  // Colab-style menu anchors
  const [fileMenuAnchor, setFileMenuAnchor] = useState(null);
  const [editMenuAnchor, setEditMenuAnchor] = useState(null);
  const [insertMenuAnchor, setInsertMenuAnchor] = useState(null);
  const [runtimeMenuAnchor, setRuntimeMenuAnchor] = useState(null);

  const palette = currentTheme?.palette || {
    primary: '#1a73e8',
    cardBg: '#ffffff',
    cardBorder: '#dadce0',
    textPrimary: '#202124',
    textSecondary: '#5f6368'
  };

  const initBlankNotebook = async (forceNew = false) => {
    const t0 = performance.now();
    const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/notebook/new`;
    console.info('[Notebook Load] POST notebook/new start', { courseSlug, forceNew, userEmail: userEmail || null });
    setLoading(true);
    setErrorMsg(null);
    const reqKey = `${courseSlug}:${Boolean(forceNew)}`;
    try {
      let pending = !forceNew ? inFlightBlankNotebookRequests.get(reqKey) : null;
      if (!pending) {
        pending = fetch(url, {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            title: 'Untitled_Notebook.ipynb',
            force_new: Boolean(forceNew)
          })
        })
          .then(async (res) => {
            const payload = await res.json().catch(() => ({}));
            return { ok: res.ok, status: res.status, data: payload };
          })
          .finally(() => {
            inFlightBlankNotebookRequests.delete(reqKey);
          });
        if (!forceNew) {
          inFlightBlankNotebookRequests.set(reqKey, pending);
        }
      }
      const { ok, status, data } = await pending;
      const tHeaders = Math.round(performance.now() - t0);
      console.info('[Notebook Load] POST notebook/new response', { status, elapsedMs: tHeaders });
      if (!ok) {
        if (status === 401) {
          throw new Error(
            data?.detail ||
              'Authentication required. Please sign in (or sign out and sign back in) to open LectureScribe Notebook.'
          );
        }
        throw new Error(`Could not initialize notebook (${status})`);
      }
      console.info('[Notebook Load] POST notebook/new ready', {
        sessionId: data.session_id,
        reused: Boolean(data.reused),
        cells: data.notebook_json?.cells?.length ?? 0,
        totalMs: Math.round(performance.now() - t0)
      });
      if (data.session_id) {
        bootstrappedKeyRef.current = `${courseSlug}:${data.session_id}:${authRefreshTick}`;
      }
      setSessionId(data.session_id);
      setTitle(data.title || 'Untitled_Notebook.ipynb');
      setDraftMarkdown(data.draft_markdown || '```python\n\n```');
      setNotebookJson(data.notebook_json || null);
      setAiMessages(Array.isArray(data.chat_history) ? data.chat_history : []);
      if (onSessionChange && data.session_id) onSessionChange(data.session_id);
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      console.error('[Notebook Load] POST notebook/new error', { elapsedMs: Math.round(performance.now() - t0), error: err });
      setErrorMsg(err.message || 'Failed to create a new notebook session.');
    } finally {
      setLoading(false);
    }
  };

  const bootstrappedKeyRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const handleAuthUpdated = () => {
      if (sessionIdRef.current) return;
      bootstrappedKeyRef.current = null;
      setAuthRefreshTick((n) => n + 1);
    };
    const handleStorage = (e) => {
      if (e.key === 'lecturescribe_session_token') {
        handleAuthUpdated();
      }
    };
    window.addEventListener('lecturescribe:auth-token-updated', handleAuthUpdated);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener('lecturescribe:auth-token-updated', handleAuthUpdated);
      window.removeEventListener('storage', handleStorage);
    };
  }, []);

  useEffect(() => {
    const key = `${courseSlug}:${initialSessionId || 'new'}:${authRefreshTick}`;
    if (bootstrappedKeyRef.current === key) {
      console.info('[Notebook Load] Skipping duplicate bootstrap for key', key);
      return undefined;
    }
    bootstrappedKeyRef.current = key;

    let cancelled = false;
    const bootstrap = async () => {
      if (initialSessionId && initialSessionId !== 'new') {
        const t0 = performance.now();
        const url = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(initialSessionId)}`;
        console.info('[Notebook Load] GET studio session start', { courseSlug, sessionId: initialSessionId });
        setLoading(true);
        try {
          const res = await fetch(url, { headers: getAuthHeaders() });
          const tHeaders = Math.round(performance.now() - t0);
          console.info('[Notebook Load] GET studio session response', {
            sessionId: initialSessionId,
            status: res.status,
            elapsedMs: tHeaders
          });
          if (!res.ok) {
            if (res.status === 401) {
              const errBody = await res.json().catch(() => ({}));
              throw new Error(
                errBody?.detail ||
                  'Authentication required. Please sign in (or sign out and sign back in) to load this notebook.'
              );
            }
            throw new Error(`Could not load notebook (${res.status})`);
          }
          const data = await res.json();
          console.info('[Notebook Load] GET studio session parsed', {
            sessionId: data.session_id,
            cells: data.notebook_json?.cells?.length ?? 0,
            hasNotebookJson: Boolean(data.notebook_json),
            hasNotebookBlob: Boolean(data.notebook_blob_name),
            chatMessages: Array.isArray(data.chat_history) ? data.chat_history.length : 0,
            totalMs: Math.round(performance.now() - t0)
          });
          if (!cancelled) {
            setSessionId(data.session_id);
            setTitle(data.title || 'Untitled_Notebook.ipynb');
            setDraftMarkdown(data.draft_markdown || '```python\n\n```');
            setNotebookJson(data.notebook_json || null);
            setAiMessages(Array.isArray(data.chat_history) ? data.chat_history : []);
            if (data.report_markdown) {
              const figs = {};
              let execCount = 0;
              for (const c of data.notebook_json?.cells || []) {
                if (c?.cell_type !== 'code') continue;
                const outs = Array.isArray(c.outputs) ? c.outputs : [];
                if (c.execution_count != null || outs.length > 0) execCount += 1;
                for (const o of outs) {
                  const png = o?.data?.['image/png'];
                  if (typeof png === 'string' && png.trim() && Object.keys(figs).length < 8) {
                    figs[`fig_${Object.keys(figs).length + 1}`] = png.trim();
                  }
                }
              }
              setReportData({
                title: (data.title || 'Assignment_Report').replace(/\.ipynb$/i, ''),
                report_markdown: data.report_markdown,
                figures: figs,
                figures_embedded: Object.keys(figs).length,
                executed_cells_count: execCount,
                has_execution_outputs: execCount > 0,
                pdf_base64: null,
                pdf_filename: `${(data.title || 'Assignment_Report').replace(/\.ipynb$/i, '')}_Report.pdf`,
              });
            }
            if (data.selected_model) setSelectedModel(data.selected_model);
            if (onSessionChange && data.session_id) onSessionChange(data.session_id);
            setLoading(false);
          }
          return;
        } catch (err) {
          console.error('[Notebook Load] GET studio session error', {
            sessionId: initialSessionId,
            elapsedMs: Math.round(performance.now() - t0),
            error: err
          });
          if (!cancelled) {
            setErrorMsg(err.message || 'Failed to load notebook.');
            setLoading(false);
          }
          return;
        }
      }
      if (!cancelled) {
        await initBlankNotebook(false);
      }
    };
    bootstrap();
    return () => {
      cancelled = true;
      if (bootstrappedKeyRef.current === key) {
        bootstrappedKeyRef.current = null;
      }
    };
  }, [courseSlug, initialSessionId, userEmail, authRefreshTick]);

  // Extract Markdown headings for the Colab-style Table of Contents sidebar
  const tocHeadings = useMemo(() => {
    const cells = notebookJson?.cells || [];
    const headings = [];
    cells.forEach((cell, idx) => {
      if (cell.cell_type !== 'markdown') return;
      const text = Array.isArray(cell.source) ? cell.source.join('') : String(cell.source || '');
      text.split('\n').forEach((line) => {
        const m = line.match(/^(#{1,3})\s+(.+)/);
        if (m) {
          headings.push({ level: m[1].length, text: m[2].trim(), cellIdx: idx });
        }
      });
    });
    return headings;
  }, [notebookJson, draftMarkdown]);

  const persistNotebookState = async (overrides = {}) => {
    const targetSessionId = overrides.sessionId || sessionId;
    if (!targetSessionId) return;
    const nbObj =
      overrides.notebook_json !== undefined
        ? overrides.notebook_json
        : (editorRef.current?.getNotebookJson() || notebookJson || { cells: [], nbformat: 4, nbformat_minor: 5 });
    const md =
      overrides.draft_markdown !== undefined
        ? overrides.draft_markdown
        : (editorRef.current?.getMarkdown() || draftMarkdown);
    const body = {
      notebook_json: nbObj,
      draft_markdown: md
    };
    if (overrides.title !== undefined) body.title = overrides.title;
    if (overrides.chat_history !== undefined) body.chat_history = overrides.chat_history;

    try {
      await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(targetSessionId)}/notebook/state`,
        {
          method: 'PUT',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify(body)
        }
      );
    } catch {
      // Non-fatal
    }
  };

  const handleTitleBlur = async () => {
    const cleanTitle = title.trim() || 'Untitled_Notebook.ipynb';
    setTitle(cleanTitle);
    if (!sessionId) return;
    setSavingTitle(true);
    try {
      await persistNotebookState({ title: cleanTitle });
      if (onAssignmentUpdated) onAssignmentUpdated();
    } finally {
      setSavingTitle(false);
    }
  };

  const handleDownloadIpynb = async () => {
    const t0 = performance.now();
    setFileMenuAnchor(null);
    const currentMd = editorRef.current?.getMarkdown() || draftMarkdown;
    const currentNb = editorRef.current?.getNotebookJson() || notebookJson;
    const cleanTitle = title.trim() || 'Untitled_Notebook.ipynb';
    const hasStructuredCells = Array.isArray(currentNb?.cells) && currentNb.cells.length > 0;
    console.info('[Notebook Download] Click triggered', {
      sessionId: sessionId || null,
      courseSlug,
      title: cleanTitle,
      mdChars: currentMd.length,
      inMemoryCells: currentNb?.cells?.length ?? 0
    });

    setDownloadingIpynb(true);
    setErrorMsg(null);
    try {
      // Export the exact in-memory nbformat v4 cells + executed outputs directly
      // (avoids re-parsing markdown or re-running code cells in a separate subprocess).
      if (hasStructuredCells) {
        console.info('[Notebook Download] Step 1/2 Exporting current notebook_json directly (preserving cells & outputs)', {
          filename: cleanTitle,
          cells: currentNb.cells.length
        });
        downloadIpynbObject(currentNb, cleanTitle);
      } else {
        console.info('[Notebook Download] Step 1/2 No structured cells in memory — exporting markdown draft as .ipynb');
        downloadDraftAsIpynb(currentMd, cleanTitle);
      }

      if (sessionId) {
        console.info('[Notebook Download] Step 2/2 Syncing exact notebook_json to PUT /notebook/state');
        await persistNotebookState({
          notebook_json: hasStructuredCells ? currentNb : undefined,
          draft_markdown: currentMd,
          title: cleanTitle
        });
      }
      setStatusNotice(`Downloaded ${cleanTitle}`);
      console.info('[Notebook Download] Complete', { totalMs: Math.round(performance.now() - t0) });
    } catch (err) {
      console.warn('[Notebook Download] Sync warning after download', {
        error: err?.message || String(err),
        elapsedMs: Math.round(performance.now() - t0)
      });
    } finally {
      setDownloadingIpynb(false);
    }
  };

  const handleImportIpynb = async (e) => {
    const file = e.target.files?.[0];
    setFileMenuAnchor(null);
    if (!file || !sessionId) return;
    setImportingIpynb(true);
    setErrorMsg(null);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/import-ipynb`,
        { method: 'POST', headers: getAuthHeaders(), body: formData }
      );
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Import failed (${res.status})`);
      }
      const data = await res.json();
      if (data.title) setTitle(data.title);
      if (data.notebook_json) setNotebookJson(data.notebook_json);
      if (data.draft_markdown !== undefined) setDraftMarkdown(data.draft_markdown);
      setStatusNotice(`Imported ${data.title || file.name}`);
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      setErrorMsg(err.message || 'Failed to import .ipynb file.');
    } finally {
      setImportingIpynb(false);
      if (ipynbUploadRef.current) ipynbUploadRef.current.value = '';
    }
  };

  const handleExportPdf = async () => {
    setFileMenuAnchor(null);
    if (!sessionId) return;
    setExportingPdf(true);
    setErrorMsg(null);
    try {
      const currentMd = editorRef.current?.getMarkdown() || draftMarkdown;
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/compile-pdf`,
        {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            title: title.trim() || 'Untitled_Notebook',
            author: userName || userEmail || undefined,
            draft_markdown: currentMd
          })
        }
      );
      if (!res.ok) throw new Error(`PDF export failed (${res.status})`);
      const pdfUrl = `${API_BASE}/api/course/assignment/${encodeURIComponent(sessionId)}/download/pdf`;
      const pdfName = `${(title || 'Untitled_Notebook').replace(/\.ipynb$/i, '')}.pdf`;
      await downloadAuthenticatedUrl(pdfUrl, pdfName);
      setStatusNotice('Downloaded notebook PDF.');
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      setErrorMsg(err.message || 'PDF export failed.');
    } finally {
      setExportingPdf(false);
    }
  };

  const handleGenerateReport = async (forceRegenerate = false) => {
    setFileMenuAnchor(null);
    if (!sessionId) return;
    setReportModalOpen(true);
    if (!forceRegenerate && reportData?.report_markdown) {
      setReportError(null);
      return;
    }
    setGeneratingReport(true);
    setReportError(null);
    try {
      const nbObj = editorRef.current?.getNotebookJson?.() || notebookJson;
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/generate-report`,
        {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            title: title.trim() || 'Assignment_Report',
            author: userName || userEmail || undefined,
            target_pages: '3-4',
            include_appendix_a: true,
            notebook_json: nbObj || undefined,
          }),
        }
      );
      if (!res.ok) {
        const errPayload = await res.json().catch(() => ({}));
        throw new Error(errPayload.detail || `Report generation failed (${res.status})`);
      }
      const data = await res.json();
      setReportData(data);
      setStatusNotice('Academic report generated and ready to download.');
    } catch (err) {
      setReportError(err.message || 'Report generation failed.');
    } finally {
      setGeneratingReport(false);
    }
  };

  const handleSaveReport = async (editedMarkdown) => {
    if (!sessionId) throw new Error('No active notebook session.');
    const res = await fetch(
      `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/report`,
      {
        method: 'PUT',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ report_markdown: editedMarkdown }),
      }
    );
    if (!res.ok) {
      const errPayload = await res.json().catch(() => ({}));
      throw new Error(errPayload.detail || `Failed to save report (${res.status})`);
    }
    setReportData((prev) => (prev ? { ...prev, report_markdown: editedMarkdown, pdf_base64: null } : prev));
    setStatusNotice('Saved report changes to database.');
  };

  const handleCompileEditedReportPdf = async (editedMarkdown, figuresMap) => {
    if (!sessionId) throw new Error('No active notebook session.');
    const res = await fetch(
      `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/compile-report-pdf`,
      {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          title: title.trim() || 'Assignment_Report',
          author: userName || userEmail || undefined,
          report_markdown: editedMarkdown,
          figures: figuresMap || undefined,
        }),
      }
    );
    if (!res.ok) {
      const errPayload = await res.json().catch(() => ({}));
      throw new Error(errPayload.detail || `PDF compilation failed (${res.status})`);
    }
    const data = await res.json();
    setReportData((prev) => (prev ? { ...prev, report_markdown: editedMarkdown, pdf_base64: data.pdf_base64, pdf_filename: data.pdf_filename } : prev));
    return data;
  };

  const extractPythonBlocks = (text = '') => {
    const blocks = [];
    const regex = /```(?:python|py)\s*\n([\s\S]*?)```/gi;
    let m;
    while ((m = regex.exec(String(text || ''))) !== null) {
      const code = (m[1] || '').trim();
      if (code) blocks.push(code);
    }
    return blocks;
  };

  const handleCopyChatText = async (text, copyKey) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(String(text));
      setCopiedChatKey(copyKey);
      setTimeout(() => setCopiedChatKey((prev) => (prev === copyKey ? null : prev)), 1600);
    } catch {}
  };

  const makeLocalMessageId = () => `msg_${Math.random().toString(16).slice(2, 10)}`;

  const handleSendAiPrompt = async (overridePrompt = null, options = {}) => {
    const promptText = (overridePrompt !== null ? overridePrompt : aiInput).trim();
    if (!promptText || !sessionId || aiSending) return;

    const priorHistory = Array.isArray(options.baseHistory) ? options.baseHistory : aiMessagesRef.current;
    const replaceHistory = Boolean(options.replaceHistory);
    if (overridePrompt === null) {
      setAiInput('');
      clearUndo();
    }
    setAiSending(true);
    setErrorMsg(null);
    const localUserMsgId = makeLocalMessageId();
    const userMsgEntry = { message_id: localUserMsgId, role: 'user', content: promptText };
    const nextWithUser = [...priorHistory, userMsgEntry];
    aiMessagesRef.current = nextWithUser;
    setAiMessages(nextWithUser);

    const t0 = performance.now();
    const wsFiles = editorRef.current?.getWorkspaceFiles?.() || [];
    const useAgentNow = shouldRunAgentForPrompt(promptText, wsFiles);
    setIsAgentStreaming(useAgentNow);
    try {
      const allCells = editorRef.current?.getCells() || [];
      if (useAgentNow) {
        preAgentCellsRef.current = allCells.map((c) => ({ ...c }));
        const { donePayload, steps } = await runNotebookAgent({
          message: promptText,
          chatHistory: priorHistory,
          cells: allCells,
          modelName: selectedModel || undefined,
          replaceHistory
        });
        const data = donePayload || {};
        if (data.notebook_json?.cells) {
          const computed = computeNotebookCellDiff(preAgentCellsRef.current, data.notebook_json.cells);
          setPendingDiffState(computed.summary.hasChanges ? { ...computed, showDiffs: true } : null);
        }
        const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
        if (data.pinned_model || data.model_used) {
          setSelectedModel((prev) => prev || data.pinned_model || data.model_used);
        }
        const resolvedUserEntry = data.user_message_id
          ? { ...userMsgEntry, message_id: data.user_message_id }
          : userMsgEntry;
        const assistantMsg = {
          message_id: data.assistant_message_id || makeLocalMessageId(),
          role: 'assistant',
          content: data.reply || 'Executed and verified notebook steps in live kernel.',
          response_time_ms: elapsedMs,
          ...(steps.length > 0 ? { agent_steps: steps } : {}),
          ...(typeof data.has_actionable_changes === 'boolean' ? { has_actionable_changes: data.has_actionable_changes } : {}),
          ...(data.action_label ? { action_label: data.action_label } : {}),
          ...(data.request_id ? { request_id: data.request_id } : {}),
          ...(data.model_used ? { model_used: data.model_used } : {})
        };
        const nextWithReply = [...priorHistory, resolvedUserEntry, assistantMsg];
        aiMessagesRef.current = nextWithReply;
        setAiMessages(nextWithReply);
        // Backend _build_done_event already persisted notebook_json & draft_markdown; sync chat_history steps in background
        // so the Thinking/Working spinner clears immediately when Answer ready arrives.
        void persistNotebookState({ chat_history: nextWithReply });
        return;
      }

      const baseNotebookChatUrl = `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/notebook/chat`;
      const { data: streamData, steps: completedSteps } = await streamNotebookChatTurn({
        streamUrl: `${baseNotebookChatUrl}/stream`,
        fallbackUrl: baseNotebookChatUrl,
        body: {
          message: promptText,
          chat_history: priorHistory.slice(-12),
          cells: allCells,
          model_name: selectedModel || undefined,
          active_cell_index: editorRef.current?.getActiveCellIndex?.() ?? null,
          replace_history: replaceHistory
        },
        initialStep: {
          id: 'init',
          label: 'Inspecting notebook & workspace context…',
          status: 'running',
          detail: 'Connecting to Notebook Co-Pilot'
        },
        errorPrefix: 'AI Assistant request failed'
      });

      const data = streamData || {};
      const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
      if (data.pinned_model || data.model_used) {
        setSelectedModel((prev) => prev || data.pinned_model || data.model_used);
      }
      setLastFallbackUsed(Boolean(data.fallback_used));
      const replyText = data.reply || data.explanation || 'Here are my suggestions for your notebook:';
      const actions = Array.isArray(data.actions) ? data.actions : [];
      const thinkingSteps = Array.isArray(data.thinking_steps) && data.thinking_steps.length > 0
        ? data.thinking_steps
        : completedSteps;
      const resolvedUserEntry = data.user_message_id
        ? { ...userMsgEntry, message_id: data.user_message_id }
        : userMsgEntry;
      const assistantMsg = {
        message_id: data.assistant_message_id || makeLocalMessageId(),
        role: 'assistant',
        content: replyText,
        response_time_ms: elapsedMs,
        ...(thinkingSteps.length > 0 ? { thinking_steps: thinkingSteps } : {}),
        ...(data.request_id ? { request_id: data.request_id } : {}),
        ...(data.model_used ? { model_used: data.model_used } : {}),
        ...(actions.length > 0 ? { actions } : {})
      };
      const nextWithReply = [...priorHistory, resolvedUserEntry, assistantMsg];
      aiMessagesRef.current = nextWithReply;
      setAiMessages(nextWithReply);
      await persistNotebookState({ chat_history: nextWithReply });
    } catch (err) {
      if (err?.name === 'AbortError') {
        aiMessagesRef.current = priorHistory;
        setAiMessages(priorHistory);
        if (overridePrompt === null) setAiInput(promptText);
        return;
      }
      const errMsg = {
        message_id: makeLocalMessageId(),
        role: 'assistant',
        content: `Could not reach AI Assistant (${err.message || 'error'}). Please try again.`
      };
      const nextWithErr = [...nextWithUser, errMsg];
      aiMessagesRef.current = nextWithErr;
      setAiMessages(nextWithErr);
      await persistNotebookState({ chat_history: nextWithErr });
    } finally {
      setAiSending(false);
      setIsAgentStreaming(false);
    }
  };

  const handleRetryAiMessage = (msgIdx) => {
    if (aiSending) return;
    const list = aiMessagesRef.current || [];
    let userIdx = msgIdx;
    while (userIdx >= 0 && list[userIdx]?.role !== 'user') {
      userIdx -= 1;
    }
    if (userIdx < 0) return;
    const targetPrompt = String(list[userIdx]?.content || '').trim();
    if (!targetPrompt) return;
    handleSendAiPrompt(targetPrompt, { baseHistory: list.slice(0, userIdx), replaceHistory: true });
  };

  const handleApplyDiscussionFixes = (msg) => {
    if (aiSending) return;
    const content = String(msg?.content || '').trim();
    if (!content) return;
    const excerpt = content.length > 3500 ? `${content.slice(0, 3500)}…` : content;
    const fixPrompt =
      'Apply all fixes, corrections, and recommendations from your audit/discussion directly to the notebook now. ' +
      'Keep all existing working cells intact (do not clear existing cells) and run the updated/new code cells to verify every output and plot.\n\n' +
      `Reference audit/discussion:\n${excerpt}`;
    handleSendAiPrompt(fixPrompt);
  };

  const markChatActionsApplied = (msgIdx, indicesList) => {
    const nextList = (aiMessagesRef.current || []).map((m, i) => {
      if (i !== msgIdx) return m;
      const existing = Array.isArray(m.applied_action_indices) ? m.applied_action_indices : [];
      const merged = Array.from(new Set([...existing, ...indicesList]));
      return { ...m, applied_action_indices: merged };
    });
    aiMessagesRef.current = nextList;
    setAiMessages(nextList);
    persistNotebookState({ chat_history: nextList });
  };

  const handleApplyChatAction = (action, actionKey, runAfter = false) => {
    if (!action || !editorRef.current) return;
    if (action.type === 'replace_cell' && typeof action.cell_index === 'number') {
      if (runAfter && typeof editorRef.current.replaceAndRunCell === 'function') {
        editorRef.current.replaceAndRunCell(action.cell_index, action.content);
      } else if (typeof editorRef.current.replaceCell === 'function') {
        editorRef.current.replaceCell(action.cell_index, action.content);
      } else {
        editorRef.current.addCell('code', action.content);
      }
    } else if (action.type === 'insert_markdown') {
      editorRef.current.addCell('markdown', action.content, action.insert_after);
    } else {
      if (runAfter && typeof editorRef.current.addAndRunCell === 'function') {
        editorRef.current.addAndRunCell('code', action.content, action.insert_after);
      } else {
        editorRef.current.addCell('code', action.content, action.insert_after);
      }
    }
    setAppliedActions((prev) => ({ ...prev, [actionKey]: true }));
    const [mStr, aStr] = String(actionKey).split('-');
    const mIdx = Number(mStr);
    const aIdx = Number(aStr);
    if (Number.isInteger(mIdx) && Number.isInteger(aIdx)) {
      markChatActionsApplied(mIdx, [aIdx]);
    }
  };

  const handleApplyAllChatActions = async (actionsList, msgIdx, runAfter = false) => {
    if (!Array.isArray(actionsList) || actionsList.length === 0 || !editorRef.current) return;
    if (typeof editorRef.current.applyActionsBatch === 'function') {
      await editorRef.current.applyActionsBatch(actionsList, runAfter);
    } else {
      actionsList.forEach((act, aIdx) => handleApplyChatAction(act, `${msgIdx}-${aIdx}`, false));
    }
    setAppliedActions((prev) => {
      const updated = { ...prev, [`${msgIdx}-all`]: true };
      actionsList.forEach((_, aIdx) => {
        updated[`${msgIdx}-${aIdx}`] = true;
      });
      return updated;
    });
    markChatActionsApplied(msgIdx, actionsList.map((_, aIdx) => aIdx));
  };

  const handleStartResizeAiPanel = (e) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = aiPanelWidth;
    const onMove = (moveEvt) => {
      const delta = startX - moveEvt.clientX;
      const clamped = Math.max(400, Math.min(920, startW + delta));
      setAiPanelWidth(clamped);
    };
    const onUp = (upEvt) => {
      const delta = startX - upEvt.clientX;
      const clamped = Math.max(400, Math.min(920, startW + delta));
      try {
        localStorage.setItem('lecturescribe_nb_ai_width', String(Math.round(clamped)));
      } catch {}
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const handleClearAiChat = async () => {
    aiMessagesRef.current = [];
    setAiMessages([]);
    setAppliedActions({});
    await persistNotebookState({ chat_history: [] });
  };

  // Start in calm full-screen headerless notebook mode (outer + notebook headers collapsed)
  // via shared Zustand store (no event-order races on mount/refresh) and restore on unmount.
  useEffect(() => {
    enterNotebookMode();
    return () => {
      exitNotebookMode();
    };
  }, [enterNotebookMode, exitNotebookMode]);

  // Re-measure available height when outer chrome is toggled open or viewport resizes.
  useEffect(() => {
    const measureExpandedHeight = () => {
      if (!workspaceRef.current || typeof window === 'undefined') return;
      const top = workspaceRef.current.getBoundingClientRect().top;
      if (Number.isFinite(top) && top >= 0 && window.innerHeight > 0) {
        const available = Math.max(460, Math.floor(window.innerHeight - top));
        setExpandedHeight(`${available}px`);
      }
    };
    let settleTimer = null;
    if (!isChromeCollapsed) {
      settleTimer = setTimeout(measureExpandedHeight, 260);
    }
    window.addEventListener('resize', measureExpandedHeight);
    return () => {
      if (settleTimer) clearTimeout(settleTimer);
      window.removeEventListener('resize', measureExpandedHeight);
    };
  }, [isChromeCollapsed]);

  const firstName = (userName || userEmail?.split('@')[0] || 'there').split(/\s+/)[0];

  // Auto-scroll Notebook Co-Pilot chat to the newest message (same pattern as AITutor / AssignmentStudio)
  useEffect(() => {
    if (!aiOpen) return;
    const rafId = requestAnimationFrame(() => {
      const listEl = aiChatListRef.current;
      if (listEl) {
        if (typeof listEl.scrollTo === 'function') {
          listEl.scrollTo({ top: listEl.scrollHeight, behavior: 'smooth' });
        } else {
          listEl.scrollTop = listEl.scrollHeight;
        }
      }
      if (typeof aiChatBottomRef.current?.scrollIntoView === 'function') {
        try {
          aiChatBottomRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
        } catch {
          aiChatBottomRef.current.scrollIntoView();
        }
      }
    });
    return () => cancelAnimationFrame(rafId);
  }, [aiMessages, aiSending, aiOpen]);

  return (
    <ThemeProvider theme={notebookDarkTheme}>
    <Box
      ref={workspaceRef}
      data-testid="lecturescribe-notebook-workspace"
      sx={{
        width: '100%',
        height: isChromeCollapsed ? '100vh' : expandedHeight,
        minHeight: 460,
        display: 'flex',
        flexDirection: 'column',
        bgcolor: '#131314',
        color: '#e8eaed',
        borderTop: isChromeCollapsed ? 'none' : '1px solid #3c4043',
        borderRadius: 0,
        overflow: 'hidden',
        transition: 'height 0.22s ease'
      }}
    >
      {/* COLLAPSIBLE NOTEBOOK HEADERS (ROW 1 + ROW 2) */}
      <Box
        data-testid="notebook-header-collapse"
        sx={{
          maxHeight: isNotebookHeaderCollapsed ? 0 : 180,
          opacity: isNotebookHeaderCollapsed ? 0 : 1,
          overflow: 'hidden',
          pointerEvents: isNotebookHeaderCollapsed ? 'none' : 'auto',
          flexShrink: 0,
          transition: 'max-height 0.22s ease, opacity 0.18s ease'
        }}
      >
      {/* GOOGLE COLAB DARK TOP BAR (ROW 1: Logo + Filename + Menu Bar + Downloads) */}
      <Box
        sx={{
          bgcolor: '#181a1b',
          borderBottom: '1px solid #2d2f31',
          px: 2,
          py: 0.85,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 1.25
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25 }}>
          <Tooltip title="Back to Assignments">
            <IconButton
              size="small"
              onClick={() => {
                editorRef.current?.flushSave?.();
                if (onClose) onClose();
              }}
              aria-label="Back to Assignments"
              sx={{ color: '#9aa0a6', '&:hover': { color: '#e8eaed' } }}
            >
              <ArrowLeft size={17} />
            </IconButton>
          </Tooltip>

          {/* LectureScribe Notebook Brand Badge */}
          <Box
            sx={{
              width: 34,
              height: 34,
              borderRadius: '9px',
              background: `linear-gradient(135deg, ${palette.primary || '#3b82f6'} 0%, #6366f1 100%)`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#ffffff',
              flexShrink: 0,
              mr: 0.5,
              boxShadow: '0 2px 8px rgba(59, 130, 246, 0.35)'
            }}
          >
            <Code2 size={18} />
          </Box>

          <Box>
            {/* Inline Editable Notebook Filename */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <input
                aria-label="Notebook filename"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                onBlur={handleTitleBlur}
                style={{
                  border: '1px solid transparent',
                  borderRadius: 4,
                  padding: '1px 6px',
                  fontSize: '0.95rem',
                  fontWeight: 600,
                  color: '#e8eaed',
                  background: 'transparent',
                  minWidth: 210,
                  outline: 'none'
                }}
              />
              {savingTitle && <Typography variant="caption" sx={{ color: '#9aa0a6' }}>Saving…</Typography>}
            </Box>

            {/* Classic Colab Menu Bar: File | Edit | Insert | Runtime */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25, mt: 0.1 }}>
              <Button size="small" onClick={(e) => setFileMenuAnchor(e.currentTarget)} sx={{ minWidth: 0, px: 0.9, py: 0.1, textTransform: 'none', fontSize: '0.76rem', color: '#e8eaed', '&:hover': { bgcolor: '#2d2f31' } }}>
                File
              </Button>
              <Menu anchorEl={fileMenuAnchor} open={Boolean(fileMenuAnchor)} onClose={() => setFileMenuAnchor(null)}>
                <MenuItem onClick={() => { setFileMenuAnchor(null); initBlankNotebook(true); }}>
                  <FilePlus2 size={14} style={{ marginRight: 8 }} /> New notebook
                </MenuItem>
                <MenuItem onClick={() => ipynbUploadRef.current?.click()} disabled={importingIpynb || !sessionId}>
                  <Upload size={14} style={{ marginRight: 8 }} /> {importingIpynb ? 'Uploading…' : 'Upload notebook (.ipynb)'}
                </MenuItem>
                <MenuItem onClick={handleDownloadIpynb}>
                  <Download size={14} style={{ marginRight: 8 }} /> Download .ipynb
                </MenuItem>
                <MenuItem onClick={handleExportPdf} disabled={exportingPdf}>
                  <FileText size={14} style={{ marginRight: 8 }} /> Export PDF
                </MenuItem>
                <MenuItem onClick={() => handleGenerateReport(false)} disabled={generatingReport || !sessionId}>
                  <Sparkles size={14} style={{ marginRight: 8, color: '#8ab4f8' }} /> Generate Report (PDF)
                </MenuItem>
              </Menu>
              <input
                ref={ipynbUploadRef}
                type="file"
                accept=".ipynb,application/x-ipynb+json,application/json"
                aria-label="Upload .ipynb file"
                style={{ display: 'none' }}
                onChange={handleImportIpynb}
              />

              <Button size="small" onClick={(e) => setEditMenuAnchor(e.currentTarget)} sx={{ minWidth: 0, px: 0.9, py: 0.1, textTransform: 'none', fontSize: '0.76rem', color: '#e8eaed', '&:hover': { bgcolor: '#2d2f31' } }}>
                Edit
              </Button>
              <Menu anchorEl={editMenuAnchor} open={Boolean(editMenuAnchor)} onClose={() => setEditMenuAnchor(null)}>
                <MenuItem onClick={() => { setEditMenuAnchor(null); editorRef.current?.clearOutputs(); }}>
                  <Eraser size={14} style={{ marginRight: 8 }} /> Clear all outputs
                </MenuItem>
                <MenuItem
                  onClick={() => { setEditMenuAnchor(null); editorRef.current?.clearAllCells(); }}
                  sx={{ color: '#ef4444' }}
                >
                  <Trash2 size={14} style={{ marginRight: 8 }} /> Clear all cells
                </MenuItem>
              </Menu>

              <Button size="small" onClick={(e) => setInsertMenuAnchor(e.currentTarget)} sx={{ minWidth: 0, px: 0.9, py: 0.1, textTransform: 'none', fontSize: '0.76rem', color: '#e8eaed', '&:hover': { bgcolor: '#2d2f31' } }}>
                Insert
              </Button>
              <Menu anchorEl={insertMenuAnchor} open={Boolean(insertMenuAnchor)} onClose={() => setInsertMenuAnchor(null)}>
                <MenuItem onClick={() => { setInsertMenuAnchor(null); editorRef.current?.addCell('code'); }}>
                  <Code2 size={14} style={{ marginRight: 8 }} /> Code cell
                </MenuItem>
                <MenuItem onClick={() => { setInsertMenuAnchor(null); editorRef.current?.addCell('markdown'); }}>
                  <Plus size={14} style={{ marginRight: 8 }} /> Text cell (Markdown)
                </MenuItem>
              </Menu>

              <Button size="small" onClick={(e) => setRuntimeMenuAnchor(e.currentTarget)} sx={{ minWidth: 0, px: 0.9, py: 0.1, textTransform: 'none', fontSize: '0.76rem', color: '#e8eaed', '&:hover': { bgcolor: '#2d2f31' } }}>
                Runtime
              </Button>
              <Menu anchorEl={runtimeMenuAnchor} open={Boolean(runtimeMenuAnchor)} onClose={() => setRuntimeMenuAnchor(null)}>
                <MenuItem onClick={() => { setRuntimeMenuAnchor(null); editorRef.current?.runAll(); }}>
                  <Play size={14} style={{ marginRight: 8 }} /> Run all
                </MenuItem>
                <MenuItem onClick={() => { setRuntimeMenuAnchor(null); editorRef.current?.interruptKernel(); }}>
                  <Square size={14} style={{ marginRight: 8 }} /> Interrupt execution
                </MenuItem>
                <Divider />
                <MenuItem onClick={() => { setRuntimeMenuAnchor(null); editorRef.current?.restartKernel(); }}>
                  <RotateCcw size={14} style={{ marginRight: 8 }} /> Restart runtime
                </MenuItem>
              </Menu>
            </Box>
          </Box>
        </Box>

        {/* Right Header Controls: History + Second Opinion + Download PDF + Download .ipynb + AI Toggle */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            size="small"
            disabled={loading || !sessionId}
            onClick={handleOpenRevisions}
            startIcon={<History size={14} />}
            aria-label="Revision History"
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.75rem',
              color: '#e8eaed',
              borderColor: '#5f6368',
              borderRadius: '18px',
              px: 1.4,
              '&:hover': { bgcolor: '#2d2f31', borderColor: '#9aa0a6' }
            }}
          >
            History
          </Button>
          <Button
            variant="outlined"
            size="small"
            disabled={loading || !sessionId}
            onClick={handleOpenSecondOpinion}
            startIcon={<Scale size={14} />}
            aria-label="Second Opinion"
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.75rem',
              color: '#8ab4f8',
              borderColor: '#5f6368',
              borderRadius: '18px',
              px: 1.5,
              '&:hover': { bgcolor: '#2d2f31', borderColor: '#8ab4f8' }
            }}
          >
            Second Opinion
          </Button>
          <Button
            variant="outlined"
            size="small"
            disabled={exportingPdf || loading || !sessionId}
            onClick={handleExportPdf}
            startIcon={exportingPdf ? <CircularProgress size={13} color="inherit" /> : <FileText size={14} />}
            aria-label="Download PDF"
            sx={{
              textTransform: 'none',
              fontWeight: 600,
              fontSize: '0.75rem',
              color: '#e8eaed',
              borderColor: '#5f6368',
              borderRadius: '18px',
              px: 1.6,
              '&:hover': { bgcolor: '#2d2f31', borderColor: '#9aa0a6' },
              '&.Mui-disabled': {
                color: '#bdc1c6',
                borderColor: '#5f6368',
                bgcolor: '#2d2f31',
                opacity: 0.78
              }
            }}
          >
            {exportingPdf ? 'Building PDF…' : 'Download PDF'}
          </Button>
          <Button
            variant="contained"
            size="small"
            disabled={downloadingIpynb || loading}
            onClick={handleDownloadIpynb}
            startIcon={downloadingIpynb ? <CircularProgress size={13} color="inherit" /> : <Download size={14} />}
            aria-label="Download .ipynb"
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              fontSize: '0.75rem',
              color: '#ffffff',
              bgcolor: '#1a73e8',
              '&:hover': { bgcolor: '#1b66c9' },
              '&.Mui-disabled': {
                bgcolor: '#1a73e8',
                color: '#ffffff',
                opacity: 0.75
              },
              borderRadius: '18px',
              px: 1.8
            }}
          >
            {downloadingIpynb ? 'Building .ipynb…' : 'Download .ipynb'}
          </Button>
          <Button
            variant={aiOpen ? 'contained' : 'outlined'}
            size="small"
            onClick={() => setAiOpen((v) => !v)}
            startIcon={<Sparkles size={14} />}
            aria-label="Toggle AI Assistant"
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              fontSize: '0.75rem',
              borderRadius: '18px',
              px: 1.5,
              ...(aiOpen
                ? { bgcolor: 'rgba(138, 180, 248, 0.22)', color: '#d2e3fc', border: '1px solid #8ab4f8', '&:hover': { bgcolor: 'rgba(138, 180, 248, 0.32)' } }
                : { color: '#8ab4f8', borderColor: '#5f6368', '&:hover': { bgcolor: '#2d2f31', borderColor: '#8ab4f8' } })
            }}
          >
            AI Assistant
          </Button>
          <Tooltip title={isChromeCollapsed ? 'Show navigation header' : 'Hide navigation header'}>
            <IconButton
              size="small"
              onClick={toggleOuterHeader}
              aria-label={isChromeCollapsed ? 'Show navigation header' : 'Hide navigation header'}
              sx={{
                color: '#9aa0a6',
                border: '1px solid #3c4043',
                borderRadius: '8px',
                p: 0.55,
                '&:hover': { color: '#e8eaed', bgcolor: '#2d2f31', borderColor: '#5f6368' }
              }}
            >
              {isChromeCollapsed ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
            </IconButton>
          </Tooltip>
        </Box>
      </Box>

      {/* GOOGLE COLAB SUB-TOOLBAR (ROW 2: + Code | + Text | Run all ... Python 3 Connected) */}
      <Box
        sx={{
          bgcolor: '#181a1b',
          px: 2,
          py: 0.6,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 1
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Button
            size="small"
            startIcon={<Plus size={14} />}
            onClick={() => editorRef.current?.addCell('code')}
            sx={{ textTransform: 'none', fontSize: '0.78rem', fontWeight: 600, color: '#e8eaed', px: 1.2, '&:hover': { bgcolor: '#2d2f31' } }}
          >
            Code
          </Button>
          <Button
            size="small"
            startIcon={<Plus size={14} />}
            onClick={() => editorRef.current?.addCell('markdown')}
            sx={{ textTransform: 'none', fontSize: '0.78rem', fontWeight: 600, color: '#e8eaed', px: 1.2, '&:hover': { bgcolor: '#2d2f31' } }}
          >
            Text
          </Button>
          <Divider orientation="vertical" flexItem sx={{ borderColor: '#3c4043', height: 18, my: 'auto', mx: 0.5 }} />
          <Button
            size="small"
            disabled={runAllState.active}
            startIcon={runAllState.active ? <CircularProgress size={13} sx={{ color: '#8ab4f8' }} /> : <Play size={13} />}
            onClick={() => editorRef.current?.runAll()}
            sx={{
              textTransform: 'none',
              fontSize: '0.78rem',
              fontWeight: 600,
              color: runAllState.active ? '#8ab4f8' : '#e8eaed',
              px: 1.2,
              '&:hover': { bgcolor: '#2d2f31' },
              '&.Mui-disabled': { color: '#8ab4f8', bgcolor: 'rgba(138, 180, 248, 0.14)' }
            }}
          >
            {runAllState.active ? `Running ${runAllState.currentStep}/${runAllState.totalSteps}...` : 'Run all'}
          </Button>
          {runAllState.active && (
            <Button
              size="small"
              startIcon={<Square size={12} />}
              onClick={() => editorRef.current?.stopRunAll()}
              aria-label="Stop Run All"
              sx={{ textTransform: 'none', fontSize: '0.76rem', fontWeight: 700, color: '#f28b82', px: 1, '&:hover': { bgcolor: 'rgba(242,139,130,0.12)' } }}
            >
              Stop
            </Button>
          )}
          <Button
            size="small"
            startIcon={<Trash2 size={13} />}
            onClick={() => editorRef.current?.clearAllCells()}
            aria-label="Clear All Cells"
            sx={{ textTransform: 'none', fontSize: '0.78rem', fontWeight: 600, color: '#e8eaed', px: 1.2, '&:hover': { bgcolor: '#2d2f31', color: '#f87171' } }}
          >
            Clear cells
          </Button>
          <Divider orientation="vertical" flexItem sx={{ borderColor: '#3c4043', height: 18, my: 'auto', mx: 0.5 }} />
          <Button
            size="small"
            disabled={generatingReport || !sessionId}
            startIcon={generatingReport ? <CircularProgress size={13} sx={{ color: '#8ab4f8' }} /> : <Sparkles size={13} color="#8ab4f8" />}
            onClick={() => handleGenerateReport(false)}
            aria-label="Generate Report PDF"
            sx={{
              textTransform: 'none',
              fontSize: '0.78rem',
              fontWeight: 600,
              color: '#8ab4f8',
              px: 1.2,
              '&:hover': { bgcolor: 'rgba(138, 180, 248, 0.14)' },
              '&.Mui-disabled': {
                color: generatingReport ? '#8ab4f8' : 'rgba(138, 180, 248, 0.55)',
                bgcolor: generatingReport ? 'rgba(138, 180, 248, 0.14)' : 'transparent'
              }
            }}
          >
            {generatingReport ? 'Generating Report…' : 'Generate Report'}
          </Button>
          <Button
            size="small"
            disabled={styleCheckLoading || !sessionId}
            startIcon={styleCheckLoading ? <CircularProgress size={13} sx={{ color: '#81c995' }} /> : <ShieldCheck size={13} color="#81c995" />}
            onClick={handleOpenStyleCheck}
            aria-label="Check AI Style Score"
            sx={{
              textTransform: 'none',
              fontSize: '0.78rem',
              fontWeight: 600,
              color: '#81c995',
              px: 1.2,
              '&:hover': { bgcolor: 'rgba(129, 201, 149, 0.14)' },
              '&.Mui-disabled': {
                color: styleCheckLoading ? '#81c995' : 'rgba(129, 201, 149, 0.55)',
                bgcolor: styleCheckLoading ? 'rgba(129, 201, 149, 0.14)' : 'transparent'
              }
            }}
          >
            {styleCheckLoading ? 'Checking…' : 'AI Style Check'}
          </Button>
        </Box>

        <ColabResourceMonitor
          kernel={kernelStatus}
          resources={runtimeResources}
          runAllState={runAllState}
          loading={resourcesLoading}
          onRefresh={refreshKernelResources}
          onInterruptKernel={() => editorRef.current?.interruptKernel?.()}
          onRestartKernel={() => editorRef.current?.restartKernel?.()}
        />
      </Box>
      </Box>

      {/* MAIN WORKSPACE: LEFT DARK ICON RAIL + ROUNDED NOTEBOOK CARD + ROUNDED GEMINI/AI CARD */}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: isCompactViewport ? 'column' : 'row', overflow: isCompactViewport ? 'auto' : 'hidden', p: 1, gap: 1, bgcolor: '#131314' }}>
        {/* Left Vertical Icon Rail (Google Colab Dark Pill Rail) */}
        <Box
          sx={{
            width: 44,
            bgcolor: '#202124',
            border: '1px solid #2d2f31',
            borderRadius: '12px',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            py: 1.5,
            gap: 1.25,
            flexShrink: 0
          }}
        >
          <Tooltip title="Back to Assignments" placement="right">
            <IconButton
              size="small"
              onClick={() => {
                editorRef.current?.flushSave?.();
                if (onClose) onClose();
              }}
              aria-label="Rail Back to Assignments"
              sx={{ color: '#9aa0a6', '&:hover': { color: '#e8eaed' } }}
            >
              <ArrowLeft size={17} />
            </IconButton>
          </Tooltip>
          <Tooltip title={isNotebookHeaderCollapsed ? 'Show notebook headers' : 'Hide notebook headers'} placement="right">
            <IconButton
              size="small"
              onClick={toggleNotebookHeader}
              aria-label={isNotebookHeaderCollapsed ? 'Show notebook headers' : 'Hide notebook headers'}
              sx={{
                color: isNotebookHeaderCollapsed ? '#9aa0a6' : '#8ab4f8',
                bgcolor: isNotebookHeaderCollapsed ? 'transparent' : 'rgba(138,180,248,0.14)',
                '&:hover': { color: '#e8eaed', bgcolor: '#2d2f31' }
              }}
            >
              {isNotebookHeaderCollapsed ? <ChevronDown size={17} /> : <ChevronUp size={17} />}
            </IconButton>
          </Tooltip>
          <Divider flexItem sx={{ borderColor: '#2d2f31', mx: 0.75 }} />
          <Tooltip title="Table of contents" placement="right">
            <IconButton
              size="small"
              onClick={() => setTocOpen((v) => !v)}
              aria-label="Toggle Table of Contents"
              sx={{ color: tocOpen ? '#8ab4f8' : '#e8eaed', bgcolor: tocOpen ? 'rgba(138,180,248,0.14)' : 'transparent' }}
            >
              <List size={18} />
            </IconButton>
          </Tooltip>
          <Tooltip title="Files" placement="right">
            <IconButton
              size="small"
              onClick={() => editorRef.current?.toggleFiles()}
              aria-label="Open Workspace Files"
              sx={{ color: '#e8eaed' }}
            >
              <FolderOpen size={18} />
            </IconButton>
          </Tooltip>
          <Tooltip title="Run all cells" placement="right">
            <IconButton
              size="small"
              onClick={() => editorRef.current?.runAll()}
              aria-label="Rail Run All"
              sx={{ color: '#81c995' }}
            >
              <Play size={18} />
            </IconButton>
          </Tooltip>
          <Tooltip title="Restart runtime" placement="right">
            <IconButton
              size="small"
              onClick={() => editorRef.current?.restartKernel()}
              aria-label="Rail Restart Runtime"
              sx={{ color: '#9aa0a6' }}
            >
              <RotateCcw size={17} />
            </IconButton>
          </Tooltip>
          <Tooltip title={aiOpen ? 'Hide AI Assistant' : 'Show AI Assistant'} placement="right">
            <IconButton
              size="small"
              onClick={() => setAiOpen((v) => !v)}
              aria-label="Rail AI Assistant"
              sx={{
                mt: 'auto',
                color: aiOpen ? '#8ab4f8' : '#9aa0a6',
                bgcolor: aiOpen ? 'rgba(138,180,248,0.14)' : 'transparent',
                '&:hover': { color: '#8ab4f8', bgcolor: 'rgba(138,180,248,0.2)' }
              }}
            >
              <Sparkles size={17} />
            </IconButton>
          </Tooltip>
        </Box>

        {/* Optional Table of Contents Sidebar */}
        {tocOpen && (
          <Box
            data-testid="colab-toc-sidebar"
            sx={{
              width: 220,
              bgcolor: '#202124',
              border: '1px solid #2d2f31',
              borderRadius: '12px',
              p: 1.5,
              overflowY: 'auto',
              flexShrink: 0
            }}
          >
            <Typography variant="caption" sx={{ fontWeight: 800, color: '#9aa0a6', display: 'block', mb: 1 }}>
              TABLE OF CONTENTS
            </Typography>
            {tocHeadings.length === 0 ? (
              <Typography variant="caption" sx={{ color: '#9aa0a6' }}>
                Add Markdown headings (# Section) to populate the outline.
              </Typography>
            ) : (
              tocHeadings.map((h, i) => (
                <Button
                  key={i}
                  size="small"
                  onClick={() => {
                    const target = canvasRef.current?.querySelectorAll('[data-testid="colab-cell-card"]')?.[h.cellIdx];
                    target?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
                  }}
                  sx={{
                    display: 'block',
                    width: '100%',
                    textAlign: 'left',
                    justifyContent: 'flex-start',
                    textTransform: 'none',
                    pl: (h.level - 1) * 1.2 + 0.5,
                    py: 0.4,
                    color: '#e8eaed',
                    fontWeight: h.level === 1 ? 700 : 500,
                    fontSize: '0.76rem',
                    '&:hover': { bgcolor: 'rgba(138, 180, 248, 0.12)' }
                  }}
                >
                  {h.text}
                </Button>
              ))
            )}
          </Box>
        )}

        {/* Rounded Dark Colab Notebook Canvas */}
        <Box
          ref={canvasRef}
          data-testid="lecturescribe-notebook-canvas"
          sx={{
            flex: 1,
            bgcolor: '#202124',
            border: '1px solid #2d2f31',
            borderRadius: '12px',
            overflowY: 'auto',
            overflowAnchor: 'none',
            overscrollBehavior: 'auto',
            p: { xs: 2, md: 3 }
          }}
        >
          {errorMsg && (
            <Alert severity="error" onClose={() => setErrorMsg(null)} sx={{ maxWidth: 1240, mx: 'auto', mb: 2 }}>
              {errorMsg}
            </Alert>
          )}
          {statusNotice && (
            <Alert severity="success" onClose={() => setStatusNotice(null)} sx={{ maxWidth: 1240, mx: 'auto', mb: 2 }}>
              {statusNotice}
            </Alert>
          )}

          {loading ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', py: 12, gap: 1.5 }}>
              <CircularProgress size={28} sx={{ color: '#f9ab00' }} />
              <Typography variant="body2" sx={{ color: '#9aa0a6', fontWeight: 600 }}>
                Loading notebook workspace…
              </Typography>
            </Box>
          ) : (
            <ColabNotebookEditor
              ref={editorRef}
              courseSlug={courseSlug}
              sessionId={sessionId}
              title={title}
              draftMarkdown={draftMarkdown}
              pendingDiff={
                pendingDiffState
                  ? {
                      ...pendingDiffState,
                      onToggleShowDiffs: () =>
                        setPendingDiffState((prev) => (prev ? { ...prev, showDiffs: !prev.showDiffs } : null)),
                      onKeepAll: handleKeepAllDiffs,
                      onRevertAll: handleRevertAllDiffs,
                      onKeepCell: handleKeepCellDiff,
                      onRevertCell: handleRevertCellDiff,
                      onRestoreRemovedCell: handleRestoreRemovedCell
                    }
                  : null
              }
              notebookJson={notebookJson}
              userEmail={userEmail}
              userName={userName}
              colabDark={true}
              hideToolbar={true}
              palette={palette}
              selectedModel={selectedModel}
              onNotebookChange={(nbObj, syncedMd) => {
                setNotebookJson(nbObj);
                setDraftMarkdown(syncedMd);
              }}
              onSubmittedToLms={() => {
                if (onAssignmentUpdated) onAssignmentUpdated();
              }}
              onRunAllStateChange={setRunAllState}
            />
          )}
        </Box>

        {/* GOOGLE COLAB-STYLE RIGHT DARK AI ASSISTANT PANEL */}
        {aiOpen && (
          <>
            <Box
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize AI Assistant panel"
              onMouseDown={handleStartResizeAiPanel}
              sx={{
                display: { xs: 'none', md: 'flex' },
                width: '8px',
                cursor: 'col-resize',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
                '&:hover > div': { bgcolor: '#8ab4f8' }
              }}
            >
              <Box sx={{ width: '3px', height: '42px', borderRadius: '99px', bgcolor: '#3c4043', transition: 'background-color 0.15s' }} />
            </Box>
            <Box
              data-testid="colab-ai-assistant-panel"
              sx={{
                width: { xs: '100%', md: `${aiPanelWidth}px` },
                maxWidth: { xs: '100%', md: '62vw' },
                bgcolor: '#202124',
                border: '1px solid #2d2f31',
                borderRadius: '12px',
                display: 'flex',
                flexDirection: 'column',
                flexShrink: 0,
                overflow: 'hidden'
              }}
            >
            <Box
              sx={{
                px: 2,
                py: 1.25,
                borderBottom: '1px solid #2d2f31',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between'
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.85 }}>
                <Sparkles size={15} color="#818cf8" />
                <Typography variant="subtitle2" sx={{ fontWeight: 700, color: '#e8eaed', fontSize: '0.88rem' }}>
                  LectureScribe Co-Pilot
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                {aiMessages.length > 0 && (
                  <Tooltip title="Clear chat history">
                    <IconButton size="small" onClick={handleClearAiChat} aria-label="Clear AI Chat" sx={{ color: '#9aa0a6', '&:hover': { color: '#e8eaed' } }}>
                      <Eraser size={14} />
                    </IconButton>
                  </Tooltip>
                )}
                <IconButton size="small" onClick={() => setAiOpen(false)} aria-label="Close AI Assistant" sx={{ color: '#9aa0a6', '&:hover': { color: '#e8eaed' } }}>
                  <X size={16} />
                </IconButton>
              </Box>
            </Box>

            {/* Chat Messages / Course-Grounded Welcome */}
            <Box
              ref={aiChatListRef}
              sx={{ flex: 1, minWidth: 0, overflowY: 'auto', overflowX: 'hidden', px: 2, py: 1.5, display: 'flex', flexDirection: 'column', gap: 1.5 }}
            >
              {aiMessages.length === 0 && (
                <Box sx={{ my: 'auto', display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', gap: 1.25, py: 4 }}>
                  <Typography
                    sx={{
                      fontSize: '1.35rem',
                      fontWeight: 700,
                      color: '#f1f5f9'
                    }}
                  >
                    Hi {firstName}, ready to code?
                  </Typography>
                  <Typography variant="caption" sx={{ color: '#94a3b8', mb: 1, maxWidth: 260, lineHeight: 1.5 }}>
                    Grounded in <strong>{courseName}</strong> lectures and your uploaded workspace datasets.
                  </Typography>
                  {[
                    'Explore uploaded lab CSV & summary statistics',
                    'Create an 80/20 train-test split & baseline model',
                    'Plot evaluation metrics & bias-variance curve'
                  ].map((chipPrompt) => (
                    <Button
                      key={chipPrompt}
                      size="small"
                      variant="outlined"
                      onClick={() => handleSendAiPrompt(chipPrompt)}
                      sx={{
                        textTransform: 'none',
                        fontSize: '0.75rem',
                        color: '#e2e8f0',
                        borderColor: '#475569',
                        borderRadius: '10px',
                        px: 1.75,
                        py: 0.6,
                        width: '100%',
                        justifyContent: 'flex-start',
                        textAlign: 'left',
                        '&:hover': { bgcolor: '#2d2f31', borderColor: '#818cf8' }
                      }}
                    >
                      {chipPrompt}
                    </Button>
                  ))}
                </Box>
              )}

              {aiMessages.map((msg, idx) => {
                const isAgentTurn = Array.isArray(msg.agent_steps) && msg.agent_steps.length > 0;
                const structuredActions = Array.isArray(msg.actions) && msg.actions.length > 0
                  ? msg.actions
                  : (msg.code
                      ? [{ type: 'insert_code', title: 'Insert Python Cell', content: msg.code }]
                      : (!isAgentTurn
                          ? extractPythonBlocks(msg.content).map((c) => ({ type: 'insert_code', title: 'Insert Python Cell', content: c }))
                          : []));
                return (
                  <Box
                    key={idx}
                    sx={{
                      alignSelf: msg.role === 'user' ? 'flex-end' : 'stretch',
                      flexShrink: 0,
                      maxWidth: msg.role === 'user' ? '88%' : '100%',
                      minWidth: 0,
                      overflowX: 'hidden',
                      overflowWrap: 'anywhere',
                      wordBreak: 'break-word',
                      bgcolor: msg.role === 'user' ? '#303134' : '#282a2c',
                      color: '#e8eaed',
                      border: '1px solid #3c4043',
                      borderRadius: '12px',
                      p: 1.25,
                      fontSize: '0.8rem',
                      '& pre': { overflowX: 'auto', maxWidth: '100%', p: 1, borderRadius: 1, bgcolor: '#18191c' },
                      '& code': { overflowWrap: 'anywhere', wordBreak: 'break-word' },
                      '& table': { display: 'block', width: '100%', maxWidth: '100%', overflowX: 'auto', borderCollapse: 'collapse', my: 1 },
                      '& th, & td': { border: '1px solid #3c4043', px: 1, py: 0.5, fontSize: '0.75rem', whiteSpace: 'nowrap' },
                      '& th': { bgcolor: '#1e1f22', fontWeight: 700 },
                      '& .katex': { color: '#e8eaed', fontSize: '0.94em' },
                      '& .katex-display': { overflowX: 'auto', overflowY: 'hidden', maxWidth: '100%', my: 0.75 }
                    }}
                  >
                    {msg.role !== 'user' && (msg.response_time_ms || msg.responseTimeMs || msg.model || msg.model_used || msg.request_id) && (
                      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 0.75, flexWrap: 'wrap' }}>
                        <Typography variant="caption" sx={{ color: '#9aa0a6', fontWeight: 700, fontSize: '0.7rem' }}>
                          Co-Pilot
                        </Typography>
                        <ResponseTimeBadge
                          model={msg.model || msg.model_used}
                          generatedAt={msg.generated_at || msg.timestamp}
                          ms={msg.response_time_ms || msg.responseTimeMs}
                          requestId={msg.request_id}
                          style={{
                            color: '#cbd5e1',
                            background: 'rgba(148, 163, 184, 0.14)',
                            borderColor: 'rgba(148, 163, 184, 0.28)'
                          }}
                        />
                      </Box>
                    )}
                    {msg.role !== 'user' && (() => {
                      const persistedSteps = (Array.isArray(msg.thinking_steps) && msg.thinking_steps.length > 0)
                        ? msg.thinking_steps
                        : (Array.isArray(msg.agent_steps) && msg.agent_steps.length > 0 ? msg.agent_steps : []);
                      return persistedSteps.length > 0 ? (
                        <ThinkingStepsTrace
                          steps={persistedSteps}
                          totalDurationMs={msg.response_time_ms || msg.responseTimeMs}
                          variant="dark"
                          testId={`notebook-thinking-steps-${idx}`}
                        />
                      ) : null;
                    })()}
                    <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                      {sanitizeMarkdownMath(msg.content)}
                    </ReactMarkdown>
                    {msg.role === 'user' ? (() => {
                      const msgId = msg.message_id || `#${idx + 1}`;
                      const idKey = `id-${idx}`;
                      const bodyKey = `body-${idx}`;
                      return (
                        <Box
                          sx={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 1,
                            mt: 0.75,
                            pt: 0.5,
                            borderTop: '1px solid rgba(148, 163, 184, 0.16)'
                          }}
                        >
                          <Tooltip title={copiedChatKey === idKey ? 'Copied ID' : 'Copy message ID'}>
                            <Button
                              size="small"
                              onClick={() => handleCopyChatText(msgId, idKey)}
                              aria-label={`Copy message ID ${msgId}`}
                              sx={{
                                textTransform: 'none',
                                fontFamily: 'monospace',
                                fontSize: '0.68rem',
                                py: 0.1,
                                px: 0.65,
                                minWidth: 0,
                                color: copiedChatKey === idKey ? '#81c995' : '#9aa0a6',
                                bgcolor: 'rgba(148, 163, 184, 0.1)',
                                borderRadius: '6px',
                                '&:hover': { bgcolor: 'rgba(148, 163, 184, 0.2)', color: '#e8eaed' }
                              }}
                            >
                              {copiedChatKey === idKey ? 'Copied' : msgId}
                            </Button>
                          </Tooltip>
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25 }}>
                            <Tooltip title={copiedChatKey === bodyKey ? 'Copied' : 'Copy message'}>
                              <Button
                                size="small"
                                startIcon={copiedChatKey === bodyKey ? <Check size={12} /> : <Copy size={12} />}
                                onClick={() => handleCopyChatText(msg.content, bodyKey)}
                                aria-label="Copy user message"
                                sx={{
                                  textTransform: 'none',
                                  fontSize: '0.72rem',
                                  fontWeight: 600,
                                  py: 0.15,
                                  px: 0.75,
                                  minWidth: 0,
                                  color: copiedChatKey === bodyKey ? '#81c995' : '#9aa0a6',
                                  '&:hover': { bgcolor: 'rgba(148, 163, 184, 0.12)', color: '#e8eaed' }
                                }}
                              >
                                {copiedChatKey === bodyKey ? 'Copied' : 'Copy'}
                              </Button>
                            </Tooltip>
                            <Tooltip title="Rewind & retry this prompt">
                              <span>
                                <Button
                                  size="small"
                                  disabled={aiSending}
                                  startIcon={<RotateCcw size={12} />}
                                  onClick={() => handleRetryAiMessage(idx)}
                                  aria-label="Retry AI prompt"
                                  sx={{
                                    textTransform: 'none',
                                    fontSize: '0.72rem',
                                    fontWeight: 600,
                                    py: 0.15,
                                    px: 0.75,
                                    minWidth: 0,
                                    color: idx === aiMessages.length - 1 ? '#fbbf24' : '#9aa0a6',
                                    '&:hover': { bgcolor: 'rgba(148, 163, 184, 0.12)', color: '#e8eaed' }
                                  }}
                                >
                                  Retry
                                </Button>
                              </span>
                            </Tooltip>
                          </Box>
                        </Box>
                      );
                    })() : (() => {
                      const isLegacyDiscuss =
                        msg.has_actionable_changes === undefined &&
                        Array.isArray(msg.agent_steps) &&
                        msg.agent_steps.some((s) => String(s?.detail || '').includes('mode=discuss'));
                      const showApplyFixes =
                        structuredActions.length === 0 &&
                        !String(msg.content || '').startsWith('Could not reach AI Assistant') &&
                        (msg.has_actionable_changes === true || isLegacyDiscuss);
                      const applyLabel = String(msg.action_label || '').trim() || 'Apply Fixes to Notebook';
                      return (
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 0.5, mt: 0.75 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          {showApplyFixes && (
                            <Button
                              size="small"
                              variant="contained"
                              disabled={aiSending}
                              startIcon={<Sparkles size={12} />}
                              onClick={() => handleApplyDiscussionFixes(msg)}
                              aria-label={applyLabel}
                              sx={{
                                textTransform: 'none',
                                fontSize: '0.72rem',
                                fontWeight: 700,
                                py: 0.2,
                                px: 1,
                                bgcolor: '#1a73e8',
                                color: '#ffffff',
                                '&:hover': { bgcolor: '#1b66c9' },
                                '&.Mui-disabled': { bgcolor: 'rgba(26, 115, 232, 0.35)', color: '#cbd5e1' }
                              }}
                            >
                              {applyLabel}
                            </Button>
                          )}
                        </Box>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25 }}>
                        <Button
                          size="small"
                          startIcon={copiedChatKey === `body-${idx}` ? <Check size={12} /> : <Copy size={12} />}
                          onClick={() => handleCopyChatText(msg.content, `body-${idx}`)}
                          aria-label="Copy assistant response"
                          sx={{
                            textTransform: 'none',
                            fontSize: '0.72rem',
                            fontWeight: 600,
                            py: 0.15,
                            px: 0.75,
                            minWidth: 0,
                            color: copiedChatKey === `body-${idx}` ? '#81c995' : '#9aa0a6',
                            '&:hover': { bgcolor: 'rgba(148, 163, 184, 0.12)', color: '#e8eaed' }
                          }}
                        >
                          {copiedChatKey === `body-${idx}` ? 'Copied' : 'Copy'}
                        </Button>
                        {!aiSending && (idx === aiMessages.length - 1 || String(msg.content || '').startsWith('Could not reach AI Assistant')) && (
                          <Button
                            size="small"
                            startIcon={<RotateCcw size={12} />}
                            onClick={() => handleRetryAiMessage(idx)}
                            aria-label="Retry AI prompt"
                            sx={{
                              textTransform: 'none',
                              fontSize: '0.72rem',
                              fontWeight: 600,
                              py: 0.15,
                              px: 0.9,
                              minWidth: 0,
                              color: String(msg.content || '').startsWith('Could not reach AI Assistant') ? '#fbbf24' : '#9aa0a6',
                              '&:hover': { bgcolor: 'rgba(148, 163, 184, 0.12)', color: '#e8eaed' }
                            }}
                          >
                            Retry
                          </Button>
                        )}
                        </Box>
                      </Box>
                      );
                    })()}
                    {structuredActions.length > 1 && (() => {
                      const persistedApplied = Array.isArray(msg.applied_action_indices) ? msg.applied_action_indices : [];
                      const isAllApplied =
                        Boolean(appliedActions[`${idx}-all`]) ||
                        structuredActions.every((_, aIdx) => Boolean(appliedActions[`${idx}-${aIdx}`]) || persistedApplied.includes(aIdx));
                      return (
                      <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 1, mb: 0.5, pb: 0.75, borderBottom: '1px solid #3c4043' }}>
                        <Button
                          size="small"
                          variant="contained"
                          disabled={isAllApplied}
                          startIcon={isAllApplied ? <CheckCircle2 size={12} /> : <Plus size={12} />}
                          onClick={() => handleApplyAllChatActions(structuredActions, idx, false)}
                          aria-label="Insert All AI Cells"
                          sx={{
                            textTransform: 'none',
                            fontSize: '0.73rem',
                            fontWeight: 700,
                            py: 0.3,
                            bgcolor: isAllApplied ? '#059669' : '#1a73e8',
                            '&:hover': { bgcolor: isAllApplied ? '#047857' : '#1b66c9' },
                            '&.Mui-disabled': { bgcolor: 'rgba(5, 150, 105, 0.35)', color: '#a7f3d0' }
                          }}
                        >
                          {isAllApplied ? `Inserted All (${structuredActions.length})` : `Insert All (${structuredActions.length} cells)`}
                        </Button>
                        {structuredActions.some((a) => a.type !== 'insert_markdown') && (
                          <Button
                            size="small"
                            variant="outlined"
                            disabled={isAllApplied}
                            startIcon={<Play size={11} />}
                            onClick={() => handleApplyAllChatActions(structuredActions, idx, true)}
                            aria-label="Insert All and Run"
                            sx={{
                              textTransform: 'none',
                              fontSize: '0.73rem',
                              fontWeight: 700,
                              py: 0.3,
                              color: '#8ab4f8',
                              borderColor: '#3c4043',
                              '&:hover': { bgcolor: '#303134', borderColor: '#8ab4f8' }
                            }}
                          >
                            Insert All & Run
                          </Button>
                        )}
                      </Box>
                      );
                    })()}
                    {structuredActions.map((act, aIdx) => {
                      const actionKey = `${idx}-${aIdx}`;
                      const persistedApplied = Array.isArray(msg.applied_action_indices) ? msg.applied_action_indices : [];
                      const isApplied = Boolean(appliedActions[actionKey]) || Boolean(appliedActions[`${idx}-all`]) || persistedApplied.includes(aIdx);
                      const isReplace = act.type === 'replace_cell' && typeof act.cell_index === 'number';
                      const isMd = act.type === 'insert_markdown';
                      const insertAfter = typeof act.insert_after === 'number' ? act.insert_after : null;
                      const placementBadge = isReplace
                        ? `Replace Cell #${act.cell_index + 1}`
                        : insertAfter === -1
                          ? 'Insert at Top'
                          : insertAfter !== null && insertAfter >= 0
                            ? `After Cell #${insertAfter + 1}`
                            : 'Append at End';
                      const primaryLabel = isApplied
                        ? 'Applied'
                        : isReplace
                          ? `Apply to Cell #${act.cell_index + 1}`
                          : isMd
                            ? 'Insert Markdown Cell'
                            : 'Insert into Notebook';
                      return (
                        <Box key={aIdx} sx={{ mt: 1 }}>
                          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 0.4 }}>
                            {act.title ? (
                              <Typography variant="caption" sx={{ color: '#9aa0a6', fontWeight: 700, fontSize: '0.72rem' }}>
                                {act.title}
                              </Typography>
                            ) : <span />}
                            <Chip
                              size="small"
                              label={placementBadge}
                              sx={{
                                height: 18,
                                fontSize: '0.65rem',
                                fontWeight: 700,
                                bgcolor: isReplace ? 'rgba(245, 158, 11, 0.14)' : 'rgba(138, 180, 248, 0.14)',
                                color: isReplace ? '#fbbf24' : '#8ab4f8',
                                '& .MuiChip-label': { px: 0.75 }
                              }}
                            />
                          </Box>
                          {isReplace ? (() => {
                            const liveCells = editorRef.current?.getCells?.() || [];
                            const targetCell = liveCells[act.cell_index];
                            const prevSrc = Array.isArray(targetCell?.source)
                              ? targetCell.source.join('')
                              : String(targetCell?.source || '');
                            return (
                              <InlineCellDiffView
                                oldText={prevSrc}
                                newText={act.content}
                                testId={`inline-cell-diff-${idx}-${aIdx}`}
                              />
                            );
                          })() : (
                            <Box
                              component="pre"
                              sx={{
                                m: 0,
                                p: 1,
                                borderRadius: 1,
                                bgcolor: '#131314',
                                color: '#e8eaed',
                                border: '1px solid #3c4043',
                                fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                                fontSize: '0.74rem',
                                overflowX: 'auto'
                              }}
                            >
                              <code>{act.content}</code>
                            </Box>
                          )}
                          <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 0.75 }}>
                            <Button
                              size="small"
                              variant="contained"
                              disabled={isApplied}
                              startIcon={isApplied ? <CheckCircle2 size={12} /> : <Plus size={12} />}
                              onClick={() => handleApplyChatAction(act, actionKey, false)}
                              aria-label="Insert AI Code Cell"
                              sx={{
                                textTransform: 'none',
                                fontSize: '0.72rem',
                                fontWeight: 700,
                                py: 0.25,
                                bgcolor: isApplied ? '#059669' : '#1a73e8',
                                '&:hover': { bgcolor: isApplied ? '#047857' : '#1b66c9' },
                                '&.Mui-disabled': { bgcolor: 'rgba(5, 150, 105, 0.35)', color: '#a7f3d0' }
                              }}
                            >
                              {primaryLabel}
                            </Button>
                            {!isMd && (
                              <Button
                                size="small"
                                variant="outlined"
                                disabled={isApplied}
                                startIcon={<Play size={11} />}
                                onClick={() => handleApplyChatAction(act, actionKey, true)}
                                aria-label={isReplace ? 'Apply and Run Cell' : 'Insert and Run Cell'}
                                sx={{
                                  textTransform: 'none',
                                  fontSize: '0.72rem',
                                  fontWeight: 700,
                                  py: 0.25,
                                  color: '#8ab4f8',
                                  borderColor: '#3c4043',
                                  '&:hover': { bgcolor: '#303134', borderColor: '#8ab4f8' }
                                }}
                              >
                                {isReplace ? 'Apply & Run' : 'Insert & Run'}
                              </Button>
                            )}
                          </Box>
                        </Box>
                      );
                    })}
                  </Box>
                );
              })}

              {aiSending && (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                  <ThinkingStepsTrace
                    steps={
                      isAgentStreaming
                        ? (agentSteps.length > 0
                            ? agentSteps
                            : [{ id: 'init', label: 'Thinking & planning with notebook context…', status: 'running' }])
                        : (notebookThinkingSteps.length > 0
                            ? notebookThinkingSteps
                            : [{ id: 'init', label: 'Thinking with notebook context…', status: 'running' }])
                    }
                    isStreaming
                    variant="dark"
                    onCancel={isAgentStreaming ? cancelAgentRun : cancelNotebookChatStream}
                    testId={isAgentStreaming ? 'notebook-agent-step-trace' : 'notebook-live-thinking-steps'}
                  />
                  {(isAgentStreaming ? agentStreamingReply : chatStreamingReply) && (
                    <Box
                      data-testid="notebook-live-streaming-reply"
                      sx={{
                        bgcolor: '#282a2c',
                        color: '#e8eaed',
                        border: '1px solid #3c4043',
                        borderRadius: '12px',
                        p: 1.25,
                        fontSize: '0.8rem'
                      }}
                    >
                      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                        {sanitizeMarkdownMath(isAgentStreaming ? agentStreamingReply : chatStreamingReply)}
                      </ReactMarkdown>
                    </Box>
                  )}
                </Box>
              )}
              <div ref={aiChatBottomRef} />
            </Box>

            {/* Bottom Colab Dark Rounded Prompt Box */}
            <Box
              component="form"
              onSubmit={(e) => {
                e.preventDefault();
                handleSendAiPrompt();
              }}
              sx={{
                m: 1.5,
                p: 1.25,
                bgcolor: '#282a2c',
                border: '1px solid #3c4043',
                borderRadius: '12px',
                display: 'flex',
                flexDirection: 'column',
                gap: 1
              }}
            >
              <textarea
                ref={aiInputRef}
                aria-label="Ask Colab AI Assistant"
                placeholder="Paste an assignment or ask what to build, explain, or debug… (Enter to send, Shift+Enter for newline)"
                rows={4}
                value={aiInput}
                onChange={(e) => setAiInput(e.target.value)}
                onPaste={(e) => {
                  const el = e.currentTarget;
                  const formatted = formatPastedCode(
                    e.clipboardData,
                    aiInput,
                    el.selectionStart ?? aiInput.length,
                    el.selectionEnd ?? aiInput.length
                  );
                  if (!formatted) return;
                  e.preventDefault();
                  setAiInput(formatted.nextValue);
                  requestAnimationFrame(() => {
                    try {
                      el.setSelectionRange(formatted.nextCursorPos, formatted.nextCursorPos);
                    } catch {}
                  });
                }}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z' && canUndoEnhance) {
                    e.preventDefault();
                    const prev = consumeUndo();
                    if (prev !== null) setAiInput(prev);
                    return;
                  }
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSendAiPrompt();
                  }
                }}
                disabled={aiSending}
                style={{
                  width: '100%',
                  minHeight: '84px',
                  maxHeight: '280px',
                  resize: 'vertical',
                  overflowY: 'hidden',
                  background: 'transparent',
                  color: '#e8eaed',
                  border: 'none',
                  fontSize: '0.84rem',
                  lineHeight: 1.45,
                  fontFamily: 'inherit',
                  outline: 'none'
                }}
              />
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                  <Typography variant="caption" sx={{ color: '#9aa0a6', fontSize: '0.7rem' }}>
                    {courseName}
                  </Typography>
                  <Tooltip
                    title={
                      isAgentMode
                        ? 'Agent ON (Colab style): multi-turn thinking model decides when to discuss vs write & run cells in the live kernel'
                        : 'Chat Only: conversational Q&A and reviewable code cards without automatic kernel execution'
                    }
                  >
                    <Chip
                      size="small"
                      clickable
                      onClick={toggleAgentMode}
                      aria-label="Toggle Agent Run Mode"
                      label={isAgentMode ? 'Agent: ON' : 'Chat Only'}
                      sx={{
                        height: 20,
                        fontSize: '0.66rem',
                        fontWeight: 700,
                        bgcolor: isAgentMode ? 'rgba(16, 185, 129, 0.18)' : 'rgba(148, 163, 184, 0.12)',
                        color: isAgentMode ? '#34d399' : '#9aa0a6',
                        border: `1px solid ${isAgentMode ? '#059669' : '#3c4043'}`
                      }}
                    />
                  </Tooltip>
                  {selectedModel && (
                    <Chip
                      size="small"
                      label={lastFallbackUsed ? `${selectedModel} (failover)` : selectedModel}
                      sx={{
                        height: 18,
                        fontSize: '0.66rem',
                        fontWeight: 700,
                        bgcolor: lastFallbackUsed ? 'rgba(245, 158, 11, 0.16)' : 'rgba(138, 180, 248, 0.14)',
                        color: lastFallbackUsed ? '#fbbf24' : '#8ab4f8'
                      }}
                    />
                  )}
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.4 }}>
                  {canUndoEnhance && (
                    <Button
                      size="small"
                      onClick={() => {
                        const prev = consumeUndo();
                        if (prev !== null) setAiInput(prev);
                      }}
                      aria-label="Undo prompt enhancement"
                      sx={{ textTransform: 'none', fontSize: '0.68rem', fontWeight: 600, minWidth: 0, px: 0.65, py: 0.15, color: '#9aa0a6' }}
                    >
                      Undo
                    </Button>
                  )}
                  <Tooltip title="Structure your prompt into Goal, Constraints & Expected Output before sending">
                    <span>
                      <Button
                        size="small"
                        disabled={aiSending || enhancingPrompt || !aiInput.trim()}
                        startIcon={enhancingPrompt ? <CircularProgress size={11} sx={{ color: '#c084fc' }} /> : <Sparkles size={12} />}
                        onClick={async () => {
                          const next = await enhancePrompt(aiInput, selectedModel || null);
                          if (next) setAiInput(next);
                        }}
                        aria-label="Enhance AI prompt"
                        sx={{
                          textTransform: 'none',
                          fontSize: '0.69rem',
                          fontWeight: 700,
                          minWidth: 0,
                          px: 0.85,
                          py: 0.2,
                          color: '#c084fc',
                          '&:hover': { bgcolor: 'rgba(192, 132, 252, 0.12)' },
                          '&.Mui-disabled': { color: '#5f6368' }
                        }}
                      >
                        {enhancingPrompt ? 'Enhancing…' : 'Enhance'}
                      </Button>
                    </span>
                  </Tooltip>
                  <IconButton
                    type="submit"
                    size="small"
                    disabled={aiSending || enhancingPrompt || !aiInput.trim()}
                    aria-label="Send AI prompt"
                    sx={{ color: aiInput.trim() ? '#8ab4f8' : '#5f6368', p: 0.4 }}
                  >
                    <Send size={16} />
                  </IconButton>
                </Box>
              </Box>
            </Box>
          </Box>
          </>
        )}
      </Box>
      <NotebookReportModal
        open={reportModalOpen}
        loading={generatingReport}
        error={reportError}
        reportData={reportData}
        onClose={() => setReportModalOpen(false)}
        onRegenerate={() => handleGenerateReport(true)}
        onSaveReport={handleSaveReport}
        onCompileEditedPdf={handleCompileEditedReportPdf}
      />

      <NotebookStyleCheckModal
        open={styleModalOpen}
        loading={styleCheckLoading}
        fixingKey={styleFixingKey}
        error={styleCheckError}
        result={styleCheckResult}
        onClose={() => setStyleModalOpen(false)}
        onRecheck={() =>
          runStyleCheck({
            cells: editorRef.current?.getCells() || [],
            includeCourseCritic: true,
            modelName: selectedModel || undefined
          })
        }
        onJumpToCell={(cellId) => {
          setStyleModalOpen(false);
          editorRef.current?.scrollToCell?.(cellId);
        }}
        onQuickClean={handleStyleQuickClean}
        onNaturalizeCell={handleStyleNaturalizeCell}
        onFixAll={handleStyleFixAll}
        canRevert={canRevertStyleFix}
        onRevert={handleRevertStyleFix}
        onRunAndVerify={() => {
          setStyleModalOpen(false);
          editorRef.current?.runAll?.();
        }}
      />

      <NotebookSecondOpinionModal
        open={secondOpinionOpen}
        loading={secondOpinionLoading}
        steps={secondOpinionSteps}
        history={secondOpinionHistory}
        selectedVersion={secondOpinionVersion}
        onSelectVersion={setSecondOpinionVersion}
        report={secondOpinionReport}
        currentCells={editorRef.current?.getCells() || []}
        error={secondOpinionError}
        authorModel={selectedModel}
        onClose={() => setSecondOpinionOpen(false)}
        onRunAudit={handleRunSecondOpinion}
        onStopAudit={stopSecondOpinion}
        onJumpToCell={(cellId) => {
          setSecondOpinionOpen(false);
          editorRef.current?.scrollToCell?.(cellId);
        }}
        onFixIssues={handleFixSecondOpinionIssues}
      />

      <NotebookRevisionsModal
        open={revisionsOpen}
        revisions={notebookRevisions}
        currentCells={editorRef.current?.getCells() || []}
        loading={revisionsLoading}
        saving={revisionsSaving}
        restoringId={restoringRevisionId}
        error={revisionsError}
        onClose={() => setRevisionsOpen(false)}
        onSaveCheckpoint={(label) => saveNotebookCheckpoint(editorRef.current?.getCells() || [], label)}
        onRestoreRevision={(revId) => restoreNotebookRevision(revId, editorRef.current?.getCells() || [])}
        onRestoreAndRunAll={async (revId) => {
          const restored = await restoreNotebookRevision(revId, editorRef.current?.getCells() || []);
          if (restored) {
            setTimeout(() => {
              editorRef.current?.runAll?.();
            }, 150);
          }
        }}
      />
    </Box>
    </ThemeProvider>
  );
}
