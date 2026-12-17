/**
 * LectureScribe Popup Controller
 * Cross-browser compatible for Chromium (Chrome, Edge, Brave) and Mozilla Firefox.
 * Coordinates detected videos display, backend health checking, and lecture navigation.
 */

// Cross-browser namespace support
const ext = typeof browser !== "undefined" ? browser : chrome;

const VIDEO_REGEX = /(?:(?:video\/)?|(?:[/?=]))(\d{6,12})(?:[/?&#]|$)|^(\d+)$/i;

let currentSettings = {
  webAppUrl: "http://localhost:5173",
  apiUrl: "http://localhost:8000",
  userEmail: "dipesh.singh2012@gmail.com"
};

let activeTabId = null;
let refreshSequence = 0;
let currentQuizQaPairs = [];
let currentQuizId = "";
let currentDetectedQuiz = null;

function isQuizPageReadOnly(quiz) {
  return Boolean(quiz && (typeof quiz.isReadOnly === "boolean" ? quiz.isReadOnly : quiz.pageMode === "review"));
}

const FLOW_BUTTONS = [
  { id: "solve-mark-btn", mode: "mark", cls: "ls-btn-primary", label: "⚡ Quick Solve & Mark" },
  { id: "solve-hint-btn", mode: "hint", cls: "ls-btn-secondary", label: "👁 Overlay Only" },
];
const SAVE_BUTTON_LABEL = "💾 Save";
let overlaySessionActive = false;
let activeFlowMode = null;

// DOM Elements
const backendStatusPill = document.getElementById("backend-status");
const backendStatusText = document.getElementById("backend-status-text");
const detectedCount = document.getElementById("detected-count");
const quizSection = document.getElementById("quiz-section");
const quizCount = document.getElementById("quiz-count");
const quizCardContainer = document.getElementById("quiz-card-container");
const videosList = document.getElementById("videos-list");
const manualForm = document.getElementById("manual-form");
const manualInput = document.getElementById("manual-url-input");
const manualError = document.getElementById("manual-error");
const openSettingsBtn = document.getElementById("open-settings-btn");
const openHomeBtn = document.getElementById("open-home-btn");

async function refreshActiveTab() {
  refreshSequence += 1;
  const seq = refreshSequence;
  await Promise.all([loadDetectedQuiz(seq), loadDetectedVideos(seq)]);
}

// Initialize panel
document.addEventListener("DOMContentLoaded", async () => {
  setupEventListeners();
  await loadSettings();
  await Promise.all([checkBackendHealth(), refreshActiveTab()]);
  ext.tabs?.onActivated?.addListener(() => {
    refreshActiveTab();
  });
  ext.tabs?.onUpdated?.addListener((_tabId, changeInfo, tab) => {
    if (tab?.active && (changeInfo.status === "complete" || changeInfo.url)) {
      refreshActiveTab();
    }
  });
});

ext.runtime.onMessage.addListener((message, sender) => {
  if (message?.type === "QUIZ_FLOW_STATE_CHANGED") {
    if (message.tabId && message.tabId === activeTabId) applyFlowState(message.tabId, message.state);
    return;
  }
  if (message?.type === "QUIZ_IMPORT_STATE_CHANGED") {
    if (message.tabId && message.tabId === activeTabId) {
      applyQuizImportState(message.tabId, message.state);
    }
    return;
  }
  if (message?.type === "QUIZ_DETECTED") {
    const senderTabId = sender?.tab?.id;
    if (!activeTabId || !senderTabId || senderTabId === activeTabId) {
      loadDetectedQuiz(refreshSequence);
    }
    return;
  }
  if (message?.type === "QUIZ_IMPORT_PROGRESS") {
    const resEl = document.getElementById("quiz-import-result");
    if (resEl && message.progressText) {
      setQuizResult(resEl, "loading", escapeHtml(message.progressText));
    }
  }
});

function setupEventListeners() {
  openSettingsBtn.addEventListener("click", () => {
    ext.runtime.openOptionsPage();
  });

  openHomeBtn.addEventListener("click", (e) => {
    e.preventDefault();
    const target = currentSettings.webAppUrl || "http://localhost:5173";
    ext.tabs.create({ url: target });
  });

  manualForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleManualSubmit();
  });

  manualInput.addEventListener("input", () => {
    manualError.textContent = "";
  });
}

async function loadSettings() {
  try {
    const resp = await ext.runtime.sendMessage({ type: "GET_SETTINGS" });
    if (resp?.settings) {
      currentSettings = { ...currentSettings, ...resp.settings };
    }
  } catch (err) {
    console.debug("Failed to load settings:", err);
  }
}

