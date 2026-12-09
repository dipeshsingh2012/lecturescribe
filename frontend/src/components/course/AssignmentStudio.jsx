import React, { useState, useEffect, useRef } from 'react';
import {
  Box,
  Typography,
  Button,
  IconButton,
  TextField,
  Chip,
  Paper,
  Divider,
  CircularProgress,
  Tooltip,
  Alert,
  Select,
  MenuItem,
  FormControl,
  InputLabel
} from '@mui/material';
import {
  ArrowLeft,
  Sparkles,
  Send,
  Download,
  FileText,
  FileCode,
  Edit3,
  Eye,
  Columns,
  CheckCircle2,
  Clock,
  BookOpen,
  RotateCcw,
  RefreshCw,
  Copy,
  Check,
  Cpu,
  Play,
  ShieldCheck,
  AlertTriangle,
  ExternalLink,
  Maximize2,
  Minimize2,
  X
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import { API_BASE } from '../../utils/constants';
import { normalizeCourseSlug } from '../../utils/routing';
import {
  isNotebookContent,
  downloadDraftAsIpynb,
  downloadIpynbObject
} from '../../utils/notebookUtils';
import ColabNotebookEditor from './ColabNotebookEditor';
import ResponseTimeBadge from '../common/ResponseTimeBadge';
import { getAuthHeaders, isSafeExternalUrl } from '../../utils/authHeaders';

export default function AssignmentStudio({
  courseName = 'Active Course',
  initialSessionId = null,
  onClose,
  onSessionChange,
  onAssignmentUpdated,
  currentTheme,
  isTutor = false,
  userEmail = '',
  userName = ''
}) {
  const courseSlug = normalizeCourseSlug(courseName);

  // Storage Keys for persistent progress across tab switches and refreshes
  const activeSessionKey = `lecturescribe_active_studio_session_${courseSlug}`;
  const setupStorageKey = `lecturescribe_studio_draft_setup_${courseSlug}`;
  const editorModeKey = `lecturescribe_studio_editor_mode_${courseSlug}`;

  // Studio State - restore active session from props or localStorage (unless explicitly 'new')
  const [sessionId, setSessionId] = useState(() => {
    if (initialSessionId === 'new') return null;
    if (initialSessionId) return initialSessionId;
    try {
      if (typeof window !== 'undefined' && courseSlug) {
        const saved = localStorage.getItem(activeSessionKey);
        if (saved && saved !== 'new') return saved;
      }
    } catch (e) {}
    return null;
  });

  const [title, setTitle] = useState('');
  const [problemPrompt, setProblemPrompt] = useState('');
  const [hasRestoredDraft, setHasRestoredDraft] = useState(false);
  const [chatHistory, setChatHistory] = useState([]);
  const [draftMarkdown, setDraftMarkdown] = useState('');
  const [notebookJson, setNotebookJson] = useState(null);
  const [citations, setCitations] = useState([]);
  const [studioStatus, setStudioStatus] = useState('discussing');
  const [pdfBlobName, setPdfBlobName] = useState(null);
  const [availableModels, setAvailableModels] = useState([]);
  const [selectedModel, setSelectedModel] = useState('');
  const [refreshingModels, setRefreshingModels] = useState(false);

  // UI state
  const [loadingSession, setLoadingSession] = useState(false);
  const [sendingMessage, setSendingMessage] = useState(false);
  const [messageInput, setMessageInput] = useState('');
  const [compilingPdf, setCompilingPdf] = useState(false);
  const [compilingIpynb, setCompilingIpynb] = useState(false);
  const [verifyingContent, setVerifyingContent] = useState(false);
  const [verificationReport, setVerificationReport] = useState(null);
  const [showVerificationPanel, setShowVerificationPanel] = useState(false);
  const [isExecutingApproved, setIsExecutingApproved] = useState(false);
  const [pdfDownloadUrl, setPdfDownloadUrl] = useState(null);
  const [ipynbDownloadUrl, setIpynbDownloadUrl] = useState(null);
  const [editorMode, setEditorMode] = useState(() => {
    try {
      if (typeof window !== 'undefined' && courseSlug) {
        return localStorage.getItem(editorModeKey) || 'preview';
      }
    } catch (e) {}
    return 'preview';
  });
  const [savingDraft, setSavingDraft] = useState(false);
  const [copiedDraft, setCopiedDraft] = useState(false);
  const [copiedMsgKey, setCopiedMsgKey] = useState(null);
  const [isFullPagePreview, setIsFullPagePreview] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);

  const chatBottomRef = useRef(null);
  const autoSaveTimerRef = useRef(null);
  const latestDraftRef = useRef(draftMarkdown);
  latestDraftRef.current = draftMarkdown;
  const fetchedSessionRef = useRef(null);

  const palette = currentTheme?.palette || {
    primary: '#3b82f6',
    cardBg: '#ffffff',
    cardBorder: '#e2e8f0',
    textPrimary: '#0f172a',
    textSecondary: '#64748b'
  };

  const inputStorageKey = sessionId ? `lecturescribe_studio_input_${courseSlug}_${sessionId}` : null;
  const draftStorageKey = sessionId ? `lecturescribe_studio_draft_${courseSlug}_${sessionId}` : null;

  // Scroll chat to bottom
  const scrollToBottom = () => {
    if (typeof chatBottomRef.current?.scrollIntoView === 'function') {
      chatBottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  };

  useEffect(() => {
    scrollToBottom();
  }, [chatHistory, sendingMessage]);

  // Restore unsaved problem prompt / title when on the setup screen
  useEffect(() => {
    if (sessionId) return;
    try {
      const saved = localStorage.getItem(setupStorageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.title) setTitle(parsed.title);
        if (parsed.problemPrompt) {
          setProblemPrompt(parsed.problemPrompt);
          setHasRestoredDraft(true);
        }
        if (parsed.selectedModel) setSelectedModel(parsed.selectedModel);
      }
    } catch (e) {}
  }, [sessionId, setupStorageKey]);

  const handleTitleChange = (val) => {
    setTitle(val);
    if (!sessionId && courseSlug) {
      try {
        const current = JSON.parse(localStorage.getItem(setupStorageKey) || '{}');
        localStorage.setItem(setupStorageKey, JSON.stringify({ ...current, title: val }));
      } catch (e) {}
    }
  };

  const handlePromptChange = (val) => {
    setProblemPrompt(val);
    if (!sessionId && courseSlug) {
      try {
        const current = JSON.parse(localStorage.getItem(setupStorageKey) || '{}');
        localStorage.setItem(setupStorageKey, JSON.stringify({ ...current, problemPrompt: val }));
      } catch (e) {}
    }
  };

  const handleClearDraftSetup = () => {
    setTitle('');
    setProblemPrompt('');
    setHasRestoredDraft(false);
    try {
      localStorage.removeItem(setupStorageKey);
    } catch (e) {}
  };

  // Restore unsent message input if user was typing in chat and switched tabs
  useEffect(() => {
    if (!inputStorageKey) return;
    try {
      const savedInput = localStorage.getItem(inputStorageKey);
      if (savedInput) {
        setMessageInput(savedInput);
      }
    } catch (e) {}
  }, [inputStorageKey]);

  const handleMessageInputChange = (val) => {
    setMessageInput(val);
    if (inputStorageKey) {
      try {
        if (val) {
          localStorage.setItem(inputStorageKey, val);
        } else {
          localStorage.removeItem(inputStorageKey);
        }
      } catch (e) {}
    }
  };

  const handleToggleEditorMode = (mode) => {
    setEditorMode(mode);
    try {
      if (courseSlug) {
        localStorage.setItem(editorModeKey, mode);
      }
    } catch (e) {}
  };

  // Load or refresh available LLM models discovered dynamically from Redis/backend
  const fetchAvailableModels = async (refresh = false) => {
    if (refresh) setRefreshingModels(true);
    try {
      const url = refresh
        ? `${API_BASE}/api/llm/available-models?refresh=true`
        : `${API_BASE}/api/llm/available-models`;
      const res = await fetch(url, { headers: getAuthHeaders() });
      if (!res.ok) throw new Error('Could not fetch models');
      const data = await res.json();
      if (data.status === 'success' && Array.isArray(data.models)) {
        setAvailableModels(data.models);
        setSelectedModel((prev) => {
          if (prev && data.models.some((m) => m.id === prev)) return prev;
          return data.recommended_model || data.models[0]?.id || 'gemini-4-hydrogen';
        });
      }
    } catch (err) {
      console.warn('Could not fetch available LLM models, using default:', err);
      setSelectedModel((prev) => prev || 'gemini-4-hydrogen');
    } finally {
      if (refresh) setRefreshingModels(false);
    }
  };

  useEffect(() => {
    fetchAvailableModels(false);
  }, []);

  // Flush any pending draft autosave immediately to backend
  const flushDraftSave = async (textToSave) => {
    if (!sessionId || !courseSlug || textToSave === undefined) return;
    try {
      await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/draft`, {
        method: 'PUT',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ draft_markdown: textToSave }),
        keepalive: true
      });
    } catch (err) {
      console.warn('Flush draft save error:', err);
    }
  };

  const handleApproveAndExecute = async () => {
    if (!sessionId || !courseSlug) return;
    setIsExecutingApproved(true);
    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/${encodeURIComponent(sessionId)}/approve`,
        {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({})
        }
      );
      if (res.ok) {
        setStudioStatus('generating');
        if (onAssignmentUpdated) onAssignmentUpdated();
      }
    } catch (e) {
      console.error('Approve and execute error:', e);
    } finally {
      setIsExecutingApproved(false);
    }
  };

  // Load existing session data from backend
  const fetchSessionData = async (targetId, showSpinner = true) => {
    if (!targetId || !courseSlug) return;
    if (showSpinner) setLoadingSession(true);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(targetId)}`, {
        headers: getAuthHeaders()
      });
      if (!res.ok) throw new Error('Could not load studio session');
      const data = await res.json();

      setSessionId(data.session_id);
      if (onSessionChange && initialSessionId !== data.session_id) {
        onSessionChange(data.session_id);
      }
      setTitle(data.title || 'Assignment Studio');
      setProblemPrompt(data.problem_statement || '');
      setChatHistory(data.chat_history || []);
      if (data.notebook_json) {
        setNotebookJson(data.notebook_json);
      }
      if (data.download_ipynb_url) {
        setIpynbDownloadUrl(`${API_BASE}${data.download_ipynb_url}`);
      }

      // Only use local cache as fallback if server draft is empty
      let draftText = data.draft_markdown || '';
      try {
        const localKey = `lecturescribe_studio_draft_${courseSlug}_${data.session_id}`;
        const cached = JSON.parse(localStorage.getItem(localKey) || 'null');
        if (!draftText && cached?.content) {
          draftText = cached.content;
        }
      } catch (e) {}

      setDraftMarkdown(draftText);
      latestDraftRef.current = draftText;
      setCitations(data.citations || []);
      setStudioStatus(data.studio_status || 'discussing');
      setPdfBlobName(data.pdf_blob_name);
      if (data.selected_model) {
        setSelectedModel(data.selected_model);
      }
      if (data.download_pdf_url) {
        setPdfDownloadUrl(`${API_BASE}${data.download_pdf_url}`);
      }
    } catch (err) {
      console.error('Error fetching studio session:', err);
      setErrorMsg('Failed to load existing studio session.');
    } finally {
      if (showSpinner) setLoadingSession(false);
    }
  };

  // Load existing session once if initialSessionId or restored sessionId is provided
  useEffect(() => {
    const targetSessionId = initialSessionId || sessionId;
    if (!targetSessionId || !courseSlug) return;
    if (fetchedSessionRef.current === targetSessionId) return;
    fetchedSessionRef.current = targetSessionId;
    fetchSessionData(targetSessionId, true);
  }, [initialSessionId, sessionId, courseSlug]);

  // Immediate flush on unmount (e.g. user clicks another course tab like Lectures/Notes)
  useEffect(() => {
    return () => {
      if (autoSaveTimerRef.current) {
        clearTimeout(autoSaveTimerRef.current);
        if (latestDraftRef.current) {
          flushDraftSave(latestDraftRef.current);
        }
      }
    };
  }, [sessionId, courseSlug]);

  // Save when switching browser tabs (visibilitychange); avoid clobbering unsaved drafts or in-flight chat
  useEffect(() => {
    const handleVisibility = () => {
      if (document.visibilityState === 'hidden') {
        if (latestDraftRef.current && sessionId && courseSlug && autoSaveTimerRef.current) {
          clearTimeout(autoSaveTimerRef.current);
          autoSaveTimerRef.current = null;
          flushDraftSave(latestDraftRef.current);
        }
      } else if (document.visibilityState === 'visible') {
        if (sessionId && courseSlug && !sendingMessage && !autoSaveTimerRef.current) {
          fetchSessionData(sessionId, false);
        }
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => document.removeEventListener('visibilitychange', handleVisibility);
  }, [sessionId, courseSlug, sendingMessage]);

  // Start new studio session
  const handleStartSession = async (e) => {
    e?.preventDefault();
    if (!problemPrompt.trim() || !courseSlug) return;

    setSendingMessage(true);
    setErrorMsg(null);
    const t0 = performance.now();
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/start`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          prompt: problemPrompt.trim(),
          title: title.trim() || undefined,
          model_name: selectedModel || undefined
        })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Could not start studio session.');
      }

      const data = await res.json();
      const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
      const historyWithTime = Array.isArray(data.chat_history)
        ? data.chat_history.map((m, i, arr) =>
            i === arr.length - 1 && m.role === 'assistant' && !m.response_time_ms
              ? { ...m, response_time_ms: elapsedMs }
              : m
          )
        : [];
      setSessionId(data.session_id);
      setTitle(data.title);
      setChatHistory(historyWithTime);
      setDraftMarkdown(data.draft_markdown || '');
      latestDraftRef.current = data.draft_markdown || '';
      setCitations(data.citations || []);
      if (data.selected_model) {
        setSelectedModel(data.selected_model);
      }
      setStudioStatus('discussing');

      // Clear setup form draft and persist active session
      try {
        localStorage.removeItem(setupStorageKey);
        localStorage.setItem(activeSessionKey, data.session_id);
      } catch (err) {}

      if (onSessionChange) onSessionChange(data.session_id);
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      console.error('Start studio session error:', err);
      setErrorMsg(err.message || 'Failed to initialize session.');
    } finally {
      setSendingMessage(false);
    }
  };

  // Send conversational chat turn (discussion, trigger draft, or iterate)
  const handleSendMessage = async (customText = null, action = null) => {
    const textToSend = (customText || messageInput).trim();
    if (!textToSend || !sessionId || !courseSlug) return;

    setMessageInput('');
    if (inputStorageKey) {
      try { localStorage.removeItem(inputStorageKey); } catch (e) {}
    }
    setSendingMessage(true);
    setErrorMsg(null);

    // Optimistically append user message
    const optimisticMessage = {
      role: 'user',
      content: textToSend,
      timestamp: new Date().toISOString()
    };
    setChatHistory((prev) => [...prev, optimisticMessage]);

    const t0 = performance.now();
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/chat`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          message: textToSend,
          model_name: selectedModel || undefined,
          action: action || undefined
        })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Co-pilot reply failed.');
      }

      const data = await res.json();
      const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
      if (data.assistant_message) {
        const finalizedUserMsg = data.user_message || optimisticMessage;
        const finalizedAiMsg = data.assistant_message.response_time_ms
          ? data.assistant_message
          : { ...data.assistant_message, response_time_ms: elapsedMs };
        setChatHistory((prev) => [
          ...prev.filter((m) => m !== optimisticMessage),
          finalizedUserMsg,
          finalizedAiMsg
        ]);
      } else if (Array.isArray(data.chat_history)) {
        const historyWithTime = data.chat_history.map((m, i, arr) =>
          i === arr.length - 1 && m.role === 'assistant' && !m.response_time_ms
            ? { ...m, response_time_ms: elapsedMs }
            : m
        );
        setChatHistory(historyWithTime);
      }
      if (data.draft_markdown) {
        setDraftMarkdown(data.draft_markdown);
        latestDraftRef.current = data.draft_markdown;
        setEditorMode('preview'); // Automatically activate preview pane
        if (draftStorageKey) {
          try {
            localStorage.setItem(draftStorageKey, JSON.stringify({
              content: data.draft_markdown,
              timestamp: Date.now()
            }));
          } catch (e) {}
        }
      }
      if (data.citations) {
        setCitations(data.citations);
      }
      if (data.selected_model) {
        setSelectedModel(data.selected_model);
      }
      if (data.studio_status) {
        setStudioStatus(data.studio_status);
      }
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      console.error('Studio chat turn error:', err);
      setChatHistory((prev) => prev.filter((m) => m !== optimisticMessage));
      if (!customText) setMessageInput(textToSend);
      setErrorMsg(err.message || 'Co-pilot communication error.');
    } finally {
      setSendingMessage(false);
    }
  };

  // Direct manual draft editing with immediate local backup and debounced cloud save
  const handleManualDraftChange = (e) => {
    const nextVal = e.target.value;
    setDraftMarkdown(nextVal);
    latestDraftRef.current = nextVal;

    // 0ms instant local storage backup
    if (draftStorageKey) {
      try {
        localStorage.setItem(draftStorageKey, JSON.stringify({
          content: nextVal,
          timestamp: Date.now()
        }));
      } catch (err) {}
    }

    if (autoSaveTimerRef.current) {
      clearTimeout(autoSaveTimerRef.current);
    }

    autoSaveTimerRef.current = setTimeout(async () => {
      autoSaveTimerRef.current = null;
      setSavingDraft(true);
      await flushDraftSave(nextVal);
      setSavingDraft(false);
    }, 1000);
  };

  // Back to Assignments / Explicit Close clears active session
  const handleBackOrClose = () => {
    try {
      if (courseSlug) {
        localStorage.removeItem(activeSessionKey);
      }
    } catch (e) {}
    if (onClose) onClose();
  };

  // Trigger preview of the document (shows existing draft or requests full first-draft generation)
  const handleTriggerPreview = async () => {
    // 1. If a real draft already exists, switch directly to preview without re-triggering LLM
    if (draftMarkdown && draftMarkdown.trim()) {
      handleToggleEditorMode('preview');
      return;
    }

    // 2. Otherwise synthesize the actual First Draft via the backend Co-Pilot
    await handleSendMessage('Generate First Draft', 'generate_draft');
  };

  // Verify content authenticity & citation grounding
  const handleVerifyContent = async () => {
    if (!sessionId || !courseSlug || !draftMarkdown.trim()) return;
    setVerifyingContent(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/verify`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          draft_markdown: draftMarkdown,
          model_name: selectedModel || undefined,
          include_llm_critic: true
        })
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Content verification failed.');
      }
      const data = await res.json();
      setVerificationReport(data);
      setShowVerificationPanel(true);
    } catch (err) {
      console.error('Content verification error:', err);
      setErrorMsg(err.message || 'Failed to verify content.');
    } finally {
      setVerifyingContent(false);
    }
  };

  // Ask Co-Pilot to fix issues surfaced by the verification report
  const handleFixVerificationIssues = async () => {
    if (!verificationReport || sendingMessage) return;
    const parts = [];
    const orphans = verificationReport.orphan_citations || [];
    const unverifiedRefs = (verificationReport.references || []).filter((r) => r.status !== 'verified');
    const flaggedClaims = (verificationReport.claims || []).filter((c) => c.verdict === 'needs_review');
    const structural = verificationReport.structural_issues || [];

    if (orphans.length > 0) {
      parts.push(`Orphan inline citations missing from ## References: ${orphans.map((o) => o.raw).join('; ')}`);
    }
    if (unverifiedRefs.length > 0) {
      parts.push(`Unverified bibliography entries (replace with Crossref/OpenAlex-verified DOIs or remove): ${unverifiedRefs.map((r) => r.raw).join(' | ')}`);
    }
    if (flaggedClaims.length > 0) {
      parts.push(`Claims needing verification/correction: ${flaggedClaims.map((c) => `"${c.claim}" (${c.suggested_fix || c.evidence || 'verify source'})`).join(' | ')}`);
    }
    if (structural.length > 0) {
      parts.push(`Structural issues: ${structural.map((s) => s.message).join(' | ')}`);
    }
    if (parts.length === 0) return;

    const prompt = `Please audit and fix the following content authenticity issues in the draft without inventing unverified papers:\n- ${parts.join('\n- ')}`;
    await handleSendMessage(prompt);
  };

  // Compile PDF
  const handleCompilePdf = async () => {
    if (!sessionId || !courseSlug) return;
    setCompilingPdf(true);
    setErrorMsg(null);

    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/compile-pdf`, {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          title: title.trim() || undefined,
          author: userName || userEmail || undefined,
          draft_markdown: draftMarkdown || undefined
        })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'PDF compilation failed.');
      }

      const data = await res.json();
      setStudioStatus('completed');
      setPdfBlobName(data.pdf_blob_name);
      setPdfDownloadUrl(`${API_BASE}/api/course/assignment/${encodeURIComponent(sessionId)}/download/pdf`);
      if (onAssignmentUpdated) onAssignmentUpdated();
    } catch (err) {
      console.error('PDF compilation error:', err);
      setErrorMsg(err.message || 'Failed to compile PDF.');
    } finally {
      setCompilingPdf(false);
    }
  };

  const handleCopyDraft = () => {
    navigator.clipboard?.writeText?.(draftMarkdown || '').catch(() => {});
    setCopiedDraft(true);
    setTimeout(() => setCopiedDraft(false), 2000);
  };

  const handleCopyText = (key, text) => {
    navigator.clipboard?.writeText?.(text || '').catch(() => {});
    setCopiedMsgKey(key);
    setTimeout(() => {
      setCopiedMsgKey((prev) => (prev === key ? null : prev));
    }, 2000);
  };

  // Exit full-page preview on Escape key
  useEffect(() => {
    if (!isFullPagePreview) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setIsFullPagePreview(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isFullPagePreview]);

  const [previewStyle, setPreviewStyle] = useState('auto'); // 'auto' | 'notebook' | 'paper'

  const notebookContextText = `${title || ''} ${problemPrompt || ''} ${(chatHistory || []).map((m) => m.content || '').join(' ')}`;
  const detectedNotebook = isNotebookContent(draftMarkdown, notebookContextText);
  const showNotebookView = previewStyle === 'notebook' || (previewStyle === 'auto' && detectedNotebook);

  const handleColabNotebookChange = (updatedNbObj, syncedMarkdown) => {
    setNotebookJson(updatedNbObj);
    if (typeof syncedMarkdown === 'string') {
      setDraftMarkdown(syncedMarkdown);
      latestDraftRef.current = syncedMarkdown;
      if (draftStorageKey) {
        try {
          localStorage.setItem(draftStorageKey, JSON.stringify({
            content: syncedMarkdown,
            timestamp: Date.now()
          }));
        } catch (e) {}
      }
    }
  };

  const handleDownloadIpynb = async () => {
    if (!draftMarkdown.trim()) return;
    if (!sessionId || !courseSlug) {
      downloadDraftAsIpynb(draftMarkdown, title || 'assignment_notebook');
      return;
    }

    setCompilingIpynb(true);
    setErrorMsg(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/course/${encodeURIComponent(courseSlug)}/assignments/studio/${encodeURIComponent(sessionId)}/compile-ipynb`,
        {
          method: 'POST',
          headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            title: title.trim() || undefined,
            draft_markdown: draftMarkdown,
            execute: true
          })
        }
      );
      if (!res.ok) {
        throw new Error(`Notebook compile failed (${res.status})`);
      }
      const data = await res.json();
      setStudioStatus('completed');
      const dlUrl = `${API_BASE}/api/course/assignment/${encodeURIComponent(sessionId)}/download/ipynb`;
      setIpynbDownloadUrl(dlUrl);
      if (onAssignmentUpdated) onAssignmentUpdated();

      if (data.notebook_json) {
        downloadIpynbObject(data.notebook_json, data.ipynb_filename || title || 'assignment_notebook');
      } else {
        downloadDraftAsIpynb(draftMarkdown, title || 'assignment_notebook');
      }
    } catch (err) {
      console.warn('Backend .ipynb execution failed, falling back to local export:', err);
      downloadDraftAsIpynb(draftMarkdown, title || 'assignment_notebook');
    } finally {
      setCompilingIpynb(false);
    }
  };

  const renderNotebookCellsView = (compact = false) => (
    <ColabNotebookEditor
      courseSlug={courseSlug}
      sessionId={sessionId}
      title={title || 'Assignment_Notebook'}
      draftMarkdown={draftMarkdown}
      notebookJson={notebookJson}
      selectedModel={selectedModel}
      userEmail={userEmail}
      userName={userName}
      compact={compact}
      palette={palette}
      onNotebookChange={handleColabNotebookChange}
      onSubmittedToLms={() => {
        if (onAssignmentUpdated) onAssignmentUpdated();
      }}
    />
  );

  // Status Chip helper
  const getStatusChip = () => {
    switch (studioStatus) {
      case 'completed':
        return <Chip icon={<CheckCircle2 size={13} />} label="Completed & Compiled" size="small" sx={{ bgcolor: 'rgba(16, 185, 129, 0.12)', color: '#047857', fontWeight: 700 }} />;
      case 'drafting':
      case 'refining':
        return <Chip icon={<Edit3 size={13} />} label="Drafting & Iterating" size="small" sx={{ bgcolor: 'rgba(147, 51, 234, 0.12)', color: '#7e22ce', fontWeight: 700 }} />;
      default:
        return <Chip icon={<Clock size={13} />} label="Discussing & Scoping" size="small" sx={{ bgcolor: 'rgba(245, 158, 11, 0.12)', color: '#b45309', fontWeight: 700 }} />;
    }
  };

  // Render initial setup screen if session not started yet
  if (!sessionId) {
    return (
      <Box sx={{ width: '100%', maxWidth: 900, mx: 'auto', p: 3 }}>
        <Button
          startIcon={<ArrowLeft size={16} />}
          onClick={handleBackOrClose}
          sx={{ mb: 3, textTransform: 'none', color: palette.textSecondary, fontWeight: 600 }}
        >
          Back to Assignments
        </Button>

        <Paper
          elevation={0}
          sx={{
            p: 4,
            borderRadius: 3,
            border: `1px solid ${palette.cardBorder}`,
            bgcolor: palette.cardBg
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1 }}>
            <Chip
              icon={<Sparkles size={14} color="#7e22ce" />}
              label="Interactive Co-Pilot"
              size="small"
              sx={{ bgcolor: 'rgba(147, 51, 234, 0.1)', color: '#7e22ce', fontWeight: 700 }}
            />
            <Typography variant="body2" sx={{ color: palette.textSecondary }}>
              Research & Theory Problem Studio
            </Typography>
          </Box>

          <Typography variant="h5" sx={{ fontWeight: 800, color: palette.textPrimary, mb: 1.5 }}>
            Co-Create Grounded Assignment & Research Solutions
          </Typography>

          <Typography variant="body2" sx={{ color: palette.textSecondary, mb: 3 }}>
            Paste any free-text question, essay prompt, or theoretical problem statement. The Co-Pilot will discuss scope with you,
            triangulate knowledge from <strong>{courseName}</strong> lecture cues, summaries, and slides, and iteratively compile a publication-grade PDF.
          </Typography>

          {hasRestoredDraft && (
            <Box
              sx={{
                mb: 3,
                p: 2,
                borderRadius: 2,
                bgcolor: 'rgba(59, 130, 246, 0.08)',
                border: '1px solid rgba(59, 130, 246, 0.25)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 2,
                flexWrap: 'wrap'
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Clock size={16} color="#2563eb" />
                <Typography variant="body2" sx={{ color: '#1d4ed8', fontWeight: 600 }}>
                  Restored unsaved problem prompt from your previous tab/session.
                </Typography>
              </Box>
              <Button
                size="small"
                onClick={handleClearDraftSetup}
                sx={{ textTransform: 'none', color: '#1d4ed8', fontWeight: 700, fontSize: '0.78rem' }}
              >
                Clear & Start Fresh
              </Button>
            </Box>
          )}

          {errorMsg && (
            <Alert severity="error" sx={{ mb: 3, borderRadius: 2 }}>
              {errorMsg}
            </Alert>
          )}

          <form onSubmit={handleStartSession}>
            <TextField
              fullWidth
              label="Assignment Title (Optional)"
              placeholder="e.g. Comparative Analysis of Attention Mechanisms"
              value={title}
              onChange={(e) => handleTitleChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  if (problemPrompt.trim() && !sendingMessage) {
                    handleStartSession(e);
                  }
                }
              }}
              sx={{ mb: 2.5 }}
              size="small"
            />

            <TextField
              fullWidth
              multiline
              rows={5}
              required
              label="Problem Statement / Question / Prompt"
              placeholder="Paste or type the problem statement, essay question, or research task here... (e.g. Compare Bahdanau vs Luong attention mechanisms, derive their mathematical formulations, and analyze computational complexity based on course lectures)"
              value={problemPrompt}
              onChange={(e) => handlePromptChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  if (problemPrompt.trim() && !sendingMessage) {
                    handleStartSession(e);
                  }
                }
              }}
              sx={{ mb: 2.5 }}
            />

            <Box sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.8 }}>
                <Typography variant="caption" sx={{ fontWeight: 700, color: palette.textSecondary, display: 'flex', alignItems: 'center', gap: 0.8 }}>
                  <Cpu size={14} /> AI Model (Discovered dynamically via Redis):
                </Typography>
                <Tooltip title="Refresh available models from Gemini & Groq">
                  <IconButton
                    size="small"
                    aria-label="Refresh available models"
                    onClick={() => fetchAvailableModels(true)}
                    disabled={refreshingModels}
                    sx={{ p: 0.5, color: palette.textSecondary }}
                  >
                    {refreshingModels ? <CircularProgress size={13} /> : <RefreshCw size={13} />}
                  </IconButton>
                </Tooltip>
              </Box>
              <FormControl fullWidth size="small">
                <Select
                  value={selectedModel || (availableModels[0]?.id || 'gemini-4-hydrogen')}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  sx={{ borderRadius: 2 }}
                >
                  {availableModels.map((m) => (
                    <MenuItem key={m.id} value={m.id}>
                      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', gap: 2 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                          <Typography variant="body2" sx={{ fontWeight: 600 }}>
                            {m.displayName || m.id}
                          </Typography>
                          {m.isRecommended && (
                            <Chip label="Recommended" size="small" color="primary" sx={{ height: 20, fontSize: '0.68rem', fontWeight: 700 }} />
                          )}
                        </Box>
                        <Typography variant="caption" sx={{ color: palette.textSecondary }}>
                          {m.provider} &bull; {(m.contextWindow / 1024).toFixed(0)}k context
                        </Typography>
                      </Box>
                    </MenuItem>
                  ))}
                  {availableModels.length === 0 && (
                    <MenuItem value={selectedModel || 'gemini-4-hydrogen'}>
                      {selectedModel || 'Gemini 4 Hydrogen (Recommended)'}
                    </MenuItem>
                  )}
                </Select>
              </FormControl>
            </Box>

            <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1.5 }}>
              <Button onClick={handleBackOrClose} sx={{ textTransform: 'none', color: palette.textSecondary }}>
                Cancel
              </Button>
              <Button
                type="submit"
                variant="contained"
                disabled={sendingMessage || !problemPrompt.trim()}
                startIcon={sendingMessage ? <CircularProgress size={16} color="inherit" /> : <Sparkles size={16} />}
                sx={{
                  textTransform: 'none',
                  fontWeight: 700,
                  bgcolor: palette.primary,
                  px: 3
                }}
              >
                {sendingMessage ? 'Initializing Studio...' : 'Launch Studio Co-Pilot'}
              </Button>
            </Box>
          </form>
        </Paper>
      </Box>
    );
  }

  return (
    <Box sx={{ width: '100%', height: 'calc(100vh - 120px)', minHeight: 650, display: 'flex', flexDirection: 'column' }}>
      {/* TOP ACTION BAR */}
      <Paper
        elevation={0}
        sx={{
          px: 3,
          py: 1.5,
          borderBottom: `1px solid ${palette.cardBorder}`,
          bgcolor: palette.cardBg,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 2
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <Button
            size="small"
            startIcon={<ArrowLeft size={16} />}
            onClick={handleBackOrClose}
            sx={{ textTransform: 'none', color: palette.textSecondary, fontWeight: 600 }}
          >
            Assignments
          </Button>
          <Divider orientation="vertical" flexItem sx={{ height: 24, my: 'auto' }} />
          <Box>
            <Typography variant="subtitle1" sx={{ fontWeight: 800, color: palette.textPrimary, lineHeight: 1.2 }}>
              {title || 'Assignment Studio'}
            </Typography>
            <Typography variant="caption" sx={{ color: palette.textSecondary }}>
              Course: <strong>{courseName}</strong> &bull; {getStatusChip()}
            </Typography>
          </Box>
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          {/* Dynamic Model Selector in active studio */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <FormControl size="small" sx={{ minWidth: 190 }}>
              <Select
                size="small"
                value={selectedModel || (availableModels[0]?.id || 'gemini-4-hydrogen')}
                onChange={(e) => setSelectedModel(e.target.value)}
                sx={{
                  height: 32,
                  fontSize: '0.78rem',
                  fontWeight: 600,
                  borderRadius: 2,
                  bgcolor: 'rgba(0,0,0,0.03)'
                }}
              >
                {availableModels.map((m) => (
                  <MenuItem key={m.id} value={m.id} sx={{ fontSize: '0.8rem' }}>
                    {m.displayName || m.id}
                  </MenuItem>
                ))}
                {availableModels.length === 0 && (
                  <MenuItem value={selectedModel || 'gemini-4-hydrogen'} sx={{ fontSize: '0.8rem' }}>
                    {selectedModel || 'Gemini 4 Hydrogen (Recommended)'}
                  </MenuItem>
                )}
              </Select>
            </FormControl>
            <Tooltip title="Refresh available models">
              <IconButton
                size="small"
                aria-label="Refresh available models"
                onClick={() => fetchAvailableModels(true)}
                disabled={refreshingModels}
                sx={{ color: palette.textSecondary }}
              >
                {refreshingModels ? <CircularProgress size={14} /> : <RefreshCw size={14} />}
              </IconButton>
            </Tooltip>
          </Box>

          {/* Preview / Split / Edit Toggle */}
          <Box sx={{ bgcolor: 'rgba(0,0,0,0.04)', borderRadius: 2, p: 0.5, display: 'flex', gap: 0.5 }}>
            <Button
              size="small"
              startIcon={<Eye size={14} />}
              onClick={() => handleToggleEditorMode('preview')}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.78rem',
                borderRadius: 1.5,
                bgcolor: editorMode === 'preview' ? palette.cardBg : 'transparent',
                color: editorMode === 'preview' ? palette.primary : palette.textSecondary,
                boxShadow: editorMode === 'preview' ? 1 : 0
              }}
            >
              Preview
            </Button>
            <Button
              size="small"
              startIcon={<Columns size={14} />}
              onClick={() => handleToggleEditorMode('split')}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.78rem',
                borderRadius: 1.5,
                bgcolor: editorMode === 'split' ? palette.cardBg : 'transparent',
                color: editorMode === 'split' ? palette.primary : palette.textSecondary,
                boxShadow: editorMode === 'split' ? 1 : 0
              }}
            >
              Split
            </Button>
            <Button
              size="small"
              startIcon={<Edit3 size={14} />}
              onClick={() => handleToggleEditorMode('edit')}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.78rem',
                borderRadius: 1.5,
                bgcolor: editorMode === 'edit' ? palette.cardBg : 'transparent',
                color: editorMode === 'edit' ? palette.primary : palette.textSecondary,
                boxShadow: editorMode === 'edit' ? 1 : 0
              }}
            >
              Edit Raw {savingDraft && '...'}
            </Button>
          </Box>

          {/* Auto-save Status Badge */}
          {draftMarkdown && (
            <Tooltip title="All revisions and discussions are continuously saved to your browser and synced with PostgreSQL.">
              <Chip
                size="small"
                icon={<CheckCircle2 size={12} color={savingDraft ? "#b45309" : "#059669"} />}
                label={savingDraft ? "Saving..." : "All changes saved"}
                sx={{
                  height: 26,
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  bgcolor: savingDraft ? 'rgba(245, 158, 11, 0.12)' : 'rgba(16, 185, 129, 0.1)',
                  color: savingDraft ? '#b45309' : '#047857'
                }}
              />
            </Tooltip>
          )}

          <Tooltip title="Copy full markdown draft">
            <IconButton size="small" aria-label="Copy full markdown draft" onClick={handleCopyDraft} sx={{ color: palette.textSecondary }}>
              {copiedDraft ? <Check size={16} color="#059669" /> : <Copy size={16} />}
            </IconButton>
          </Tooltip>

          {/* Compile & Download .ipynb button when notebook content is detected or notebook view is active */}
          {draftMarkdown.trim() && (showNotebookView || detectedNotebook) && (
            <Button
              variant="contained"
              size="small"
              disabled={compilingIpynb}
              startIcon={compilingIpynb ? <CircularProgress size={14} color="inherit" /> : <Download size={14} />}
              onClick={handleDownloadIpynb}
              aria-label="Download Jupyter Notebook"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                bgcolor: '#059669',
                '&:hover': { bgcolor: '#047857' },
                px: 2
              }}
            >
              {compilingIpynb ? 'Executing & Building .ipynb...' : 'Download .ipynb'}
            </Button>
          )}

          {/* Download PDF button if compiled */}
          {pdfDownloadUrl && (
            <Button
              variant="outlined"
              size="small"
              startIcon={<Download size={14} />}
              href={pdfDownloadUrl}
              target="_blank"
              download
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                color: '#047857',
                borderColor: '#10b981'
              }}
            >
              Download PDF
            </Button>
          )}

          {/* Verify Content Button */}
          {draftMarkdown.trim() && (
            <Button
              variant="outlined"
              size="small"
              disabled={verifyingContent || !draftMarkdown.trim()}
              onClick={handleVerifyContent}
              startIcon={verifyingContent ? <CircularProgress size={14} color="inherit" /> : <ShieldCheck size={14} />}
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                color: '#0f766e',
                borderColor: '#14b8a6'
              }}
            >
              {verifyingContent ? 'Verifying...' : 'Verify Content'}
            </Button>
          )}

          {/* Compile PDF Button */}
          <Button
            variant={(showNotebookView || detectedNotebook) ? 'outlined' : 'contained'}
            size="small"
            disabled={compilingPdf || !draftMarkdown.trim()}
            onClick={handleCompilePdf}
            startIcon={compilingPdf ? <CircularProgress size={14} color="inherit" /> : <FileText size={14} />}
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              ...((showNotebookView || detectedNotebook)
                ? { color: palette.primary, borderColor: palette.primary }
                : { bgcolor: palette.primary }),
              px: 2
            }}
          >
            {compilingPdf ? 'Compiling PDF...' : 'Compile to PDF'}
          </Button>
        </Box>
      </Paper>

      {/* SPLIT STUDIO WORKSPACE */}
      {errorMsg && (
        <Alert severity="error" onClose={() => setErrorMsg(null)} sx={{ mx: 2, mt: 1, flexShrink: 0 }}>
          {errorMsg}
        </Alert>
      )}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: { xs: 'column', md: 'row' }, overflow: { xs: 'auto', md: 'hidden' } }}>
        {/* LEFT PANE: INTERACTIVE CO-PILOT (45%, hidden in Full-Page Preview) */}
        {!isFullPagePreview && (
        <Box
          data-testid="studio-chat-pane"
          sx={{
            width: { xs: '100%', md: '45%' },
            borderRight: `1px solid ${palette.cardBorder}`,
            display: 'flex',
            flexDirection: 'column',
            bgcolor: palette.cardBg
          }}
        >
          {/* Co-Pilot Header */}
          <Box sx={{ p: 2, borderBottom: `1px solid ${palette.cardBorder}`, bgcolor: 'rgba(59, 130, 246, 0.03)', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Sparkles size={16} color="#2563eb" />
              <Typography variant="subtitle2" sx={{ fontWeight: 800, color: palette.textPrimary }}>
                Studio Co-Pilot
              </Typography>
            </Box>
            {citations.length > 0 && (
              <Chip
                icon={<BookOpen size={12} />}
                label={`${citations.length} Grounded References`}
                size="small"
                sx={{ fontSize: '0.72rem', height: 22 }}
              />
            )}
          </Box>

          {/* Chat message thread */}
          <Box sx={{ flex: 1, overflowY: 'auto', p: 2.5, display: 'flex', flexDirection: 'column', gap: 2 }}>
            {studioStatus === 'awaiting_approval' && (
              <Alert
                severity="warning"
                icon={<Sparkles size={16} />}
                action={
                  <Button
                    variant="contained"
                    size="small"
                    color="warning"
                    onClick={() => handleApproveAndExecute()}
                    disabled={isExecutingApproved}
                    startIcon={isExecutingApproved ? <CircularProgress size={14} color="inherit" /> : <Play size={14} />}
                    sx={{ textTransform: 'none', fontWeight: 800, borderRadius: 1.5 }}
                  >
                    {isExecutingApproved ? 'Executing...' : 'Approve & Execute Now'}
                  </Button>
                }
                sx={{ mb: 1, borderRadius: 2 }}
              >
                <strong>Awaiting Your Go-Ahead:</strong> The AI parsed this assignment and mapped lecture references. Review the extracted questions below or click <strong>Approve & Execute Now</strong> to run the code in the sandbox.
              </Alert>
            )}
            {chatHistory.map((msg, idx) => {
              const isUser = msg.role === 'user';
              const msgId = msg.message_id || msg.messageId || `msg_${idx + 1}`;
              const displayId = `#${idx + 1} · ${msgId}`;
              const copyContentKey = `content:${msgId}:${idx}`;
              const copyIdKey = `id:${msgId}:${idx}`;
              return (
                <Box
                  key={msg.message_id || idx}
                  sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: isUser ? 'flex-end' : 'flex-start'
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.5, px: 1, flexWrap: 'wrap' }}>
                    <Typography variant="caption" sx={{ color: palette.textSecondary, fontWeight: 700 }}>
                      {isUser ? 'You' : 'Co-Pilot'}
                    </Typography>
                    <Tooltip title={copiedMsgKey === copyIdKey ? 'Copied ID!' : 'Click to copy message ID'}>
                      <Chip
                        size="small"
                        data-testid="chat-message-id"
                        label={copiedMsgKey === copyIdKey ? `Copied ${msgId}` : displayId}
                        onClick={() => handleCopyText(copyIdKey, msgId)}
                        sx={{
                          height: 18,
                          fontSize: '0.65rem',
                          fontFamily: 'Consolas, Monaco, monospace',
                          bgcolor: 'rgba(15, 23, 42, 0.06)',
                          color: palette.textSecondary,
                          cursor: 'pointer'
                        }}
                      />
                    </Tooltip>
                    <Tooltip title={copiedMsgKey === copyContentKey ? 'Copied message!' : 'Copy message'}>
                      <IconButton
                        size="small"
                        aria-label={`Copy ${isUser ? 'user' : 'AI'} message ${idx + 1}`}
                        data-testid="copy-chat-message-btn"
                        onClick={() => handleCopyText(copyContentKey, msg.content || '')}
                        sx={{ p: 0.35, color: palette.textSecondary }}
                      >
                        {copiedMsgKey === copyContentKey ? <Check size={13} color="#059669" /> : <Copy size={13} />}
                      </IconButton>
                    </Tooltip>
                    {!isUser && (
                      <ResponseTimeBadge
                        model={msg.model || msg.model_used || selectedModel}
                        generatedAt={msg.generated_at || msg.timestamp}
                        ms={msg.response_time_ms || msg.responseTimeMs}
                        requestId={msg.request_id || msg.requestId}
                      />
                    )}
                  </Box>
                  <Paper
                    elevation={0}
                    sx={{
                      p: 2,
                      maxWidth: '90%',
                      borderRadius: 2.5,
                      bgcolor: isUser ? palette.primary : 'rgba(0,0,0,0.03)',
                      color: isUser ? '#ffffff' : palette.textPrimary,
                      border: isUser ? 'none' : `1px solid ${palette.cardBorder}`,
                      fontSize: '0.88rem',
                      lineHeight: 1.55
                    }}
                  >
                    {isUser ? (
                      <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                        {msg.content}
                      </Typography>
                    ) : (
                      <Box sx={{ '& p': { m: 0, mb: 1 }, '& p:last-child': { mb: 0 }, '& ul, & ol': { pl: 2, m: 0 } }}>
                        <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                          {msg.content}
                        </ReactMarkdown>
                      </Box>
                    )}
                  </Paper>
                </Box>
              );
            })}

            {sendingMessage && (
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, p: 1.5 }}>
                <CircularProgress size={16} />
                <Typography variant="caption" sx={{ color: palette.textSecondary }}>
                  Co-Pilot is researching course materials and formulating response...
                </Typography>
              </Box>
            )}

            <div ref={chatBottomRef} />
          </Box>

          {/* Quick Action Suggestion Chips */}
          <Box sx={{ px: 2, py: 1, borderTop: `1px solid ${palette.cardBorder}`, display: 'flex', gap: 1, overflowX: 'auto', bgcolor: 'rgba(0,0,0,0.01)' }}>
            {!draftMarkdown ? (
              <Chip
                icon={<Eye size={12} color="#ffffff" />}
                label="Preview Document"
                size="small"
                onClick={handleTriggerPreview}
                sx={{ bgcolor: palette.primary, color: '#fff', fontWeight: 700, cursor: 'pointer' }}
              />
            ) : (
              <>
                <Chip
                  label="Expand derivations"
                  size="small"
                  onClick={() => handleSendMessage('Please expand the mathematical derivations step-by-step.')}
                  sx={{ cursor: 'pointer', fontSize: '0.75rem' }}
                />
                <Chip
                  label="Add complexity table"
                  size="small"
                  onClick={() => handleSendMessage('Add a structured markdown comparison table for computational complexity.')}
                  sx={{ cursor: 'pointer', fontSize: '0.75rem' }}
                />
                <Chip
                  label="Formal academic tone"
                  size="small"
                  onClick={() => handleSendMessage('Refine the tone to be formal, scholarly, and publication-ready.')}
                  sx={{ cursor: 'pointer', fontSize: '0.75rem' }}
                />
              </>
            )}
          </Box>

          {/* Chat input box */}
          <Box sx={{ p: 2, borderTop: `1px solid ${palette.cardBorder}` }}>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <TextField
                fullWidth
                multiline
                maxRows={4}
                size="small"
                placeholder={draftMarkdown ? "Ask Co-Pilot to refine or expand draft... (Enter to send, Shift+Enter for newline)" : "Discuss scope or type 'Generate First Draft'... (Enter to send, Shift+Enter for newline)"}
                value={messageInput}
                onChange={(e) => handleMessageInputChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    if (!sendingMessage && messageInput.trim()) {
                      handleSendMessage();
                    }
                  }
                }}
              />
              <IconButton
                color="primary"
                aria-label="Send message to Studio Co-Pilot"
                disabled={sendingMessage || !messageInput.trim()}
                onClick={() => handleSendMessage()}
                sx={{
                  bgcolor: palette.primary,
                  color: '#fff',
                  borderRadius: 2,
                  '&:hover': { bgcolor: palette.primary },
                  '&.Mui-disabled': { bgcolor: 'rgba(0,0,0,0.08)', color: 'rgba(0,0,0,0.2)' }
                }}
              >
                <Send size={18} />
              </IconButton>
            </Box>
          </Box>
        </Box>
        )}

        {/* RIGHT PANE: LIVE ACADEMIC DRAFT (55% split, or 100% in Full-Page Preview) */}
        <Box
          data-testid="studio-preview-pane"
          sx={{
            width: isFullPagePreview ? '100%' : { xs: '100%', md: '55%' },
            display: 'flex',
            flexDirection: 'column',
            bgcolor: '#f8fafc',
            overflow: 'hidden'
          }}
        >
          {/* Draft Toolbar */}
          <Box sx={{ p: 2, borderBottom: `1px solid ${palette.cardBorder}`, bgcolor: palette.cardBg, display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <FileCode size={16} color="#475569" />
              <Typography variant="subtitle2" sx={{ fontWeight: 800, color: palette.textPrimary }}>
                {editorMode === 'preview'
                  ? (showNotebookView ? 'Rendered Jupyter Notebook (.ipynb)' : 'Rendered Academic Document')
                  : editorMode === 'split'
                    ? 'Side-by-Side Live Editor & Preview'
                    : 'Raw Markdown Editor'}
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
              {draftMarkdown.trim() && editorMode !== 'edit' && (
                <Box sx={{ bgcolor: 'rgba(0,0,0,0.04)', borderRadius: 1.5, p: 0.3, display: 'inline-flex', gap: 0.3 }}>
                  <Button
                    size="small"
                    onClick={() => setPreviewStyle('notebook')}
                    sx={{
                      minWidth: 0,
                      px: 1.2,
                      py: 0.25,
                      textTransform: 'none',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: 1,
                      bgcolor: showNotebookView ? palette.cardBg : 'transparent',
                      color: showNotebookView ? palette.primary : palette.textSecondary,
                      boxShadow: showNotebookView ? 1 : 0
                    }}
                  >
                    Notebook
                  </Button>
                  <Button
                    size="small"
                    onClick={() => setPreviewStyle('paper')}
                    sx={{
                      minWidth: 0,
                      px: 1.2,
                      py: 0.25,
                      textTransform: 'none',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: 1,
                      bgcolor: !showNotebookView ? palette.cardBg : 'transparent',
                      color: !showNotebookView ? palette.primary : palette.textSecondary,
                      boxShadow: !showNotebookView ? 1 : 0
                    }}
                  >
                    Paper
                  </Button>
                </Box>
              )}
              <Typography variant="caption" sx={{ color: palette.textSecondary }}>
                {showNotebookView ? 'Markdown Cells • Python Code • .ipynb Export' : 'LaTeX Math ($...$) • Markdown Tables • Real-time Sync'}
              </Typography>
              <Tooltip title={isFullPagePreview ? 'Exit full-page preview (Esc)' : 'Expand preview to full page'}>
                <Button
                  size="small"
                  variant={isFullPagePreview ? 'contained' : 'outlined'}
                  aria-label="Toggle full-page preview"
                  onClick={() => setIsFullPagePreview((v) => !v)}
                  startIcon={isFullPagePreview ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                  sx={{
                    textTransform: 'none',
                    fontSize: '0.74rem',
                    fontWeight: 700,
                    px: 1.25,
                    py: 0.35,
                    ...(isFullPagePreview ? { bgcolor: palette.primary } : { color: palette.textPrimary, borderColor: palette.cardBorder })
                  }}
                >
                  {isFullPagePreview ? 'Exit Full Page' : 'Full Page'}
                </Button>
              </Tooltip>
            </Box>
          </Box>

          {/* Content Authenticity & Verification Panel */}
          {showVerificationPanel && verificationReport && (
            <Paper
              elevation={0}
              data-testid="verification-report-panel"
              sx={{
                mx: 2,
                mt: 2,
                p: 2,
                borderRadius: 2,
                border: `1px solid ${
                  verificationReport.overall_status === 'verified'
                    ? '#86efac'
                    : verificationReport.overall_status === 'warnings'
                      ? '#fde68a'
                      : '#fca5a5'
                }`,
                bgcolor:
                  verificationReport.overall_status === 'verified'
                    ? '#f0fdf4'
                    : verificationReport.overall_status === 'warnings'
                      ? '#fffbeb'
                      : '#fef2f2',
                maxHeight: 280,
                overflowY: 'auto'
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1, gap: 1, flexWrap: 'wrap' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {verificationReport.overall_status === 'verified'
                    ? <ShieldCheck size={16} color="#15803d" />
                    : <AlertTriangle size={16} color={verificationReport.overall_status === 'warnings' ? '#b45309' : '#b91c1c'} />}
                  <Typography variant="subtitle2" sx={{ fontWeight: 800 }}>
                    Content Authenticity Audit &bull; Score: {verificationReport.authenticity_score}/100
                  </Typography>
                  <Chip
                    size="small"
                    label={
                      verificationReport.overall_status === 'verified'
                        ? 'Verified'
                        : verificationReport.overall_status === 'warnings'
                          ? 'Warnings'
                          : 'Issues Found'
                    }
                    color={
                      verificationReport.overall_status === 'verified'
                        ? 'success'
                        : verificationReport.overall_status === 'warnings'
                          ? 'warning'
                          : 'error'
                    }
                    sx={{ height: 20, fontSize: '0.7rem', fontWeight: 700 }}
                  />
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {verificationReport.overall_status !== 'verified' && (
                    <Button
                      size="small"
                      variant="contained"
                      disabled={sendingMessage}
                      onClick={handleFixVerificationIssues}
                      sx={{ textTransform: 'none', fontWeight: 700, fontSize: '0.72rem', py: 0.3, bgcolor: '#b45309', '&:hover': { bgcolor: '#92400e' } }}
                    >
                      Ask Co-Pilot to Fix Issues
                    </Button>
                  )}
                  <IconButton size="small" aria-label="Close verification report" onClick={() => setShowVerificationPanel(false)}>
                    <X size={14} />
                  </IconButton>
                </Box>
              </Box>

              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 1.5 }}>
                <Chip size="small" variant="outlined" label={`Verified Refs: ${verificationReport.summary?.verified_references_count ?? 0}/${verificationReport.summary?.references_count ?? 0}`} sx={{ fontSize: '0.7rem', height: 22 }} />
                <Chip size="small" variant="outlined" label={`Orphan Citations: ${verificationReport.summary?.orphan_citations_count ?? 0}`} sx={{ fontSize: '0.7rem', height: 22 }} />
                <Chip size="small" variant="outlined" label={`Flagged Claims: ${verificationReport.summary?.flagged_claims_count ?? 0}/${verificationReport.summary?.total_claims_checked ?? 0}`} sx={{ fontSize: '0.7rem', height: 22 }} />
              </Box>

              {(verificationReport.orphan_citations || []).length > 0 && (
                <Box sx={{ mb: 1 }}>
                  <Typography variant="caption" sx={{ fontWeight: 800, color: '#991b1b', display: 'block' }}>
                    Orphan Inline Citations (missing from ## References):
                  </Typography>
                  <Typography variant="caption" sx={{ color: '#7f1d1d' }}>
                    {verificationReport.orphan_citations.map((c) => c.raw).join(', ')}
                  </Typography>
                </Box>
              )}

              {(verificationReport.references || []).length > 0 && (
                <Box sx={{ mb: 1 }}>
                  <Typography variant="caption" sx={{ fontWeight: 800, display: 'block', mb: 0.4 }}>
                    Bibliography Verification (Crossref / OpenAlex):
                  </Typography>
                  {verificationReport.references.map((r, rIdx) => (
                    <Box key={rIdx} sx={{ display: 'flex', alignItems: 'center', gap: 0.8, mb: 0.3, flexWrap: 'wrap' }}>
                      <Chip
                        size="small"
                        label={r.status === 'verified' ? 'Verified' : 'Unverified'}
                        color={r.status === 'verified' ? 'success' : 'error'}
                        sx={{ height: 18, fontSize: '0.65rem', fontWeight: 700 }}
                      />
                      <Typography variant="caption" sx={{ color: palette.textPrimary }}>
                        {r.matched_title || r.title_hint || r.raw} {r.matched_year || r.year ? `(${r.matched_year || r.year})` : ''}
                      </Typography>
                      {isSafeExternalUrl(r.verified_url) && (
                        <a href={r.verified_url} target="_blank" rel="noopener noreferrer" style={{ display: 'inline-flex', alignItems: 'center', fontSize: '0.7rem', color: '#2563eb' }}>
                          DOI <ExternalLink size={11} style={{ marginLeft: 2 }} />
                        </a>
                      )}
                    </Box>
                  ))}
                </Box>
              )}

              {(verificationReport.claims || []).length > 0 && (
                <Box>
                  <Typography variant="caption" sx={{ fontWeight: 800, display: 'block', mb: 0.4 }}>
                    Claim Faithfulness Audit:
                  </Typography>
                  {verificationReport.claims.map((c, cIdx) => (
                    <Box key={cIdx} sx={{ mb: 0.5, pl: 1, borderLeft: `2px solid ${c.verdict === 'needs_review' ? '#ef4444' : '#10b981'}` }}>
                      <Typography variant="caption" sx={{ fontWeight: 700, display: 'block', color: palette.textPrimary }}>
                        [{c.verdict.replace('_', ' ')}] {c.claim}
                      </Typography>
                      {(c.suggested_fix || c.evidence) && (
                        <Typography variant="caption" sx={{ color: palette.textSecondary, display: 'block' }}>
                          {c.verdict === 'needs_review' && c.suggested_fix ? `Suggested fix: ${c.suggested_fix}` : c.evidence}
                        </Typography>
                      )}
                    </Box>
                  ))}
                </Box>
              )}
            </Paper>
          )}

          {/* Draft Content Area */}
          <Box sx={{ flex: 1, overflowY: 'auto', p: editorMode === 'split' ? 2.5 : 4 }}>
            {!draftMarkdown.trim() ? (
              <Paper
                elevation={0}
                sx={{
                  p: 5,
                  borderRadius: 3,
                  textAlign: 'center',
                  border: `2px dashed ${palette.cardBorder}`,
                  bgcolor: palette.cardBg,
                  maxWidth: 550,
                  mx: 'auto',
                  mt: 8
                }}
              >
                <Eye size={36} color="#2563eb" style={{ margin: '0 auto 16px' }} />
                <Typography variant="h6" sx={{ fontWeight: 800, color: palette.textPrimary, mb: 1 }}>
                  Live Document Preview
                </Typography>
                <Typography variant="body2" sx={{ color: palette.textSecondary, mb: 3 }}>
                  Click <strong>"Preview"</strong> to render and review the course-grounded academic document, derivations, and solutions.
                </Typography>
                <Button
                  variant="contained"
                  disabled={sendingMessage}
                  onClick={handleTriggerPreview}
                  startIcon={sendingMessage ? <CircularProgress size={16} color="inherit" /> : <Eye size={16} />}
                  sx={{ textTransform: 'none', fontWeight: 700, bgcolor: palette.primary, px: 3, py: 1 }}
                >
                  {sendingMessage ? 'Generating Preview...' : 'Preview'}
                </Button>
              </Paper>
            ) : editorMode === 'edit' ? (
              <TextField
                fullWidth
                multiline
                rows={28}
                value={draftMarkdown}
                onChange={handleManualDraftChange}
                onBlur={() => {
                  if (draftMarkdown && sessionId) {
                    flushDraftSave(draftMarkdown);
                  }
                }}
                placeholder="Markdown and LaTeX math content..."
                sx={{
                  bgcolor: palette.cardBg,
                  borderRadius: 2,
                  '& .MuiInputBase-input': {
                    fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                    fontSize: '0.88rem',
                    lineHeight: 1.6
                  }
                }}
              />
            ) : editorMode === 'split' ? (
              <Box sx={{ display: 'flex', flexDirection: { xs: 'column', md: 'row' }, gap: 2.5, alignItems: 'flex-start', width: '100%' }}>
                <Box sx={{ width: { xs: '100%', md: '50%' } }}>
                  <Typography variant="caption" sx={{ fontWeight: 700, color: palette.textSecondary, mb: 1, display: 'block' }}>
                    MARKDOWN SOURCE (LIVE EDITING)
                  </Typography>
                  <TextField
                    fullWidth
                    multiline
                    rows={26}
                    value={draftMarkdown}
                    onChange={handleManualDraftChange}
                    onBlur={() => {
                      if (draftMarkdown && sessionId) {
                        flushDraftSave(draftMarkdown);
                      }
                    }}
                    placeholder="Markdown content..."
                    sx={{
                      bgcolor: palette.cardBg,
                      borderRadius: 2,
                      '& .MuiInputBase-input': {
                        fontFamily: 'Consolas, Monaco, "Courier New", monospace',
                        fontSize: '0.86rem',
                        lineHeight: 1.6
                      }
                    }}
                  />
                </Box>
                <Box sx={{ width: '50%' }}>
                  <Typography variant="caption" sx={{ fontWeight: 700, color: palette.textSecondary, mb: 1, display: 'block' }}>
                    {showNotebookView ? 'LIVE NOTEBOOK PREVIEW' : 'LIVE PREVIEW'}
                  </Typography>
                  {showNotebookView ? (
                    <Box sx={{ maxHeight: 'calc(100vh - 240px)', overflowY: 'auto', pr: 0.5 }}>
                      {renderNotebookCellsView(true)}
                    </Box>
                  ) : (
                    <Paper
                      elevation={0}
                      sx={{
                        p: 3,
                        borderRadius: 2,
                        border: `1px solid ${palette.cardBorder}`,
                        bgcolor: palette.cardBg,
                        fontFamily: '"Times New Roman", Times, Georgia, serif',
                        color: '#0f172a',
                        lineHeight: 1.65,
                        maxHeight: 'calc(100vh - 240px)',
                        overflowY: 'auto',
                        '& h1': { fontSize: '1.45rem', fontWeight: 800, borderBottom: '2px solid #0f172a', pb: 0.5, mb: 1.5, mt: 0.5 },
                        '& h2': { fontSize: '1.15rem', fontWeight: 700, borderBottom: '1px solid #cbd5e1', pb: 0.5, mt: 2, mb: 1, color: '#1e40af' },
                        '& h3': { fontSize: '1rem', fontWeight: 700, mt: 1.5, mb: 0.8, color: '#0f172a' },
                        '& p': { fontSize: '0.92rem', mb: 1.4, textAlign: 'justify' },
                        '& table': { width: '100%', borderCollapse: 'collapse', my: 2, fontSize: '0.82rem' },
                        '& th, & td': { border: '1px solid #cbd5e1', p: '6px 10px', textAlign: 'left' },
                        '& th': { bgcolor: '#f8fafc', fontWeight: 700 },
                        '& blockquote': { borderLeft: '3px solid #3b82f6', m: 0, my: 1.5, pl: 1.5, color: '#475569', fontStyle: 'italic' },
                        '& pre': { bgcolor: '#f1f5f9', p: 1.5, borderRadius: 1.5, overflowX: 'auto', fontFamily: 'monospace', fontSize: '0.8rem' }
                      }}
                    >
                      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                        {draftMarkdown}
                      </ReactMarkdown>
                    </Paper>
                  )}
                </Box>
              </Box>
            ) : showNotebookView ? (
              /* Rendered Jupyter Notebook Cells View */
              renderNotebookCellsView(false)
            ) : (
              /* Rendered Academic Paper View (Full Width) */
              <Paper
                elevation={0}
                sx={{
                  p: { xs: 3, md: 5 },
                  borderRadius: 2,
                  border: `1px solid ${palette.cardBorder}`,
                  bgcolor: palette.cardBg,
                  maxWidth: 820,
                  mx: 'auto',
                  boxShadow: '0 4px 20px -4px rgba(0,0,0,0.06)',
                  fontFamily: '"Times New Roman", Times, Georgia, serif',
                  color: '#0f172a',
                  lineHeight: 1.7,
                  '& h1': {
                    fontSize: '1.75rem',
                    fontWeight: 800,
                    borderBottom: '2px solid #0f172a',
                    pb: 1,
                    mb: 2,
                    mt: 1
                  },
                  '& h2': {
                    fontSize: '1.25rem',
                    fontWeight: 700,
                    borderBottom: '1px solid #cbd5e1',
                    pb: 0.5,
                    mt: 3,
                    mb: 1.5,
                    color: '#1e40af'
                  },
                  '& h3': {
                    fontSize: '1.05rem',
                    fontWeight: 700,
                    mt: 2.5,
                    mb: 1,
                    color: '#0f172a'
                  },
                  '& p': {
                    fontSize: '0.98rem',
                    mb: 1.8,
                    textAlign: 'justify'
                  },
                  '& table': {
                    width: '100%',
                    borderCollapse: 'collapse',
                    my: 2.5,
                    fontSize: '0.88rem'
                  },
                  '& th, & td': {
                    border: '1px solid #cbd5e1',
                    p: '8px 12px',
                    textAlign: 'left'
                  },
                  '& th': {
                    bgcolor: '#f8fafc',
                    fontWeight: 700
                  },
                  '& blockquote': {
                    borderLeft: '3px solid #3b82f6',
                    m: 0,
                    my: 2,
                    pl: 2,
                    color: '#475569',
                    fontStyle: 'italic'
                  },
                  '& pre': {
                    bgcolor: '#f1f5f9',
                    p: 2,
                    borderRadius: 1.5,
                    overflowX: 'auto',
                    fontFamily: 'monospace',
                    fontSize: '0.84rem'
                  }
                }}
              >
                <ReactMarkdown
                  remarkPlugins={[remarkGfm, remarkMath]}
                  rehypePlugins={[rehypeKatex]}
                >
                  {draftMarkdown}
                </ReactMarkdown>
              </Paper>
            )}
          </Box>
        </Box>
      </Box>
    </Box>
  );
}
