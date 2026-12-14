# Design Doc: Browser Extension LMS Quiz Importer (v1.1 — Review & In-Progress Structured JSON)

> **Status**: Proposed (Phase 2 Contract Gate — v1.1 In-Progress Support)  
> **Scope**: LectureScribe Browser Extension (`extension/`), FastAPI Backend (`backend/`), Course Quiz UI (`frontend/`)

---

## 1. Goals & Non-Goals

### v1 / v1.1 Goals
- **Single-action Moodle quiz capture (Review & In-Progress)**: Detect both Moodle Quiz Review (`mod/quiz/review.php`) and In-Progress Attempt (`mod/quiz/attempt.php`) pages in the LectureScribe MV3 extension (Chrome & Firefox) and expose one clear **`📥 Send to LectureScribe`** action in the popup (plus the optional 1-click floating pill when `showFloatingBadge` is enabled).
- **Automatic read-only unpagination**:
  - On `mod/quiz/review.php`: fetch `review.php?attempt=...&cmid=...&showall=1` in the user's same-origin authenticated LMS session (`credentials: "include"`), falling back to sequential `&page=0..N` `GET` fetches parsed via `DOMParser`.
  - On `mod/quiz/attempt.php`: skip `showall=1` (unsupported by Moodle on active attempts), perform strictly read-only `GET` fetches on discovered `&page=0..N` navigation links (never `POST`ing or interacting with form submission / "Finish attempt" buttons), and gracefully capture the currently visible page(s) when Moodle sequential navigation locks other pages.
