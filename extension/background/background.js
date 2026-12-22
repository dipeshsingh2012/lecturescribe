/**
 * LectureScribe Background Service Worker (Manifest V3)
 * Cross-browser compatible for Chromium (Chrome, Edge, Brave) and Mozilla Firefox.
 * Manages detected videos per tab, extension badge counts, context menus, and navigation.
 */

// Cross-browser namespace support (Firefox `browser` and Chrome `chrome`)
const ext = typeof browser !== "undefined" ? browser : chrome;

const AUTH_TOKEN_STORAGE_KEY = "lecturescribe_session_token";
const TAB_QUIZ_STORAGE_KEY = "_ls_tab_quiz_state_";
const TAB_QUIZ_IMPORT_STORAGE_KEY = "_ls_tab_quiz_import_state_";
const TAB_FLOW_STORAGE_KEY = "_ls_tab_flow_state_";
const TAB_DOCK_STORAGE_KEY = "_ls_tab_dock_active_";
const FLOW_STATE_TTL_MS = 10 * 60 * 1000;
const MAX_ADVANCE_PAGES = 300;
const QUIZ_IMPORT_TIMEOUT_MS = 15000;

function computeLmsQuizId(attemptId, cmid) {
  const cleanAttempt = String(attemptId || "").trim();
  const cleanCmid = String(cmid || "").trim();
  if (cleanAttempt && cleanCmid) return `lms_attempt_${cleanAttempt}_cmid_${cleanCmid}`;
  if (cleanAttempt) return `lms_attempt_${cleanAttempt}`;
  return "";
}

function isLocalhostUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    return parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1";
  } catch (_) {
    return false;
  }
}

function classifyImportHttpError(status, detail, webAppUrl) {
  if (status === 401) {
    return {
      errorCode: "AUTH_REQUIRED",
      error: `Your LectureScribe session expired. Sign out and sign in again on local LectureScribe (${webAppUrl}), then retry.`,
    };
  }
  if (status === 422) {
    return {
      errorCode: "VALIDATION_ERROR",
      error: detail || "Quiz data could not be validated by LectureScribe.",
    };
  }
  if (status >= 500) {
    return {
      errorCode: "SERVER_ERROR",
      error: `LectureScribe backend error (HTTP ${status}). Check local backend logs and retry.`,
    };
  }
  return {
    errorCode: "VALIDATION_ERROR",
    error: detail || `Quiz import failed (HTTP ${status}).`,
  };
}

function getWebAppUrlPatterns(webAppUrl) {
  try {
    const parsed = new URL((webAppUrl || "http://localhost:5173").trim());
    // WebExtension match patterns forbid port numbers (e.g. :5173 throws Invalid url pattern).
    if (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1") {
      return [
        `${parsed.protocol}//localhost/*`,
        `${parsed.protocol}//127.0.0.1/*`,
      ];
    }
    return [`${parsed.protocol}//${parsed.hostname}/*`];
  } catch (_) {
    return ["http://localhost/*", "http://127.0.0.1/*"];
  }
}

function isMatchingWebAppTabUrl(tabUrl, webAppUrl) {
  try {
    const cur = new URL(String(tabUrl || ""));
    const target = new URL((webAppUrl || "http://localhost:5173").trim());
    if (cur.origin === target.origin) return true;
    const loopbackHosts = new Set(["localhost", "127.0.0.1"]);
    return (
      cur.protocol === target.protocol &&
      cur.port === target.port &&
      loopbackHosts.has(cur.hostname) &&
      loopbackHosts.has(target.hostname)
    );
  } catch (_) {
    return false;
  }
}

async function findMatchingWebAppTabs(webAppUrl) {
  if (!ext.tabs?.query) return [];
  // Query all tabs and filter by URL in JS because Firefox match patterns
  // like "http://localhost/*" do not match non-default ports (e.g. :5173).
  const tabs = await ext.tabs.query({}).catch(() => []) || [];
  return tabs.filter((tab) => isMatchingWebAppTabUrl(tab?.url, webAppUrl));
}

async function readTokenFromTab(tabId) {
  if (!tabId) return { token: "", reason: "no_tab_id" };
  let scriptErr = "";
  try {
    if (ext.scripting?.executeScript) {
      const results = await ext.scripting.executeScript({
        target: { tabId },
        func: () => {
          try {
            const ls = window.localStorage?.getItem("lecturescribe_session_token");
            if (ls) return ls;
          } catch (_) {}
          try {
            const ss = window.sessionStorage?.getItem("lecturescribe_session_token");
            if (ss) return ss;
          } catch (_) {}
          return "";
        },
      });
      const token = String(results?.[0]?.result || "").trim();
      if (token) return { token, reason: "ok" };
    }
  } catch (err) {
    scriptErr = err?.message || "script_blocked";
  }
  try {
    const res = await ext.tabs.sendMessage(tabId, { type: "READ_AUTH_TOKEN" });
    const token = String(res?.token || "").trim();
    return { token, reason: token ? "ok" : "empty_token_in_tab" };
  } catch (err) {
    return {
      token: "",
      reason: scriptErr ? `tab_permission_or_script_error: ${scriptErr}` : `content_script_unreachable: ${err?.message || "no_receiver"}`,
    };
  }
}

async function autolinkSessionToken(settings, { forceRefresh = false } = {}) {
  if (!forceRefresh) {
    const stored = await ext.storage.local.get(AUTH_TOKEN_STORAGE_KEY).catch(() => ({}));
    const existing = String(stored?.[AUTH_TOKEN_STORAGE_KEY] || "").trim();
    if (existing) {
      return { token: existing, source: "storage", openTabId: null, reason: "ok" };
    }
  }
  const tabs = await findMatchingWebAppTabs(settings?.webAppUrl);
  let lastReason = tabs.length === 0 ? "no_matching_webapp_tab_open" : "empty_token_in_tab";
  for (const tab of tabs) {
    const res = await readTokenFromTab(tab.id);
    if (res.token) {
      await ext.storage.local.set({ [AUTH_TOKEN_STORAGE_KEY]: res.token }).catch(() => {});
      return { token: res.token, source: "tab", openTabId: tab.id, reason: "ok" };
    }
    if (res.reason) lastReason = res.reason;
  }
  return { token: "", source: "none", openTabId: tabs[0]?.id || null, reason: lastReason };
}

