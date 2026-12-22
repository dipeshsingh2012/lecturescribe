/**
 * LectureScribe Shared LMS Context & Session Token Sync
 * Extracts normalized course names across Moodle/Canvas/Blackboard
 * and keeps the extension's Bearer token synced with the local LectureScribe web app.
 */
(function () {
  const ext = typeof browser !== "undefined" ? browser : typeof chrome !== "undefined" ? chrome : null;

  const KNOWN_LMS_CODE_MAPPINGS = {
    AMDSAIC04: "1.1 Applied Mathematics for Data Science and AI",
    MLPC04: "1.2 Machine Learning Paradigms",
    ISNLPC04: "1.3 Introduction to Speech and Natural Language Processing",
    ICVC04: "1.4 Introduction to Computer Vision",
    IGAIC04: "1.5 Introduction to Generative AI",
    IFAC04: "1.6 Introduction to Financial Analytics",
    IAIHC04: "1.7 Introduction to AI in Healthcare",
    IRC04: "1.8 Introduction to Research",
    DSLC04: "1.9 Data Science Lab",
  };

  function isCourseCode(value) {
    return /^[A-Za-z]{2,}[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*$/.test((value || "").trim());
  }

  function cleanCourseName(name) {
    if (!name || typeof name !== "string") return null;
    let s = name.trim();
    s = s.replace(/^Course\s*[:\-–]\s*/i, "");
    s = s.replace(/^[A-Za-z]{2,}[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*\s*[:\-–]\s*/i, "");
    s = s.replace(/\s*\([A-Za-z]{2,}[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*\)\s*$/i, "");
    s = s.replace(/\s*[\(\[\{]\s*\d{1,2}[\s/.\-]+\d{1,2}[\s/.\-]+\d{2,4}\s*[\)\]\}]/g, "");
    s = s.replace(/\s*[-:|•]\s*(?:Live\s+Session|Session|Lecture|Module|Class|Week|Part|Episode|Topic|Recording)\b.*$/i, "");
    s = s.replace(/[\s\-_:\|\/]+$/, "").trim();
    return s.length >= 3 ? s : null;
  }

  function resolveKnownCode(rawCode) {
    const code = (rawCode || "").trim().toUpperCase().replace(/CO4$/, "C04");
    if (code && KNOWN_LMS_CODE_MAPPINGS[code]) return KNOWN_LMS_CODE_MAPPINGS[code];
    const noDigits = code.replace(/\d+$/, "");
    return noDigits && KNOWN_LMS_CODE_MAPPINGS[noDigits] ? KNOWN_LMS_CODE_MAPPINGS[noDigits] : null;
  }

  function extractFromCourseLinks(doc) {
    const links = doc.querySelectorAll('a[href*="/course/view.php"]');
    for (const link of links) {
      const titleAttr = link.getAttribute("title") || link.getAttribute("aria-label");
      const fromAttr = titleAttr ? cleanCourseName(titleAttr) : null;
      if (fromAttr && !isCourseCode(fromAttr)) return fromAttr;
      const text = link.textContent?.trim();
      if (text && !["home", "dashboard", "my courses", "courses"].includes(text.toLowerCase())) {
        const fromText = cleanCourseName(text);
        if (fromText && !isCourseCode(fromText)) return fromText;
      }
    }
    return null;
  }

  function extractFromMoodleSelectors(doc) {
    const selectors = [
      "[data-course-fullname]", "[data-coursefullname]", ".course-header .coursename",
      ".course-header .course-title", ".page-context-header h1",
      ".page-context-header .page-header-headings h1", ".page-header-headings h1",
      "#page-header h1", ".coursebox .coursename", ".header-title h1",
      "[data-region='course-header']", "[data-region='course-name']",
      ".coursename", ".course-title",
    ];
    for (const sel of selectors) {
      const el = doc.querySelector(sel);
      const raw = el?.getAttribute("data-course-fullname") || el?.getAttribute("data-coursefullname") || el?.textContent?.trim();
      const cleaned = raw ? cleanCourseName(raw) : null;
      if (cleaned && !isCourseCode(cleaned)) return cleaned;
    }
    return null;
  }

  function extractFromMoodleTitle(doc) {
    const docTitle = doc.title || "";
    const courseMatch = docTitle.match(/Course:\s*([^|•\-\n:]+)/i);
    if (courseMatch?.[1]) {
      const cleaned = cleanCourseName(courseMatch[1]);
      if (cleaned && !isCourseCode(cleaned)) return cleaned;
    }
    const codeMatch = docTitle.match(/[A-Za-z]{2,}[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*\s*[:\-–]\s*([^|•\-\n:]+)/i);
    if (codeMatch?.[1]) {
      const cleaned = cleanCourseName(codeMatch[1]);
      if (cleaned && !isCourseCode(cleaned)) return cleaned;
    }
    for (const part of docTitle.split(/[:|•\-–]/)) {
      const cleaned = cleanCourseName(part);
      if (cleaned && !isCourseCode(cleaned) && !["moodle", "home", "lms", "player", "video"].includes(cleaned.toLowerCase())) {
        return cleaned;
      }
    }
    return null;
  }

  function getMoodleCourseFullName(breadcrumb, codeText = null, doc = document) {
    const known = resolveKnownCode(codeText || breadcrumb?.textContent || "");
    if (known) return known;

    const link = breadcrumb?.querySelector?.("a") || breadcrumb;
    const linkTitle = link?.getAttribute?.("title") || link?.getAttribute?.("aria-label");
    const fromCrumbAttr = linkTitle ? cleanCourseName(linkTitle) : null;
    if (fromCrumbAttr && !isCourseCode(fromCrumbAttr)) return fromCrumbAttr;

    return (
      extractFromCourseLinks(doc) ||
      extractFromMoodleSelectors(doc) ||
      extractFromMoodleTitle(doc) ||
      null
    );
  }

  function extractLmsCourseContext(doc = document) {
    try {
      const canvasCrumbs = doc.querySelectorAll('#breadcrumbs li, .breadcrumbs li, nav[aria-label="breadcrumbs"] li');
      for (let i = 1; i < canvasCrumbs.length; i += 1) {
        const text = canvasCrumbs[i]?.textContent?.trim();
        if (text && !["home", "dashboard", "courses", "modules", "pages", "assignments", "announcements"].includes(text.toLowerCase())) {
          return cleanCourseName(text) || text;
        }
      }
      const canvasHeader = doc.querySelector("#section-tabs-header, .course-title, #course_header, .course-header");
      if (canvasHeader?.textContent?.trim()) {
        return cleanCourseName(canvasHeader.textContent.trim()) || canvasHeader.textContent.trim();
      }
      const moodleCrumbs = doc.querySelectorAll(".breadcrumb-item, .breadcrumb li, nav.ba-crumb a");
      for (let i = 0; i < moodleCrumbs.length; i += 1) {
        const text = moodleCrumbs[i]?.textContent?.trim();
        if (text && !["home", "dashboard", "my courses", "courses"].includes(text.toLowerCase())) {
          if (isCourseCode(text)) return getMoodleCourseFullName(moodleCrumbs[i], text, doc) || text;
          return cleanCourseName(text) || text;
        }
      }
      const bbHeader = doc.querySelector(".course-name, #courseMenu_link, #crumb_1, .d2l-navigation-s-header-title");
      if (bbHeader?.textContent?.trim()) {
        return cleanCourseName(bbHeader.textContent.trim()) || bbHeader.textContent.trim();
      }
      for (const a of doc.querySelectorAll('[aria-label*="breadcrumb" i] a, .breadcrumb a')) {
        const text = a.textContent?.trim();
        if (text && text.length > 3 && !["home", "dashboard", "my courses", "courses"].includes(text.toLowerCase())) {
          return cleanCourseName(text) || text;
        }
      }
    } catch (_) {}
    return null;
  }

  function isMatchingWebAppOrigin(currentOrigin, webAppUrl) {
    try {
      const cur = new URL(String(currentOrigin || ""));
      const target = new URL(String(webAppUrl || ""));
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

  let inMemorySessionToken = "";

  function readLocalSessionToken() {
    try {
      const ls = window.localStorage?.getItem("lecturescribe_session_token");
      if (ls) return String(ls).trim();
    } catch (_) {}
    try {
      const ss = window.sessionStorage?.getItem("lecturescribe_session_token");
      if (ss) return String(ss).trim();
    } catch (_) {}
    return inMemorySessionToken;
  }

  function requestInMemoryAuthTokenFromPage() {
    try {
      const origin = window.location?.origin;
      if (origin && origin !== "null") {
        window.postMessage({ type: "LECTURESCRIBE_REQUEST_AUTH_TOKEN" }, origin);
      }
    } catch (_) {}
  }

  async function syncLectureScribeAuthToken(explicitToken = null) {
    if (!ext?.runtime?.sendMessage || typeof window === "undefined") return;
    try {
      const data = await ext.storage?.sync?.get?.(["webAppUrl"]).catch(() => ({})) || {};
      const webAppUrl = (data?.webAppUrl || "http://localhost:5173").trim();
      if (!isMatchingWebAppOrigin(window.location.origin, webAppUrl)) return;
      const token =
        typeof explicitToken === "string" ? explicitToken.trim() : readLocalSessionToken();
      if (token) {
        inMemorySessionToken = token;
      }
      await ext.runtime.sendMessage({ type: "SYNC_AUTH_TOKEN", token });
    } catch (_) {}
  }

  globalThis.LectureScribeLmsContext = {
    KNOWN_LMS_CODE_MAPPINGS,
    isCourseCode,
    cleanCourseName,
    getMoodleCourseFullName,
    extractLmsCourseContext,
    isMatchingWebAppOrigin,
    syncLectureScribeAuthToken,
  };

  function isSameWindowSource(source) {
    if (!source) return false;
    if (source === window) return true;
    try {
      if (window.wrappedJSObject && source === window.wrappedJSObject) return true;
    } catch (_) {}
    return false;
  }

  if (typeof window !== "undefined" && typeof document !== "undefined" && window.top === window && ext?.runtime) {
    window.addEventListener("message", (event) => {
      if (!isSameWindowSource(event.source)) return;
      if (event.origin && window.location?.origin && event.origin !== window.location.origin) return;
      if (event.data?.type !== "LECTURESCRIBE_AUTH_TOKEN") return;
      const nextToken = typeof event.data.token === "string" ? event.data.token.trim() : "";
      inMemorySessionToken = nextToken;
      syncLectureScribeAuthToken(nextToken);
    });
    syncLectureScribeAuthToken();
    if (!readLocalSessionToken()) {
      requestInMemoryAuthTokenFromPage();
    }
    window.addEventListener("focus", () => {
      if (!readLocalSessionToken()) requestInMemoryAuthTokenFromPage();
      syncLectureScribeAuthToken();
    });
    window.addEventListener("lecturescribe:auth-token-updated", () => syncLectureScribeAuthToken());
    window.addEventListener("storage", (event) => {
      if (event.key === "lecturescribe_session_token") syncLectureScribeAuthToken();
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        if (!readLocalSessionToken()) requestInMemoryAuthTokenFromPage();
        syncLectureScribeAuthToken();
      }
    });
    ext.runtime.onMessage?.addListener((message, _sender, sendResponse) => {
      if (message?.type !== "READ_AUTH_TOKEN") return false;
      const immediate = readLocalSessionToken();
      if (immediate) {
        sendResponse({ success: true, token: immediate });
        return false;
      }
      let settled = false;
      const onReply = (event) => {
        if (!isSameWindowSource(event.source)) return;
        if (event.origin && window.location?.origin && event.origin !== window.location.origin) return;
        if (event.data?.type !== "LECTURESCRIBE_AUTH_TOKEN") return;
        if (settled) return;
        settled = true;
        window.removeEventListener("message", onReply);
        const token = typeof event.data.token === "string" ? event.data.token.trim() : "";
        inMemorySessionToken = token;
        sendResponse({ success: true, token });
      };
      window.addEventListener("message", onReply);
      requestInMemoryAuthTokenFromPage();
      setTimeout(() => {
        if (settled) return;
        settled = true;
        window.removeEventListener("message", onReply);
        sendResponse({ success: true, token: readLocalSessionToken() });
      }, 250);
      return true;
    });
  }
})();