- **Structured JSON extraction in extension**: Extract clean JSON (`attempt_mode`, `quiz_title`, `course_name`, `page_url`, `attempt_id`, `cmid`, `summary_info`, `questions[]`) directly from the Moodle DOM (~3–8 KB) — **zero raw HTML or `sesskey` tokens ever leave the browser**.
- **Server-authoritative scoring, nullable answer keys & idempotent upgrade**: Backend validates strict Pydantic bounds with nullable `correct_index: int | None` (never fabricating option `0` when `.rightanswer` / `.correct` is absent on `attempt.php`), computes `has_answer_key`, `score`, `completed` (`false` for in-progress or unkeyed quizzes), 1-based `imported_answers`, and deterministic `quiz_id` (`lms_attempt_{attempt_id}_cmid_{cmid}` matching [`backend/lms_quiz_parser.py`](file:///home/dipes/projects/lecturescribe/backend/lms_quiz_parser.py)), and persists into `lecturescribe_course_quiz_history` tagged `source: "original_lms"` / `is_original_lms: true`. Re-sending the same attempt later from `mod/quiz/review.php` upgrades the same `quiz_id` in place with official answers and scores.
- **Localhost-only target**: Quiz import sends strictly to `localhost` / `127.0.0.1` (`http://localhost:8000` by default) and refuses non-localhost API targets with a clear user-facing error.
- **Strict session-token authentication**: Sync LectureScribe's signed Bearer token (`lecturescribe_session_token`) from the web app tab into `chrome.storage.local` and enforce `Depends(get_current_user)` on `POST /api/extension/import-quiz`.

### Deferred to v2 (Non-Goals)
- **Strictly read-only on `mod/quiz/attempt.php`**: Never submit forms, click "Next page" / "Finish attempt", or trigger mutating Moodle requests during extraction.
- **No `mod/quiz/view.php` attempt table listing or `course/view.php` batch scanner** (deferred to v2).
- **No Target Course dropdown (`GET /api/extension/courses`), pre-import DB status polling (`POST /api/extension/quiz-status`), separate Open / Re-sync split buttons, or right-click context menu** (deferred to v2).
- **No non-Moodle DOM extractors** (Canvas, Blackboard, Google Forms deferred to v2 — the JSON contract is LMS-agnostic so future extractors can target the same endpoint).
- **No changes to existing video capture** (`POST /api/extension/import`, `POST /api/moodle/map-video`) or the existing HTML paste/upload modal (`POST /api/course/{course_name}/quiz/import-html`).

---

## 2. Architecture, Layer Boundaries & Reuse

### Existing Modules Reused
| Layer | Module | Reused Symbols / Capabilities |
| :--- | :--- | :--- |
| Backend DB | [`backend/database.py`](file:///home/dipes/projects/lecturescribe/backend/database.py) | `resolve_course_canonical_name`, `to_course_slug`, `save_course_quiz_history`, `get_course_quiz_history_by_id` |
| Backend Auth | [`backend/auth_dependencies.py`](file:///home/dipes/projects/lecturescribe/backend/auth_dependencies.py) | `get_current_user`, `verify_session_token` |
| Backend Parser | [`backend/lms_quiz_parser.py`](file:///home/dipes/projects/lecturescribe/backend/lms_quiz_parser.py) | Kept untouched for the web modal; extension & service share its deterministic `quiz_id` convention (`lms_attempt_{attempt}_cmid_{cmid}`) so imports deduplicate cleanly |
| Extension Shell | [`extension/content/content.js`](file:///home/dipes/projects/lecturescribe/extension/content/content.js), [`extension/background/background.js`](file:///home/dipes/projects/lecturescribe/extension/background/background.js), [`extension/popup/`](file:///home/dipes/projects/lecturescribe/extension/popup/popup.js) | LMS course name detection, floating badge styling, MV3 message bridge, [`scripts/package_extension.py`](file:///home/dipes/projects/lecturescribe/scripts/package_extension.py) |

### New / Modified Modules & Layer Boundaries
1. **`extension/content/lmsContext.js` *(new shared helper)***:
   - Extracts `KNOWN_LMS_CODE_MAPPINGS`, `isCourseCode`, `cleanCourseName`, `getMoodleCourseFullName`, and `extractLmsCourseContext` from `content.js` into `window.LectureScribeLmsContext` so video capture and quiz scanning share one course-detection helper.
   - Syncs `localStorage.getItem('lecturescribe_session_token')` to `background.js` when running on the configured `webAppUrl` origin.
2. **`extension/content/quizScanner.js` *(content script, ≤ 50 lines/fn)***:
   - Detects both `mod/quiz/review.php` (`pageMode: "review"`) and `mod/quiz/attempt.php` (`pageMode: "in_progress"`).
   - Supports both BAZ/RUI (`.sa-qah-title`, `.rui-qno`, `.rui-infobox`) and Moodle Boost/Classic (`.page-header-headings h1`, `.qno`, `table.quizreviewsummary`) DOM selectors.
   - Extracts `correct_index: null` whenever neither `.rightanswer` nor `.correct` option classes exist (standard on `attempt.php`), rather than defaulting to `0`.
   - On send, fetches `showall=1` (on `review.php` only) or performs read-only `GET` fetches of discovered `&page=0..N` links via `DOMParser`, deduplicates questions by slot/ID, captures currently visible pages when sequential navigation locks other pages on `attempt.php`, and renders a minimal 1-click floating pill (`📥 Send to LectureScribe`) when `showFloatingBadge` is enabled.
3. **`extension/background/background.js`**:
   - Persists per-tab detected quizzes and videos in `chrome.storage.session` (with `chrome.storage.local` fallback for Firefox 109–114) and stores the synced Bearer token exclusively in `chrome.storage.local`.
   - Counts both `review` and `in_progress` quiz detections toward the extension action badge.
   - Enforces `isLocalhostUrl(apiUrl)` (`new URL(url).hostname` in `{"localhost", "127.0.0.1"}`) before sending quiz imports, applies an `AbortController` 15s request timeout, clears stale tokens on `401`, and returns structured `{ success, errorCode, error }` responses.
   - Routes `SYNC_AUTH_TOKEN`, `GET_AUTH_STATUS`, `QUIZ_DETECTED`, `GET_DETECTED_QUIZZES`, and `IMPORT_LMS_QUIZ` (`Authorization: Bearer <token>`).
4. **`extension/popup/popup.html`, `popup.js`, `popup.css`**:
   - Shows a single **Detected LMS Quiz** card for both `review` and `in_progress` modes (quiz title, question count, `"In Progress · No answer key yet"` badge when `pageMode === "in_progress"`, detected course, and one **`📥 Send to LectureScribe`** button with inline success/error status), a non-localhost warning when `apiUrl` is not `localhost`/`127.0.0.1`, and a 1-click **"Connect LectureScribe Account"** banner when no session token is synced yet.
5. **`backend/lms_quiz_service.py` *(thin service layer)***:
   - Validates and normalizes the structured JSON payload (`correct_index: int | None`, `attempt_mode: "review" | "in_progress"`), computes `has_answer_key`, `score` (counting only questions with non-null `correct_index`), `completed` (`false` when `attempt_mode == "in_progress"` or `!has_answer_key`), and 1-based `imported_answers`, resolves canonical course name & deterministic `quiz_id`, persists via `save_course_quiz_history(..., overwrite_quiz_json=True)`, and emits `[ExtQuizImport]` logs.
6. **`backend/database.py` & `backend/main.py`**:
   - Project `has_answer_key` (default `true`) and `attempt_mode` (default `""`) from `quiz_json` in `get_course_quiz_history(...)` (zero DDL/migration required).
   - Keep `overwrite_quiz_json=True` on `save_course_quiz_history(...)` so re-sending from `review.php` upgrades an earlier `attempt.php` import in place without changing replay/answer-save flows.
   - Expose `POST /api/extension/import-quiz` in `backend/main.py`.
7. **`frontend/src/components/course/CourseQuiz.jsx`, `QuizQuestionPalette.jsx`, `PastQuizzesAccordion.jsx`, `frontend/src/hooks/useCourseQuiz.js`**:
   - Handle `correct_index == null` (`has_answer_key === false`) neutrally: avoid marking options red/incorrect, avoid counting unkeyed questions as wrong (`0%` failed) in score summaries or past-quiz chips (display `"In Progress"` / `"Awaiting Key"`), and guard `selectAnswer`/`finishQuiz` scoring against null `correct_index`.

---

## 3. End-to-End Flow

```mermaid
flowchart LR
    LMS["Moodle Quiz (mod/quiz/review.php or mod/quiz/attempt.php)"] --> QS["extension/content/quizScanner.js\n(detect + read-only GET page stitch + DOM -> JSON)"]
    QS -->|"chrome.runtime.sendMessage"| BG["extension/background/background.js\n(localhost guard + Bearer token)"]
    POP["extension/popup/popup.js\n(Single 'Send to LectureScribe' action)"] <--> BG
    BG -->|"POST /api/extension/import-quiz (JSON)\nAuthorization: Bearer"| API["backend/main.py (thin route)"]
    API --> SVC["backend/lms_quiz_service.py\n(normalize + nullable key + scoring)"]
    SVC --> DB["Postgres: lecturescribe_course_quiz_history"]
    DB --> UI["frontend CourseQuiz\n(Graded review or neutral In-Progress view)"]
```

---

## 4. API, DB & Extension Contracts

### 4.1 Backend HTTP Endpoint (`POST /api/extension/import-quiz`)
- **Auth**: `Depends(get_current_user)` (derives verified `email` from `Authorization: Bearer <session_token>`; never accepts client-supplied email/role).
- **Request Models** (`ConfigDict(extra="forbid")`):
  ```python
  class ExtensionQuizQuestionInput(BaseModel):
      model_config = ConfigDict(extra="forbid")
      id: int = Field(..., ge=1, le=1000)
      question: str = Field(..., min_length=1, max_length=10000)
      options: list[str] = Field(..., min_length=2, max_length=12)
      correct_index: int | None = Field(default=None, ge=0, le=11)
      selected_index: int | None = Field(default=None, ge=0, le=11)
      lms_state: str = Field(default="", max_length=120)
      lms_grade: str = Field(default="", max_length=120)

  class ExtensionImportQuizRequest(BaseModel):
      model_config = ConfigDict(extra="forbid")
      lms_platform: Literal["moodle"] = "moodle"
      attempt_mode: Literal["review", "in_progress"] = "review"
      quiz_title: str | None = Field(default=None, max_length=255)
      course_name: str | None = Field(default=None, max_length=255)
      page_url: str | None = Field(default=None, max_length=2048)
      attempt_id: str | None = Field(default=None, max_length=64)
      cmid: str | None = Field(default=None, max_length=64)
      summary_info: dict[str, str] = Field(default_factory=dict)
      questions: list[ExtensionQuizQuestionInput] = Field(..., min_length=1, max_length=200)
      import_answers: bool = True
      save: bool = True
  ```
  - **Validators**:
    - Every option in `options` must be non-empty after `.strip()`.
    - If `correct_index is not None`, `0 <= correct_index < len(options)`.
    - If `selected_index is not None`, `0 <= selected_index < len(options)`.
    - `summary_info` bounded to ≤ 20 keys (`len(key) <= 64`, `len(val) <= 256`).
    - All validation violations return HTTP `422`.
- **Response (`200 OK`)**:
  ```json
  {
    "status": "success",
    "saved": true,
    "already_existed": false,
    "quiz_id": "lms_attempt_12025_cmid_3296",
    "quiz_title": "Quiz 1",
    "course_name": "1.7 Introduction to AI in Healthcare",
    "course_slug": "1-7-introduction-to-ai-in-healthcare",
    "source": "original_lms",
    "is_original_lms": true,
    "source_label": "Original LMS",
    "attempt_mode": "review",
    "has_answer_key": true,
    "question_count": 25,
    "score": 24,
    "completed": true,
    "deep_link_path": "/course/1-7-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_12025_cmid_3296",
    "lms_meta": {
      "attempt_id": "12025",
      "cmid": "3296",
      "attempt_mode": "review",
      "has_answer_key": true,
      "url": "https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296",
      "status": "Finished",
      "duration": "10 mins 42 secs",
      "grade": "24.00 out of 25.00 (96%)"
    }
  }
  ```
- **Error Codes**: `401` (missing/invalid/expired Bearer token), `422` (extra forbidden fields, out-of-range option indices, empty options/questions, blank question text).

### 4.2 Deterministic `quiz_id` & DB Persistence
- **Deterministic `quiz_id` resolution** (matches [`backend/lms_quiz_parser.py`](file:///home/dipes/projects/lecturescribe/backend/lms_quiz_parser.py)):
  1. Extract `attempt_id` and `cmid` from payload fields or `page_url` query params.
  2. If both `attempt_id` & `cmid`: `lms_attempt_{attempt_id}_cmid_{cmid}`; else if `attempt_id`: `lms_attempt_{attempt_id}`; else `lms_import_{sha256(quiz_title + first 3 stems)[:12]}`.
- **DB persistence (`backend/database.py`)**:
  - `save_course_quiz_history(..., overwrite_quiz_json: bool = False)`: No DDL/migration required. When `overwrite_quiz_json=True`, both in-memory and PostgreSQL `ON CONFLICT (quiz_id) DO UPDATE` update `quiz_json`, `course_slug`, `course_name`, `answers`, `score`, `total_questions`, `completed`, and `updated_at`.
  - Server computes `imported_answers` keyed by 1-based `str(question["id"])`, `score`, and `completed` (never trusts client-computed scores).

### 4.3 Extension Runtime Message Contracts
| Message Type | Direction | Purpose |
| :--- | :--- | :--- |
| `SYNC_AUTH_TOKEN` | `lmsContext.js` -> `background.js` | Save `lecturescribe_session_token` from `webAppUrl` into `chrome.storage.local` |
| `GET_AUTH_STATUS` | `popup.js` -> `background.js` | Check whether a non-empty Bearer token is stored |
| `QUIZ_DETECTED` | `quizScanner.js` -> `background.js` | Store detected quiz metadata per `tabId` in `storage.session` & refresh badge |
| `GET_DETECTED_QUIZZES` | `popup.js` -> `background.js` | Read stored quiz for tab (with live content-script ping fallback if SW restarted) |
| `EXTRACT_LMS_QUIZ_JSON` | `popup.js` / `background.js` -> `quizScanner.js` | Detect pagination, fetch `showall=1` or `&page=0..N` via `DOMParser`, merge & return structured quiz JSON |
| `QUIZ_IMPORT_PROGRESS` | `quizScanner.js` -> `popup.js` / `background.js` | Stream `"Fetching page X of Y..."` progress updates during multi-page extraction |
| `IMPORT_LMS_QUIZ` | `quizScanner.js` / `popup.js` -> `background.js` | Validate localhost `apiUrl`, POST structured JSON to `/api/extension/import-quiz` with Bearer token |

### 4.4 Pagination Discovery, Unpagination & Merging (`quizScanner.js`)
Moodle `mod/quiz/review.php` and `mod/quiz/attempt.php` pages commonly display only a subset of questions per page (e.g., 5 of 25). `quizScanner.js` handles multi-page quizzes automatically:

1. **Pagination Discovery**:
   - Count visible `.que` containers in the active `document` (`visibleCount`).
   - Count total quiz questions from Moodle's quiz navigation block (`.qn_buttons a.qnbutton`, `a[id^="quiznavbutton"]`) (`totalCount = max(visibleCount, navButtons.length)`).
   - Inspect pagination `<a>` links (`a[href*="showall=1"]`, `a[href*="page="]`) using `URLSearchParams` (`page` is 0-based) while ignoring `summary.php` / submit links to build `{ visibleCount, totalCount, isPaginated, showAllUrl, pageIndices }`.
   - On `mod/quiz/attempt.php`, also check whether Moodle navigation buttons lack navigable links (sequential navigation mode where Moodle locks unvisited/previous pages) so only accessible pages are fetched without failing.
   - When `isPaginated` is true, the popup card displays `"<total> Qs (<visible> on this page · fetches all pages)"` (or notes visible-page capture when sequential navigation restricts access).
2. **3-Step Fetch Strategy** (strictly read-only `GET`, same-origin `credentials: "include"`, 10s per-request `AbortController` timeout):
   - **Step 1 — Already complete**: If `!isPaginated`, extract directly from `document` with 0 extra network requests.
   - **Step 2 — Fast path (`showall=1`, `review.php` only)**: Fetch `showAllUrl` (or current URL with `page` removed and `showall=1` set), parse via `DOMParser`, and accept if extracted questions meet `totalCount` (or no remaining page links exist). Skipped for `attempt_mode === "in_progress"` since Moodle does not support `showall=1` on active attempts.
   - **Step 3 — Sequential `&page=0..maxPage` `GET` fallback**: Build the sorted unique list of accessible page indices (capped at `MAX_QUIZ_PAGES = 25`), **reuse the already-loaded `document`** for the current page index, and fetch remaining pages sequentially with `PAGE_FETCH_DELAY_MS = 150` while emitting `QUIZ_IMPORT_PROGRESS` (`"Fetching page X of Y..."`). On `attempt.php` with sequential navigation lock (only current page navigable in DOM), extract visible questions from `document` cleanly without erroring.
3. **Merging, Deduplication & Summary Metadata**:
   - Key each extracted question by Moodle slot ID (parsed from `#question-<usage>-<slot>` or `.rui-qno`/`.qno`, falling back to normalized stem), deduplicate across pages, and sort ascending by 1-based `id`.
   - Extract `summary_info`, `quiz_title`, and `course_name` from `showall=1` or page `0` (where Moodle renders `.rui-quizreviewsummary` / `table.quizreviewsummary`).
4. **Strict Failure & Session-Redirect Guard**:
   - If any fetched response redirects to `/login/` or yields 0 `.que` containers, abort immediately with `MOODLE_SESSION_EXPIRED`.
   - If any page fails mid-pagination, abort and return `MOODLE_PAGINATION_FAILED` (with fetched vs. expected counts) — **never silently save an incomplete quiz** when paginated links were expected to succeed.

---

## 5. Edge Cases, Error Handling, Security & Observability

| Risk / Edge Case | Mitigation |
| :--- | :--- |
| **Paginated Moodle quiz review** | Attempt same-origin `fetch(reviewUrl + "&showall=1", { credentials: "include" })` first; if still paginated, fetch `&page=0..N` sequentially (capped at 20 pages, 150 ms polite delay), parse each via `DOMParser`, and deduplicate questions by slot/ID. |
| **In-progress live attempt (`mod/quiz/attempt.php`)** | Read-only `GET` extraction only (never submits forms or touches `summary.php`); sets `attempt_mode: "in_progress"` and `correct_index: null` when no answer key exists; uses the same `lms_attempt_{attempt_id}_cmid_{cmid}` `quiz_id` so re-importing from `review.php` later upgrades the record in place with official answers & score. |
| **Sequential-locked `attempt.php` pages** | If Moodle disables navigation links to other pages, capture the currently visible page(s) cleanly and surface a partial-page notice instead of failing. |
| **Neutral unkeyed UI (`correct_index === null`)** | Frontend `CourseQuiz`, `QuizQuestionPalette`, `PastQuizzesAccordion`, and `useCourseQuiz` render selected options neutrally without red/incorrect badges or `0%` scores when `has_answer_key === false`. |
| **MV3 Service Worker 30s suspension** | Persist tab quiz/video state in `chrome.storage.session` (with `chrome.storage.local` fallback for Firefox < 115); if empty on popup open, ping `quizScanner.js` directly via `tabs.sendMessage`. |
| **Auth token exposure & RBAC** | Store `lecturescribe_session_token` strictly in `chrome.storage.local` (never `storage.sync`); backend derives `user_email` exclusively from `Depends(get_current_user)` and rejects `401` on invalid/missing/expired tokens. |
| **Zero raw HTML / `sesskey` leakage** | Extension extracts only question text, option text, selected/correct indices, and quiz metadata into JSON; Moodle sidebars, scripts, and hidden `sesskey` inputs never leave the browser. |
| **Partial-to-full re-import** | Set `overwrite_quiz_json=True` only in `lms_quiz_service.import_extension_lms_quiz(...)`; existing answer-save / replay flows leave default `False`. |
| **XSS / MV3 CSP violations** | Render all extracted titles/course names via `textContent` or `escapeHtml`; zero inline `<script>` or `on*` attributes; all `chrome.*` calls use `async/await`. |

### Error Handling Matrix
| Failure Case | `errorCode` | Handling & User-Facing Message |
| :--- | :--- | :--- |
| Non-localhost `apiUrl` configured | `NON_LOCALHOST_BLOCKED` | Blocked pre-flight in `background.js` via `isLocalhostUrl(apiUrl)`: `"Quiz import only sends to localhost. Set API URL to http://localhost:8000 in Extension Settings."` |
| Localhost API offline / network error / 15s timeout | `LOCALHOST_UNREACHABLE` | Caught via `AbortController` (15s) or `fetch` rejection: `"Local LectureScribe backend is not reachable at <apiUrl>. Start the local server and retry."` |
| Missing token or HTTP `401` | `AUTH_REQUIRED` | Clears stale token in `chrome.storage.local` on `401`: `"Sign in on local LectureScribe (<webAppUrl>) first, then retry."` |
| No MCQ/TF questions found in DOM | `NO_QUESTIONS_FOUND` | Returned cleanly before network call: `"No multiple-choice questions found on this Moodle review page."` |
| HTTP `422` Validation error | `VALIDATION_ERROR` | Surfaces backend `detail` cleanly. |
| HTTP `5xx` Backend error | `SERVER_ERROR` | `"LectureScribe backend error (HTTP <status>). Check local backend logs and retry."` |
| Moodle session expired / login redirect | `MOODLE_SESSION_EXPIRED` | Detected via `/login/` redirect or 0 `.que` nodes on fetched page: `"Moodle session expired while fetching quiz pages. Refresh Moodle, sign in again, and retry."` |
| Moodle mid-pagination failure | `MOODLE_PAGINATION_FAILED` | Aborts without partial save: `"Fetched <fetched> of <expected> questions (page <p> failed: <reason>). Retry to import the complete quiz."` |

- **UI recovery guarantee**: Both the popup and floating pill always re-enable the **Send to LectureScribe** button inside `finally` and render errors inline or via an error toast (never left stuck in a loading state).

### Observability (`[ExtQuizImport]`)
- `logger.info("[ExtQuizImport] [user=%s] [course=%s] Imported quiz_id=%s questions=%d score=%d/%d overwrite=%s", ...)`
- `logger.warning("[ExtQuizImport] [user=%s] Validation rejected (422): %s", ...)`

---

## 6. Verification & Test Matrix

| Check | Command / Scope | Expected Outcome |
| :--- | :--- | :--- |
| Syntax check | `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile backend/lms_quiz_service.py backend/database.py backend/main.py` | Exit `0` |
| Backend unit & security tests | `/home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/test_extension_quiz_import.py backend/tests/test_lms_quiz_parser.py -q` | All pass: JSON import (both `review` and `in_progress`), nullable `correct_index: null` handling (`has_answer_key=false`, `completed=false`), `attempt.php` -> `review.php` in-place upgrade via `overwrite_quiz_json=True`, negative `401` & `422` (`extra="forbid"`, out-of-range indices, empty options/questions) |
| Extension packaging | `/home/dipes/projects/lecturescribe/.venv/bin/python scripts/package_extension.py` | Generates valid Chrome (`service_worker`) and Firefox (`background.scripts`) MV3 archives in `extension/dist/` |
| Localhost & error recovery checks | Extension popup + `background.js` checks against localhost & mocked errors | Refuses non-localhost `apiUrl` (`NON_LOCALHOST_BLOCKED`), handles offline/15s timeout (`LOCALHOST_UNREACHABLE`), clears token on `401`, surfaces `422`/`500`/`NO_QUESTIONS_FOUND` cleanly, and always re-enables the Send button |
| Pagination & merging checks | Unit tests (`vitest`) + manual multi-page Moodle `review.php` & `attempt.php` | Covers `review.php` (`showall=1` + `&page=0..N`), `attempt.php` (skips `showall=1`, read-only `&page=0..N` `GET`, `correct_index: null`, sequential-lock visible-page capture), login-redirect (`MOODLE_SESSION_EXPIRED`), and mid-page failure (`MOODLE_PAGINATION_FAILED`) |
| Frontend unkeyed quiz UI checks | `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run src/components/course/__tests__/CourseQuiz.test.jsx` | Verifies `correct_index: null` (`has_answer_key: false`) renders selected answers neutrally (no red/incorrect state or `0%` badge) and shows `"In Progress"` / `"Awaiting Key"` in past quizzes |
| Manual E2E checklist | Moodle `attempt.php` (in-progress) followed by `review.php` (submitted) | In-progress import saves neutrally under `lms_attempt_<id>_cmid_<cmid>`; re-sending from `review.php` upgrades the same quiz with official answers & score |
