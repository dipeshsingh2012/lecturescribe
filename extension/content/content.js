/**
 * LectureScribe Content Script
 * Cross-browser compatible for Chromium (Chrome, Edge, Brave) and Mozilla Firefox.
 * Detects videos across any webpage, LMS, or direct player embed,
 * and attaches floating LectureScribe action badges.
 */

(function () {
  // Avoid multiple initializations in the same frame
  if (window.__lecturescribeInitialized) return;
  window.__lecturescribeInitialized = true;

  // Cross-browser namespace support
  const ext = typeof browser !== "undefined" ? browser : chrome;

  const VIDEO_REGEX = /(?:(?:video\/)?|(?:[/?=]))(\d{6,12})(?:[/?&#]|$)|^(\d+)$/i;

  let currentSettings = {
    webAppUrl: "http://localhost:5173",
    apiUrl: "http://localhost:8000",
    userEmail: "dipesh.singh2012@gmail.com",
    showFloatingBadge: true,
    badgePosition: "top-right"
  };

  // Keep track of detected videos in this frame
  const detectedVideos = new Map();

  // Load initial settings using async/await
  (async () => {
    try {
      const data = await ext.storage.sync.get(["webAppUrl", "apiUrl", "userEmail", "showFloatingBadge", "badgePosition"]);
      if (data) {
        currentSettings = { ...currentSettings, ...data, userEmail: data.userEmail || currentSettings.userEmail };
      }
    } catch (e) {
      console.debug("Could not read settings from storage:", e);
    }
    scanForVideos();
  })();

  // Listen for storage changes
  ext.storage.onChanged.addListener((changes, area) => {
    if (area === "sync") {
      for (const [key, change] of Object.entries(changes)) {
        currentSettings[key] = change.newValue;
      }
      // Re-evaluate badges if settings changed
      if (changes.showFloatingBadge || changes.badgePosition) {
        document.querySelectorAll(".ls-badge-container").forEach(el => el.remove());
        scanForVideos();
      }
    }
  });

  function extractVideoId(url) {
    if (!url) return null;
    const match = String(url).match(VIDEO_REGEX);
    return match ? (match[1] || match[2]) : null;
  }

  function extractHHash(url) {
    if (!url) return null;
    const match = String(url).match(/[?&]h=([a-zA-Z0-9]+)/);
    return match ? match[1] : null;
  }

  function extractHHashFromDOM() {
    try {
      // 1. Check current URL
      const urlHash = extractHHash(window.location.href);
      if (urlHash) return urlHash;

      // 2. Check JSON-LD
      const ldScripts = document.querySelectorAll('script[type="application/ld+json"]');
      for (const ls of ldScripts) {
        try {
          const data = JSON.parse(ls.textContent || "{}");
          if (data.embedUrl) {
            const m = String(data.embedUrl).match(/[?&]h=([a-zA-Z0-9]+)/);
            if (m) return m[1];
          }
        } catch (_) {}
      }
    } catch (_) {}
    return null;
  }

  function extractPlayerConfigFromDOM() {
    try {
      if (typeof window !== "undefined" && window.playerConfig && typeof window.playerConfig === "object") {
        return window.playerConfig;
      }
      const scripts = document.querySelectorAll("script");
      for (const s of scripts) {
        const text = s.textContent || "";
        if (text.includes("var config =") || text.includes("window.playerConfig =")) {
          const match = text.match(/(?:var config\s*=\s*|window\.playerConfig\s*=\s*)({[\s\S]*?})(?:;|\s*<\/script>|\s*$)/);
          if (match) {
            try {
              return JSON.parse(match[1]);
            } catch (jsonErr) {
              console.debug("Config JSON parse notice:", jsonErr);
            }
          }
        }
      }
    } catch (e) {
      console.debug("Config DOM parse notice:", e);
    }
    return null;
  }

  async function fetchInBrowserConfig(videoId, hHash) {
    try {
      const q = hHash ? `?h=${hHash}` : window.location.search;
      const res = await fetch(`https://video.lecturescribe.local/${videoId}/config${q}`, {
        headers: { "Accept": "application/json" }
      });
      if (res.ok) {
        return await res.json();
      }
    } catch (e) {
      console.debug("In-browser fetch config notice:", e);
    }
    return null;
  }

  function getPageTitle() {
    const ogTitle = document.querySelector('meta[property="og:title"]')?.getAttribute('content');
    if (ogTitle && ogTitle.trim()) return ogTitle.trim();
    return document.title ? document.title.replace(/\s*[-|•]\s*(?:Video|Player).*$/i, '').trim() : null;
  }

  // Shared LMS course context extracted to extension/content/lmsContext.js
  function extractLmsCourseContext() {
    return globalThis.LectureScribeLmsContext?.extractLmsCourseContext?.(document) || null;
  }


  // Toast notification helper
  function showToast(message) {
    const existing = document.querySelector(".ls-toast");
    if (existing) existing.remove();

    const toast = document.createElement("div");
    toast.className = "ls-toast";
    toast.textContent = message;
    document.body.appendChild(toast);

    setTimeout(() => {
      toast.style.transition = "opacity 0.3s ease";
      toast.style.opacity = "0";
      setTimeout(() => toast.remove(), 300);
    }, 2500);
  }

  // Open video in LectureScribe
  function openInLectureScribe(videoId, tab = "transcript") {
    ext.runtime.sendMessage({
      type: "OPEN_LECTURE",
      videoId,
      tab
    }).catch(() => {});
  }

  // Create floating badge element
  function createBadgeElement(videoId, videoTitle) {
    const container = document.createElement("div");
    container.className = `ls-badge-container ls-badge-${currentSettings.badgePosition || "top-right"}`;
    container.dataset.videoId = videoId;

    const pill = document.createElement("div");
    pill.className = "ls-pill";
    pill.title = "Click to open in LectureScribe or expand quick actions";

    const icon = document.createElement("span");
    icon.className = "ls-pill-icon";
    icon.textContent = "🎓";

    const label = document.createElement("span");
    label.className = "ls-pill-label";
    label.textContent = "LectureScribe";

    const idSpan = document.createElement("span");
    idSpan.className = "ls-pill-id";
    idSpan.textContent = `#${videoId}`;

    const closeBtn = document.createElement("span");
    closeBtn.className = "ls-badge-close";
    closeBtn.textContent = "✕";
    closeBtn.title = "Dismiss badge";
    closeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      container.remove();
    });

    pill.appendChild(icon);
    pill.appendChild(label);
    pill.appendChild(idSpan);
    pill.appendChild(closeBtn);

    // Actions dropdown menu
    const menu = document.createElement("div");
    menu.className = "ls-actions-menu";

    const openWorkspaceBtn = document.createElement("button");
    openWorkspaceBtn.className = "ls-action-btn ls-primary";
    openWorkspaceBtn.innerHTML = '<span class="ls-action-btn-icon">🚀</span> Open LectureScribe';
    openWorkspaceBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      openInLectureScribe(videoId, "transcript");
      container.classList.remove("ls-open");
    });

    const copyToLectureScribeBtn = document.createElement("button");
    copyToLectureScribeBtn.className = "ls-action-btn";
    copyToLectureScribeBtn.innerHTML = '<span class="ls-action-btn-icon">📥</span> Copy to LectureScribe';
    copyToLectureScribeBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      showToast(`Importing lecture #${videoId} to LectureScribe...`);
      container.classList.remove("ls-open");

      try {
        const currentVideo = detectedVideos.get(videoId);
        const lmsCourse = extractLmsCourseContext() || currentVideo?.courseName || null;
        const lmsUrl = window.location.href;

        const res = await ext.runtime.sendMessage({
          type: "IMPORT_LECTURE",
          videoId,
          title: videoTitle || currentVideo?.title || null,
          courseName: lmsCourse,
          lmsPageUrl: lmsUrl,
          playerConfig: currentVideo?.playerConfig || null,
          email: currentSettings.userEmail || "dipesh.singh2012@gmail.com"
        });

        if (res && res.success) {
          showToast(`✓ Lecture #${videoId} saved to ${res.course_name || "LectureScribe"}!`);
          ext.runtime.sendMessage({
            type: "OPEN_LECTURE",
            videoId,
            courseSlug: res.course_slug || null,
            tab: "transcript"
          }).catch(() => {});
        } else {
          showToast(`✕ Import failed: ${res?.error || "Check backend API"}`);
        }
      } catch (err) {
        showToast(`✕ Import error: ${err.message}`);
      }
    });

    menu.appendChild(openWorkspaceBtn);
    menu.appendChild(copyToLectureScribeBtn);


    // Toggle dropdown menu on pill click
    pill.addEventListener("click", (e) => {
      e.stopPropagation();
      container.classList.toggle("ls-open");
    });

    // Close menu when clicking outside
    document.addEventListener("click", () => {
      container.classList.remove("ls-open");
    });

    container.appendChild(pill);
    container.appendChild(menu);

    return container;
  }

  // Attach badge to an embedded player iframe
  function attachBadgeToIframe(iframe, videoId, title) {
    if (!currentSettings.showFloatingBadge) return;
    if (iframe.dataset.lecturescribeBadgeInjected === "true") return;
    iframe.dataset.lecturescribeBadgeInjected = "true";

    const badge = createBadgeElement(videoId, title);

    // Determine wrapper or container
    const parent = iframe.parentElement;
    if (!parent) return;

    // Ensure the parent container can host absolute positioned children
    const computedStyle = window.getComputedStyle(parent);
    if (computedStyle.position === "static") {
      parent.style.position = "relative";
    }

    parent.appendChild(badge);
  }

  // Attach badge when running directly inside the player iframe
  function attachBadgeToDirectPlayer(videoId, title) {
    if (!currentSettings.showFloatingBadge) return;
    if (document.body.dataset.lecturescribeBadgeInjected === "true") return;
    document.body.dataset.lecturescribeBadgeInjected = "true";

    const badge = createBadgeElement(videoId, title);
    document.body.appendChild(badge);
  }

  // Scan current frame and DOM for videos
  function scanForVideos() {
    const newlyDetected = [];

    // 1. Check if the current window URL itself contains a video
    const selfId = extractVideoId(window.location.href);
    if (selfId && !detectedVideos.has(selfId)) {
      const isPlayerEmbed = window.location.hostname.includes("player.") || window.location.pathname.includes("/embed/");
      const hHash = extractHHashFromDOM();
      let playerConfig = null;

      if (isPlayerEmbed) {
        playerConfig = extractPlayerConfigFromDOM();
        if (!playerConfig) {
          fetchInBrowserConfig(selfId, hHash).then((cfg) => {
            if (cfg) {
              const current = detectedVideos.get(selfId);
              if (current) {
                current.playerConfig = cfg;
                if (cfg.video?.title) current.title = cfg.video.title;
                ext.runtime.sendMessage({
                  type: "VIDEOS_DETECTED",
                  videos: [current]
                }).catch(() => {});
              }
            }
          });
        }
      }

      const lmsCourse = extractLmsCourseContext();
      const lmsPageUrl = isPlayerEmbed ? (document.referrer || null) : window.location.href;
      const title = (playerConfig?.video?.title) || getPageTitle() || (isPlayerEmbed ? `Embedded Video ${selfId}` : `Video ${selfId}`);
      const videoInfo = {
        videoId: selfId,
        title: title,
        url: window.location.href,
        type: isPlayerEmbed ? "player_embed" : "direct_page",
        hHash: hHash,
        referer: document.referrer || window.location.href,
        lmsPageUrl: lmsPageUrl,
        courseName: lmsCourse,
        playerConfig: playerConfig,
        detectedAt: Date.now()
      };
      detectedVideos.set(selfId, videoInfo);
      newlyDetected.push(videoInfo);

      // If directly inside player iframe, inject floating badge
      if (isPlayerEmbed) {
        attachBadgeToDirectPlayer(selfId, title);
      }
    }

    // 2. Scan for embedded <iframe> elements
    const iframes = document.querySelectorAll('iframe[src*="video"], iframe[data-src*="video"], iframe[data-video-id], iframe[src*="player"], iframe[data-src*="player"]');
    iframes.forEach((iframe) => {
      const src = iframe.getAttribute("src") || iframe.getAttribute("data-src") || "";
      const vId = extractVideoId(src) || iframe.getAttribute("data-video-id");
      if (vId) {
        const hHash = extractHHash(src);
        const title = iframe.getAttribute("title") || iframe.getAttribute("aria-label") || `Embedded Lecture ${vId}`;
        const lmsCourse = extractLmsCourseContext();
        const lmsPageUrl = window.location.href;
        if (!detectedVideos.has(vId)) {
          const videoInfo = {
            videoId: vId,
            title: title,
            url: src || `https://video.lecturescribe.local/${vId}`,
            type: "embedded_iframe",
            hHash: hHash,
            referer: window.location.href,
            lmsPageUrl: lmsPageUrl,
            courseName: lmsCourse,
            playerConfig: null,
            detectedAt: Date.now()
          };
          detectedVideos.set(vId, videoInfo);
          newlyDetected.push(videoInfo);
        }
        attachBadgeToIframe(iframe, vId, title);
      }
    });

    // 3. Scan for video links on page (e.g. course resources, lecture links)
    const links = document.querySelectorAll('a[href*="/video/"], a[href*="video_id="]');
    links.forEach((a) => {
      const href = a.getAttribute("href") || "";
      const vId = extractVideoId(href);
      if (vId && !detectedVideos.has(vId)) {
        const title = a.textContent?.trim() || `Linked Lecture ${vId}`;
        const videoInfo = {
          videoId: vId,
          title: title,
          url: href,
          type: "link",
          detectedAt: Date.now()
        };
        detectedVideos.set(vId, videoInfo);
        newlyDetected.push(videoInfo);
      }
    });

    // Notify background worker of any detected videos
    if (detectedVideos.size > 0) {
      ext.runtime.sendMessage({
        type: "VIDEOS_DETECTED",
        videos: Array.from(detectedVideos.values())
      }).catch(() => {});
    }

    // Auto-map Moodle source URL for videos found on Moodle LMS
    const isMoodlePage = window.location.hostname.includes("learning.iiitdwd.ac.in") ||
                         window.location.pathname.includes("/mod/page/view.php") ||
                         window.location.pathname.includes("/mod/url/view.php");
    if (isMoodlePage && newlyDetected.length > 0) {
      const lmsCourse = extractLmsCourseContext();
      for (const nv of newlyDetected) {
        ext.runtime.sendMessage({
          type: "MAP_MOODLE_VIDEO",
          videoId: nv.videoId,
          moodleUrl: window.location.href,
          courseName: lmsCourse || nv.courseName,
          title: nv.title
        }).catch(() => {});
      }
    }
  }

  // Run initial scan
  scanForVideos();

  // Watch for dynamic DOM modifications (SPAs, Canvas, Blackboard, Coursera, Moodle)
  let scanTimeout = null;
  const observer = new MutationObserver((mutations) => {
    let hasRelevantNodes = false;
    for (const mutation of mutations) {
      if (mutation.addedNodes.length > 0) {
        hasRelevantNodes = true;
        break;
      }
    }
    if (hasRelevantNodes) {
      clearTimeout(scanTimeout);
      scanTimeout = setTimeout(scanForVideos, 600);
    }
  });

  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
  } else {
    document.addEventListener("DOMContentLoaded", () => {
      observer.observe(document.body, { childList: true, subtree: true });
      scanForVideos();
    });
  }
})();