function buildQuizQaPairs(quizRecord) {
  const questions = Array.isArray(quizRecord?.quiz_json?.questions)
    ? [...quizRecord.quiz_json.questions]
    : [];
  const savedAnswers =
    quizRecord?.answers && typeof quizRecord.answers === "object" ? quizRecord.answers : {};
  questions.sort((a, b) => (Number(a?.id) || 0) - (Number(b?.id) || 0));

  return questions.map((q, idx) => {
    const qId = Number.isFinite(Number(q?.id)) ? Number(q.id) : idx + 1;
    const options = Array.isArray(q?.options) ? q.options : [];
    const isValidIdx = (v) => Number.isInteger(v) && v >= 0 && v < options.length;
    const optLetter = (i) => (i !== null ? String.fromCharCode(65 + i) : "");
    const optText = (i) => (i !== null ? String(options[i] || "").trim() : "");

    const rawSel = savedAnswers[String(qId)];
    const selectedIdx = isValidIdx(rawSel) ? rawSel : null;
    const aiIdx = isValidIdx(q?.ai_solution?.predicted_index) ? q.ai_solution.predicted_index : null;

    let answerIndex = null;
    let source = "Unsolved";
    if (selectedIdx !== null) {
      answerIndex = selectedIdx;
      source = aiIdx !== null && selectedIdx === aiIdx ? "AI" : "Manual";
    } else if (aiIdx !== null) {
      answerIndex = aiIdx;
      source = "AI";
    }

    return {
      id: qId,
      question: String(q?.question || "").trim(),
      answerIndex,
      optionLetter: optLetter(answerIndex),
      answer: optText(answerIndex),
      source,
      confidence: source === "AI" ? String(q?.ai_solution?.confidence || "") : "",
    };
  });
}

async function updateLmsFromLectureScribe(explicitTabId, quizId, { autoSubmit = true, markAnswers = true, advance = false } = {}) {
  let targetTabId = explicitTabId;
  if (!targetTabId && ext.tabs?.query) {
    const [activeTab] = await ext.tabs.query({ active: true, currentWindow: true }).catch(() => []);
    targetTabId = activeTab?.id;
  }
  if (!targetTabId) {
    return { success: false, errorCode: "NO_ACTIVE_TAB", error: "No active Moodle tab found." };
  }
  const settings = await getSettings();
  const qaRes = await fetchQuizQaPairsById(quizId, settings);
  if (!qaRes?.success) {
    return { success: false, errorCode: "LOCALHOST_UNREACHABLE", error: qaRes?.error || "Could not load LectureScribe solutions." };
  }
  if (!qaRes.answered_pairs_count) {
    return {
      success: false,
      errorCode: "NO_SOLVED_ANSWERS",
      error: "No LectureScribe solutions yet. Solve this quiz in LectureScribe first.",
      qa_pairs: qaRes.qa_pairs,
      answered_pairs_count: 0,
    };
  }
  try {
    const applyRes = await ext.tabs.sendMessage(targetTabId, {
      type: "APPLY_LECTURESCRIBE_ANSWERS_TO_LMS",
      qaPairs: qaRes.qa_pairs,
      autoSubmit,
      markAnswers,
      advance,
    });
    return {
      ...(applyRes || { success: false, error: "No response from Moodle tab." }),
      autoSubmit,
      qa_pairs: qaRes.qa_pairs,
      answered_pairs_count: qaRes.answered_pairs_count,
    };
  } catch (err) {
    return {
      success: false,
      errorCode: "TAB_UNREACHABLE",
      error: "Could not access the Moodle tab. Refresh Moodle and retry.",
    };
  }
}

function parseSseEvents(rawText) {
  const events = [];
  for (const line of String(rawText || "").split("\n")) {
    if (!line.startsWith("data:")) continue;
    try {
      events.push(JSON.parse(line.slice(5).trim()));
    } catch (_) {}
  }
  return events;
}

async function solveImportedQuizWithAi(importRes, settings, { questionIds = null } = {}) {
  const apiBase = (settings?.apiUrl || "").trim().replace(/\/+$/, "");
  const { token } = await autolinkSessionToken(settings);
  if (!token || !importRes?.course_slug || !importRes?.quiz_id) {
    return { success: false, errorCode: "AUTH_REQUIRED", error: "Sign in on LectureScribe, then retry." };
  }
  const url = `${apiBase}/api/course/${encodeURIComponent(importRes.course_slug)}/quiz/history/${encodeURIComponent(importRes.quiz_id)}/solve`;
  const payload = {
    auto_select_answers: true,
    use_rag: false,
    include_slides: false,
    rag_fallback: true,
    concise: true,
  };
  if (Array.isArray(questionIds) && questionIds.length > 0) {
    payload.question_ids = questionIds;
  }
  try {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return { success: false, errorCode: "SOLVE_FAILED", error: data?.detail || `AI solve failed (HTTP ${resp.status}).` };
    }
    const events = parseSseEvents(await resp.text());
    const errEvent = events.find((e) => e?.type === "error");
    if (errEvent) return { success: false, errorCode: "SOLVE_FAILED", error: errEvent.error || "AI solve failed." };
    return { success: true };
  } catch (err) {
    return { success: false, errorCode: "SOLVE_FAILED", error: err?.message || "AI solve failed." };
  }
}

async function getTabFlowState(tabId) {
  if (!tabId) return null;
  const res = await getSessionStorageArea().get(TAB_FLOW_STORAGE_KEY).catch(() => ({}));
  const state = res?.[TAB_FLOW_STORAGE_KEY]?.[String(tabId)] || null;
  if (state && Date.now() - (state.updatedAt || 0) > FLOW_STATE_TTL_MS) return null;
  return state;
}

async function setTabFlowState(tabId, state) {
  if (!tabId) return null;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_FLOW_STORAGE_KEY).catch(() => ({}));
  const map = { ...(res?.[TAB_FLOW_STORAGE_KEY] || {}) };
  const next = state ? { ...state, updatedAt: Date.now() } : null;
  if (next) map[String(tabId)] = next; else delete map[String(tabId)];
  await area.set({ [TAB_FLOW_STORAGE_KEY]: map }).catch(() => {});
  return next;
}

async function getTabDockActive(tabId) {
  if (!tabId) return false;
  const res = await getSessionStorageArea().get(TAB_DOCK_STORAGE_KEY).catch(() => ({}));
  return Boolean(res?.[TAB_DOCK_STORAGE_KEY]?.[String(tabId)]);
}