async function checkBackendHealth() {
  const apiBase = currentSettings.apiUrl.replace(/\/+$/, "");
  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 2000);
    const res = await fetch(`${apiBase}/health`, { signal: controller.signal });
    clearTimeout(timeoutId);

    if (res.ok) {
      backendStatusPill.className = "ls-status-pill online";
      backendStatusText.textContent = "API Connected";
      backendStatusPill.title = `Connected to ${apiBase}`;
    } else {
      backendStatusPill.className = "ls-status-pill offline";
      backendStatusText.textContent = "API Error";
      backendStatusPill.title = `Server returned status ${res.status}`;
    }
  } catch (err) {
    backendStatusPill.className = "ls-status-pill offline";
    backendStatusText.textContent = "API Offline";
    backendStatusPill.title = `Could not reach ${apiBase}. Ensure backend is running.`;
  }
}

function buildQuizCountText(quiz) {
  const total = quiz.totalCount || quiz.visibleCount || 0;
  if (quiz.pageMode === "in_progress" && quiz.isPaginated && (quiz.pageIndices?.length || 0) <= 1) {
    return `${quiz.visibleCount} of ${total} Qs (visible page)`;
  }
  if (quiz.isPaginated && quiz.visibleCount > 0 && total > quiz.visibleCount) {
    return `${total} Qs (${quiz.visibleCount} on this page · fetches all pages)`;
  }
  return total > 0 ? `${total} Qs` : (quiz.pageMode === "in_progress" ? "In-Progress Quiz" : "Moodle Review");
}

function hideQuizSection() {
  quizSection.hidden = true;
  if (quizCount) quizCount.textContent = "0";
  quizCardContainer.innerHTML = "";
}

function renderQuizReloadCard(tabId) {
  quizSection.hidden = false;
  if (quizCount) quizCount.textContent = "0";
  quizCardContainer.innerHTML = `
    <div class="ls-quiz-card ls-quiz-info-card">
      <div class="ls-card-title">Moodle Quiz Detected</div>
      <p class="ls-quiz-hint">Refresh this tab once so the extension can scan the quiz questions.</p>
      <button type="button" id="quiz-reload-tab-btn" class="ls-btn ls-btn-primary">🔄 Refresh Tab</button>
    </div>
  `;
  const reloadBtn = document.getElementById("quiz-reload-tab-btn");
  reloadBtn?.addEventListener("click", async () => {
    reloadBtn.disabled = true;
    reloadBtn.textContent = "⏳ Refreshing tab...";
    try {
      await ext.tabs.reload(tabId);
    } finally {
      window.close();
    }
  });
}

function renderQuizOverviewHintCard() {
  quizSection.hidden = false;
  if (quizCount) quizCount.textContent = "0";
  quizCardContainer.innerHTML = `
    <div class="ls-quiz-card ls-quiz-info-card">
      <div class="ls-card-title">Moodle Quiz Overview</div>
      <p class="ls-quiz-hint">Open an <strong>Attempt</strong> or <strong>Review</strong> page to send this quiz to LectureScribe.</p>
    </div>
  `;
}

function setQuizResult(resultEl, state, html) {
  if (!resultEl) return;
  resultEl.className = state && state !== "idle" ? `ls-import-result is-${state}` : "ls-import-result";
  resultEl.innerHTML = html || "";
}

function sendWithTimeout(promise, timeoutMs = 20000, timeoutMsg = "Request timed out. Refresh the tab and retry.") {
  let timer;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(timeoutMsg)), timeoutMs);
  });
  return Promise.race([promise, timeoutPromise]).finally(() => clearTimeout(timer));
}

async function openQuizDeepLink(deepLinkPath) {
  const webBase = (currentSettings.webAppUrl || "http://localhost:5173").replace(/\/+$/, "");
  const deepLinkUrl = `${webBase}${deepLinkPath || ""}`;
  const openRes = await ext.runtime.sendMessage({ type: "OPEN_QUIZ_DEEP_LINK", deepLinkPath }).catch(() => null);
  if (!openRes?.success) {
    ext.tabs.create({ url: deepLinkUrl });
  }
}

function renderAlreadyImportedNotice(resultEl, existingImport) {
  const qCount = existingImport.question_count ?? 0;
  const solvedCount = existingImport.answered_pairs_count ?? 0;
  const courseName = existingImport.course_name || "Course";
  const detailText = solvedCount > 0
    ? `${solvedCount}/${qCount} solved in ${courseName}. Click Update LMS to apply LectureScribe answers & submit, or open in LectureScribe.`
    : `Saved in ${courseName} → Quiz tab. Solve it in LectureScribe first, then click Update LMS.`;

  setQuizResult(
    resultEl,
    "success",
    `<div>✓ Saved in LectureScribe (${qCount} Qs)</div>` +
    `<div class="ls-import-meta">${escapeHtml(detailText)}</div>`
  );
}

function formatQaPairsAsJson(qaPairs) {
  const mapping = {};
  for (const pair of qaPairs || []) {
    const key = `Q${pair.id}: ${pair.question || ""}`;
    const val = pair.answer
      ? `${pair.optionLetter ? `(${pair.optionLetter}) ` : ""}${pair.answer}`
      : "(Unsolved)";
    mapping[key] = val;
  }
  return JSON.stringify(mapping, null, 2);
}

