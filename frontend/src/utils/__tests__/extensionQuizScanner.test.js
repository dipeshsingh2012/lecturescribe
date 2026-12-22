import { describe, it, expect, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const REPO_ROOT = path.resolve(process.cwd(), '..');

function loadQuizScannerHelpers() {
  const ctxCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/lmsContext.js'), 'utf8');
  const scannerCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/quizScanner.js'), 'utf8');
  const sandbox = {
    globalThis: {},
    DOMParser: window.DOMParser,
    Event: window.Event,
    URL,
    URLSearchParams,
    AbortController,
    setTimeout,
    clearTimeout,
    console,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(ctxCode, sandbox);
  vm.runInNewContext(scannerCode, sandbox);
  return sandbox.__LectureScribeQuizHelpers;
}

function loadBackgroundHelpers() {
  const bgCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/background/background.js'), 'utf8');
  const noopListener = { addListener: () => {} };
  const mockChrome = {
    runtime: { onInstalled: noopListener, onMessage: noopListener },
    contextMenus: { create: () => {}, onClicked: noopListener },
    tabs: { onRemoved: noopListener, onUpdated: noopListener },
    storage: { sync: { get: async () => ({}) }, local: { get: async () => ({}) } },
    action: { setBadgeText: async () => {} },
  };
  const sandbox = {
    chrome: mockChrome,
    globalThis: {},
    URL,
    AbortController,
    setTimeout,
    clearTimeout,
    fetch: vi.fn(),
    console,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(bgCode, sandbox);
  return sandbox.__LectureScribeBgHelpers;
}

function buildMoodlePageHtml({ title = 'Quiz 1', course = '1.7 Introduction to AI in Healthcare', questions = [], navTotal = null, showAllLink = false, pageLinks = [], summaryGrade = null }) {
  const navCount = navTotal ?? questions.length;
  const navButtons = Array.from({ length: navCount }, (_, i) => `<a id="quiznavbutton${i + 1}" class="qnbutton">${i + 1}</a>`).join('');
  const showAllHtml = showAllLink ? '<a href="https://lms.local/mod/quiz/review.php?attempt=10&cmid=20&showall=1">Show all questions on one page</a>' : '';
  const pageLinksHtml = pageLinks.map((p) => `<a href="https://lms.local/mod/quiz/review.php?attempt=10&cmid=20&page=${p}">${p + 1}</a>`).join('');
  const summaryHtml = summaryGrade ? `<table class="quizreviewsummary"><tr><th>Grade</th><td>${summaryGrade}</td></tr></table>` : '';
  const qBlocks = questions.map((q) => `
    <div id="question-99-${q.id}" class="que multichoice">
      <div class="info"><span class="qno">${q.id}</span><div class="state">Correct</div></div>
      <div class="content">
        <div class="qtext"><p>${q.text}</p></div>
        <div class="answer">
          ${q.options.map((opt, oi) => `
            <div class="r${oi % 2}">
              <input type="radio" ${q.selected === oi ? 'checked="checked"' : ''} />
              <span class="answernumber">${String.fromCharCode(97 + oi)}. </span>${opt}
            </div>
          `).join('')}
        </div>
        <div class="rightanswer">The correct answer is: ${q.options[q.correct]}</div>
      </div>
    </div>
  `).join('');
  return `<!DOCTYPE html><html><head><title>${title}</title></head><body>
    <nav class="breadcrumb"><li class="breadcrumb-item"><a href="/course/view.php?id=9">${course}</a></li></nav>
    <div class="page-header-headings"><h1>${title}</h1></div>
    ${summaryHtml}
    <div class="qn_buttons">${navButtons}</div>
    ${showAllHtml}${pageLinksHtml}
    ${qBlocks}
  </body></html>`;
}

describe('Extension LMS Quiz Scanner & Pagination Helpers', () => {
  const helpers = loadQuizScannerHelpers();
  const bgHelpers = loadBackgroundHelpers();

  it('recognizes both attempt.php and review.php pages distinctly', () => {
    expect(helpers.isMoodleQuizAttemptPage('https://lms.local/mod/quiz/attempt.php?attempt=5')).toBe(true);
    expect(helpers.isMoodleQuizReviewPage('https://lms.local/mod/quiz/attempt.php?attempt=5', document)).toBe(false);
    expect(helpers.isMoodleQuizReviewPage('https://lms.local/mod/quiz/review.php?attempt=5', document)).toBe(true);
  });

  it('extracts single-page Boost/Classic Moodle quiz with 0 extra fetches', async () => {
    const html = buildMoodlePageHtml({
      questions: [
        { id: 1, text: 'Q1 text', options: ['Opt A', 'Opt B'], correct: 1, selected: 1 },
        { id: 2, text: 'Q2 text', options: ['Opt C', 'Opt D'], correct: 0, selected: 1 },
      ],
      summaryGrade: '1.00 out of 2.00',
    });
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const fetchMock = vi.fn();

    const result = await helpers.fetchAllQuizPages(
      doc,
      'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20',
      fetchMock,
      null,
      { DomParserCtor: DOMParser, delayMs: 0 }
    );
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.questions).toHaveLength(2);
    expect(result.questions[0].correct_index).toBe(1);
    expect(result.questions[0].selected_index).toBe(1);
    expect(result.summary_info.grade).toBe('1.00 out of 2.00');
  });

  it('resolves paginated quiz via showall=1 fast path in 1 fetch', async () => {
    const page0Html = buildMoodlePageHtml({
      questions: [{ id: 1, text: 'Q1', options: ['A', 'B'], correct: 0, selected: 0 }],
      navTotal: 3,
      showAllLink: true,
      pageLinks: [0, 1, 2],
    });
    const showAllHtml = buildMoodlePageHtml({
      questions: [
        { id: 1, text: 'Q1', options: ['A', 'B'], correct: 0, selected: 0 },
        { id: 2, text: 'Q2', options: ['C', 'D'], correct: 1, selected: 1 },
        { id: 3, text: 'Q3', options: ['E', 'F'], correct: 0, selected: 0 },
      ],
      summaryGrade: '3.00 out of 3.00',
    });
    const doc = new DOMParser().parseFromString(page0Html, 'text/html');
    const fetchMock = vi.fn().mockResolvedValueOnce({
      ok: true,
      url: 'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20&showall=1',
      text: async () => showAllHtml,
    });

    const result = await helpers.fetchAllQuizPages(
      doc,
      'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20',
      fetchMock,
      null,
      { DomParserCtor: DOMParser, delayMs: 0 }
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.questions.map((q) => q.id)).toEqual([1, 2, 3]);
    expect(result.summary_info.grade).toBe('3.00 out of 3.00');
  });

  it('falls back to sequential &page=0..2 fetching, reuses current page, and deduplicates slots', async () => {
    const page1Html = buildMoodlePageHtml({
      questions: [{ id: 2, text: 'Q2', options: ['C', 'D'], correct: 1, selected: 0 }],
      navTotal: 3,
      pageLinks: [0, 1, 2],
    });
    const page0Html = buildMoodlePageHtml({
      questions: [{ id: 1, text: 'Q1', options: ['A', 'B'], correct: 0, selected: 0 }],
      navTotal: 3,
      pageLinks: [0, 1, 2],
      summaryGrade: '2.00 out of 3.00',
    });
    const page2Html = buildMoodlePageHtml({
      questions: [
        { id: 2, text: 'Q2', options: ['C', 'D'], correct: 1, selected: 0 },
        { id: 3, text: 'Q3', options: ['E', 'F'], correct: 0, selected: 1 },
      ],
      navTotal: 3,
      pageLinks: [0, 1, 2],
    });

    const currentDoc = new DOMParser().parseFromString(page1Html, 'text/html');
    const progressEvents = [];
    const fetchMock = vi.fn(async (url) => {
      if (url.includes('showall=1')) return { ok: false, status: 404, url };
      if (url.includes('page=0')) return { ok: true, url, text: async () => page0Html };
      if (url.includes('page=2')) return { ok: true, url, text: async () => page2Html };
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    const result = await helpers.fetchAllQuizPages(
      currentDoc,
      'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20&page=1',
      fetchMock,
      (p) => progressEvents.push(p),
      { DomParserCtor: DOMParser, delayMs: 0 }
    );
    // 1 showall attempt + page 0 + page 2 (page 1 reused from currentDoc!)
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(result.questions.map((q) => q.id)).toEqual([1, 2, 3]);
    expect(result.summary_info.grade).toBe('2.00 out of 3.00');
    expect(progressEvents.length).toBeGreaterThanOrEqual(3);
  });

  it('aborts with MOODLE_SESSION_EXPIRED on login redirect', async () => {
    const page0Html = buildMoodlePageHtml({
      questions: [{ id: 1, text: 'Q1', options: ['A', 'B'], correct: 0 }],
      navTotal: 2,
      showAllLink: true,
    });
    const doc = new DOMParser().parseFromString(page0Html, 'text/html');
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      url: 'https://lms.local/login/index.php',
      text: async () => '<html><body>Login</body></html>',
    });

    await expect(
      helpers.fetchAllQuizPages(
        doc,
        'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20',
        fetchMock,
        null,
        { DomParserCtor: DOMParser, delayMs: 0 }
      )
    ).rejects.toMatchObject({ errorCode: 'MOODLE_SESSION_EXPIRED' });
  });

  it('aborts with MOODLE_PAGINATION_FAILED without partial save when a page fails', async () => {
    const page0Html = buildMoodlePageHtml({
      questions: [{ id: 1, text: 'Q1', options: ['A', 'B'], correct: 0 }],
      navTotal: 2,
      pageLinks: [0, 1],
    });
    const doc = new DOMParser().parseFromString(page0Html, 'text/html');
    const fetchMock = vi.fn(async (url) => {
      if (url.includes('showall=1')) return { ok: false, status: 404, url };
      return { ok: false, status: 503, url };
    });

    await expect(
      helpers.fetchAllQuizPages(
        doc,
        'https://lms.local/mod/quiz/review.php?attempt=10&cmid=20&page=0',
        fetchMock,
        null,
        { DomParserCtor: DOMParser, delayMs: 0 }
      )
    ).rejects.toMatchObject({ errorCode: 'MOODLE_PAGINATION_FAILED' });
  });

  it('enforces localhost-only API URLs and classifies HTTP errors cleanly', () => {
    expect(bgHelpers.isLocalhostUrl('http://localhost:8000')).toBe(true);
    expect(bgHelpers.isLocalhostUrl('http://127.0.0.1:8000')).toBe(true);
    expect(bgHelpers.isLocalhostUrl('https://localhost:8443')).toBe(true);
    expect(bgHelpers.isLocalhostUrl('https://lecturescribe-api.run.app')).toBe(false);
    expect(bgHelpers.isLocalhostUrl('http://localhost.evil.com:8000')).toBe(false);
    expect(bgHelpers.isLocalhostUrl('')).toBe(false);

    const authErr = bgHelpers.classifyImportHttpError(401, '', 'http://localhost:5173');
    expect(authErr.errorCode).toBe('AUTH_REQUIRED');
    expect(authErr.error).toMatch(/sign out and sign in again/i);
    expect(bgHelpers.getWebAppUrlPatterns('http://localhost:5173')).toEqual([
      'http://localhost/*',
      'http://127.0.0.1/*',
    ]);
    expect(bgHelpers.isMatchingWebAppTabUrl('http://localhost:5173/course/ml', 'http://localhost:5173')).toBe(true);
    expect(bgHelpers.isMatchingWebAppTabUrl('http://127.0.0.1:5173/', 'http://localhost:5173')).toBe(true);
    expect(bgHelpers.isMatchingWebAppTabUrl('http://localhost:8000/docs', 'http://localhost:5173')).toBe(false);
    expect(bgHelpers.computeLmsQuizId('14677', '3838')).toBe('lms_attempt_14677_cmid_3838');
    expect(bgHelpers.computeLmsQuizId('14677', '')).toBe('lms_attempt_14677');
    expect(bgHelpers.computeLmsQuizId('', '')).toBe('');
    expect(bgHelpers.classifyImportHttpError(422, 'Bad field', 'http://localhost:5173')).toEqual({
      errorCode: 'VALIDATION_ERROR',
      error: 'Bad field',
    });
    expect(bgHelpers.classifyImportHttpError(502, '', 'http://localhost:5173').errorCode).toBe('SERVER_ERROR');
  });

  it('resolves relative showall=1 and page= links against real pageUrl origin and survives malformed hrefs', () => {
    const pageUrl = 'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296';
    const html = `<!DOCTYPE html><html><body>
      <a href="/mod/quiz/review.php?attempt=12025&cmid=3296&showall=1">Show all</a>
      <a href="/mod/quiz/review.php?attempt=12025&cmid=3296&page=1">2</a>
      <a href="http://[invalid-url?page=2">Broken</a>
      <div class="que"></div>
    </body></html>`;
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const pag = helpers.detectPagination(doc, pageUrl);
    expect(pag.showAllUrl).toBe('https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296&showall=1');
    expect(pag.pageIndices).toEqual([0, 1]);
    expect(helpers.buildShowAllUrl(pageUrl, '/mod/quiz/review.php?attempt=12025&cmid=3296&showall=1')).toBe(
      'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296&showall=1'
    );
  });

  it('extracts in-progress attempt.php with nullable correct_index, skips showall=1, and ignores summary.php', async () => {
    const page0Html = `<!DOCTYPE html><html><head><title>Quiz 2</title></head><body>
      <nav class="breadcrumb"><li class="breadcrumb-item"><a href="/course/view.php?id=9">1.7 Introduction to AI in Healthcare</a></li></nav>
      <div class="page-header-headings"><h1>Quiz 2</h1></div>
      <div class="qn_buttons">
        <a id="quiznavbutton1" class="qnbutton" href="/mod/quiz/attempt.php?attempt=14677&cmid=3838&page=0">1</a>
        <a id="quiznavbutton2" class="qnbutton" href="/mod/quiz/attempt.php?attempt=14677&cmid=3838&page=1">2</a>
      </div>
      <a href="/mod/quiz/summary.php?attempt=14677&cmid=3838&page=9">Finish attempt</a>
      <div id="question-55-1" class="que multichoice">
        <div class="info"><span class="qno">1</span></div>
        <div class="content">
          <div class="qtext"><p>Question 1?</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" checked="checked" /> Opt 1</div>
            <div class="r1"><input type="radio" /> Opt 2</div>
          </div>
        </div>
      </div>
    </body></html>`;
    const page1Html = `<!DOCTYPE html><html><body>
      <div id="question-55-2" class="que multichoice">
        <div class="info"><span class="qno">2</span></div>
        <div class="content">
          <div class="qtext"><p>Question 2?</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" /> Opt 3</div>
            <div class="r1"><input type="radio" /> Opt 4</div>
          </div>
        </div>
      </div>
    </body></html>`;

    const doc = new DOMParser().parseFromString(page0Html, 'text/html');
    const fetchMock = vi.fn(async (url) => {
      if (url.includes('showall=1')) throw new Error('Should not call showall=1 on attempt.php');
      if (url.includes('page=1')) return { ok: true, url, text: async () => page1Html };
      throw new Error(`Unexpected URL: ${url}`);
    });

    const result = await helpers.fetchAllQuizPages(
      doc,
      'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      fetchMock,
      null,
      { DomParserCtor: DOMParser, delayMs: 0 }
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.attempt_mode).toBe('in_progress');
    expect(result.questions).toHaveLength(2);
    expect(result.questions[0].correct_index).toBeNull();
    expect(result.questions[0].selected_index).toBe(0);
    expect(result.questions[1].correct_index).toBeNull();
    expect(result.questions[1].selected_index).toBeNull();
  });

  it('captures currently visible questions cleanly on sequential-locked attempt.php pages', async () => {
    const lockedAttemptHtml = `<!DOCTYPE html><html><head><title>Locked Quiz</title></head><body>
      <div class="page-header-headings"><h1>Locked Quiz</h1></div>
      <div class="qn_buttons">
        <span id="quiznavbutton1" class="qnbutton">1</span>
        <span id="quiznavbutton2" class="qnbutton">2</span>
      </div>
      <div id="question-77-1" class="que multichoice">
        <div class="info"><span class="qno">1</span></div>
        <div class="content">
          <div class="qtext"><p>Visible Q1</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" /> A</div>
            <div class="r1"><input type="radio" checked="checked" /> B</div>
          </div>
        </div>
      </div>
    </body></html>`;
    const doc = new DOMParser().parseFromString(lockedAttemptHtml, 'text/html');
    const fetchMock = vi.fn();

    const result = await helpers.fetchAllQuizPages(
      doc,
      'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      fetchMock,
      null,
      { DomParserCtor: DOMParser, delayMs: 0 }
    );
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.attempt_mode).toBe('in_progress');
    expect(result.questions).toHaveLength(1);
    expect(result.questions[0].correct_index).toBeNull();
    expect(result.questions[0].selected_index).toBe(1);
  });

  it('extracts correct_index on review.php across .que.correct, nested .fa-check + .sr-only, lettered .rightanswer, and wrapped options', async () => {
    const reviewVariantsHtml = `<!DOCTYPE html><html><head><title>Review Variants</title></head><body>
      <div class="page-header-headings"><h1>Review Variants</h1></div>
      <div id="question-10-1" class="que multichoice deferredfeedback correct">
        <div class="info"><span class="qno">1</span><div class="state">Correct</div><div class="grade">Mark 1.00 out of 1.00</div></div>
        <div class="content">
          <div class="qtext"><p>Graded correct without rightanswer block</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" /> Alpha</div>
            <div class="r1"><input type="radio" checked="checked" /> Beta</div>
          </div>
        </div>
      </div>
      <div id="question-10-2" class="que multichoice deferredfeedback incorrect">
        <div class="info"><span class="qno">2</span><div class="state">Incorrect</div></div>
        <div class="content">
          <div class="qtext"><p>Nested icon &amp; sr-only marker</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" checked="checked" /> Wrong Choice <i class="fa fa-times text-danger" title="Incorrect"></i><span class="sr-only">Incorrect</span></div>
            <div class="r1"><input type="radio" /> Right Choice <i class="fa fa-check text-success" title="Correct"></i><span class="sr-only">Correct</span></div>
          </div>
        </div>
      </div>
      <div id="question-10-3" class="que multichoice deferredfeedback incorrect">
        <div class="info"><span class="qno">3</span><div class="state">Incorrect</div></div>
        <div class="content">
          <div class="qtext"><p>Lettered rightanswer avoiding substring match</p></div>
          <div class="answer">
            <div><input type="radio" checked="checked" /> Not true</div>
            <div><input type="radio" /> True</div>
          </div>
          <div class="feedback"><div class="rightanswer">The correct answer is: b. True.</div></div>
        </div>
      </div>
    </body></html>`;

    const doc = new DOMParser().parseFromString(reviewVariantsHtml, 'text/html');
    const result = await helpers.fetchAllQuizPages(
      doc,
      'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=10&cmid=20',
      vi.fn(),
      null,
      { DomParserCtor: DOMParser, delayMs: 0 }
    );

    expect(result.questions).toHaveLength(3);
    expect(result.questions[0].correct_index).toBe(1);
    expect(result.questions[1].options).toEqual(['Wrong Choice', 'Right Choice']);
    expect(result.questions[1].correct_index).toBe(1);
    expect(result.questions[2].options).toEqual(['Not true', 'True']);
    expect(result.questions[2].correct_index).toBe(1);
  });

  it('applyLectureScribeAnswersToDoc selects matching inputs (even when option order shuffled), fires change, and submits form', () => {
    const attemptHtml = `<!DOCTYPE html><html><body>
      <form id="responseform" action="https://lms.local/mod/quiz/processattempt.php" method="post">
        <div id="question-55-1" class="que multichoice">
          <div class="info"><span class="qno">1</span></div>
          <div class="content">
            <div class="qtext"><p>Which method reduces variance?</p></div>
            <div class="answer">
              <div class="r0"><input type="radio" name="q55:1_answer" value="0" /> Boosting</div>
              <div class="r1"><input type="radio" name="q55:1_answer" value="1" /> Bagging</div>
            </div>
          </div>
        </div>
        <div class="submitbtns">
          <input type="submit" name="previous" value="Previous page" />
          <input type="submit" name="next" class="mod_quiz-next-nav" value="Next page" />
        </div>
      </form>
    </body></html>`;
    const doc = new DOMParser().parseFromString(attemptHtml, 'text/html');
    const prevBtn = doc.querySelector('input[name="previous"]');
    const nextBtn = doc.querySelector('input[name="next"]');
    const prevClicked = vi.fn();
    const nextClicked = vi.fn((e) => e.preventDefault());
    const radioChanged = vi.fn();
    prevBtn.addEventListener('click', prevClicked);
    nextBtn.addEventListener('click', nextClicked);
    doc.querySelectorAll('input[type="radio"]')[1].addEventListener('change', radioChanged);

    const res = helpers.applyLectureScribeAnswersToDoc(
      doc,
      [{ id: 1, question: 'Which method reduces variance?', answerIndex: 0, answer: 'Bagging', source: 'AI' }],
      { autoSubmit: true }
    );

    expect(res.success).toBe(true);
    expect(res.appliedCount).toBe(1);
    expect(res.submitted).toBe(true);
    expect(res.submitButtonLabel).toBe('Next page');
    expect(doc.querySelectorAll('input[type="radio"]')[1].checked).toBe(true);
    expect(radioChanged).toHaveBeenCalled();
    expect(nextClicked).toHaveBeenCalledTimes(1);
    expect(prevClicked).not.toHaveBeenCalled();
  });

  it('applyLectureScribeAnswersToDoc renders visual overlay & floating banner on read-only pages and clears cleanly', () => {
    const readOnlyHtml = `<!DOCTYPE html><body>
      <div id="question-55-1" class="que multichoice">
        <div class="info"><span class="qno">1</span></div>
        <div class="content">
          <div class="qtext"><p>Locked question</p></div>
          <div class="answer">
            <div class="r0"><input type="radio" disabled="disabled" /> Opt A</div>
            <div class="r1"><input type="radio" disabled="disabled" /> Opt B</div>
          </div>
        </div>
      </div>
    </body></html>`;
    const doc = new DOMParser().parseFromString(readOnlyHtml, 'text/html');
    const res = helpers.applyLectureScribeAnswersToDoc(doc, [
      { id: 1, question: 'Locked question', answerIndex: 1, optionLetter: 'B', answer: 'Opt B', source: 'Manual' },
    ]);
    expect(res.success).toBe(true);
    expect(res.mode).toBe('overlay');
    expect(res.isReadOnly).toBe(true);
    expect(res.overlayCount).toBe(1);
    expect(res.appliedCount).toBe(0);
    expect(res.submitted).toBe(false);

    const optB = doc.querySelector('.r1');
    expect(optB.classList.contains('ls-quiz-overlay-highlight')).toBe(true);
    expect(optB.querySelector('.ls-quiz-overlay-badge')?.textContent).toContain('LectureScribe (Manual): (B)');
    const inlineRemoveBtn = optB.querySelector('.ls-quiz-overlay-badge-close');
    expect(inlineRemoveBtn).not.toBeNull();
    const banner = doc.getElementById('ls-quiz-overlay-banner');
    expect(banner).not.toBeNull();
    expect(banner.textContent).toContain('1/1 solutions highlighted (Read-only Moodle page)');

    inlineRemoveBtn.click();
    expect(doc.getElementById('ls-quiz-overlay-banner')).toBeNull();
    expect(doc.querySelector('.ls-quiz-overlay-badge')).toBeNull();
    expect(optB.classList.contains('ls-quiz-overlay-highlight')).toBe(false);
  });

  it('applyLectureScribeAnswersToDoc with markAnswers=false highlights without clicking or submitting', () => {
    const doc = new DOMParser().parseFromString(
      `<!DOCTYPE html><body><form id="responseform">
        <div class="que multichoice"><div class="qno">1</div><div class="qtext">Pick one</div><div class="answer">
          <div class="r0"><input type="radio" name="q1" /> A</div>
          <div class="r1"><input type="radio" name="q1" /> B</div>
        </div></div>
        <input type="submit" name="next" value="Next page" /></form></body>`,
      'text/html'
    );
    const submitted = vi.fn((e) => e.preventDefault());
    doc.querySelector('input[name="next"]').addEventListener('click', submitted);
    const res = helpers.applyLectureScribeAnswersToDoc(
      doc,
      [{ id: 1, question: 'Pick one', answerIndex: 1, optionLetter: 'B', answer: 'B', source: 'AI' }],
      { autoSubmit: true, markAnswers: false }
    );
    expect(res).toMatchObject({ success: true, mode: 'overlay', appliedCount: 0, overlayCount: 1, submitted: false });
    expect(doc.querySelectorAll('input[type="radio"]')[1].checked).toBe(false);
    expect(doc.querySelector('.r1').classList.contains('ls-quiz-overlay-highlight')).toBe(true);
    expect(doc.getElementById('ls-quiz-overlay-banner').textContent).toContain('pick them yourself');
    expect(submitted).not.toHaveBeenCalled();
  });

  it('advance mode clicks Next on middle pages but never clicks Finish on the last page', () => {
    const buildPage = (label) => new DOMParser().parseFromString(
      `<!DOCTYPE html><body><form id="responseform">
        <div class="que multichoice"><div class="qno">1</div><div class="qtext">Pick one</div><div class="answer">
          <div class="r0"><input type="radio" name="q1" /> A</div>
          <div class="r1"><input type="radio" name="q1" /> B</div>
        </div></div>
        <input type="submit" name="next" class="mod_quiz-next-nav" value="${label}" /></form></body>`,
      'text/html'
    );
    const pairs = [{ id: 1, question: 'Pick one', answerIndex: 1, optionLetter: 'B', answer: 'B', source: 'AI' }];
    const middle = buildPage('Next page');
    const nextClick = vi.fn((e) => e.preventDefault());
    middle.querySelector('input[name="next"]').addEventListener('click', nextClick);
    const midRes = helpers.applyLectureScribeAnswersToDoc(middle, pairs, { autoSubmit: true, advance: true });
    expect(midRes).toMatchObject({ success: true, submitted: true, atLastPage: false, incomplete: false });
    expect(nextClick).toHaveBeenCalledTimes(1);

    const last = buildPage('Finish attempt ...');
    const finishClick = vi.fn((e) => e.preventDefault());
    last.querySelector('input[name="next"]').addEventListener('click', finishClick);
    const lastRes = helpers.applyLectureScribeAnswersToDoc(last, pairs, { autoSubmit: true, advance: true });
    expect(lastRes).toMatchObject({ success: true, submitted: false, atLastPage: true });
    expect(last.querySelectorAll('input[type="radio"]')[1].checked).toBe(true);
    expect(finishClick).not.toHaveBeenCalled();
  });

  it('detectPageEditability distinguishes editable attempt.php from read-only review.php', () => {
    const attemptDoc = new DOMParser().parseFromString(
      `<!DOCTYPE html><body>
        <form id="responseform" action="https://lms.local/mod/quiz/processattempt.php">
          <div class="que multichoice"><div class="qtext">Q1</div><div class="answer">
            <div class="r0"><input type="radio" /> A</div>
            <div class="r1"><input type="radio" /> B</div>
          </div></div>
          <input type="submit" name="next" value="Next page" />
        </form>
      </body>`,
      'text/html'
    );
    expect(helpers.detectPageEditability(attemptDoc, 'https://lms.local/mod/quiz/attempt.php?attempt=1')).toMatchObject({
      isReadOnly: false,
      uiState: 'editable_attempt',
      editableInputs: 2,
      disabledInputs: 0,
      hasSubmitButton: true,
    });

    const reviewDoc = new DOMParser().parseFromString(
      `<!DOCTYPE html><body>
        <div class="que multichoice"><div class="qtext">Q1</div><div class="answer">
          <div class="r0"><input type="radio" disabled="disabled" /> A</div>
          <div class="r1"><input type="radio" disabled="disabled" /> B</div>
        </div></div>
      </body>`,
      'text/html'
    );
    expect(helpers.detectPageEditability(reviewDoc, 'https://lms.local/mod/quiz/review.php?attempt=1')).toMatchObject({
      isReadOnly: true,
      uiState: 'read_only_review',
      editableInputs: 0,
      disabledInputs: 2,
      hasSubmitButton: false,
    });
  });
});

async function mountPopup({
  tabUrl,
  quizResponse,
  importState = null,
  existingImport = null,
  authStatus = { hasToken: true, isLocalhostApi: true },
  onTabSendMessage,
  onRuntimeSendMessage,
}) {
  const popupHtml = fs.readFileSync(path.join(REPO_ROOT, 'extension/popup/popup.html'), 'utf8');
  const popupJs = fs.readFileSync(path.join(REPO_ROOT, 'extension/popup/popup.js'), 'utf8');
  const doc = new DOMParser().parseFromString(popupHtml, 'text/html');
  const reloadMock = vi.fn().mockResolvedValue(undefined);
  const createTabMock = vi.fn().mockResolvedValue({});
  const closeMock = vi.fn();
  const clipboardWriteMock = vi.fn().mockResolvedValue(undefined);

  const mockChrome = {
    tabs: {
      query: vi.fn().mockResolvedValue([{ id: 42, url: tabUrl }]),
      reload: reloadMock,
      create: createTabMock,
      onActivated: { addListener: vi.fn() },
      onUpdated: { addListener: vi.fn() },
      sendMessage: vi.fn(async (tabId, msg) => (onTabSendMessage ? onTabSendMessage(tabId, msg) : { success: false })),
    },
    runtime: {
      onMessage: { addListener: vi.fn() },
      openOptionsPage: vi.fn(),
      sendMessage: vi.fn(async (msg) => {
        if (onRuntimeSendMessage) {
          const custom = await onRuntimeSendMessage(msg);
          if (custom !== undefined) return custom;
        }
        if (msg.type === 'GET_SETTINGS') return { settings: { apiUrl: 'http://localhost:8000', webAppUrl: 'http://localhost:5173' } };
        if (msg.type === 'GET_DETECTED_QUIZZES') return { success: true, quiz: quizResponse, importState, existingImport };
        if (msg.type === 'GET_AUTH_STATUS') return authStatus;
        if (msg.type === 'GET_DETECTED_VIDEOS') return { success: true, videos: [] };
        return { success: true };
      }),
    },
  };

  const sandbox = {
    document: doc,
    window: { close: closeMock },
    navigator: { clipboard: { writeText: clipboardWriteMock } },
    chrome: mockChrome,
    fetch: vi.fn().mockResolvedValue({ ok: true }),
    AbortController,
    setTimeout,
    clearTimeout,
    console,
  };
  vm.runInNewContext(popupJs, sandbox);
  doc.dispatchEvent(new Event('DOMContentLoaded'));
  await new Promise((r) => setTimeout(r, 15));
  return { doc, reloadMock, createTabMock, closeMock, clipboardWriteMock, mockChrome };
}

describe('Extension Popup LMS Quiz Section', () => {
  it('enforces [hidden] display override in CSS and defaults #quiz-count to 0 in HTML', () => {
    const css = fs.readFileSync(path.join(REPO_ROOT, 'extension/popup/popup.css'), 'utf8');
    const html = fs.readFileSync(path.join(REPO_ROOT, 'extension/popup/popup.html'), 'utf8');
    expect(css).toMatch(/\[hidden\]\s*\{[^}]*display:\s*none\s*!important/i);
    const doc = new DOMParser().parseFromString(html, 'text/html');
    expect(doc.getElementById('quiz-count')?.textContent?.trim()).toBe('0');
  });

  it('keeps #quiz-section hidden with count 0 on non-quiz tabs when quiz is null', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/course/view.php?id=90',
      quizResponse: null,
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(true);
    expect(doc.getElementById('quiz-count').textContent).toBe('0');
    expect(doc.getElementById('quiz-card-container').innerHTML).toBe('');
  });

  it('shows refresh prompt on mod/quiz/review.php when quiz is null and triggers tabs.reload closing popup', async () => {
    const { doc, reloadMock, closeMock } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296',
      quizResponse: null,
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(false);
    expect(doc.getElementById('quiz-count').textContent).toBe('0');
    const reloadBtn = doc.getElementById('quiz-reload-tab-btn');
    expect(reloadBtn).not.toBeNull();
    reloadBtn.click();
    await new Promise((r) => setTimeout(r, 10));
    expect(reloadMock).toHaveBeenCalledWith(42);
    expect(closeMock).toHaveBeenCalled();
  });

  it('shows overview hint on mod/quiz/view.php when quiz is null', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/view.php?id=3296',
      quizResponse: null,
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(false);
    expect(doc.getElementById('quiz-count').textContent).toBe('0');
    expect(doc.getElementById('quiz-card-container').textContent).toContain('Open an Attempt or Review page');
  });

  it('shows refresh prompt on uninjected mod/quiz/attempt.php when quiz is null', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: null,
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(false);
    expect(doc.getElementById('quiz-count').textContent).toBe('0');
    expect(doc.getElementById('quiz-reload-tab-btn')).not.toBeNull();
  });

  it('renders Send to LectureScribe and In Progress tag for detected attempt.php quiz', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: '1.7 Introduction to AI in Healthcare',
        totalCount: 10,
        visibleCount: 5,
        isPaginated: true,
        pageIndices: [0, 1],
      },
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(false);
    expect(doc.getElementById('quiz-count').textContent).toBe('1');
    expect(doc.getElementById('quiz-card-container').textContent).toContain('In Progress');
    expect(doc.getElementById('send-quiz-btn')).not.toBeNull();
  });

  it('renders Send to LectureScribe button and count 1 when review quiz is detected', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296',
      quizResponse: {
        pageMode: 'review',
        quiz_title: 'Quiz 1',
        course_name: '1.7 Introduction to AI in Healthcare',
        totalCount: 25,
        visibleCount: 25,
        isPaginated: false,
      },
    });
    expect(doc.getElementById('quiz-section').hidden).toBe(false);
    expect(doc.getElementById('quiz-count').textContent).toBe('1');
    const sendBtn = doc.getElementById('send-quiz-btn');
    expect(sendBtn).not.toBeNull();
    expect(sendBtn.textContent).toContain('Save');
    expect(doc.getElementById('solve-hint-btn')?.textContent).toContain('Overlay Only');
    expect(doc.getElementById('solve-mark-btn')).toBeNull();
  });

  it('does not attach floating quiz pill onto Moodle quiz pages', () => {
    const scannerCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/quizScanner.js'), 'utf8');
    const doc = new DOMParser().parseFromString(
      '<!DOCTYPE html><html><head><title>Quiz 2</title></head><body><div class="que multichoice"></div></body></html>',
      'text/html'
    );
    const windowObj = {
      location: { href: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838' },
    };
    windowObj.top = windowObj;
    const sandbox = {
      chrome: {
        runtime: {
          onMessage: { addListener: vi.fn() },
          sendMessage: vi.fn().mockResolvedValue({ success: true }),
        },
        storage: { sync: { get: vi.fn().mockResolvedValue({ showFloatingBadge: true }) } },
      },
      window: windowObj,
      document: doc,
      globalThis: {},
      DOMParser,
      URL,
      URLSearchParams,
      AbortController,
      setTimeout,
      clearTimeout,
      console,
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(scannerCode, sandbox);
    expect(doc.querySelector('.ls-quiz-pill')).toBeNull();
    expect(doc.querySelector('.ls-quiz-pill-container')).toBeNull();
  });

  it('triggers START_LMS_QUIZ_IMPORT and shows success feedback and Open Quiz button, or error box on failure', async () => {
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: '1.7 Introduction to AI in Healthcare',
        totalCount: 5,
        visibleCount: 5,
        isPaginated: false,
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'START_LMS_QUIZ_IMPORT') {
          return {
            success: true,
            quiz_title: 'Quiz 2',
            question_count: 1,
            course_name: '1.7 Introduction to AI in Healthcare',
            attempt_mode: 'in_progress',
            has_answer_key: false,
            deep_link_path: '/course/17-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_14677_cmid_3838',
          };
        }
        return undefined;
      },
    });

    const sendBtn = doc.getElementById('send-quiz-btn');
    sendBtn.click();
    await new Promise((r) => setTimeout(r, 20));

    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({
      type: 'START_LMS_QUIZ_IMPORT',
      tabId: 42,
    });
    const resultEl = doc.getElementById('quiz-import-result');
    expect(resultEl.className).toContain('is-success');
    expect(resultEl.textContent).toContain('Saved Quiz 2 (1 Qs)');
    expect(resultEl.textContent).toContain('Quiz tab → Past Quizzes');
    const openBtn = doc.getElementById('open-imported-quiz-btn');
    expect(openBtn).not.toBeNull();
    openBtn.click();
    await new Promise((r) => setTimeout(r, 10));
    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({
      type: 'OPEN_QUIZ_DEEP_LINK',
      deepLinkPath: '/course/17-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_14677_cmid_3838',
    });

    const failedMount = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: 'Course',
        totalCount: 1,
        visibleCount: 1,
        isPaginated: false,
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'START_LMS_QUIZ_IMPORT') {
          return { success: false, errorCode: 'TAB_UNREACHABLE', error: 'Refresh Moodle tab' };
        }
        return undefined;
      },
    });
    failedMount.doc.getElementById('send-quiz-btn').click();
    await new Promise((r) => setTimeout(r, 20));
    const errEl = failedMount.doc.getElementById('quiz-import-result');
    expect(errEl.className).toContain('is-error');
    expect(errEl.textContent).toContain('Refresh Moodle tab');
  });

  it('rehydrates persisted importState on popup reopen and uses regular toolbar popup manifest & CSS', async () => {
    const { doc } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: '1.7 Introduction to AI in Healthcare',
        totalCount: 5,
        visibleCount: 5,
        isPaginated: false,
      },
      importState: {
        status: 'success',
        result: {
          success: true,
          quiz_title: 'Quiz 2',
          question_count: 5,
          course_name: '1.7 Introduction to AI in Healthcare',
          attempt_mode: 'in_progress',
          has_answer_key: false,
          deep_link_path: '/course/17-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_14677_cmid_3838',
        },
      },
    });

    const resultEl = doc.getElementById('quiz-import-result');
    expect(resultEl.className).toContain('is-success');
    expect(resultEl.textContent).toContain('Saved Quiz 2 (5 Qs)');
    expect(doc.getElementById('open-imported-quiz-btn')).not.toBeNull();
    expect(doc.getElementById('send-quiz-btn').textContent).toContain('Re-save');

    const manifest = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'extension/manifest.json'), 'utf8'));
    const css = fs.readFileSync(path.join(REPO_ROOT, 'extension/popup/popup.css'), 'utf8');
    expect(manifest.action?.default_popup).toBe('popup/popup.html');
    expect(manifest.sidebar_action).toBeUndefined();
    expect(manifest.side_panel).toBeUndefined();
    expect(css).toMatch(/body\s*\{[^}]*width:\s*380px/i);
  });

  it('shows Quick Solve & Mark primary, Show Answers and Save secondary when backend already has quiz', async () => {
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: '1.7 Introduction to AI in Healthcare',
        attempt_id: '14677',
        cmid: '3838',
        totalCount: 10,
        visibleCount: 10,
        isPaginated: false,
      },
      existingImport: {
        imported: true,
        quiz_id: 'lms_attempt_14677_cmid_3838',
        quiz_title: 'Quiz 2',
        course_name: '1.7 Introduction to AI in Healthcare',
        question_count: 10,
        answered_pairs_count: 8,
        attempt_mode: 'in_progress',
        has_answer_key: false,
        deep_link_path: '/course/17-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_14677_cmid_3838&mode=solve',
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'IMPORT_SOLVE_UPDATE_LMS') {
          return {
            success: true,
            visibleQuestions: 10,
            appliedCount: 8,
            submitted: true,
            submitButtonLabel: 'Next page',
            qa_pairs: [],
          };
        }
        return undefined;
      },
    });

    expect(doc.getElementById('quiz-saved-tag')?.textContent).toContain('Saved');
    expect(doc.getElementById('keep-ls-answers-checkbox')).toBeNull();
    const updateLmsBtn = doc.getElementById('solve-mark-btn');
    const openBtn = doc.getElementById('open-existing-quiz-btn');
    expect(updateLmsBtn?.textContent).toContain('Quick Solve & Mark');
    expect(updateLmsBtn?.className).toContain('ls-btn-primary');
    expect(doc.getElementById('solve-hint-btn')?.textContent).toContain('Overlay Only');
    expect(doc.getElementById('send-quiz-btn')?.textContent).toContain('Re-save');
    expect(openBtn?.textContent).toContain('Open in LectureScribe');

    const resultEl = doc.getElementById('quiz-import-result');
    expect(resultEl.className).toContain('is-success');
    expect(resultEl.textContent).toContain('Saved in LectureScribe (10 Qs)');

    updateLmsBtn.click();
    await new Promise((r) => setTimeout(r, 20));
    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({
      type: 'IMPORT_SOLVE_UPDATE_LMS',
      tabId: 42,
      markAnswers: true,
      advance: true,
      autoSubmit: false,
    });
    expect(resultEl.textContent).toContain('Applied 8/10 answers on Moodle & clicked "Next page"');

    openBtn.click();
    await new Promise((r) => setTimeout(r, 10));
    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({
      type: 'OPEN_QUIZ_DEEP_LINK',
      deepLinkPath: '/course/17-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_14677_cmid_3838&mode=solve',
    });
  });

  it('identifies read-only review.php UI, triggers overlay mode, and clears Moodle overlay', async () => {
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296',
      quizResponse: {
        pageMode: 'review',
        isReadOnly: true,
        uiState: 'read_only_review',
        quiz_title: 'Quiz 1',
        course_name: 'AI in Healthcare',
        attempt_id: '12025',
        cmid: '3296',
        totalCount: 5,
        visibleCount: 5,
        isPaginated: false,
      },
      existingImport: {
        imported: true,
        quiz_id: 'lms_attempt_12025_cmid_3296',
        quiz_title: 'Quiz 1',
        course_name: 'AI in Healthcare',
        question_count: 5,
        answered_pairs_count: 5,
        attempt_mode: 'review',
        has_answer_key: true,
        deep_link_path: '/course/ai-in-healthcare?tab=quiz&quiz=lms_attempt_12025_cmid_3296',
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'IMPORT_SOLVE_UPDATE_LMS') {
          return {
            success: true,
            mode: 'overlay',
            isReadOnly: true,
            visibleQuestions: 5,
            appliedCount: 0,
            overlayCount: 5,
            submitted: false,
            qa_pairs: [],
          };
        }
        return undefined;
      },
    });

    expect(doc.getElementById('quiz-card-container').textContent).toContain('Read-only Review');
    expect(doc.getElementById('solve-mark-btn')).toBeNull();
    const actionBtn = doc.getElementById('solve-hint-btn');
    expect(actionBtn?.textContent).toContain('Overlay Only');

    actionBtn.click();
    await new Promise((r) => setTimeout(r, 20));
    const resultEl = doc.getElementById('quiz-import-result');
    expect(resultEl.textContent).toContain('Overlay active: highlighted 5/5 LectureScribe solutions');
    expect(actionBtn.textContent).toContain('Remove Overlay');

    const clearBtn = doc.getElementById('clear-lms-overlay-btn');
    expect(clearBtn).not.toBeNull();
    clearBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({ type: 'CLEAR_OVERLAY_SESSION', tabId: 42 });
    expect(mockChrome.tabs.sendMessage).toHaveBeenCalledWith(42, { type: 'CLEAR_LECTURESCRIBE_OVERLAY' });
    expect(resultEl.textContent).toContain('Removed Moodle overlay');
    expect(actionBtn.textContent).toContain('Overlay Only');
  });

  it('rehydrates one-shot flow state on popup reopen and sends autoSubmit opt-in', async () => {
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=99901&cmid=8801',
      quizResponse: {
        pageMode: 'review',
        isReadOnly: true,
        quiz_title: 'Mock',
        course_name: 'Course',
        totalCount: 5,
        visibleCount: 5,
        isPaginated: false,
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'GET_DETECTED_QUIZZES') {
          return {
            success: true,
            quiz: { pageMode: 'review', isReadOnly: true, quiz_title: 'Mock', course_name: 'Course', totalCount: 5, visibleCount: 5 },
            importState: null,
            existingImport: null,
            flowState: { status: 'done', stage: 'update', text: 'x', result: { mode: 'applied', appliedCount: 5, visibleQuestions: 5, submitted: false, autoSubmit: false } },
          };
        }
        return undefined;
      },
    });
    expect(doc.getElementById('solve-hint-btn')).not.toBeNull();
    expect(doc.getElementById('quiz-import-result').textContent).toContain('Applied 5/5 answers');
    expect(doc.getElementById('quiz-import-result').textContent).toContain('click Submit yourself');
    expect(mockChrome.runtime.sendMessage).not.toHaveBeenCalledWith(expect.objectContaining({ type: 'IMPORT_SOLVE_UPDATE_LMS' }));
  });

  it('connects via CONNECT_LECTURESCRIBE when Connect button is clicked and removes banner on autolink', async () => {
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: 'Course',
        totalCount: 2,
        visibleCount: 2,
        isPaginated: false,
      },
      authStatus: { hasToken: false, isLocalhostApi: true },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'CONNECT_LECTURESCRIBE') return { success: true, linked: true };
        return undefined;
      },
    });

    const connectBtn = doc.getElementById('quiz-connect-btn');
    expect(connectBtn).not.toBeNull();
    connectBtn.click();
    await new Promise((r) => setTimeout(r, 20));

    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({ type: 'CONNECT_LECTURESCRIBE' });
    expect(doc.getElementById('quiz-auth-banner')).toBeNull();
    expect(doc.getElementById('quiz-import-result').className).toContain('is-success');
  });

  it('shows Working only on Overlay Only button while solving and resets when overlay clears on page navigation', async () => {
    let resolveSolve;
    const { doc, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880',
      quizResponse: {
        pageMode: 'in_progress',
        isReadOnly: false,
        quiz_title: 'Quiz 1',
        course_name: 'NLP',
        totalCount: 1,
        visibleCount: 1,
        isPaginated: true,
      },
      onRuntimeSendMessage: (msg) => {
        if (msg.type === 'IMPORT_SOLVE_UPDATE_LMS') {
          return new Promise((resolve) => { resolveSolve = resolve; });
        }
        return undefined;
      },
    });

    const markBtn = doc.getElementById('solve-mark-btn');
    const hintBtn = doc.getElementById('solve-hint-btn');
    expect(markBtn?.textContent).toContain('Quick Solve & Mark');
    expect(hintBtn?.textContent).toContain('Overlay Only');

    hintBtn.click();
    expect(hintBtn.disabled).toBe(true);
    expect(markBtn.disabled).toBe(true);
    expect(hintBtn.textContent).toContain('Working...');
    expect(markBtn.textContent).toContain('Quick Solve & Mark');
    expect(markBtn.textContent).not.toContain('Working...');

    const onMessage = mockChrome.runtime.onMessage.addListener.mock.calls[0][0];
    onMessage({ type: 'QUIZ_FLOW_STATE_CHANGED', tabId: 42, state: { status: 'running', stage: 'solve', flowMode: 'hint', text: 'Solving Q1 with AI...' } });
    expect(hintBtn.textContent).toContain('Working...');
    expect(markBtn.textContent).not.toContain('Working...');

    resolveSolve({ success: true, mode: 'overlay', overlayCount: 1, visibleQuestions: 1, overlayActive: true });
    await new Promise((r) => setTimeout(r, 20));
    expect(hintBtn.disabled).toBe(false);
    expect(markBtn.disabled).toBe(false);
    expect(hintBtn.textContent).toContain('Remove Overlay');
    expect(doc.getElementById('quiz-import-result').textContent).toContain('Overlay active');

    // Moving to the next LMS page clears flow state (state: null)
    onMessage({ type: 'QUIZ_FLOW_STATE_CHANGED', tabId: 42, state: null });
    expect(hintBtn.textContent).toContain('Overlay Only');
    expect(doc.getElementById('quiz-import-result').hidden).toBe(true);
  });

  it('clears active overlay session in background when moving to the next LMS page', async () => {
    const bgCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/background/background.js'), 'utf8');
    const sessionStore = new Map();
    const sentTabMessages = [];
    const sentRuntimeMessages = [];
    let onMessageHandler = null;
    let onUpdatedHandler = null;
    const mockChrome = {
      storage: {
        session: {
          get: vi.fn(async (k) => (typeof k === 'string' ? { [k]: sessionStore.get(k) } : Object.fromEntries(sessionStore))),
          set: vi.fn(async (obj) => { Object.entries(obj).forEach(([k, v]) => sessionStore.set(k, v)); }),
          remove: vi.fn(async (k) => { sessionStore.delete(k); }),
        },
        sync: { get: vi.fn(async () => ({ apiUrl: 'http://localhost:8000', webAppUrl: 'http://localhost:5173' })) },
        local: { get: vi.fn(async () => ({})), set: vi.fn(async () => {}), remove: vi.fn(async () => {}) },
      },
      tabs: {
        onRemoved: { addListener: vi.fn() },
        onUpdated: { addListener: (fn) => { onUpdatedHandler = fn; } },
        sendMessage: vi.fn(async (tabId, msg) => { sentTabMessages.push({ tabId, msg }); return { success: true }; }),
        query: vi.fn(async () => []),
      },
      runtime: {
        onMessage: { addListener: (fn) => { onMessageHandler = fn; } },
        onInstalled: { addListener: vi.fn() },
        sendMessage: vi.fn(async (msg) => { sentRuntimeMessages.push(msg); return { success: true }; }),
      },
      action: { setBadgeText: vi.fn(async () => {}), setBadgeBackgroundColor: vi.fn(async () => {}) },
      contextMenus: { create: vi.fn(), removeAll: vi.fn((cb) => cb?.()), onClicked: { addListener: vi.fn() } },
      webRequest: { onBeforeRequest: { addListener: vi.fn() } },
    };
    const sandbox = { chrome: mockChrome, fetch: vi.fn(), URL, AbortController, setTimeout, clearTimeout, console };
    vm.runInNewContext(bgCode, sandbox);

    // Seed an active overlay session on page 0
    sessionStore.set('_ls_tab_flow_state_', {
      '42': {
        status: 'done',
        stage: 'update',
        overlayActive: true,
        updatedAt: Date.now(),
        pageUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880',
        result: { mode: 'overlay', overlayCount: 1, visibleQuestions: 1 },
      },
    });

    // 1. Soft/SPA QUIZ_DETECTED on page 1 clears overlay session & sends CLEAR_LECTURESCRIBE_OVERLAY
    onMessageHandler(
      { type: 'QUIZ_DETECTED', quiz: { pageMode: 'in_progress', pageUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880&page=1' } },
      { tab: { id: 42 } },
      () => {},
    );
    await new Promise((r) => setTimeout(r, 25));
    expect(sessionStore.get('_ls_tab_flow_state_')?.['42']).toBeUndefined();
    expect(sentTabMessages).toContainEqual({ tabId: 42, msg: { type: 'CLEAR_LECTURESCRIBE_OVERLAY' } });
    expect(sandbox.fetch).not.toHaveBeenCalled();

    // 2. Full page reload (tabs.onUpdated loading) also clears overlay session
    sessionStore.set('_ls_tab_flow_state_', {
      '42': { status: 'done', stage: 'update', overlayActive: true, updatedAt: Date.now(), pageUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880&page=1' },
    });
    sessionStore.set('_ls_tab_dock_active_', { '42': true });
    onUpdatedHandler(42, { status: 'loading', url: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880&page=2' });
    await new Promise((r) => setTimeout(r, 25));
    expect(sessionStore.get('_ls_tab_flow_state_')?.['42']).toBeUndefined();
    expect(sessionStore.get('_ls_tab_dock_active_')?.['42']).toBe(true);
    expect(sentRuntimeMessages).toContainEqual({ type: 'QUIZ_FLOW_STATE_CHANGED', tabId: 42, state: null });

    // 3. Closing dock via SET_QUIZ_DOCK_ACTIVE disables sticky dock
    onMessageHandler({ type: 'SET_QUIZ_DOCK_ACTIVE', active: false }, { tab: { id: 42 } }, () => {});
    await new Promise((r) => setTimeout(r, 15));
    expect(sessionStore.get('_ls_tab_dock_active_')?.['42']).toBeUndefined();
  });

  it('renders sticky Quiz Dock on subsequent Moodle pages once activated, triggers Overlay Only, and closes cleanly', async () => {
    const scannerCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/quizScanner.js'), 'utf8');
    const doc = new DOMParser().parseFromString(
      '<!DOCTYPE html><html><head><title>Quiz 2</title></head><body><form id="responseform"><div class="que multichoice"><div class="qtext">What is TTS?</div><div class="answer"><div class="r0"><input type="radio" name="q1" value="0"><label>Text to Speech</label></div></div></div></form></body></html>',
      'text/html'
    );
    const windowObj = {
      location: { href: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14800&cmid=3880&page=1' },
      sessionStorage: { getItem: () => '', setItem: () => {} },
    };
    windowObj.top = windowObj;
    let onMessageHandler = null;
    const sendMessage = vi.fn(async (msg) => {
      if (msg.type === 'GET_TAB_FLOW_STATE') return { success: true, state: null, dockActive: true };
      return { success: true };
    });
    const sandbox = {
      chrome: {
        runtime: {
          onMessage: { addListener: (fn) => { onMessageHandler = fn; } },
          sendMessage,
        },
      },
      window: windowObj,
      document: doc,
      globalThis: {},
      DOMParser,
      URL,
      URLSearchParams,
      AbortController,
      setTimeout,
      clearTimeout,
      console,
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(scannerCode, sandbox);
    await new Promise((r) => setTimeout(r, 20));

    const dock = doc.getElementById('ls-quiz-sticky-dock');
    expect(dock).not.toBeNull();
    const markBtn = dock.querySelector('[data-ls-dock-mode="mark"]');
    const hintBtn = dock.querySelector('[data-ls-dock-mode="hint"]');
    expect(markBtn?.textContent).toContain('Solve & Mark');
    expect(hintBtn?.textContent).toContain('Overlay Only');

    hintBtn.click();
    expect(sendMessage).toHaveBeenCalledWith({
      type: 'IMPORT_SOLVE_UPDATE_LMS',
      markAnswers: false,
      advance: false,
      autoSubmit: false,
    });
    expect(hintBtn.disabled).toBe(true);
    expect(markBtn.disabled).toBe(true);
    expect(hintBtn.textContent).toContain('Working...');
    expect(markBtn.textContent).not.toContain('Working...');

    onMessageHandler({ type: 'LS_FLOW_PROGRESS', state: { status: 'done', overlayActive: true, text: 'Highlighted 1/1' } }, {}, () => {});
    expect(hintBtn.disabled).toBe(false);
    expect(hintBtn.textContent).toContain('Remove Overlay');

    const closeBtn = dock.querySelector('[aria-label="Close LectureScribe dock"]');
    closeBtn.click();
    expect(doc.getElementById('ls-quiz-sticky-dock')).toBeNull();
    expect(sendMessage).toHaveBeenCalledWith({ type: 'SET_QUIZ_DOCK_ACTIVE', active: false });
  });
});

describe('lmsContext auth token synchronization', () => {
  it('matches loopback localhost/127.0.0.1 origins, syncs on auth events, and answers READ_AUTH_TOKEN', async () => {
    const ctxCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/lmsContext.js'), 'utf8');
    const storageMap = new Map([['lecturescribe_session_token', 'initial-token']]);
    const sendMessageMock = vi.fn().mockResolvedValue({ success: true });
    let messageHandler = null;
    const windowTarget = new EventTarget();
    windowTarget.top = windowTarget;
    windowTarget.location = { origin: 'http://127.0.0.1:5173' };
    windowTarget.localStorage = {
      getItem: (k) => storageMap.get(k) ?? null,
    };

    const sandbox = {
      chrome: {
        runtime: {
          sendMessage: sendMessageMock,
          onMessage: { addListener: (fn) => { messageHandler = fn; } },
        },
        storage: { sync: { get: vi.fn().mockResolvedValue({ webAppUrl: 'http://localhost:5173' }) } },
      },
      window: windowTarget,
      document: { hidden: false, addEventListener: vi.fn() },
      globalThis: {},
      URL,
      console,
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(ctxCode, sandbox);
    await new Promise((r) => setTimeout(r, 10));

    const { isMatchingWebAppOrigin } = sandbox.LectureScribeLmsContext;
    expect(isMatchingWebAppOrigin('http://localhost:5173', 'http://localhost:5173')).toBe(true);
    expect(isMatchingWebAppOrigin('http://127.0.0.1:5173', 'http://localhost:5173')).toBe(true);
    expect(isMatchingWebAppOrigin('http://localhost:5173', 'http://127.0.0.1:5173')).toBe(true);
    expect(isMatchingWebAppOrigin('http://localhost:4173', 'http://localhost:5173')).toBe(false);
    expect(isMatchingWebAppOrigin('https://evil.example', 'http://localhost:5173')).toBe(false);

    expect(sendMessageMock).toHaveBeenCalledWith({ type: 'SYNC_AUTH_TOKEN', token: 'initial-token' });

    storageMap.set('lecturescribe_session_token', 'fresh-same-tab-token');
    windowTarget.dispatchEvent(new Event('lecturescribe:auth-token-updated'));
    await new Promise((r) => setTimeout(r, 10));

    expect(sendMessageMock).toHaveBeenLastCalledWith({
      type: 'SYNC_AUTH_TOKEN',
      token: 'fresh-same-tab-token',
    });

    const sendResponseMock = vi.fn();
    messageHandler({ type: 'READ_AUTH_TOKEN' }, {}, sendResponseMock);
    expect(sendResponseMock).toHaveBeenCalledWith({ success: true, token: 'fresh-same-tab-token' });
  });

  it('falls back to postMessage in-memory token when localStorage throws NS_ERROR_NOT_AVAILABLE', async () => {
    const ctxCode = fs.readFileSync(path.join(REPO_ROOT, 'extension/content/lmsContext.js'), 'utf8');
    const sendMessageMock = vi.fn().mockResolvedValue({ success: true });
    let messageHandler = null;
    const windowTarget = new EventTarget();
    windowTarget.top = windowTarget;
    windowTarget.location = { origin: 'http://localhost:5173' };
    Object.defineProperty(windowTarget, 'localStorage', {
      get() {
        throw new Error('NS_ERROR_NOT_AVAILABLE');
      },
    });
    Object.defineProperty(windowTarget, 'sessionStorage', {
      get() {
        throw new Error('NS_ERROR_NOT_AVAILABLE');
      },
    });
    windowTarget.postMessage = vi.fn((data, origin) => {
      if (data?.type === 'LECTURESCRIBE_REQUEST_AUTH_TOKEN') {
        const reply = new MessageEvent('message', {
          data: { type: 'LECTURESCRIBE_AUTH_TOKEN', token: 'in-memory-fallback-token' },
          origin,
          source: windowTarget,
        });
        windowTarget.dispatchEvent(reply);
      }
    });

    const sandbox = {
      chrome: {
        runtime: {
          sendMessage: sendMessageMock,
          onMessage: { addListener: (fn) => { messageHandler = fn; } },
        },
        storage: { sync: { get: vi.fn().mockResolvedValue({ webAppUrl: 'http://localhost:5173' }) } },
      },
      window: windowTarget,
      document: { hidden: false, addEventListener: vi.fn() },
      globalThis: {},
      URL,
      console,
      setTimeout,
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(ctxCode, sandbox);
    await new Promise((r) => setTimeout(r, 15));

    expect(windowTarget.postMessage).toHaveBeenCalledWith(
      { type: 'LECTURESCRIBE_REQUEST_AUTH_TOKEN' },
      'http://localhost:5173'
    );
    expect(sendMessageMock).toHaveBeenLastCalledWith({
      type: 'SYNC_AUTH_TOKEN',
      token: 'in-memory-fallback-token',
    });

    const sendResponseMock = vi.fn();
    messageHandler({ type: 'READ_AUTH_TOKEN' }, {}, sendResponseMock);
    expect(sendResponseMock).toHaveBeenCalledWith({
      success: true,
      token: 'in-memory-fallback-token',
    });
  });
});

describe('Extension LectureScribe Solution Q&A Pairs', () => {
  const bgHelpers = loadBackgroundHelpers();

  it('buildQuizQaPairs merges Manual + AI into LectureScribe Solution and ignores Moodle correct_index', () => {
    const pairs = bgHelpers.buildQuizQaPairs({
      answers: { 2: 1, 3: 0 },
      quiz_json: {
        questions: [
          { id: 4, question: 'Unsolved Q?', options: ['X', 'Y'], correct_index: 1 },
          {
            id: 2,
            question: 'AI-selected Q?',
            options: ['Wrong', 'AI Right'],
            correct_index: 0,
            ai_solution: { predicted_index: 1, confidence: 'high' },
          },
          {
            id: 3,
            question: 'Manual override Q?',
            options: ['Manual Pick', 'AI Pick'],
            correct_index: null,
            ai_solution: { predicted_index: 1, confidence: 'medium' },
          },
          {
            id: 1,
            question: 'Moodle-key-only Q (unsolved in LectureScribe)?',
            options: ['Opt A', 'Opt B'],
            correct_index: 0,
            ai_solution: null,
          },
          {
            id: 5,
            question: 'AI fallback Q?',
            options: ['Alpha', 'Beta'],
            correct_index: null,
            ai_solution: { predicted_index: 1, confidence: 'high' },
          },
        ],
      },
    });

    expect(pairs.map((p) => p.id)).toEqual([1, 2, 3, 4, 5]);
    expect(pairs[0]).toMatchObject({ id: 1, answerIndex: null, answer: '', source: 'Unsolved' });
    expect(pairs[1]).toMatchObject({ id: 2, optionLetter: 'B', answer: 'AI Right', source: 'AI' });
    expect(pairs[2]).toMatchObject({ id: 3, optionLetter: 'A', answer: 'Manual Pick', source: 'Manual' });
    expect(pairs[3]).toMatchObject({ id: 4, answerIndex: null, answer: '', source: 'Unsolved' });
    expect(pairs[4]).toMatchObject({ id: 5, optionLetter: 'B', answer: 'Beta', source: 'AI' });
  });

  it('renders unified LectureScribe Solution panel without Moodle Key tab, filters, refreshes, and copies JSON', async () => {
    const { doc, clipboardWriteMock, mockChrome } = await mountPopup({
      tabUrl: 'https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838',
      quizResponse: {
        pageMode: 'in_progress',
        quiz_title: 'Quiz 2',
        course_name: 'Machine Learning',
        attempt_id: '14677',
        cmid: '3838',
        totalCount: 2,
        visibleCount: 2,
        isPaginated: false,
      },
      existingImport: {
        imported: true,
        quiz_id: 'lms_attempt_14677_cmid_3838',
        course_name: 'Machine Learning',
        question_count: 2,
        attempt_mode: 'in_progress',
        has_answer_key: false,
        deep_link_path: '/course/machine-learning?tab=quiz&quiz=lms_attempt_14677_cmid_3838&mode=solve',
        qa_pairs: [
          { id: 1, question: 'What reduces variance?', answerIndex: 0, optionLetter: 'A', answer: 'Bagging', source: 'AI' },
          { id: 2, question: 'What prevents overfitting?', answerIndex: null, optionLetter: '', answer: '', source: 'Unsolved' },
        ],
      },
      onRuntimeSendMessage: async (msg) => {
        if (msg.type === 'GET_QUIZ_QA_PAIRS') {
          return {
            success: true,
            quiz_id: msg.quizId,
            qa_pairs: [
              { id: 1, question: 'What reduces variance?', answerIndex: 0, optionLetter: 'A', answer: 'Bagging', source: 'AI' },
              { id: 2, question: 'What prevents overfitting?', answerIndex: 1, optionLetter: 'B', answer: 'Regularization', source: 'Manual' },
            ],
          };
        }
        return undefined;
      },
    });

    expect(doc.getElementById('quiz-qa-panel')).not.toBeNull();
    expect(doc.getElementById('quiz-qa-source-bar')).toBeNull();
    expect(doc.getElementById('quiz-qa-panel').textContent).toContain('LectureScribe Solution');
    expect(doc.getElementById('quiz-qa-count').textContent).toBe('1/2');
    expect(doc.getElementById('quiz-qa-list').textContent).toContain('Bagging');
    expect(doc.getElementById('quiz-qa-list').textContent).toContain('Not solved in LectureScribe yet');

    const filterEl = doc.getElementById('quiz-qa-filter');
    filterEl.value = 'Bagging';
    filterEl.dispatchEvent(new Event('input'));
    expect(doc.getElementById('quiz-qa-list').textContent).toContain('What reduces variance?');
    expect(doc.getElementById('quiz-qa-list').textContent).not.toContain('What prevents overfitting?');

    filterEl.value = '';
    filterEl.dispatchEvent(new Event('input'));
    doc.getElementById('quiz-qa-refresh-btn').click();
    await new Promise((r) => setTimeout(r, 20));
    expect(mockChrome.runtime.sendMessage).toHaveBeenCalledWith({
      type: 'GET_QUIZ_QA_PAIRS',
      quizId: 'lms_attempt_14677_cmid_3838',
    });
    expect(doc.getElementById('quiz-qa-count').textContent).toBe('2/2');
    expect(doc.getElementById('quiz-qa-list').textContent).toContain('Regularization');

    doc.getElementById('quiz-qa-copy-btn').click();
    await new Promise((r) => setTimeout(r, 10));
    expect(JSON.parse(clipboardWriteMock.mock.calls[0][0])).toEqual({
      'Q1: What reduces variance?': '(A) Bagging',
      'Q2: What prevents overfitting?': '(B) Regularization',
    });
  });

  it('extracts MathJax/KaTeX LaTeX cleanly, matches signed math options without confusion, and consolidates dock UI', () => {
    const html = `
      <!doctype html>
      <html><body>
        <div id="question-100-1" class="que multichoice deferredfeedback">
          <div class="info"><h3 class="no">Question <span class="qno">1</span></h3></div>
          <div class="content">
            <div class="qtext">
              Find the value of
              <span class="MathJax_Preview">x</span>
              <span class="MathJax">x</span>
              <script type="math/tex">\\lambda_1</script>
              for
              <mjx-container><svg><text>A</text></svg><mjx-assistive-mml><math><semantics><annotation encoding="application/x-tex">A = \\begin{bmatrix}-1 & 2\\\\2 & -4\\end{bmatrix}</annotation></semantics></math></mjx-assistive-mml></mjx-container>
            </div>
            <div class="answer">
              <div class="r0"><input type="radio" name="q1" disabled /><span class="answernumber">a. </span><div class="flex-fill">1</div></div>
              <div class="r1"><input type="radio" name="q1" disabled /><span class="answernumber">b. </span><div class="flex-fill">-1</div></div>
            </div>
          </div>
        </div>
      </body></html>
    `;
    const doc = new window.DOMParser().parseFromString(html, 'text/html');
    const scanner = loadQuizScannerHelpers();

    // 1. LaTeX extraction preserves TeX without doubling
    const extracted = scanner.extractQuestionsFromDoc(doc);
    expect(extracted).toHaveLength(1);
    const qObj = extracted[0].question;
    expect(qObj.question).toContain('$\\lambda_1$');
    expect(qObj.question).toContain('$A = \\begin{bmatrix}-1 & 2\\\\2 & -4\\end{bmatrix}$');
    expect(qObj.options).toEqual(['1', '-1']);

    // 2. Mount sticky dock, then apply signed math answer "-1" (must highlight r1, NOT r0!)
    scanner.renderStickyQuizDock(doc, { runtime: { sendMessage: vi.fn() } }, { pageMode: 'review', isReadOnly: true }, null);
    const applyRes = scanner.applyLectureScribeAnswersToDoc(
      doc,
      [{ id: 1, question: qObj.question, answer: '-1', answerIndex: 1, optionLetter: 'B', source: 'AI', reasoning: 'Eigenvalue is -1' }],
      { markAnswers: false }
    );
    expect(applyRes.success).toBe(true);
    expect(doc.querySelector('.r0').classList.contains('ls-quiz-overlay-highlight')).toBe(false);
    expect(doc.querySelector('.r1').classList.contains('ls-quiz-overlay-highlight')).toBe(true);
    expect(doc.querySelector('.ls-quiz-overlay-badge').title).toContain('Eigenvalue is -1');

    // 3. Single consolidated dock (no stacked #ls-quiz-overlay-banner, no bottom-left #ls-quiz-flow-banner)
    expect(doc.getElementById('ls-quiz-overlay-banner')).toBeNull();
    scanner.updateStickyDockButtons(doc, { status: 'done', overlayActive: true, requestId: 'ce36ec996327' });
    const dock = doc.getElementById('ls-quiz-sticky-dock');
    expect(dock.querySelector('.ls-quiz-dock-brand').textContent).toBe('🎓 1/1');
    expect(dock.querySelector('[data-ls-dock-mode="reqid"]').textContent).toBe('id:ce36ec996327');
    scanner.renderFlowBanner(doc, { status: 'running', text: 'Solving 1 question(s)...', advance: false });
    expect(doc.getElementById('ls-quiz-flow-banner')).toBeNull();
  });
});