async function setTabDockActive(tabId, active) {
  if (!tabId) return false;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_DOCK_STORAGE_KEY).catch(() => ({}));
  const map = { ...(res?.[TAB_DOCK_STORAGE_KEY] || {}) };
  if (active) map[String(tabId)] = true; else delete map[String(tabId)];
  await area.set({ [TAB_DOCK_STORAGE_KEY]: map }).catch(() => {});
  try {
    ext.tabs?.sendMessage?.(tabId, { type: "LS_DOCK_STATE", active: Boolean(active) })?.catch?.(() => {});
  } catch (_) {}
  return Boolean(active);
}

async function reportFlowState(tabId, state) {
  const saved = await setTabFlowState(tabId, state);
  const safeSend = (p) => { try { p?.catch?.(() => {}); } catch (_) {} };
  safeSend(ext.tabs?.sendMessage?.(tabId, { type: "LS_FLOW_PROGRESS", state: saved }));
  safeSend(ext.runtime?.sendMessage?.({ type: "QUIZ_FLOW_STATE_CHANGED", tabId, state: saved }));
  return saved;
}

function summarizeFlowResult(res) {
  return {
    mode: res.mode || "applied",
    appliedCount: res.appliedCount || 0,
    overlayCount: res.overlayCount || 0,
    visibleQuestions: res.visibleQuestions || 0,
    submitted: Boolean(res.submitted),
    submitButtonLabel: res.submitButtonLabel || "",
    autoSubmit: res.autoSubmit !== false,
  };
}

