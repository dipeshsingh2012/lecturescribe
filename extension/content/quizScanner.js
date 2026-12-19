/**
 * LectureScribe LMS Quiz Scanner & Structured JSON Extractor (v1 MVP)
 * Detects Moodle quiz review pages (`mod/quiz/review.php`), handles pagination
 * (`showall=1` + sequential `&page=0..N` fallback), and builds clean JSON.
 */
(function () {
  const MAX_QUIZ_PAGES = 25;
  const PAGE_FETCH_DELAY_MS = 150;
  const PAGE_FETCH_CONCURRENCY = 4;
  const FINISH_LABEL_RE = /finish|submit/i;
  const PAGE_FETCH_TIMEOUT_MS = 10000;

  function cleanText(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function normCompare(text) {
    return cleanText(text).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  }

  function isMoodleQuizAttemptPage(url) {
    return /\/mod\/quiz\/attempt\.php/i.test(String(url || ""));
  }

  function isMoodleQuizReviewPage(url, doc) {
    if (isMoodleQuizAttemptPage(url)) return false;
    if (/\/mod\/quiz\/review\.php/i.test(String(url || ""))) return true;
    return Boolean(doc?.querySelector(".que.multichoice, .que.truefalse") && doc?.querySelector(".rui-quizreviewsummary, table.quizreviewsummary"));
  }

  function parseUrlSafe(rawUrl, baseUrl = "https://moodle.local") {
    let safeBase = "https://moodle.local";
    try {
      if (baseUrl) safeBase = new URL(String(baseUrl)).href;
    } catch (_) {}
    try {
      return new URL(String(rawUrl || ""), safeBase);
    } catch (_) {
      try {
        return new URL(String(rawUrl || ""), "https://moodle.local");
      } catch (_) {
        return new URL("https://moodle.local");
      }
    }
  }

  function detectPagination(doc, pageUrl) {
    const visibleCount = doc?.querySelectorAll(".que")?.length || 0;
    const navButtons = doc?.querySelectorAll('.qn_buttons a.qnbutton, a[id^="quiznavbutton"]')?.length || 0;
    const totalCount = Math.max(visibleCount, navButtons);
    const parsedUrl = parseUrlSafe(pageUrl || "https://moodle.local/mod/quiz/review.php");
    const currentPage = Math.max(0, Number.parseInt(parsedUrl.searchParams.get("page") || "0", 10) || 0);
    const showAllEl = doc?.querySelector('a[href*="showall=1"]');
    const showAllUrl = showAllEl ? parseUrlSafe(showAllEl.getAttribute("href"), pageUrl).href : null;

    const foundPages = new Set([currentPage]);
    for (const link of doc?.querySelectorAll('a[href*="page="]') || []) {
      const resolved = parseUrlSafe(link.getAttribute("href"), pageUrl);
      if (/\/mod\/quiz\/summary\.php/i.test(resolved.pathname || "")) continue;
      const pVal = resolved.searchParams.get("page");
      const num = Number.parseInt(pVal ?? "", 10);
      if (Number.isFinite(num) && num >= 0) foundPages.add(num);
    }
    const maxPage = Math.max(...foundPages);
    const accessiblePages = Array.from(foundPages).filter((p) => p < MAX_QUIZ_PAGES).sort((a, b) => a - b);
    const pageIndices = isMoodleQuizAttemptPage(pageUrl)
      ? accessiblePages
      : Array.from({ length: Math.min(maxPage + 1, MAX_QUIZ_PAGES) }, (_, idx) => idx);
    const isPaginated = totalCount > visibleCount || Boolean(showAllUrl) || maxPage > 0 || pageIndices.length > 1;
    return { visibleCount, totalCount, currentPage, isPaginated, showAllUrl, pageIndices, accessiblePages };
  }

  function buildShowAllUrl(pageUrl, showAllHref = null) {
    if (showAllHref) return parseUrlSafe(showAllHref, pageUrl).href;
    const u = parseUrlSafe(pageUrl);
    u.searchParams.delete("page");
    u.searchParams.set("showall", "1");
    return u.href;
  }

  function buildPageUrl(pageUrl, pageIndex) {
    const u = parseUrlSafe(pageUrl);
    u.searchParams.delete("showall");
    u.searchParams.set("page", String(pageIndex));
    return u.href;
  }

  function extractSummaryInfo(doc) {
    const info = {};
    for (const box of doc?.querySelectorAll(".rui-infobox") || []) {
      const key = cleanText(box.querySelector(".rui-infobox-title")?.textContent).toLowerCase();
      const val = cleanText(box.querySelector('[class*="rui-infobox-content"]')?.textContent);
      if (key && val) info[key] = val;
    }
    for (const row of doc?.querySelectorAll("table.quizreviewsummary tr") || []) {
      const key = cleanText(row.querySelector("th")?.textContent).toLowerCase();
      const val = cleanText(row.querySelector("td")?.textContent);
      if (key && val && !info[key]) info[key] = val;
    }
    return info;
  }

  function extractQuizMetadataFromDoc(doc, pageUrl) {
    const titleEl = doc?.querySelector("h1.sa-qah-title, .page-header-headings h1, #page-header h1");
    const rawPageTitle = cleanText(doc?.querySelector("title")?.textContent);
    const titleFallback = rawPageTitle ? cleanText(rawPageTitle.split(":")[0].split("|")[0]) : "";
    const quizTitle = cleanText(titleEl?.textContent) || titleFallback || "Imported LMS Quiz";

    const courseFromHelper = globalThis.LectureScribeLmsContext?.extractLmsCourseContext?.(doc);
    const crumbEl = doc?.querySelector('nav.ba-crumb a, .breadcrumb-item a[href*="/course/view.php"]');
    const courseName = courseFromHelper || cleanText(crumbEl?.textContent) || "Course";

    const canonical = doc?.querySelector('link[rel="canonical"]')?.getAttribute("href") || pageUrl || "";
    const params = parseUrlSafe(canonical).searchParams;
    const fallbackParams = parseUrlSafe(pageUrl || "").searchParams;
    const attemptId = (params.get("attempt") || fallbackParams.get("attempt") || "").trim();
    const cmid = (params.get("cmid") || fallbackParams.get("cmid") || "").trim();

    return {
      quiz_title: quizTitle,
      course_name: courseName,
      attempt_id: attemptId,
      cmid,
      summary_info: extractSummaryInfo(doc),
    };
  }

  function isOptionMarkedCorrect(optEl) {
    if (!optEl || optEl.classList?.contains("incorrect")) return false;
    if (optEl.classList?.contains("correct")) return true;
    const hasNeg = Boolean(
      optEl.querySelector(
        '.incorrect, .text-danger, .fa-times, .fa-xmark, [title="Incorrect" i], [aria-label="Incorrect" i], img[alt="Incorrect" i]'
      )
    );
    if (hasNeg) return false;
    return Boolean(
      optEl.querySelector(
        '.correct, .text-success, .fa-check, .fa-circle-check, [title="Correct" i], [aria-label="Correct" i], img[alt="Correct" i]'
      )
    );
  }

  function isQuestionGradedCorrect(qEl, lmsState, lmsGrade) {
    if (!qEl || qEl.classList?.contains("incorrect") || qEl.classList?.contains("partiallycorrect")) {
      return false;
    }
    if (qEl.classList?.contains("correct") || /^correct$/i.test(cleanText(lmsState))) {
      return true;
    }
    const gradeMatch = cleanText(lmsGrade).match(/(\d+(?:\.\d+)?)\s+out\s+of\s+(\d+(?:\.\d+)?)/i);
    if (gradeMatch) {
      const earned = Number.parseFloat(gradeMatch[1]);
      const max = Number.parseFloat(gradeMatch[2]);
      if (Number.isFinite(earned) && Number.isFinite(max) && earned > 0 && Math.abs(earned - max) < 1e-6) {
        return true;
      }
    }
    return false;
  }

  function resolveCorrectIndex(options, rightAnswerRaw, selectedIndex = -1, questionCorrect = false) {
    const cleanedRa = cleanText(rightAnswerRaw)
      .replace(/^(?:the\s+)?correct\s+answers?\s+(?:is|are)\s*:?\s*/i, "")
      .replace(/^['"]|['"]$/g, "")
      .replace(/\.+$/, "")
      .trim();
    const cleanedWithoutLetter = cleanedRa.replace(/^[a-z]\s*[.)]\s+/i, "").trim();
    if (cleanedRa) {
      const raNorm = normCompare(cleanedRa);
      const raAltNorm = normCompare(cleanedWithoutLetter);
      const exactIdx = options.findIndex((o) => {
        const optNorm = normCompare(o.text);
        return optNorm === raNorm || (raAltNorm && optNorm === raAltNorm);
      });
      if (exactIdx >= 0) return exactIdx;
      if (/^[a-l]$/i.test(cleanedRa)) {
        const letterIdx = cleanedRa.toLowerCase().charCodeAt(0) - 97;
        if (letterIdx >= 0 && letterIdx < options.length) return letterIdx;
      }
      const searchNorm = raAltNorm || raNorm;
      if (searchNorm.length >= 2) {
        let bestIdx = -1;
        let bestScore = -1;
        options.forEach((o, idx) => {
          const optNorm = normCompare(o.text);
          if (optNorm && (optNorm.includes(searchNorm) || searchNorm.includes(optNorm))) {
            const closeness = Math.min(optNorm.length, searchNorm.length);
            if (closeness > bestScore) {
              bestScore = closeness;
              bestIdx = idx;
            }
          }
        });
        if (bestIdx >= 0) return bestIdx;
      }
    }
    const markedIdx = options.findIndex((o) => o.markedCorrect);
    if (markedIdx >= 0) return markedIdx;
    if (questionCorrect && selectedIndex >= 0 && selectedIndex < options.length) {
      return selectedIndex;
    }
    return null;
  }

  function extractRichMathText(rootEl, { stripOptionChrome = false } = {}) {
    if (!rootEl) return "";
    const clone = rootEl.cloneNode(true);
    const docRef = rootEl.ownerDocument || (typeof document !== "undefined" ? document : null);

    // 1. Preserve MathJax v2 raw LaTeX stored inside <script type="math/tex"> before removing scripts
    clone.querySelectorAll('script[type^="math/tex"]').forEach((sc) => {
      const tex = cleanText(sc.textContent);
      const replacement = docRef ? docRef.createTextNode(tex ? ` $${tex}$ ` : "") : null;
      if (replacement && sc.parentNode) {
        const prev = sc.previousElementSibling;
        if (prev && (prev.classList?.contains("MathJax") || prev.classList?.contains("MathJax_Preview") || prev.classList?.contains("MathJax_SVG"))) {
          prev.remove();
        }
        sc.parentNode.replaceChild(replacement, sc);
      } else {
        sc.remove();
      }
    });

    // 2. Preserve MathJax v3 (<mjx-container>) and KaTeX (.katex) LaTeX annotations cleanly without doubling
    clone.querySelectorAll("mjx-container, .katex").forEach((mathEl) => {
      const ann = mathEl.querySelector('annotation[encoding="application/x-tex"], annotation');
      const tex = cleanText(ann?.textContent);
      if (tex && docRef && mathEl.parentNode) {
        mathEl.parentNode.replaceChild(docRef.createTextNode(` $${tex}$ `), mathEl);
        return;
      }
      // Fallback when no TeX annotation exists: keep only assistive MathML or rendered text, not both
      const assistive = mathEl.querySelector("mjx-assistive-mml, .katex-mathml");
      if (assistive && docRef && mathEl.parentNode) {
        mathEl.parentNode.replaceChild(docRef.createTextNode(` ${cleanText(assistive.textContent)} `), mathEl);
      }
    });

    const removeSelector = stripOptionChrome
      ? ".answernumber, input, script, style, .sr-only, .visually-hidden, .accesshide, .icon, svg, .MathJax_Preview"
      : "script, style, .sr-only, .visually-hidden, .accesshide, .MathJax_Preview";
    clone.querySelectorAll(removeSelector).forEach((n) => n.remove());
    return cleanText(clone.textContent);
  }

  function extractOptionText(optEl) {
    return extractRichMathText(optEl, { stripOptionChrome: true });
  }

  function findOptionNodes(qEl) {
    const direct = qEl.querySelectorAll(".answer > div.r0, .answer > div.r1");
    if (direct.length >= 2) return Array.from(direct);
    const nested = qEl.querySelectorAll(".answer .r0, .answer .r1");
    if (nested.length >= 2) return Array.from(nested);
    return Array.from(qEl.querySelectorAll(".answer > div, .answer > label")).filter((el) =>
      Boolean(el.querySelector("input"))
    );
  }

  function extractSingleQuestion(qEl, fallbackIdx) {
    const qtext = extractRichMathText(qEl.querySelector(".qtext"));
    if (!qtext) return null;
    const optNodes = findOptionNodes(qEl);
    const parsedOpts = [];
    for (const optEl of optNodes) {
      const text = extractOptionText(optEl);
      if (!text) continue;
      const input = optEl.querySelector("input");
      const checked = Boolean(input?.checked || input?.hasAttribute("checked"));
      const markedCorrect = isOptionMarkedCorrect(optEl);
      parsedOpts.push({ text, checked, markedCorrect });
    }
    if (parsedOpts.length < 2) return null;

    const qnoText = cleanText(qEl.querySelector(".rui-qno, .qno")?.textContent);
    const slotMatch = String(qEl.id || "").match(/-(\d+)$/);
    const qId = /^\d+$/.test(qnoText) ? Number.parseInt(qnoText, 10) : (slotMatch ? Number.parseInt(slotMatch[1], 10) : fallbackIdx);
    const slotKey = slotMatch ? `slot_${slotMatch[1]}` : `qno_${qId}_${normCompare(qtext).slice(0, 32)}`;
    const lmsState = cleanText(qEl.querySelector(".state")?.textContent);
    const lmsGrade = cleanText(qEl.querySelector(".grade")?.textContent);
    const selectedIndex = parsedOpts.findIndex((o) => o.checked);
    const questionCorrect = isQuestionGradedCorrect(qEl, lmsState, lmsGrade);
    const rightAnsText = cleanText(qEl.querySelector(".rightanswer")?.textContent);
    const correctIndex = resolveCorrectIndex(parsedOpts, rightAnsText, selectedIndex, questionCorrect);

    return {
      slotKey,
      question: {
        id: qId,
        question: qtext,
        options: parsedOpts.map((o) => o.text),
        correct_index: correctIndex,
        selected_index: selectedIndex >= 0 ? selectedIndex : null,
        lms_state: lmsState,
        lms_grade: lmsGrade,
      },
    };
  }

  function extractQuestionsFromDoc(doc) {
    const results = [];
    const nodes = doc?.querySelectorAll(".que") || [];
    nodes.forEach((qEl, idx) => {
      const parsed = extractSingleQuestion(qEl, idx + 1);
      if (parsed) results.push(parsed);
    });
    return results;
  }

  function mergeQuestionLists(pageEntries) {
    const bySlot = new Map();
    const sortedEntries = [...pageEntries].sort((a, b) => (a.pageIndex ?? 0) - (b.pageIndex ?? 0));
    let chosenMeta = null;

    for (const entry of sortedEntries) {
      if (!chosenMeta && entry.meta && Object.keys(entry.meta.summary_info || {}).length > 0) {
        chosenMeta = entry.meta;
      }
      for (const item of entry.questions || []) {
        if (!bySlot.has(item.slotKey)) {
          bySlot.set(item.slotKey, item.question);
        }
      }
    }
    chosenMeta = chosenMeta || sortedEntries[0]?.meta || { quiz_title: "Imported LMS Quiz", course_name: "Course", attempt_id: "", cmid: "", summary_info: {} };
    const questions = Array.from(bySlot.values()).sort((a, b) => a.id - b.id);
    return { meta: chosenMeta, questions };
  }

  function makeScannerError(errorCode, message) {
    const err = new Error(message);
    err.errorCode = errorCode;
    return err;
  }

  async function fetchHtmlWithTimeout(url, fetchFn, timeoutMs = PAGE_FETCH_TIMEOUT_MS) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const resp = await fetchFn(url, { credentials: "include", signal: controller.signal });
      if (resp.url && /\/login\//i.test(resp.url)) {
        throw makeScannerError("MOODLE_SESSION_EXPIRED", "Moodle session expired while fetching quiz pages. Refresh Moodle, sign in again, and retry.");
      }
      if (!resp.ok) {
        throw makeScannerError("MOODLE_PAGINATION_FAILED", `HTTP ${resp.status}`);
      }
      return await resp.text();
    } catch (err) {
      if (err?.errorCode) throw err;
      throw makeScannerError("MOODLE_PAGINATION_FAILED", err?.name === "AbortError" ? "request timed out" : (err?.message || "network error"));
    } finally {
      clearTimeout(timer);
    }
  }

  function parseHtmlDoc(htmlText, DomParserCtor = globalThis.DOMParser) {
    return new DomParserCtor().parseFromString(htmlText, "text/html");
  }

  async function tryShowAllFastPath(pageUrl, pagination, fetchFn, DomParserCtor) {
    const showAllUrl = buildShowAllUrl(pageUrl, pagination.showAllUrl);
    try {
      const html = await fetchHtmlWithTimeout(showAllUrl, fetchFn);
      const showDoc = parseHtmlDoc(html, DomParserCtor);
      if ((showDoc.querySelectorAll(".que")?.length || 0) === 0) {
        throw makeScannerError("MOODLE_SESSION_EXPIRED", "Moodle session expired while fetching quiz pages. Refresh Moodle, sign in again, and retry.");
      }
      const extracted = extractQuestionsFromDoc(showDoc);
      const stillPaginated = detectPagination(showDoc, showAllUrl).isPaginated && extracted.length < pagination.totalCount;
      if (!stillPaginated && extracted.length > 0) {
        return { meta: extractQuizMetadataFromDoc(showDoc, showAllUrl), questions: extracted.map((e) => e.question) };
      }
      return { showDoc, showAllUrl };
    } catch (err) {
      if (err?.errorCode === "MOODLE_SESSION_EXPIRED") throw err;
      return null;
    }
  }

  async function fetchOnePageEntry(pageNum, pageUrl, fetchFn, DomParserCtor, timeoutMs) {
    const targetUrl = buildPageUrl(pageUrl, pageNum);
    const html = await fetchHtmlWithTimeout(targetUrl, fetchFn, timeoutMs);
    const pageDoc = parseHtmlDoc(html, DomParserCtor);
    if ((pageDoc.querySelectorAll(".que")?.length || 0) === 0) {
      throw makeScannerError("MOODLE_SESSION_EXPIRED", "Moodle session expired while fetching quiz pages. Refresh Moodle, sign in again, and retry.");
    }
    return { pageIndex: pageNum, meta: extractQuizMetadataFromDoc(pageDoc, targetUrl), questions: extractQuestionsFromDoc(pageDoc) };
  }

  async function fetchSequentialPages(doc, pageUrl, pagination, fetchFn, onProgress, options = {}) {
    const DomParserCtor = options.DomParserCtor || globalThis.DOMParser;
    const concurrency = Math.max(1, options.concurrency ?? PAGE_FETCH_CONCURRENCY);
    const pageIndices = pagination.pageIndices.length > 0 ? pagination.pageIndices : [pagination.currentPage];
    const pageEntries = [];
    const remote = [];
    for (const pageNum of pageIndices) {
      if (pageNum === pagination.currentPage) {
        pageEntries.push({ pageIndex: pageNum, meta: extractQuizMetadataFromDoc(doc, pageUrl), questions: extractQuestionsFromDoc(doc) });
      } else {
        remote.push(pageNum);
      }
    }
    let done = pageEntries.length;
    let failure = null;
    const queue = [...remote];
    const report = (pageIndex) => {
      if (typeof onProgress === "function") onProgress({ current: done, total: pageIndices.length, pageIndex });
    };
    report(pagination.currentPage);
    const worker = async () => {
      while (queue.length > 0 && !failure) {
        const pageNum = queue.shift();
        try {
          pageEntries.push(await fetchOnePageEntry(pageNum, pageUrl, fetchFn, DomParserCtor, options.timeoutMs));
          done += 1;
          report(pageNum);
        } catch (err) {
          failure = failure || { err, pageNum };
        }
      }
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, remote.length) }, worker));
    if (failure) {
      if (failure.err?.errorCode === "MOODLE_SESSION_EXPIRED") throw failure.err;
      const fetchedCount = pageEntries.reduce((n, e) => n + e.questions.length, 0);
      throw makeScannerError(
        "MOODLE_PAGINATION_FAILED",
        `Fetched ${fetchedCount} of ${pagination.totalCount} questions (page ${failure.pageNum + 1} failed: ${failure.err?.message || "network error"}). Retry to import the complete quiz.`
      );
    }
    return mergeQuestionLists(pageEntries);
  }

  async function fetchAllQuizPages(doc, pageUrl, fetchFn = globalThis.fetch, onProgress = null, options = {}) {
    const DomParserCtor = options.DomParserCtor || globalThis.DOMParser;
    const attemptMode = isMoodleQuizAttemptPage(pageUrl) ? "in_progress" : "review";
    const pagination = detectPagination(doc, pageUrl);
    const extractLocalOnly = () => {
      const localQs = extractQuestionsFromDoc(doc);
      if (localQs.length === 0) {
        throw makeScannerError("NO_QUESTIONS_FOUND", "No multiple-choice questions found on this Moodle quiz page.");
      }
      return {
        ...extractQuizMetadataFromDoc(doc, pageUrl),
        page_url: pageUrl,
        lms_platform: "moodle",
        attempt_mode: attemptMode,
        questions: localQs.map((item) => item.question),
      };
    };

    if (!pagination.isPaginated) return extractLocalOnly();

    if (attemptMode === "in_progress") {
      if (pagination.pageIndices.length <= 1) return extractLocalOnly();
      const merged = await fetchSequentialPages(doc, pageUrl, pagination, fetchFn, onProgress, options);
      if (merged.questions.length === 0) {
        throw makeScannerError("NO_QUESTIONS_FOUND", "No multiple-choice questions found on this Moodle quiz page.");
      }
      return { ...merged.meta, page_url: pageUrl, lms_platform: "moodle", attempt_mode: attemptMode, questions: merged.questions };
    }

    if (typeof onProgress === "function") {
      onProgress({ current: 1, total: pagination.pageIndices.length || 1, label: "Fetching all quiz questions..." });
    }
    const fast = await tryShowAllFastPath(pageUrl, pagination, fetchFn, DomParserCtor);
    if (fast?.questions) {
      return { ...fast.meta, page_url: pageUrl, lms_platform: "moodle", attempt_mode: attemptMode, questions: fast.questions };
    }

    let effectivePagination = pagination;
    if (pagination.pageIndices.length <= 1 && fast?.showDoc) {
      effectivePagination = { ...pagination, pageIndices: detectPagination(fast.showDoc, fast.showAllUrl).pageIndices };
    }
    if (effectivePagination.pageIndices.length <= 1 && pagination.totalCount > pagination.visibleCount && !fast?.questions) {
      throw makeScannerError(
        "MOODLE_PAGINATION_FAILED",
        `Fetched ${pagination.visibleCount} of ${pagination.totalCount} questions (could not load remaining quiz pages). Retry to import the complete quiz.`
      );
    }
    const merged = await fetchSequentialPages(doc, pageUrl, effectivePagination, fetchFn, onProgress, options);
    if (merged.questions.length === 0) {
      throw makeScannerError("NO_QUESTIONS_FOUND", "No multiple-choice questions found on this Moodle review page.");
    }
    return { ...merged.meta, page_url: pageUrl, lms_platform: "moodle", attempt_mode: attemptMode, questions: merged.questions };
  }

  function findMoodleSubmitButton(doc) {
    const selectors = [
      'form#responseform input[type="submit"][name="next"]:not([disabled])',
      'form#responseform button[type="submit"][name="next"]:not([disabled])',
      '.submitbtns input[type="submit"].mod_quiz-next-nav:not([disabled])',
      '.submitbtns button[type="submit"].mod_quiz-next-nav:not([disabled])',
      'form#responseform input[type="submit"]:not([name="previous"]):not([disabled])',
      'form#responseform button[type="submit"]:not([name="previous"]):not([disabled])',
      'form[action*="processattempt.php"] button[type="submit"]:not([disabled])',
      'form[action*="processattempt.php"] input[type="submit"]:not([disabled])',
    ];
    for (const sel of selectors) {
      const btn = doc?.querySelector(sel);
      if (btn) return btn;
    }
    return null;
  }

  function detectPageEditability(doc, pageUrl = "") {
    let visibleQuestions = 0;
    let editableInputs = 0;
    let disabledInputs = 0;
    for (const qEl of doc?.querySelectorAll(".que") || []) {
      const qtext = cleanText(qEl.querySelector(".qtext")?.textContent);
      const optNodes = findOptionNodes(qEl);
      if (!qtext || optNodes.length < 2) continue;
      visibleQuestions += 1;
      for (const optEl of optNodes) {
        const input = optEl.querySelector('input[type="radio"], input[type="checkbox"], input');
        if (!input) continue;
        if (input.disabled || input.hasAttribute("disabled") || input.readOnly || input.hasAttribute("readonly")) {
          disabledInputs += 1;
        } else {
          editableInputs += 1;
        }
      }
    }
    const hasSubmitButton = Boolean(findMoodleSubmitButton(doc));
    const isReadOnly =
      isMoodleQuizReviewPage(pageUrl, doc) ||
      (editableInputs === 0 && disabledInputs > 0) ||
      (visibleQuestions > 0 && editableInputs === 0 && !hasSubmitButton);
    return {
      isReadOnly,
      uiState: isReadOnly ? "read_only_review" : "editable_attempt",
      visibleQuestions,
      editableInputs,
      disabledInputs,
      hasSubmitButton,
    };
  }

  function clearLectureScribeOverlay(doc) {
    doc?.getElementById?.("ls-quiz-overlay-banner")?.remove();
    doc?.querySelectorAll(".ls-quiz-overlay-badge").forEach((el) => el.remove());
    const classes = ["ls-quiz-overlay-highlight", "ls-quiz-overlay-match", "ls-quiz-overlay-diff", "ls-quiz-overlay-qbox"];
    for (const cls of classes) {
      doc?.querySelectorAll(`.${cls}`).forEach((el) => el.classList.remove(cls));
    }
  }

  function triggerRemoveOverlay(doc) {
    clearLectureScribeOverlay(doc);
    try {
      const ext = typeof browser !== "undefined" ? browser : typeof chrome !== "undefined" ? chrome : null;
      safeSendRuntimeMessage(ext, { type: "CLEAR_OVERLAY_SESSION" });
    } catch (_) {}
  }

  function renderOptionOverlay(doc, qEl, targetOpt, pair, { isReadOnly = false, alreadySelected = false } = {}) {
    qEl.classList?.add("ls-quiz-overlay-qbox");
    targetOpt.classList?.add("ls-quiz-overlay-highlight");
    if (isReadOnly) {
      targetOpt.classList?.add(alreadySelected ? "ls-quiz-overlay-match" : "ls-quiz-overlay-diff");
    }
    const badge = doc.createElement("span");
    badge.className = "ls-quiz-overlay-badge";
    const letter = pair.optionLetter ? `(${pair.optionLetter})` : "Selected";
    const statusSuffix = isReadOnly ? (alreadySelected ? " · ✓ Matches" : " · Suggested") : "";
    const textSpan = doc.createElement("span");
    textSpan.textContent = `🎓 LectureScribe (${pair.source || "Solved"}): ${letter}${statusSuffix}`;
    const removeBtn = doc.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "ls-quiz-overlay-badge-close";
    removeBtn.textContent = "✕";
    removeBtn.title = "Remove LectureScribe overlay";
    removeBtn.setAttribute("aria-label", "Remove overlay");
    removeBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      triggerRemoveOverlay(doc);
    });
    badge.title = pair.reasoning ? String(pair.reasoning) : (pair.answer || "");
    badge.appendChild(textSpan);
    badge.appendChild(removeBtn);
    targetOpt.appendChild(badge);
  }

  function renderFloatingOverlayBanner(doc, stats) {
    if (!doc?.body) return;
    // When the sticky dock is already mounted, fold count + Next + Remove into it
    // instead of stacking a second duplicate overlay bar above the dock.
    const existingDock = doc.getElementById("ls-quiz-sticky-dock");
    if (existingDock) {
      doc.getElementById("ls-quiz-overlay-banner")?.remove();
      const count = stats.mode === "overlay" ? stats.overlayCount : stats.appliedCount;
      updateStickyDockButtons(doc, {
        ...(dockFlowState || {}),
        status: "done",
        overlayActive: true,
        overlayLabel: `🎓 ${count}/${stats.visibleQuestions}`,
      });
      return;
    }
    const banner = doc.createElement("div");
    banner.id = "ls-quiz-overlay-banner";
    banner.className = "ls-quiz-overlay-banner";
    banner.setAttribute("role", "region");
    banner.setAttribute("aria-label", "LectureScribe Solution Overlay");

    const label = doc.createElement("span");
    label.className = "ls-quiz-overlay-label";
    label.textContent =
      stats.mode === "overlay"
        ? `🎓 LectureScribe Overlay · ${stats.overlayCount}/${stats.visibleQuestions} solutions highlighted${stats.readOnly ? " (Read-only Moodle page)" : " — pick them yourself"}`
        : `🎓 LectureScribe · Applied ${stats.appliedCount}/${stats.visibleQuestions} answers`;

    let navIndex = 0;
    const nextBtn = doc.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "ls-quiz-overlay-btn";
    nextBtn.textContent = "Next";
    nextBtn.addEventListener("click", () => {
      const highlights = Array.from(doc.querySelectorAll(".ls-quiz-overlay-highlight"));
      if (!highlights.length) return;
      const target = highlights[navIndex % highlights.length];
      navIndex = (navIndex + 1) % highlights.length;
      try { target?.scrollIntoView?.({ behavior: "smooth", block: "center" }); } catch (_) {}
    });

    const closeBtn = doc.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "ls-quiz-overlay-btn is-close";
    closeBtn.textContent = "✕ Remove Overlay";
    closeBtn.addEventListener("click", () => triggerRemoveOverlay(doc));

    banner.appendChild(label);
    banner.appendChild(nextBtn);
    banner.appendChild(closeBtn);
    doc.body.appendChild(banner);
  }

  function findMatchingOptionForPair(optNodes, pair) {
    const targetClean = cleanText(pair.answer).toLowerCase();
    // 1. Exact sign-preserving match first (prevents "-1" matching "1" or "x - y" matching "x + y")
    if (targetClean) {
      const byExact = optNodes.find((el) => cleanText(extractOptionText(el)).toLowerCase() === targetClean);
      if (byExact) return byExact;
    }
    // 2. When exact text didn't match, only use sign-stripping normCompare if no math sign/operator ambiguity
    const hasMathOperator = /[+\-=<>±≠≤≥]/.test(targetClean);
    if (!hasMathOperator) {
      const targetNorm = normCompare(pair.answer);
      const byText = targetNorm ? optNodes.find((el) => normCompare(extractOptionText(el)) === targetNorm) : null;
      if (byText) return byText;
    }
    // 3. Index fallback (authoritative for live single-page quick-solve)
    if (Number.isInteger(pair.answerIndex) && optNodes[pair.answerIndex]) {
      return optNodes[pair.answerIndex];
    }
    const targetNorm = normCompare(pair.answer);
    return targetNorm ? (optNodes.find((el) => normCompare(extractOptionText(el)) === targetNorm) || null) : null;
  }

  function indexQaPairs(qaPairs) {
    const byStem = new Map();
    const byId = new Map();
    for (const pair of qaPairs || []) {
      if (!pair || pair.answerIndex === null || pair.answerIndex === undefined) continue;
      const stemKey = normCompare(pair.question);
      if (stemKey && !byStem.has(stemKey)) byStem.set(stemKey, pair);
      if (Number.isFinite(Number(pair.id))) byId.set(Number(pair.id), pair);
    }
    return { byStem, byId };
  }

  function clickEditableOption(input, targetOpt) {
    if (input) {
      if (input.type === "checkbox") {
        if (!input.checked) input.click();
      } else {
        input.click();
      }
      if (!input.checked) input.checked = true;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    const label = targetOpt.querySelector("label");
    (label || targetOpt).click();
  }

  function applyLectureScribeAnswersToDoc(doc, qaPairs, { autoSubmit = true, markAnswers = true, advance = false } = {}) {
    clearLectureScribeOverlay(doc);
    const { byStem, byId } = indexQaPairs(qaPairs);
    let visibleQuestions = 0;
    let matchedCount = 0;
    let appliedCount = 0;
    let overlayCount = 0;
    let skippedDisabled = 0;

    (doc?.querySelectorAll(".que") || []).forEach((qEl, idx) => {
      const qtext = cleanText(qEl.querySelector(".qtext")?.textContent);
      const optNodes = findOptionNodes(qEl);
      if (!qtext || optNodes.length < 2) return;
      visibleQuestions += 1;
      const qnoText = cleanText(qEl.querySelector(".rui-qno, .qno")?.textContent);
      const slotMatch = String(qEl.id || "").match(/-(\d+)$/);
      const qId = /^\d+$/.test(qnoText) ? Number.parseInt(qnoText, 10) : (slotMatch ? Number.parseInt(slotMatch[1], 10) : idx + 1);
      const pair = byStem.get(normCompare(qtext)) || byId.get(qId);
      if (!pair) return;
      matchedCount += 1;
      const targetOpt = findMatchingOptionForPair(optNodes, pair);
      if (!targetOpt) return;
      const input = targetOpt.querySelector('input[type="radio"], input[type="checkbox"], input');
      const isDisabled = Boolean(input && (input.disabled || input.hasAttribute("disabled") || input.readOnly || input.hasAttribute("readonly")));
      const hintOnly = isDisabled || !markAnswers;
      renderOptionOverlay(doc, qEl, targetOpt, pair, { isReadOnly: hintOnly, alreadySelected: Boolean(input?.checked) });
      overlayCount += 1;
      if (hintOnly) { skippedDisabled += 1; return; }
      clickEditableOption(input, targetOpt);
      appliedCount += 1;
    });

    if (visibleQuestions === 0) return { success: false, errorCode: "NO_QUESTIONS_FOUND", error: "No quiz questions found on this Moodle page." };
    if (matchedCount === 0) return { success: false, errorCode: "NO_MATCHED_QUESTIONS", error: "None of the visible Moodle questions matched this LectureScribe quiz." };
    if (appliedCount === 0 && overlayCount > 0) {
      renderFloatingOverlayBanner(doc, { mode: "overlay", overlayCount, visibleQuestions, readOnly: markAnswers });
      try { doc.querySelector(".ls-quiz-overlay-highlight")?.scrollIntoView?.({ behavior: "smooth", block: "center" }); } catch (_) {}
      return { success: true, mode: "overlay", isReadOnly: true, visibleQuestions, matchedCount, appliedCount: 0, overlayCount, skippedDisabled, submitted: false, submitButtonLabel: "" };
    }
    let submitBtn = autoSubmit && appliedCount > 0 ? findMoodleSubmitButton(doc) : null;
    const rawLabel = submitBtn ? cleanText(submitBtn.value || submitBtn.textContent) : "";
    const complete = matchedCount === visibleQuestions;
    const atLastPage = advance && (!submitBtn || FINISH_LABEL_RE.test(rawLabel));
    if (advance && (atLastPage || !complete)) submitBtn = null;
    const submitButtonLabel = submitBtn ? (rawLabel || "Submit") : "";
    if (submitBtn) submitBtn.click();
    if (!submitBtn) renderFloatingOverlayBanner(doc, { mode: "applied", appliedCount, visibleQuestions });
    return { success: true, mode: "applied", isReadOnly: false, visibleQuestions, matchedCount, appliedCount, overlayCount, skippedDisabled, submitted: Boolean(submitBtn), submitButtonLabel, atLastPage, incomplete: advance && !complete };
  }

  function renderFlowBanner(doc, state) {
    doc?.getElementById?.("ls-quiz-flow-banner")?.remove();
    if (!doc?.body || !state) return;
    const hasDock = Boolean(doc.getElementById("ls-quiz-sticky-dock"));
    // Suppress redundant bottom-left toast when the sticky dock already shows status (keep only errors or multi-page Stop).
    if (hasDock && state.status !== "error" && !(state.status === "running" && state.advance)) {
      return;
    }
    if (state.status === "done" && doc.getElementById("ls-quiz-overlay-banner")) {
      return;
    }
    const dismissKey = "ls_flow_dismissed";
    let dismissed = "";
    try { dismissed = String(window.sessionStorage.getItem(dismissKey) || ""); } catch (_) {}
    if (state.status !== "running" && dismissed === String(state.updatedAt)) return;
    const banner = doc.createElement("div");
    banner.id = "ls-quiz-flow-banner";
    banner.className = `ls-quiz-flow-banner is-${state.status || "running"}`;
    banner.setAttribute("role", "status");
    const icon = state.status === "done" ? "✓" : state.status === "error" ? "✕" : "⏳";
    const label = doc.createElement("span");
    label.textContent = `🎓 LectureScribe ${icon} ${state.text || ""}`;
    banner.appendChild(label);
    if (state.status === "running" && state.advance) {
      const stopBtn = doc.createElement("button");
      stopBtn.type = "button";
      stopBtn.className = "ls-quiz-overlay-btn is-close";
      stopBtn.textContent = "Stop";
      stopBtn.addEventListener("click", () => {
        try { (typeof browser !== "undefined" ? browser : chrome).runtime.sendMessage({ type: "CANCEL_FLOW" }); } catch (_) {}
      });
      banner.appendChild(stopBtn);
    }
    if (state.status !== "running") {
      const closeBtn = doc.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "ls-quiz-overlay-btn is-close";
      closeBtn.textContent = "✕";
      closeBtn.setAttribute("aria-label", "Dismiss LectureScribe status");
      closeBtn.addEventListener("click", () => {
        try { window.sessionStorage.setItem(dismissKey, String(state.updatedAt)); } catch (_) {}
        banner.remove();
      });
      banner.appendChild(closeBtn);
    }
    doc.body.appendChild(banner);
  }

  let dockFlowState = null;

  function updateStickyDockButtons(doc, state) {
    const dock = doc?.getElementById?.("ls-quiz-sticky-dock");
    if (!dock) return;
    const prevState = dockFlowState;
    const mergedState = state
      ? {
          ...state,
          overlayLabel: state.overlayLabel || (state.overlayActive ? prevState?.overlayLabel : ""),
          requestId: state.requestId || (state.overlayActive ? prevState?.requestId : ""),
        }
      : null;
    dockFlowState = mergedState;
    const isRunning = mergedState?.status === "running";
    const activeMode = isRunning ? (mergedState.flowMode || null) : null;
    const isOverlay = Boolean(mergedState?.overlayActive);
    const brand = dock.querySelector(".ls-quiz-dock-brand");
    const idBtn = dock.querySelector('[data-ls-dock-mode="reqid"]');
    const markBtn = dock.querySelector('[data-ls-dock-mode="mark"]');
    const nextBtn = dock.querySelector('[data-ls-dock-mode="next"]');
    const hintBtn = dock.querySelector('[data-ls-dock-mode="hint"]');
    const reqId = String(mergedState?.requestId || "").trim();
    if (brand) {
      brand.textContent = isOverlay && mergedState?.overlayLabel ? mergedState.overlayLabel : "🎓 LectureScribe";
    }
    if (idBtn) {
      idBtn.dataset.lsReqId = reqId;
      idBtn.style.display = reqId ? "" : "none";
      idBtn.textContent = reqId ? `id:${reqId}` : "";
      idBtn.title = reqId ? `Copy solve session ID (${reqId})` : "";
    }
    if (markBtn) {
      markBtn.disabled = isRunning;
      markBtn.style.display = isOverlay ? "none" : "";
      markBtn.textContent = isRunning && (!activeMode || activeMode === "mark") ? "⏳ Working..." : "⚡ Solve & Mark";
    }
    if (nextBtn) {
      nextBtn.style.display = isOverlay ? "" : "none";
    }
    if (hintBtn) {
      hintBtn.disabled = isRunning;
      if (isRunning && (!activeMode || activeMode === "hint")) {
        hintBtn.textContent = "⏳ Working...";
      } else {
        hintBtn.textContent = isOverlay ? "✕ Remove Overlay" : "👁 Overlay Only";
      }
    }
  }

  function removeStickyQuizDock(doc) {
    doc?.getElementById?.("ls-quiz-sticky-dock")?.remove();
  }

  function renderStickyQuizDock(doc, ext, summary, state) {
    if (!doc?.body || !summary) return;
    if (summary.pageMode !== "in_progress" && summary.pageMode !== "review") return;
    let dock = doc.getElementById("ls-quiz-sticky-dock");
    if (!dock) {
      dock = doc.createElement("div");
      dock.id = "ls-quiz-sticky-dock";
      dock.className = "ls-quiz-sticky-dock";
      dock.setAttribute("role", "region");
      dock.setAttribute("aria-label", "LectureScribe Quick Controls");

      const brand = doc.createElement("span");
      brand.className = "ls-quiz-dock-brand";
      brand.textContent = "🎓 LectureScribe";
      dock.appendChild(brand);

      const idBtn = doc.createElement("button");
      idBtn.type = "button";
      idBtn.className = "ls-quiz-overlay-btn";
      idBtn.dataset.lsDockMode = "reqid";
      idBtn.style.display = "none";
      idBtn.style.fontFamily = "monospace";
      idBtn.style.fontSize = "11px";
      idBtn.addEventListener("click", () => {
        const val = idBtn.dataset.lsReqId || "";
        if (!val) return;
        try { navigator?.clipboard?.writeText?.(val); } catch (_) {}
        idBtn.textContent = "Copied ID";
        setTimeout(() => {
          if (idBtn.dataset.lsReqId === val) idBtn.textContent = `id:${val}`;
        }, 1400);
      });
      dock.appendChild(idBtn);

      const triggerMode = (mode) => {
        if (mode === "hint" && dockFlowState?.overlayActive) {
          triggerRemoveOverlay(doc);
          updateStickyDockButtons(doc, null);
          return;
        }
        updateStickyDockButtons(doc, { status: "running", flowMode: mode });
        safeSendRuntimeMessage(ext, {
          type: "IMPORT_SOLVE_UPDATE_LMS",
          markAnswers: mode === "mark",
          advance: mode === "mark",
          autoSubmit: false,
        });
      };

      if (!summary.isReadOnly) {
        const markBtn = doc.createElement("button");
        markBtn.type = "button";
        markBtn.className = "ls-quiz-overlay-btn is-primary";
        markBtn.dataset.lsDockMode = "mark";
        markBtn.textContent = "⚡ Solve & Mark";
        markBtn.addEventListener("click", () => triggerMode("mark"));
        dock.appendChild(markBtn);
      }

      let dockNavIndex = 0;
      const nextBtn = doc.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "ls-quiz-overlay-btn";
      nextBtn.dataset.lsDockMode = "next";
      nextBtn.textContent = "Next";
      nextBtn.style.display = "none";
      nextBtn.addEventListener("click", () => {
        const highlights = Array.from(doc.querySelectorAll(".ls-quiz-overlay-highlight"));
        if (!highlights.length) return;
        const target = highlights[dockNavIndex % highlights.length];
        dockNavIndex = (dockNavIndex + 1) % highlights.length;
        try { target?.scrollIntoView?.({ behavior: "smooth", block: "center" }); } catch (_) {}
      });
      dock.appendChild(nextBtn);

      const hintBtn = doc.createElement("button");
      hintBtn.type = "button";
      hintBtn.className = "ls-quiz-overlay-btn";
      hintBtn.dataset.lsDockMode = "hint";
      hintBtn.textContent = "👁 Overlay Only";
      hintBtn.addEventListener("click", () => triggerMode("hint"));
      dock.appendChild(hintBtn);

      const closeBtn = doc.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "ls-quiz-overlay-btn is-close";
      closeBtn.textContent = "✕";
      closeBtn.title = "Close sticky dock";
      closeBtn.setAttribute("aria-label", "Close LectureScribe dock");
      closeBtn.addEventListener("click", () => {
        removeStickyQuizDock(doc);
        safeSendRuntimeMessage(ext, { type: "SET_QUIZ_DOCK_ACTIVE", active: false });
      });
      dock.appendChild(closeBtn);
      doc.body.appendChild(dock);
    }
    updateStickyDockButtons(doc, state);
  }

  function safeSendRuntimeMessage(ext, msg) {
    try {
      const maybePromise = ext?.runtime?.sendMessage?.(msg);
      if (maybePromise && typeof maybePromise.catch === "function") {
        maybePromise.catch(() => {});
      }
    } catch (_) {}
  }

  function buildQuizSummary() {
    try {
      const url = window.location.href;
      const inProgress = isMoodleQuizAttemptPage(url);
      if (!inProgress && !isMoodleQuizReviewPage(url, document)) return null;
      const pageMode = inProgress ? "in_progress" : "review";
      const meta = extractQuizMetadataFromDoc(document, url);
      const pag = detectPagination(document, url);
      const editability = detectPageEditability(document, url);
      const visibleQuestionIds = extractQuestionsFromDoc(document)
        .map((item) => Number(item?.question?.id))
        .filter((id) => Number.isInteger(id) && id > 0);
      return {
        pageMode,
        attempt_mode: pageMode,
        pageUrl: url,
        isReadOnly: editability.isReadOnly,
        uiState: editability.uiState,
        editableInputs: editability.editableInputs,
        disabledInputs: editability.disabledInputs,
        hasSubmitButton: editability.hasSubmitButton,
        visibleQuestionIds,
        ...meta,
        ...pag,
      };
    } catch (_) {
      return null;
    }
  }

  async function extractCurrentQuizWithProgress(ext) {
    const summary = buildQuizSummary();
    if (!summary || (summary.pageMode !== "review" && summary.pageMode !== "in_progress")) {
      throw makeScannerError("NO_QUESTIONS_FOUND", "Open a Moodle quiz attempt or review page first.");
    }
    return fetchAllQuizPages(document, window.location.href, window.fetch.bind(window), (prog) => {
      const text = prog.label || `Fetching page ${prog.current} of ${prog.total}...`;
      safeSendRuntimeMessage(ext, { type: "QUIZ_IMPORT_PROGRESS", progressText: text });
    });
  }

  function initRuntime() {
    const ext = typeof browser !== "undefined" ? browser : typeof chrome !== "undefined" ? chrome : null;
    if (!ext?.runtime || typeof window === "undefined" || window.top !== window) return;
    if (window.__lecturescribeQuizScannerInitialized) return;
    window.__lecturescribeQuizScannerInitialized = true;

    ext.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (message?.type === "SCAN_LMS_QUIZ") {
        sendResponse({ success: true, quiz: buildQuizSummary() });
        return false;
      }
      if (message?.type === "EXTRACT_VISIBLE_QUESTIONS") {
        try {
          const meta = extractQuizMetadataFromDoc(document, window.location.href);
          const questions = extractQuestionsFromDoc(document).map((item) => ({
            id: item.question.id,
            question: item.question.question,
            options: item.question.options,
          }));
          sendResponse({ success: true, course_name: meta.course_name, quiz_title: meta.quiz_title, questions });
        } catch (err) {
          sendResponse({ success: false, error: err?.message || "Failed to read visible quiz questions." });
        }
        return false;
      }
      if (message?.type === "EXTRACT_LMS_QUIZ_JSON") {
        (async () => {
          try {
            const payload = await extractCurrentQuizWithProgress(ext);
            sendResponse({ success: true, payload });
          } catch (err) {
            sendResponse({ success: false, errorCode: err?.errorCode || "MOODLE_PAGINATION_FAILED", error: err?.message || "Failed to extract quiz" });
          }
        })();
        return true;
      }
      if (message?.type === "APPLY_LECTURESCRIBE_ANSWERS_TO_LMS") {
        try {
          const res = applyLectureScribeAnswersToDoc(document, message.qaPairs || [], {
            autoSubmit: message.autoSubmit !== false,
            markAnswers: message.markAnswers !== false,
            advance: message.advance === true,
          });
          sendResponse(res);
        } catch (err) {
          sendResponse({ success: false, errorCode: "APPLY_FAILED", error: err?.message || "Failed to apply answers on Moodle" });
        }
        return false;
      }
      if (message?.type === "LS_FLOW_PROGRESS") {
        renderFlowBanner(document, message.state);
        updateStickyDockButtons(document, message.state);
        sendResponse({ success: true });
        return false;
      }
      if (message?.type === "LS_DOCK_STATE") {
        if (message.active) {
          renderStickyQuizDock(document, ext, buildQuizSummary(), dockFlowState);
        } else {
          removeStickyQuizDock(document);
        }
        sendResponse({ success: true });
        return false;
      }
      if (message?.type === "CLEAR_LECTURESCRIBE_OVERLAY") {
        clearLectureScribeOverlay(document);
        updateStickyDockButtons(document, null);
        sendResponse({ success: true });
        return false;
      }
      return false;
    });

    const summary = buildQuizSummary();
    if (summary) {
      safeSendRuntimeMessage(ext, { type: "QUIZ_DETECTED", quiz: summary });
      try {
        const p = ext.runtime.sendMessage({ type: "GET_TAB_FLOW_STATE" });
        p?.then?.((res) => {
          renderFlowBanner(document, res?.state);
          if (res?.dockActive) {
            renderStickyQuizDock(document, ext, summary, res?.state || null);
          }
        })?.catch?.(() => {});
      } catch (_) {}
    }
  }

  globalThis.__LectureScribeQuizHelpers = {
    MAX_QUIZ_PAGES,
    PAGE_FETCH_DELAY_MS,
    isMoodleQuizAttemptPage,
    isMoodleQuizReviewPage,
    detectPagination,
    buildShowAllUrl,
    buildPageUrl,
    extractQuizMetadataFromDoc,
    extractQuestionsFromDoc,
    mergeQuestionLists,
    fetchHtmlWithTimeout,
    fetchAllQuizPages,
    findMoodleSubmitButton,
    detectPageEditability,
    clearLectureScribeOverlay,
    applyLectureScribeAnswersToDoc,
    renderStickyQuizDock,
    updateStickyDockButtons,
    renderFlowBanner,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = globalThis.__LectureScribeQuizHelpers;
  }
  initRuntime();
})();