function buildQaListRowsHtml(qaPairs, filterQuery = "") {
  const cleanFilter = String(filterQuery || "").trim().toLowerCase();
  const filtered = (qaPairs || []).filter((p) => {
    if (!cleanFilter) return true;
    return (
      `q${p.id}`.includes(cleanFilter) ||
      String(p.question || "").toLowerCase().includes(cleanFilter) ||
      String(p.answer || "").toLowerCase().includes(cleanFilter) ||
      String(p.source || "").toLowerCase().includes(cleanFilter)
    );
  });
  if (!filtered.length) {
    return '<div class="ls-qa-empty">No matching questions or answers.</div>';
  }
  return filtered
    .map((p) => {
      const sourceLabel = p.source || "Unsolved";
      const sourceSlug = sourceLabel.toLowerCase();
      const optBadge = p.optionLetter
        ? `<span class="ls-qa-opt">${escapeHtml(p.optionLetter)}</span>`
        : "";
      const valText = p.answer ? escapeHtml(p.answer) : "Not solved in LectureScribe yet";
      return `
        <div class="ls-qa-item">
          <div class="ls-qa-key-row">
            <span class="ls-qa-qnum">Q${escapeHtml(String(p.id))}</span>
            <span class="ls-qa-key">${escapeHtml(p.question)}</span>
          </div>
          <div class="ls-qa-val-row">
            ${optBadge}
            <span class="ls-qa-val ${p.answer ? "" : "is-empty"}">${valText}</span>
            <span class="ls-qa-source is-${escapeHtml(sourceSlug)}">${escapeHtml(sourceLabel)}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function countAnsweredPairs(qaPairs) {
  return (qaPairs || []).filter((p) => p.answerIndex !== null && p.answerIndex !== undefined).length;
}

function renderQuizQaPanel(containerEl, quizId, qaPairs) {
  if (!containerEl) return;
  const pairs = Array.isArray(qaPairs) ? qaPairs : [];
  currentQuizId = String(quizId || "");
  currentQuizQaPairs = pairs;
  if (!pairs.length) {
    containerEl.innerHTML = "";
    return;
  }

  const answered = countAnsweredPairs(pairs);
  containerEl.innerHTML = `
    <div id="quiz-qa-panel" class="ls-qa-panel">
      <div class="ls-qa-header">
        <button type="button" id="quiz-qa-toggle-btn" class="ls-qa-toggle" aria-expanded="false">
          <span class="ls-qa-caret">▸</span>
          <span>LectureScribe Solution (<span id="quiz-qa-count">${answered}/${pairs.length}</span>)</span>
        </button>
        <div class="ls-qa-actions">
          <button type="button" id="quiz-qa-refresh-btn" class="ls-btn ls-btn-sub" title="Refresh answers from LectureScribe">↻ Refresh</button>
          <button type="button" id="quiz-qa-copy-btn" class="ls-btn ls-btn-sub" title="Copy LectureScribe Q&amp;A JSON">📋 Copy JSON</button>
        </div>
      </div>
      <div id="quiz-qa-body" class="ls-qa-body" hidden>
        <input type="text" id="quiz-qa-filter" class="ls-qa-filter" placeholder="Filter questions or answers..." autocomplete="off" spellcheck="false" />
        <div id="quiz-qa-list" class="ls-qa-list">${buildQaListRowsHtml(pairs)}</div>
      </div>
    </div>
  `;

  const toggleBtn = document.getElementById("quiz-qa-toggle-btn");
  const qaBody = document.getElementById("quiz-qa-body");
  const filterInput = document.getElementById("quiz-qa-filter");
  const listEl = document.getElementById("quiz-qa-list");
  const countEl = document.getElementById("quiz-qa-count");
  const refreshBtn = document.getElementById("quiz-qa-refresh-btn");
  const copyBtn = document.getElementById("quiz-qa-copy-btn");

  const redrawQaRows = () => {
    const nextAns = countAnsweredPairs(currentQuizQaPairs);
    if (countEl) countEl.textContent = `${nextAns}/${currentQuizQaPairs.length}`;
    if (listEl) listEl.innerHTML = buildQaListRowsHtml(currentQuizQaPairs, filterInput?.value || "");
  };

  toggleBtn?.addEventListener("click", () => {
    const isExpanded = toggleBtn.getAttribute("aria-expanded") !== "false";
    toggleBtn.setAttribute("aria-expanded", String(!isExpanded));
    const caret = toggleBtn.querySelector(".ls-qa-caret");
    if (caret) caret.textContent = isExpanded ? "▸" : "▾";
    if (qaBody) qaBody.hidden = isExpanded;
  });

  filterInput?.addEventListener("input", () => {
    if (listEl) listEl.innerHTML = buildQaListRowsHtml(currentQuizQaPairs, filterInput.value);
  });

  refreshBtn?.addEventListener("click", async () => {
    if (!currentQuizId) return;
    const origText = refreshBtn.textContent;
    refreshBtn.disabled = true;
    refreshBtn.textContent = "⏳";
    try {
      const res = await ext.runtime.sendMessage({ type: "GET_QUIZ_QA_PAIRS", quizId: currentQuizId });
      if (res?.success && Array.isArray(res.qa_pairs)) {
        currentQuizQaPairs = res.qa_pairs;
        redrawQaRows();
      }
    } finally {
      refreshBtn.disabled = false;
      refreshBtn.textContent = origText;
    }
  });

  copyBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(formatQaPairsAsJson(currentQuizQaPairs));
      const origText = copyBtn.textContent;
      copyBtn.textContent = "✓ Copied";
      setTimeout(() => {
        copyBtn.textContent = origText;
      }, 1500);
    } catch (_) {}
  });
}

function renderDetectedQuizCard(tabId, quiz, authStatus, importState = null, existingImport = null) {
  quizSection.hidden = false;
  if (quizCount) quizCount.textContent = "1";
  currentDetectedQuiz = quiz || null;
  const isInProgress = quiz.pageMode === "in_progress";
  const isReadOnlyPage = isQuizPageReadOnly(quiz);
  const isAlreadySaved = Boolean(existingImport?.imported);
  const title = quiz.quiz_title || "LMS Quiz";
  const course = quiz.course_name || "Course";
  const qMeta = buildQuizCountText(quiz);
  const modeTag = isReadOnlyPage
    ? '<span class="ls-card-tag">Read-only Review</span>'
    : (isInProgress ? '<span class="ls-card-tag">In Progress</span>' : "");
  const savedTag = isAlreadySaved ? '<span class="ls-card-tag cached" id="quiz-saved-tag">✓ Saved</span>' : "";
  const linkedTag = authStatus?.hasToken ? '<span class="ls-card-tag cached" id="quiz-linked-tag">🔗 Linked</span>' : "";
  const grade = quiz.summary_info?.grade ? `<span class="ls-card-tag">${escapeHtml(quiz.summary_info.grade)}</span>` : "";
  const hintHtml = (isInProgress && !isAlreadySaved)
    ? '<p class="ls-quiz-hint">Quick Solve imports, solves with AI and marks Moodle. Save only stores it for later.</p>'
    : "";

  const flowButtons = FLOW_BUTTONS
    .filter((b) => !(isReadOnlyPage && b.mode === "mark"))
    .map((b) => `<button type="button" id="${b.id}" class="ls-btn ${b.cls}">${escapeHtml(b.label)}</button>`)
    .join("");
  const utilityRow =
    `<div class="ls-utility-row">` +
    `<button type="button" id="send-quiz-btn" class="ls-btn ls-btn-sub">${isAlreadySaved ? "💾 Re-save" : SAVE_BUTTON_LABEL}</button>` +
    (isAlreadySaved ? `<button type="button" id="open-existing-quiz-btn" class="ls-btn ls-btn-sub">↗ Open in LectureScribe</button>` : "") +
    `</div>`;
  const actionsHtml = flowButtons + utilityRow;

  quizCardContainer.innerHTML = `
    <div class="ls-video-card ls-quiz-card">
      ${renderQuizBanners(authStatus)}
      <div class="ls-card-header">
        <div class="ls-card-info">
          <div class="ls-card-title" title="${escapeHtml(title)}">${escapeHtml(title)}</div>
          <div class="ls-card-meta">
            <span class="ls-id-badge">${escapeHtml(qMeta)}</span>
            ${modeTag}
            ${savedTag}
            ${linkedTag}
            <span class="ls-card-tag">${escapeHtml(course)}</span>
            ${grade}
          </div>
        </div>
      </div>
      <div class="ls-card-actions">
        ${actionsHtml}
        <div class="ls-import-result" id="quiz-import-result" role="status" aria-live="polite"></div>
        ${hintHtml}
      </div>
      <div id="quiz-qa-slot"></div>
    </div>
  `;
  bindQuizBannerButtons();
  const sendBtn = document.getElementById("send-quiz-btn");
  const resultEl = document.getElementById("quiz-import-result");
  const qaSlot = document.getElementById("quiz-qa-slot");
  document.getElementById("open-existing-quiz-btn")?.addEventListener("click", () => {
    openQuizDeepLink(existingImport?.deep_link_path || "");
  });
  sendBtn?.addEventListener("click", () => handleSendQuizClick(tabId, sendBtn, resultEl));
  for (const b of FLOW_BUTTONS) {
    document.getElementById(b.id)?.addEventListener("click", () => handleAutoFlowClick(tabId, b.mode, resultEl));
  }
  if (isAlreadySaved && Array.isArray(existingImport?.qa_pairs) && existingImport.qa_pairs.length > 0) {
    renderQuizQaPanel(qaSlot, existingImport.quiz_id, existingImport.qa_pairs);
  }
  if (importState) {
    applyQuizImportState(tabId, importState);
  } else if (isAlreadySaved) {
    renderAlreadyImportedNotice(resultEl, existingImport);
  }
}

function renderQuizBanners(authStatus) {
  let html = "";
  if (authStatus && !authStatus.isLocalhostApi) {
    html += `
      <div class="ls-banner ls-warning-banner">
        <span>Quiz import only sends to <strong>localhost</strong>. Set API URL to <code>http://localhost:8000</code>.</span>
        <button type="button" id="quiz-open-settings-btn" class="ls-btn ls-btn-sub">Settings</button>
      </div>
    `;
  }
  if (authStatus && !authStatus.hasToken) {
    html += `
      <div class="ls-banner ls-auth-banner" id="quiz-auth-banner">
        <span>Not linked yet. Sign in on LectureScribe to autolink.</span>
        <button type="button" id="quiz-connect-btn" class="ls-btn ls-btn-sub">🔗 Connect / Sign in</button>
      </div>
    `;
  }
  return html;
}

function bindQuizBannerButtons() {
  document.getElementById("quiz-open-settings-btn")?.addEventListener("click", () => {
    ext.runtime.openOptionsPage();
  });
  const connectBtn = document.getElementById("quiz-connect-btn");
  connectBtn?.addEventListener("click", async () => {
    const resultEl = document.getElementById("quiz-import-result");
    const origText = connectBtn.textContent;
    connectBtn.disabled = true;
    connectBtn.textContent = "⏳ Linking...";
    try {
      const res = await ext.runtime.sendMessage({ type: "CONNECT_LECTURESCRIBE" });
      if (res?.linked) {
        document.getElementById("quiz-auth-banner")?.remove();
        setQuizResult(resultEl, "success", "✓ Automatically linked to your LectureScribe session!");
      } else if (res?.openedTab) {
        setQuizResult(resultEl, "loading", "Opened LectureScribe sign-in tab. After signing in, return here and click Send.");
      } else {
        setQuizResult(resultEl, "error", `✕ ${escapeHtml(res?.error || "Could not connect to LectureScribe.")}`);
      }
    } catch (err) {
      setQuizResult(resultEl, "error", `✕ ${escapeHtml(err?.message || "Could not connect to LectureScribe.")}`);
    } finally {
      connectBtn.disabled = false;
      connectBtn.textContent = origText;
    }
  });
}

function renderQuizImportSuccess(resultEl, importRes) {
  const deepLinkPath = importRes.deep_link_path || "";
  setQuizResult(
    resultEl,
    "success",
    `<div>✓ Saved <strong>${escapeHtml(importRes.quiz_title)}</strong> (${importRes.question_count} Qs)</div>` +
    `<div class="ls-import-meta">Saved to: <strong>${escapeHtml(importRes.course_name)}</strong> → Quiz tab → Past Quizzes</div>` +
    `<button type="button" id="open-imported-quiz-btn" class="ls-btn ls-btn-secondary ls-open-quiz-btn">↗ Open Quiz in LectureScribe</button>`
  );
  document.getElementById("open-imported-quiz-btn")?.addEventListener("click", () => {
    openQuizDeepLink(deepLinkPath);
  });
  if (importRes?.quiz_id) {
    const qaSlot = document.getElementById("quiz-qa-slot");
    if (qaSlot) {
      ext.runtime
        .sendMessage({ type: "GET_QUIZ_QA_PAIRS", quizId: importRes.quiz_id })
        .then((res) => {
          if (res?.success && Array.isArray(res.qa_pairs) && res.qa_pairs.length > 0) {
            renderQuizQaPanel(document.getElementById("quiz-qa-slot"), importRes.quiz_id, res.qa_pairs);
          }
        })
        .catch(() => {});
    }
  }
}

function applyQuizImportState(tabId, state) {
  if (!state || tabId !== activeTabId) return;
  const sendBtn = document.getElementById("send-quiz-btn");
  const resultEl = document.getElementById("quiz-import-result");
  if (!resultEl) return;

  if (state.status === "extracting" || state.status === "sending") {
    if (sendBtn) {
      sendBtn.disabled = true;
      sendBtn.textContent = state.status === "extracting" ? "⏳ Extracting..." : "⏳ Sending...";
    }
    setQuizResult(resultEl, "loading", escapeHtml(state.progressText || "Working..."));
    return;
  }
  if (sendBtn) sendBtn.disabled = false;
  if (state.status === "success" && state.result) {
    renderQuizImportSuccess(resultEl, state.result);
    if (sendBtn) {
      sendBtn.className = "ls-btn ls-btn-sub";
      sendBtn.textContent = "💾 Re-save";
    }
    return;
  }
  if (sendBtn) sendBtn.textContent = SAVE_BUTTON_LABEL;
  if (state.status === "error") {
    setQuizResult(resultEl, "error", `✕ ${escapeHtml(state.error || "Quiz import failed")}`);
    if (state.errorCode === "AUTH_REQUIRED") {
      refreshQuizAuthBanner();
    }
  }
}

function renderUpdateLmsSuccess(resultEl, tabId, res) {
  if (res.mode === "advance") {
    const tail = res.atLastPage ? " \u2014 last page reached, review and click Finish yourself" : (res.incomplete ? " \u2014 stopped: a question has no LectureScribe answer" : "");
    setQuizResult(resultEl, "success", `<div>\u2713 Marked ${res.appliedCount ?? res.markedTotal} answers across ${res.pagesMarked} page(s)${tail}</div>`);
    return;
  }
  if (res.mode === "overlay") {
    overlaySessionActive = true;
    syncOverlayToggleButton();
    setQuizResult(
      resultEl,
      "success",
      `<div>✓ Overlay active: highlighted ${res.overlayCount}/${res.visibleQuestions} LectureScribe solutions</div>` +
      `<button type="button" id="clear-lms-overlay-btn" class="ls-btn ls-btn-sub ls-open-quiz-btn">✕ Remove Overlay</button>`
    );
    document.getElementById("clear-lms-overlay-btn")?.addEventListener("click", () => handleClearOverlay(tabId, resultEl));
    return;
  }
  const submitInfo = res.submitted
    ? ` &amp; clicked "${escapeHtml(res.submitButtonLabel || "Submit")}"`
    : (res.autoSubmit === false ? " — review the page, then click Submit yourself" : " (no submit button found on this page)");
  setQuizResult(
    resultEl,
    "success",
    `<div>✓ Applied ${res.appliedCount}/${res.visibleQuestions} answers on Moodle${submitInfo}</div>`
  );
}

function syncOverlayToggleButton() {
  const hintBtn = document.getElementById("solve-hint-btn");
  if (!hintBtn || hintBtn.disabled) return;
  hintBtn.textContent = overlaySessionActive ? "✕ Remove Overlay" : "👁 Overlay Only";
}

async function handleClearOverlay(tabId, resultEl) {
  overlaySessionActive = false;
  syncOverlayToggleButton();
  await ext.runtime.sendMessage({ type: "CLEAR_OVERLAY_SESSION", tabId }).catch(() => {});
  await ext.tabs.sendMessage(tabId, { type: "CLEAR_LECTURESCRIBE_OVERLAY" }).catch(() => {});
  setQuizResult(resultEl, "success", "✓ Removed Moodle overlay");
}

function setFlowButtonsBusy(busy, mode = activeFlowMode) {
  activeFlowMode = busy ? (mode || activeFlowMode) : null;
  for (const b of FLOW_BUTTONS) {
    const el = document.getElementById(b.id);
    if (!el) continue;
    el.disabled = busy;
    if (busy) {
      const isActive = !activeFlowMode || b.mode === activeFlowMode;
      el.textContent = isActive ? "⏳ Working..." : b.label;
    } else {
      el.textContent = b.label;
    }
  }
  if (!busy) syncOverlayToggleButton();
}

function applyFlowState(tabId, state) {
  if (tabId !== activeTabId) return;
  const resultEl = document.getElementById("quiz-import-result");
  if (!state) {
    const wasOverlayActive = overlaySessionActive;
    overlaySessionActive = false;
    setFlowButtonsBusy(false);
    if (wasOverlayActive && resultEl) {
      resultEl.hidden = true;
      resultEl.className = "ls-quiz-result";
      resultEl.innerHTML = "";
    }
    return;
  }
  overlaySessionActive = Boolean(state.overlayActive);
  if (!resultEl) return;
  if (state.status === "running") {
    setFlowButtonsBusy(true, state.flowMode || activeFlowMode);
    setQuizResult(resultEl, "loading", escapeHtml(state.text || "Working..."));
    return;
  }
  setFlowButtonsBusy(false);
  if (state.status === "done" && state.result) {
    renderUpdateLmsSuccess(resultEl, tabId, { success: true, ...state.result });
  } else if (state.status === "error") {
    const stage = state.stage ? ` (${escapeHtml(state.stage)} step)` : "";
    setQuizResult(resultEl, "error", `✕ ${escapeHtml(state.text || "Auto flow failed.")}${stage}`);
  }
}

async function handleAutoFlowClick(tabId, mode, resultEl) {
  if (!resultEl) return;
  if (mode === "hint" && overlaySessionActive) {
    await handleClearOverlay(tabId, resultEl);
    return;
  }
  setFlowButtonsBusy(true, mode);
  setQuizResult(resultEl, "loading", "Starting... You can close this popup; progress shows on the Moodle page.");
  try {
    const res = await sendWithTimeout(
      ext.runtime.sendMessage({ type: "IMPORT_SOLVE_UPDATE_LMS", tabId, markAnswers: mode === "mark", advance: mode === "mark", autoSubmit: false }),
      240000,
      "Timed out. Check the quiz in LectureScribe and retry."
    );
    if (res?.running) return;
    setFlowButtonsBusy(false);
    if (res && !res.success) {
      applyFlowState(tabId, { status: "error", stage: res.stage, text: res.error });
    } else if (res?.success) {
      renderUpdateLmsSuccess(resultEl, tabId, res);
      if (Array.isArray(res.qa_pairs) && res.qa_pairs.length > 0) {
        renderQuizQaPanel(document.getElementById("quiz-qa-slot"), res.quiz_id, res.qa_pairs);
      }
    }
  } catch (err) {
    applyFlowState(tabId, { status: "error", text: err?.message || "Auto flow failed." });
  }
}

async function handleSendQuizClick(tabId, sendBtn, resultEl) {
  sendBtn.disabled = true;
  sendBtn.textContent = "⏳ Extracting...";
  setQuizResult(resultEl, "loading", "Extracting questions from Moodle...");
  try {
    const res = await sendWithTimeout(
      ext.runtime.sendMessage({ type: "START_LMS_QUIZ_IMPORT", tabId }),
      35000,
      "Timed out importing quiz. Refresh the Moodle tab and retry."
    );
    if (res?.success) {
      applyQuizImportState(tabId, { status: "success", result: res });
    } else {
      applyQuizImportState(tabId, {
        status: "error",
        errorCode: res?.errorCode || "SERVER_ERROR",
        error: res?.error || "Quiz import failed",
      });
    }
  } catch (err) {
    applyQuizImportState(tabId, {
      status: "error",
      errorCode: "LOCALHOST_UNREACHABLE",
      error: err?.message || "Failed to send quiz",
    });
  }
}

async function refreshQuizAuthBanner() {
  const existing = document.getElementById("quiz-auth-banner");
  if (existing) return;
  const authStatus = await ext.runtime.sendMessage({ type: "GET_AUTH_STATUS" }).catch(() => null);
  if (authStatus && !authStatus.hasToken) {
    const card = quizCardContainer.querySelector(".ls-quiz-card");
    if (card) {
      card.insertAdjacentHTML("afterbegin", renderQuizBanners({ hasToken: false, isLocalhostApi: true }));
      bindQuizBannerButtons();
    }
  }
}

async function loadDetectedQuiz(seq = refreshSequence) {
  try {
    const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
    if (seq !== refreshSequence) return;
    if (!tab?.id) {
      activeTabId = null;
      hideQuizSection();
      return;
    }
    activeTabId = tab.id;
    const [quizRes, authStatus] = await Promise.all([
      ext.runtime.sendMessage({ type: "GET_DETECTED_QUIZZES", tabId: tab.id }),
      ext.runtime.sendMessage({ type: "GET_AUTH_STATUS" }),
    ]);
    if (seq !== refreshSequence) return;
    const quiz = quizRes?.quiz;
    if (!quiz) {
      const tabUrl = tab.url || "";
      if (/\/mod\/quiz\/(review|attempt)\.php/i.test(tabUrl)) {
        renderQuizReloadCard(tab.id);
      } else if (/\/mod\/quiz\/view\.php/i.test(tabUrl)) {
        renderQuizOverviewHintCard();
      } else {
        hideQuizSection();
      }
      return;
    }
    if (quiz.pageMode !== "review" && quiz.pageMode !== "in_progress") {
      hideQuizSection();
      return;
    }
    renderDetectedQuizCard(tab.id, quiz, authStatus, quizRes?.importState || null, quizRes?.existingImport || null);
    applyFlowState(tab.id, quizRes?.flowState || null);
  } catch (err) {
    console.debug("Error loading detected quiz:", err);
    hideQuizSection();
  }
}

async function loadDetectedVideos(seq = refreshSequence) {
  try {
    const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
    if (seq !== refreshSequence) return;
    if (!tab) {
      renderEmptyState("Unable to inspect current tab.");
      return;
    }

    const response = await ext.runtime.sendMessage({
      type: "GET_DETECTED_VIDEOS",
      tabId: tab.id
    });
    if (seq !== refreshSequence) return;

    const videos = response?.videos || [];
    detectedCount.textContent = String(videos.length);

    if (videos.length === 0) {
      renderEmptyState("No videos detected on this tab.<br>Navigate to a page with video embeds or paste an ID below.");
      return;
    }

    renderVideosList(videos);
  } catch (err) {
    console.error("Error loading detected videos:", err);
    renderEmptyState("Error scanning tab for videos.");
  }
}

function renderEmptyState(message) {
  videosList.innerHTML = `
    <div class="ls-empty-state">
      <div class="ls-empty-icon">📺</div>
      <p>${message}</p>
    </div>
  `;
}

function renderVideosList(videos) {
  videosList.innerHTML = "";

  for (const video of videos) {
    const card = document.createElement("div");
    card.className = "ls-video-card";
    card.dataset.videoId = video.videoId;

    const typeLabel = video.type === "player_embed" ? "Player Embed" :
                      video.type === "embedded_iframe" ? "Embedded Iframe" :
                      video.type === "direct_page" ? "Direct Page" : "Page Link";

    card.innerHTML = `
      <div class="ls-card-header">
        <div class="ls-card-info">
          <div class="ls-card-title" title="${escapeHtml(video.title || `Video ${video.videoId}`)}">
            ${escapeHtml(video.title || `Video ${video.videoId}`)}
          </div>
          <div class="ls-card-meta">
            <span class="ls-id-badge">ID: ${video.videoId}</span>
            <span class="ls-card-tag">${typeLabel}</span>
            <span class="ls-card-tag status-tag" id="status-tag-${video.videoId}">Checking cache...</span>
          </div>
        </div>
      </div>
      <div class="ls-card-actions">
        <button class="ls-btn ls-btn-primary btn-open-main" data-id="${video.videoId}">
          🚀 Open in LectureScribe
        </button>
        <button class="ls-btn ls-btn-secondary btn-copy-import" data-id="${video.videoId}">
          📥 Copy to LectureScribe
        </button>
        <div class="ls-sub-actions">
          <button class="ls-btn ls-btn-sub btn-copy" data-id="${video.videoId}" title="Copy Video ID">
            📋 Copy ID
          </button>
        </div>
        <div class="ls-import-result" id="import-result-${video.videoId}"></div>
      </div>
    `;

    // Hook up buttons
    card.querySelector(".btn-open-main").addEventListener("click", () => {
      openLecture(video.videoId, "transcript");
    });
    card.querySelector(".btn-copy").addEventListener("click", async (e) => {
      try {
        await navigator.clipboard.writeText(video.videoId);
        const originalText = e.target.textContent;
        e.target.textContent = "✓ Copied";
        setTimeout(() => { e.target.textContent = originalText; }, 1500);
      } catch (err) {
        // Fallback
      }
    });

    // Copy to LectureScribe (Import) Handler
    const importBtn = card.querySelector(".btn-copy-import");
    const importResult = card.querySelector(`#import-result-${video.videoId}`);

    importBtn.addEventListener("click", async () => {
      importBtn.disabled = true;
      const originalText = importBtn.innerHTML;
      importBtn.innerHTML = "⏳ Importing to LectureScribe...";
      importResult.innerHTML = '<span class="ls-loading-text">Extracting transcripts & generating AI summary...</span>';

      try {
        const res = await ext.runtime.sendMessage({
          type: "IMPORT_LECTURE",
          videoId: video.videoId,
          title: video.title,
          courseName: video.courseName || null,
          lmsPageUrl: video.lmsPageUrl || video.referer || null,
          playerConfig: video.playerConfig || null,
          email: currentSettings.userEmail || "dipesh.singh2012@gmail.com"
        });

        if (res && res.success) {
          importBtn.innerHTML = "✓ Copied to LectureScribe";
          importBtn.classList.add("ls-btn-success");
          importResult.innerHTML = `<span class="ls-success-text">✓ Saved to ${res.course_name || "LectureScribe"}!</span>`;
          setTimeout(() => {
            ext.runtime.sendMessage({
              type: "OPEN_LECTURE",
              videoId: video.videoId,
              courseSlug: res.course_slug || null,
              tab: "transcript"
            }).catch(() => {});
          }, 400);
        } else {
          importBtn.disabled = false;
          importBtn.innerHTML = originalText;
          importResult.innerHTML = `<span class="ls-error-text">✕ ${res?.error || 'Import failed'}</span>`;
        }
      } catch (err) {
        importBtn.disabled = false;
        importBtn.innerHTML = originalText;
        importResult.innerHTML = `<span class="ls-error-text">✕ Error: ${err.message}</span>`;
      }
    });

    videosList.appendChild(card);

    // Asynchronously check backend cache status
    checkVideoCacheStatus(video.videoId);
  }
}

async function checkVideoCacheStatus(videoId) {
  const statusEl = document.getElementById(`status-tag-${videoId}`);
  if (!statusEl) return;

  try {
    const res = await ext.runtime.sendMessage({
      type: "CHECK_LECTURE_STATUS",
      videoId: videoId
    });

    if (res && res.success) {
      if (res.cached) {
        statusEl.className = "ls-card-tag cached";
        statusEl.textContent = res.course_name ? `✓ ${res.course_name}` : "✓ In DB";
        statusEl.title = "Transcript and summary are saved in LectureScribe";
      } else {
        statusEl.className = "ls-card-tag";
        statusEl.textContent = "Ready to Import";
        statusEl.title = "Click 'Copy to LectureScribe' to ingest";
      }
    } else {
      statusEl.className = "ls-card-tag";
      statusEl.textContent = "Ready";
    }
  } catch (e) {
    statusEl.textContent = "Ready";
  }
}


function handleManualSubmit() {
  const raw = manualInput.value.trim();
  if (!raw) {
    manualError.textContent = "Please enter a Video URL or Video ID";
    return;
  }

  const match = raw.match(VIDEO_REGEX);
  const videoId = match ? (match[1] || match[2]) : null;

  if (!videoId) {
    manualError.textContent = "Invalid Video URL or ID. Example: 76979871";
    return;
  }

  openLecture(videoId, "transcript");
}

function openLecture(videoId, tab = "transcript") {
  ext.runtime.sendMessage({
    type: "OPEN_LECTURE",
    videoId: videoId,
    tab: tab
  });
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