async function postQuickSolve(apiBase, token, payload) {
  const resp = await fetch(`${apiBase}/api/extension/quick-solve`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
  const data = await resp.json().catch(() => ({}));
  return { resp, data };
}

async function quickSolveVisibleTabQuestions(tabId, settings, { flowMode = null } = {}) {
  const apiBase = (settings?.apiUrl || "").trim().replace(/\/+$/, "");
  if (!isLocalhostUrl(apiBase)) {
    return { success: false, stage: "solve", error: "Localhost LectureScribe API URL is required." };
  }
  const visible = await ext.tabs.sendMessage(tabId, { type: "EXTRACT_VISIBLE_QUESTIONS" }).catch(() => null);
  const questions = Array.isArray(visible?.questions) ? visible.questions : [];
  if (!visible?.success || !questions.length) {
    return { success: false, stage: "extract", error: "No visible quiz questions found on this Moodle page." };
  }
  let { token, reason } = await autolinkSessionToken(settings);
  if (!token) {
    const diag = reason && reason !== "ok" ? ` (${reason})` : "";
    return { success: false, stage: "solve", errorCode: "AUTH_REQUIRED", error: `Sign in on local LectureScribe (${settings.webAppUrl}) first, then retry.${diag}` };
  }
  const payload = {
    course_name: visible.course_name || "Course",
    quiz_title: visible.quiz_title || "LMS Quiz",
    questions,
    rag_fallback: true,
  };
  const qLabel = questions.length === 1 ? `Q${questions[0].id}` : `${questions.length} question(s)`;
  await reportFlowState(tabId, { status: "running", stage: "solve", flowMode, text: `Solving ${qLabel} with AI...` });
  let { resp, data } = await postQuickSolve(apiBase, token, payload);
  if (resp.status === 401) {
    await ext.storage.local.remove(AUTH_TOKEN_STORAGE_KEY).catch(() => {});
    const refreshed = await autolinkSessionToken(settings, { forceRefresh: true });
    if (refreshed.token && refreshed.token !== token) {
      ({ resp, data } = await postQuickSolve(apiBase, refreshed.token, payload));
    }
  }
  if (!resp.ok || !Array.isArray(data?.solutions)) {
    return { success: false, stage: "solve", error: data?.detail || `Quick solve failed (HTTP ${resp.status}).` };
  }
  const byId = new Map(questions.map((q) => [Number(q.id), q]));
  const qaPairs = data.solutions.map((sol) => {
    const q = byId.get(Number(sol.id)) || {};
    const opts = Array.isArray(q.options) ? q.options : [];
    const idx = Number.isInteger(sol.predicted_index) ? sol.predicted_index : null;
    return {
      id: Number(sol.id),
      question: String(q.question || "").trim(),
      answerIndex: idx,
      optionLetter: idx !== null ? String.fromCharCode(65 + idx) : "",
      answer: idx !== null && opts[idx] ? String(opts[idx]).trim() : "",
      source: "AI",
      confidence: String(sol.confidence || ""),
      reasoning: String(sol.reasoning || "").trim(),
    };
  });
  const fallbackId = `qs_${Date.now().toString(36)}`;
  return {
    success: true,
    qa_pairs: qaPairs,
    model: data.model || "AI",
    request_id: String(data.request_id || fallbackId),
  };
}

async function applyEphemeralQaPairsToTab(tabId, qaPairs, { autoSubmit = false, markAnswers = true, advance = false } = {}) {
  try {
    const applyRes = await ext.tabs.sendMessage(tabId, {
      type: "APPLY_LECTURESCRIBE_ANSWERS_TO_LMS",
      qaPairs,
      autoSubmit,
      markAnswers,
      advance,
    });
    return {
      ...(applyRes || { success: false, error: "No response from Moodle tab." }),
      autoSubmit,
      qa_pairs: qaPairs,
    };
  } catch (_) {
    return { success: false, errorCode: "TAB_UNREACHABLE", error: "Could not access the Moodle tab. Refresh Moodle and retry." };
  }
}

const advanceBusyTabs = new Set();
const advancePendingTabs = new Map();

function advanceDoneText(res, progress) {
  const base = `Marked ${progress.markedTotal} answers across ${progress.pagesMarked} page(s).`;
  if (res.incomplete) return `${base} Stopped: a question on this page has no LectureScribe answer.`;
  return `${base} Last page reached - review and click Finish yourself.`;
}

async function runAdvanceStep(tabId, qaPairs, progress, pageUrl) {
  const label = `Marking page ${progress.pagesMarked + 1}...`;
  await reportFlowState(tabId, { status: "running", stage: "advance", flowMode: "mark", advance: true, pageUrl, progress, text: label });
  const res = await applyEphemeralQaPairsToTab(tabId, qaPairs, { autoSubmit: true, markAnswers: true, advance: true });
  const live = await getTabFlowState(tabId);
  if (live?.status !== "running") return { success: false, stage: "cancel", error: "Stopped." };
  if (!res?.success) {
    await reportFlowState(tabId, { status: "error", stage: "update", text: res?.error || "Marking failed." });
    return { ...res, stage: "update" };
  }
  const next = { pagesMarked: progress.pagesMarked + 1, markedTotal: progress.markedTotal + (res.appliedCount || 0) };
  if (res.submitted) {
    await reportFlowState(tabId, { status: "running", stage: "advance", flowMode: "mark", advance: true, pageUrl, progress: next, text: `Page ${next.pagesMarked} marked, moving to the next page...` });
    return { success: true, mode: "advance", running: true, ...next };
  }
  const result = { mode: "advance", ...next, atLastPage: Boolean(res.atLastPage), incomplete: Boolean(res.incomplete) };
  await reportFlowState(tabId, { status: "done", stage: "update", text: advanceDoneText(res, next), result });
  return { success: true, running: false, qa_pairs: res.qa_pairs, ...result };
}

async function continueAdvanceFlow(tabId, quiz) {
  if (advanceBusyTabs.has(tabId)) {
    advancePendingTabs.set(tabId, quiz);
    return;
  }
  const state = await getTabFlowState(tabId);
  if (state?.overlayActive && quiz?.pageUrl && quiz.pageUrl !== state.pageUrl) {
    await reportFlowState(tabId, null);
    await ext.tabs?.sendMessage?.(tabId, { type: "CLEAR_LECTURESCRIBE_OVERLAY" }).catch(() => {});
    return;
  }
  const isActive = state?.advance && state.status === "running" && state.stage === "advance";
  if (!isActive || !quiz?.pageUrl || quiz.pageUrl === state.pageUrl) return;
  advanceBusyTabs.add(tabId);
  try {
    if (quiz.pageMode !== "in_progress" || (state.progress?.pagesMarked || 0) >= MAX_ADVANCE_PAGES) {
      await reportFlowState(tabId, { status: "done", stage: "update", text: advanceDoneText({}, state.progress), result: { mode: "advance", ...state.progress, atLastPage: true } });
      return;
    }
    const solved = await quickSolveVisibleTabQuestions(tabId, await getSettings(), { flowMode: "mark" });
    if (!solved?.success) {
      await reportFlowState(tabId, { status: "error", stage: solved?.stage || "solve", text: solved?.error || "Failed to solve current question." });
      return;
    }
    await runAdvanceStep(tabId, solved.qa_pairs, state.progress, quiz.pageUrl);
  } finally {
    advanceBusyTabs.delete(tabId);
    const pending = advancePendingTabs.get(tabId);
    advancePendingTabs.delete(tabId);
    if (pending) continueAdvanceFlow(tabId, pending);
  }
}

async function importSolveAndUpdateLms(explicitTabId, { autoSubmit = false, markAnswers = true, advance = false } = {}) {
  const current = await getTabFlowState(explicitTabId);
  if (current?.status === "running") {
    return { success: false, stage: current.stage, error: "A one-shot run is already in progress for this tab (use Stop on the page to cancel)." };
  }
  await setTabDockActive(explicitTabId, true);
  const fail = async (stage, res) => {
    await reportFlowState(explicitTabId, { status: "error", stage, text: res?.error || "Flow failed." });
    return { ...res, stage };
  };
  const quiz = await getTabQuizState(explicitTabId);
  const flowMode = markAnswers ? "mark" : "hint";
  const solved = await quickSolveVisibleTabQuestions(explicitTabId, await getSettings(), { flowMode });
  if (!solved.success) return fail(solved.stage || "solve", solved);
  if (advance && markAnswers) {
    advanceBusyTabs.add(explicitTabId);
    try {
      return await runAdvanceStep(explicitTabId, solved.qa_pairs, { pagesMarked: 0, markedTotal: 0 }, quiz?.pageUrl || "");
    } finally {
      advanceBusyTabs.delete(explicitTabId);
      const pending = advancePendingTabs.get(explicitTabId);
      advancePendingTabs.delete(explicitTabId);
      if (pending) continueAdvanceFlow(explicitTabId, pending);
    }
  }
  await reportFlowState(explicitTabId, { status: "running", stage: "update", flowMode, text: "Applying answers on Moodle..." });
  const updateRes = await applyEphemeralQaPairsToTab(explicitTabId, solved.qa_pairs, { autoSubmit, markAnswers });
  if (!updateRes?.success) return fail("update", updateRes);
  const result = summarizeFlowResult(updateRes);
  const doneText = result.mode === "overlay"
    ? `Highlighted ${result.overlayCount}/${result.visibleQuestions} solutions (${solved.model})`
    : `Filled ${result.appliedCount}/${result.visibleQuestions} answers (${solved.model})${result.submitted ? " and submitted" : " - review and click Submit"}`;
  const overlayActive = result.mode === "overlay" && !markAnswers;
  await reportFlowState(explicitTabId, {
    status: "done",
    stage: "update",
    text: doneText,
    pageUrl: quiz?.pageUrl || "",
    overlayActive,
    requestId: solved.request_id || "",
    result,
  });
  return { ...updateRes, stage: "update", overlayActive, request_id: solved.request_id || "" };
}

async function fetchQuizQaPairsById(quizId, settings) {
  const cleanId = String(quizId || "").trim();
  const apiBase = (settings?.apiUrl || "").trim().replace(/\/+$/, "");
  if (!cleanId || !isLocalhostUrl(apiBase)) {
    return { success: false, error: "Localhost LectureScribe API URL is required." };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    const resp = await fetch(
      `${apiBase}/api/course/lms/quiz/history/${encodeURIComponent(cleanId)}`,
      { signal: controller.signal }
    );
    if (!resp.ok) {
      return { success: false, error: `Quiz not found (HTTP ${resp.status}).` };
    }
    const data = await resp.json().catch(() => null);
    if (!data) return { success: false, error: "Invalid quiz response." };
    const qaPairs = buildQuizQaPairs(data);
    return {
      success: true,
      quiz_id: cleanId,
      course_slug: String(data.course_slug || "").trim(),
      qa_pairs: qaPairs,
      answered_pairs_count: qaPairs.filter((p) => p.answerIndex !== null).length,
      total_questions: qaPairs.length,
    };
  } catch (err) {
    return { success: false, error: err?.message || "Failed to fetch Q&A pairs." };
  } finally {
    clearTimeout(timer);
  }
}

async function checkImportedQuizStatus(quiz, settings) {
  const quizId = computeLmsQuizId(quiz?.attempt_id, quiz?.cmid);
  const apiBase = (settings?.apiUrl || "").trim().replace(/\/+$/, "");
  if (!quizId || !isLocalhostUrl(apiBase)) return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const resp = await fetch(
      `${apiBase}/api/course/lms/quiz/history/${encodeURIComponent(quizId)}`,
      { signal: controller.signal }
    );
    if (!resp.ok) return { imported: false, quiz_id: quizId };
    const data = await resp.json().catch(() => null);
    if (!data) return null;
    const quizJson = data.quiz_json || {};
    const courseSlug = String(data.course_slug || "").trim();
    const attemptMode = quizJson.attempt_mode || quizJson.lms_meta?.attempt_mode || (data.completed ? "review" : "in_progress");
    const hasAnswerKey = quizJson.has_answer_key !== undefined ? Boolean(quizJson.has_answer_key) : true;
    const modeSuffix = !hasAnswerKey || attemptMode === "in_progress" ? "&mode=solve" : "";
    const qaPairs = buildQuizQaPairs(data);
    return {
      imported: true,
      quiz_id: quizId,
      quiz_title: quizJson.quiz_title || quiz.quiz_title || "LMS Quiz",
      course_name: data.course_name || quizJson.course_name || quiz.course_name || "Course",
      course_slug: courseSlug,
      question_count: data.total_questions || (quizJson.questions?.length ?? 0),
      attempt_mode: attemptMode,
      has_answer_key: hasAnswerKey,
      score: data.score ?? 0,
      completed: Boolean(data.completed),
      deep_link_path: courseSlug ? `/course/${courseSlug}?tab=quiz&quiz=${quizId}${modeSuffix}` : "",
      qa_pairs: qaPairs,
      answered_pairs_count: qaPairs.filter((p) => p.answerIndex !== null).length,
    };
  } catch (_) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

globalThis.__LectureScribeBgHelpers = {
  isLocalhostUrl,
  classifyImportHttpError,
  getWebAppUrlPatterns,
  isMatchingWebAppTabUrl,
  findMatchingWebAppTabs,
  computeLmsQuizId,
  buildQuizQaPairs,
};

const DEFAULT_SETTINGS = {
  webAppUrl: "http://localhost:5173",
  apiUrl: "http://localhost:8000",
  userEmail: "dipesh.singh2012@gmail.com",
  showFloatingBadge: true,
  badgePosition: "top-right",
  defaultTab: "transcript",
  gcsBucketName: "lecturescribe-resources",
  gcsFolderPrefix: "lectures"
};

// Map of tabId -> Map of videoId -> VideoDetails
const tabVideos = new Map();

// Initialize extension settings and context menus
ext.runtime.onInstalled.addListener(async () => {
  const existing = await ext.storage.sync.get(null);
  const toSet = {};
  for (const [key, value] of Object.entries(DEFAULT_SETTINGS)) {
    if (existing[key] === undefined) {
      toSet[key] = value;
    }
  }
  if (Object.keys(toSet).length > 0) {
    await ext.storage.sync.set(toSet);
  }

  // Create context menus
  try {
    ext.contextMenus.create({
      id: "lecturescribe-open-link",
      title: "🎓 Open Video in LectureScribe",
      contexts: ["link", "video"]
    });
  } catch (err) {
    console.debug("Context menu setup notice:", err);
  }

  getSettings().then((s) => autolinkSessionToken(s)).catch(() => {});
});

ext.runtime.onStartup?.addListener(() => {
  getSettings().then((s) => autolinkSessionToken(s)).catch(() => {});
});

// Helper to extract video ID from URL
function extractVideoId(url) {
  if (!url) return null;
  const match = url.match(/(?:[/?=]|^)(\d{6,12})(?:[/?&#]|$)/);
  return match ? match[1] : null;
}

// Handle Context Menu clicks
ext.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "lecturescribe-open-link" && (info.linkUrl || info.srcUrl)) {
    const videoId = extractVideoId(info.linkUrl || info.srcUrl);
    if (videoId) {
      const settings = await getSettings();
      const targetUrl = `${settings.webAppUrl.replace(/\/+$/, "")}/lecture/${videoId}`;
      await ext.tabs.create({ url: targetUrl, index: (tab?.index ?? 0) + 1 });
    }
  }
});

// Tab session storage helpers (survives MV3 SW suspension; falls back to storage.local for older Firefox)
function getSessionStorageArea() {
  return ext.storage?.session || ext.storage?.local;
}

async function getTabQuizState(tabId) {
  if (!tabId) return null;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_QUIZ_STORAGE_KEY).catch(() => ({}));
  return res?.[TAB_QUIZ_STORAGE_KEY]?.[String(tabId)] || null;
}

async function setTabQuizState(tabId, quizSummary) {
  if (!tabId) return;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_QUIZ_STORAGE_KEY).catch(() => ({}));
  const map = { ...(res?.[TAB_QUIZ_STORAGE_KEY] || {}) };
  if (quizSummary) {
    map[String(tabId)] = { ...quizSummary, lastDetected: Date.now() };
  } else {
    delete map[String(tabId)];
  }
  await area.set({ [TAB_QUIZ_STORAGE_KEY]: map }).catch(() => {});
}

async function getTabQuizImportState(tabId) {
  if (!tabId) return null;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_QUIZ_IMPORT_STORAGE_KEY).catch(() => ({}));
  return res?.[TAB_QUIZ_IMPORT_STORAGE_KEY]?.[String(tabId)] || null;
}

async function setTabQuizImportState(tabId, importState) {
  if (!tabId) return;
  const area = getSessionStorageArea();
  const res = await area.get(TAB_QUIZ_IMPORT_STORAGE_KEY).catch(() => ({}));
  const map = { ...(res?.[TAB_QUIZ_IMPORT_STORAGE_KEY] || {}) };
  if (importState) {
    map[String(tabId)] = { ...importState, updatedAt: Date.now() };
  } else {
    delete map[String(tabId)];
  }
  await area.set({ [TAB_QUIZ_IMPORT_STORAGE_KEY]: map }).catch(() => {});
}

function broadcastQuizImportState(tabId, state) {
  try {
    const maybePromise = ext.runtime?.sendMessage?.({ type: "QUIZ_IMPORT_STATE_CHANGED", tabId, state });
    if (maybePromise && typeof maybePromise.catch === "function") {
      maybePromise.catch(() => {});
    }
  } catch (_) {}
}

// Clean up tab tracking when tabs are closed or navigated
ext.tabs.onRemoved.addListener((tabId) => {
  tabVideos.delete(tabId);
  setTabQuizState(tabId, null);
  setTabQuizImportState(tabId, null);
  setTabFlowState(tabId, null);
  setTabDockActive(tabId, false);
});

ext.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading") {
    tabVideos.delete(tabId);
    setTabQuizState(tabId, null);
    if (changeInfo.url) {
      setTabQuizImportState(tabId, null);
    }
    getTabFlowState(tabId).then((flow) => {
      if (flow && !(flow.advance && flow.status === "running")) {
        reportFlowState(tabId, null);
      }
    }).catch(() => {});
    ext.action?.setBadgeText?.({ tabId, text: "" }).catch(() => {});
  }
});

// Get merged settings
async function getSettings() {
  const stored = await ext.storage.sync.get(null);
  return { ...DEFAULT_SETTINGS, ...stored, userEmail: stored?.userEmail || DEFAULT_SETTINGS.userEmail };
}

// Update extension icon badge
async function updateBadge(tabId) {
  try {
    const videos = tabVideos.get(tabId);
    const quiz = await getTabQuizState(tabId);
    const quizCount = (quiz?.pageMode === "review" || quiz?.pageMode === "in_progress") ? 1 : 0;
    const count = (videos ? videos.size : 0) + quizCount;
    if (count > 0) {
      await ext.action.setBadgeText({ tabId, text: String(count) });
      await ext.action.setBadgeBackgroundColor({ tabId, color: "#6366f1" });
    } else {
      await ext.action.setBadgeText({ tabId, text: "" });
    }
  } catch (err) {
    // Tab might be closed or inactive
  }
}

// Message Listener
ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const tabId = sender?.tab?.id;

  if ((message.type === "VIDEOS_DETECTED" || message.type === "VIMEO_VIDEOS_DETECTED") && tabId) {
    let currentMap = tabVideos.get(tabId);
    if (!currentMap) {
      currentMap = new Map();
      tabVideos.set(tabId, currentMap);
    }

    if (Array.isArray(message.videos)) {
      for (const video of message.videos) {
        if (video && video.videoId) {
          const existing = currentMap.get(video.videoId) || {};
          currentMap.set(video.videoId, {
            ...existing,
            ...video,
            lastDetected: Date.now()
          });
        }
      }
    }

    updateBadge(tabId);
    sendResponse({ success: true, total: currentMap.size });
    return true;
  }

  if (message.type === "MAP_MOODLE_VIDEO") {
    (async () => {
      const settings = await getSettings();
      const apiBase = settings.apiUrl.replace(/\/+$/, "");
      try {
        const resp = await fetch(`${apiBase}/api/moodle/map-video`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            video_id: message.videoId,
            moodle_url: message.moodleUrl,
            course_name: message.courseName || null,
            title: message.title || null,
            user_email: message.userEmail || settings.userEmail || "dipesh.singh2012@gmail.com"
          })
        });
        const data = await resp.json().catch(() => ({}));
        sendResponse({ success: resp.ok, data });
      } catch (err) {
        console.debug("MAP_MOODLE_VIDEO notice:", err);
        sendResponse({ success: false, error: err.message });
      }
    })();
    return true;
  }

  if (message.type === "GET_DETECTED_VIDEOS") {
    (async () => {
      const targetTabId = message.tabId || tabId;
      const videosMap = tabVideos.get(targetTabId);
      const list = videosMap ? Array.from(videosMap.values()) : [];
      const settings = await getSettings();
      sendResponse({ success: true, videos: list, settings });
    })();
    return true; // Keep message channel open for async response
  }

  if (message.type === "GET_SETTINGS") {
    (async () => {
      const settings = await getSettings();
      sendResponse({ success: true, settings });
    })();
    return true;
  }

  if (message.type === "OPEN_LECTURE") {
    (async () => {
      const settings = await getSettings();
      const videoId = message.videoId;
      const courseSlug = message.courseSlug;
      const tabParam = message.tab ? `?tab=${encodeURIComponent(message.tab)}` : "";
      const base = settings.webAppUrl.replace(/\/+$/, "");
      const fullUrl = courseSlug
        ? `${base}/course/${courseSlug}/lecture/${videoId}${tabParam}`
        : `${base}/lecture/${videoId}${tabParam}`;

      const createdTab = await ext.tabs.create({
        url: fullUrl,
        index: (sender?.tab?.index ?? 0) + 1
      });
      sendResponse({ success: true, url: fullUrl, tabId: createdTab.id });
    })();
    return true;
  }

  if (message.type === "IMPORT_LECTURE") {
    (async () => {
      const settings = await getSettings();
      const videoId = message.videoId;
      const apiBase = settings.apiUrl.replace(/\/+$/, "");

      // Look up cached video details across tabs
      let targetVideo = null;
      for (const map of tabVideos.values()) {
        if (map.has(videoId)) {
          targetVideo = map.get(videoId);
          break;
        }
      }

      const playerConfig = message.playerConfig || targetVideo?.playerConfig || null;
      const videoDetails = message.videoDetails || (targetVideo?.title ? { title: targetVideo.title } : null);
      const courseName = message.courseName || targetVideo?.courseName || null;
      const lmsPageUrl = message.lmsPageUrl || targetVideo?.referer || null;
      const userEmail = message.email || settings.userEmail || "dipesh.singh2012@gmail.com";

      try {
        const resp = await fetch(`${apiBase}/api/extension/import`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            video_id: videoId,
            player_config: playerConfig,
            video_details: videoDetails,
            course_name: courseName,
            lms_page_url: lmsPageUrl,
            email: userEmail
          })
        });

        const data = await resp.json();
        if (!resp.ok) {
          sendResponse({
            success: false,
            error: data.detail || `Import failed with status HTTP ${resp.status}`
          });
          return;
        }

        sendResponse({
          success: true,
          ...data
        });
      } catch (err) {
        sendResponse({
          success: false,
          error: err.message || "Failed to reach LectureScribe API for import"
        });
      }
    })();
    return true;
  }

  if (message.type === "CHECK_LECTURE_STATUS") {
    (async () => {
      const settings = await getSettings();
      const videoId = message.videoId;
      const apiBase = settings.apiUrl.replace(/\/+$/, "");

      try {
        // 1. Try lightweight status endpoint first
        const resp = await fetch(`${apiBase}/api/videos/${videoId}/status`);
        if (resp.ok) {
          const data = await resp.json();
          sendResponse({
            success: true,
            videoId: data.videoId,
            cached: Boolean(data.cached_in_db),
            synced_to_gcs: Boolean(data.synced_to_gcs),
            video_source: data.video_source || "external",
            blob_name: data.blob_name || null,
            gcs_uri: data.gcs_uri || null,
            size_mb: data.size_mb || null,
            title: data.title || null,
            course_name: data.course_name || null,
            tracking_status: data.tracking_status || null
          });
          return;
        }

        // 2. Fallback to standard lecture endpoint
        const legResp = await fetch(`${apiBase}/api/lecture/${videoId}`);
        if (legResp.ok) {
          const data = await legResp.json();
          sendResponse({
            success: true,
            cached: Boolean(data.cached),
            synced_to_gcs: Boolean(data.gcs_video_url || data.video_source === "gcs"),
            video_source: data.video_source || (data.gcs_video_url ? "gcs" : "external"),
            title: data.title || null,
            duration: data.duration || null,
            transcript_available: Boolean(data.transcript_available),
            has_summary: Boolean(data.summary_sections && data.summary_sections.length > 0)
          });
          return;
        }

        sendResponse({
          success: false,
          cached: false,
          synced_to_gcs: false,
          detail: `HTTP ${resp.status}`
        });
      } catch (err) {
        sendResponse({
          success: false,
          cached: false,
          synced_to_gcs: false,
          error: err.message || "Failed to connect to LectureScribe API"
        });
      }
    })();
    return true;
  }

  if (message.type === "GET_SYNC_STATUS") {
    (async () => {
      const settings = await getSettings();
      const apiBase = settings.apiUrl.replace(/\/+$/, "");
      try {
        const resp = await fetch(`${apiBase}/api/videos/sync-status`);
        if (resp.ok) {
          const data = await resp.json();
          sendResponse({ success: true, ...data });
          return;
        }
        sendResponse({ success: false, error: `HTTP ${resp.status}` });
      } catch (err) {
        sendResponse({ success: false, error: err.message });
      }
    })();
    return true;
  }

  if (message.type === "SYNC_AUTH_TOKEN") {
    (async () => {
      const token = typeof message.token === "string" ? message.token.trim() : "";
      if (token) {
        await ext.storage.local.set({ [AUTH_TOKEN_STORAGE_KEY]: token });
      } else {
        await ext.storage.local.remove(AUTH_TOKEN_STORAGE_KEY);
      }
      sendResponse({ success: true, hasToken: Boolean(token) });
    })();
    return true;
  }

  if (message.type === "GET_AUTH_STATUS") {
    (async () => {
      try {
        const settings = await getSettings();
        const linked = await autolinkSessionToken(settings);
        sendResponse({
          success: true,
          hasToken: Boolean(linked.token),
          linkSource: linked.source,
          isLocalhostApi: isLocalhostUrl(settings.apiUrl),
          settings,
        });
      } catch (err) {
        sendResponse({ success: false, hasToken: false, error: err?.message || "Auth status check failed" });
      }
    })();
    return true;
  }

  if (message.type === "CONNECT_LECTURESCRIBE") {
    (async () => {
      try {
        const settings = await getSettings();
        const linked = await autolinkSessionToken(settings, { forceRefresh: true });
        if (linked.token) {
          sendResponse({ success: true, linked: true });
          return;
        }
        const connectUrl = `${(settings.webAppUrl || "http://localhost:5173").trim().replace(/\/+$/, "")}/?extension_connect=1`;
        if (linked.openTabId) {
          await ext.tabs.update(linked.openTabId, { url: connectUrl, active: true });
        } else {
          await ext.tabs.create({ url: connectUrl });
        }
        sendResponse({ success: true, linked: false, openedTab: true });
      } catch (err) {
        sendResponse({ success: false, linked: false, error: err?.message || "Failed to connect LectureScribe." });
      }
    })();
    return true;
  }

  if (message.type === "OPEN_QUIZ_DEEP_LINK") {
    (async () => {
      try {
        const settings = await getSettings();
        const webBase = (settings.webAppUrl || "http://localhost:5173").trim().replace(/\/+$/, "");
        const fullUrl = `${webBase}${message.deepLinkPath || ""}`;
        const tabs = await findMatchingWebAppTabs(webBase);
        if (tabs[0]?.id) {
          await ext.tabs.update(tabs[0].id, { url: fullUrl, active: true });
          if (tabs[0].windowId && ext.windows?.update) {
            await ext.windows.update(tabs[0].windowId, { focused: true }).catch(() => {});
          }
        } else {
          await ext.tabs.create({ url: fullUrl });
        }
        sendResponse({ success: true, url: fullUrl });
      } catch (err) {
        sendResponse({ success: false, error: err?.message || "Failed to open LectureScribe quiz tab." });
      }
    })();
    return true;
  }

  if (message.type === "QUIZ_DETECTED" && tabId) {
    (async () => {
      await setTabQuizState(tabId, message.quiz || null);
      await updateBadge(tabId);
      sendResponse({ success: true });
      if (message.quiz) continueAdvanceFlow(tabId, message.quiz).catch(() => {});
    })();
    return true;
  }

  if (message.type === "GET_DETECTED_QUIZZES") {
    (async () => {
      const targetTabId = message.tabId || tabId;
      let quiz = await getTabQuizState(targetTabId);
      if (!quiz && targetTabId) {
        try {
          const liveRes = await ext.tabs.sendMessage(targetTabId, { type: "SCAN_LMS_QUIZ" });
          if (liveRes?.quiz) {
            quiz = liveRes.quiz;
            await setTabQuizState(targetTabId, quiz);
            await updateBadge(targetTabId);
          }
        } catch (_) {}
      }
      const importState = await getTabQuizImportState(targetTabId);
      const isBusy = importState?.status === "extracting" || importState?.status === "sending";
      const existingImport = (quiz && !isBusy) ? await checkImportedQuizStatus(quiz, await getSettings()) : null;
      sendResponse({
        success: true,
        quiz: quiz || null,
        importState: importState || null,
        flowState: await getTabFlowState(targetTabId),
        existingImport: existingImport || null,
      });
    })();
    return true;
  }

  if (message.type === "QUIZ_IMPORT_PROGRESS" && tabId && message.progressText) {
    (async () => {
      const current = await getTabQuizImportState(tabId);
      if (current && (current.status === "extracting" || current.status === "sending")) {
        const next = { ...current, progressText: message.progressText, updatedAt: Date.now() };
        await setTabQuizImportState(tabId, next);
        broadcastQuizImportState(tabId, next);
      }
      sendResponse({ success: true });
    })();
    return true;
  }

  if (message.type === "GET_QUIZ_QA_PAIRS") {
    (async () => {
      const settings = await getSettings();
      const res = await fetchQuizQaPairsById(message.quizId, settings);
      sendResponse(res);
    })();
    return true;
  }

  if (message.type === "UPDATE_LMS_FROM_LECTURESCRIBE") {
    updateLmsFromLectureScribe(message.tabId || tabId, message.quizId).then(sendResponse);
    return true;
  }

  if (message.type === "IMPORT_SOLVE_UPDATE_LMS") {
    importSolveAndUpdateLms(message.tabId || tabId, { autoSubmit: message.autoSubmit === true, markAnswers: message.markAnswers !== false, advance: message.advance === true }).then(sendResponse);
    return true;
  }

  if (message.type === "CLEAR_OVERLAY_SESSION") {
    const targetTabId = message.tabId || tabId;
    (async () => {
      await reportFlowState(targetTabId, null);
      if (targetTabId) {
        await ext.tabs?.sendMessage?.(targetTabId, { type: "CLEAR_LECTURESCRIBE_OVERLAY" }).catch(() => {});
      }
      sendResponse({ success: true });
    })();
    return true;
  }

  if (message.type === "CANCEL_FLOW") {
    reportFlowState(tabId, { status: "error", stage: "cancel", text: "Stopped. Answers already marked on earlier pages are kept." }).then(() => sendResponse({ success: true }));
    return true;
  }

  if (message.type === "GET_TAB_FLOW_STATE") {
    Promise.all([getTabFlowState(tabId), getTabDockActive(tabId)]).then(([state, dockActive]) => {
      sendResponse({ success: true, state, dockActive });
    });
    return true;
  }

  if (message.type === "SET_QUIZ_DOCK_ACTIVE") {
    const targetTabId = message.tabId || tabId;
    setTabDockActive(targetTabId, message.active === true).then((dockActive) => sendResponse({ success: true, dockActive }));
    return true;
  }

  if (message.type === "START_LMS_QUIZ_IMPORT") {
    startQuizImportForTab(message.tabId || tabId, { importAnswers: message.importAnswers }).then(sendResponse);
    return true;
  }

  if (message.type === "IMPORT_LMS_QUIZ") {
    handleImportQuizMessage(message).then(sendResponse);
    return true;
  }

  return false;
});

async function updateAndBroadcastImportState(targetTabId, state) {
  await setTabQuizImportState(targetTabId, state);
  broadcastQuizImportState(targetTabId, state);
  return state;
}

async function startQuizImportForTab(explicitTabId, options = {}) {
  let targetTabId = explicitTabId;
  if (!targetTabId && ext.tabs?.query) {
    const [activeTab] = await ext.tabs.query({ active: true, currentWindow: true }).catch(() => []);
    targetTabId = activeTab?.id;
  }
  if (!targetTabId) {
    return { success: false, errorCode: "NO_ACTIVE_TAB", error: "No active Moodle tab found." };
  }

  await updateAndBroadcastImportState(targetTabId, { status: "extracting", progressText: "Extracting questions from Moodle..." });
  let extractRes;
  try {
    extractRes = await ext.tabs.sendMessage(targetTabId, { type: "EXTRACT_LMS_QUIZ_JSON" });
  } catch (err) {
    const error = "Could not read quiz from this tab. Refresh the Moodle tab and retry.";
    await updateAndBroadcastImportState(targetTabId, { status: "error", errorCode: "TAB_UNREACHABLE", error });
    return { success: false, errorCode: "TAB_UNREACHABLE", error };
  }

  if (!extractRes?.success || !extractRes.payload) {
    const error = extractRes?.error || "Could not extract quiz questions.";
    const errorCode = extractRes?.errorCode || "NO_QUESTIONS_FOUND";
    await updateAndBroadcastImportState(targetTabId, { status: "error", errorCode, error });
    return { success: false, errorCode, error };
  }

  const qCount = extractRes.payload.questions?.length || 0;
  if (options.importAnswers === false) {
    extractRes.payload.import_answers = false;
  }
  await updateAndBroadcastImportState(targetTabId, { status: "sending", progressText: `Sending ${qCount} questions to LectureScribe...` });
  const importRes = await handleImportQuizMessage({ payload: extractRes.payload });
  if (importRes?.success) {
    await updateAndBroadcastImportState(targetTabId, { status: "success", result: importRes });
    return importRes;
  }
  await updateAndBroadcastImportState(targetTabId, {
    status: "error",
    errorCode: importRes?.errorCode || "SERVER_ERROR",
    error: importRes?.error || "Quiz import failed",
  });
  return importRes;
}

async function postQuizImport(apiBase, token, payload) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), QUIZ_IMPORT_TIMEOUT_MS);
  try {
    const resp = await fetch(`${apiBase}/api/extension/import-quiz`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${token}`,
      },
      body: JSON.stringify(payload || {}),
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    return { resp, data };
  } finally {
    clearTimeout(timeoutId);
  }
}

async function handleImportQuizMessage(message) {
  let apiBase = "http://localhost:8000";
  try {
    const settings = await getSettings();
    apiBase = (settings.apiUrl || "").trim().replace(/\/+$/, "");
    if (!isLocalhostUrl(apiBase)) {
      return {
        success: false,
        errorCode: "NON_LOCALHOST_BLOCKED",
        error: "Quiz import only sends to localhost. Set API URL to http://localhost:8000 in Extension Settings.",
      };
    }

    let { token, reason } = await autolinkSessionToken(settings);
    if (!token) {
      const diag = reason && reason !== "ok" ? ` (${reason})` : "";
      return {
        success: false,
        errorCode: "AUTH_REQUIRED",
        error: `Sign in on local LectureScribe (${settings.webAppUrl}) first, then retry.${diag}`,
      };
    }

    let { resp, data } = await postQuizImport(apiBase, token, message.payload);
    if (resp.status === 401) {
      await ext.storage.local.remove(AUTH_TOKEN_STORAGE_KEY).catch(() => {});
      const refreshed = await autolinkSessionToken(settings, { forceRefresh: true });
      if (refreshed.token && refreshed.token !== token) {
        ({ resp, data } = await postQuizImport(apiBase, refreshed.token, message.payload));
        if (resp.status === 401) {
          await ext.storage.local.remove(AUTH_TOKEN_STORAGE_KEY).catch(() => {});
        }
      }
    }

    if (!resp.ok) {
      return { success: false, ...classifyImportHttpError(resp.status, data?.detail, settings.webAppUrl) };
    }
    return { success: true, ...data };
  } catch (err) {
    if (err?.name === "AbortError") {
      return { success: false, errorCode: "TIMEOUT", error: `Request timed out reaching ${apiBase}. Check local backend and retry.` };
    }
    return {
      success: false,
      errorCode: "LOCALHOST_UNREACHABLE",
      error: `Local LectureScribe backend is not reachable at ${apiBase}. Start the local server and retry.`,
    };
  }
}

