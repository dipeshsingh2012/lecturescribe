# Course Summary Pipeline — Reconciled Fix Plan

> **Status:** Audit-verified specification (no code changes applied yet)  
> **Scope:** `backend/main.py`, `backend/rag_engine.py`, `backend/database.py`, `backend/redis_service.py`, `frontend/src/hooks/useCourseSummary.js`, `frontend/src/components/views/HomeView.jsx`, `frontend/src/components/course/CourseSummary.jsx`

---

## Verified Scope & Refuted Claims (Excluded)

The following items from an earlier draft review were **refuted** against the codebase and are intentionally excluded from this fix plan:
- **`backend/assignment_studio_service.py` coupling:** Despite comments mentioning "Course Summary", the SQL query (`backend/assignment_studio_service.py:265-274`) only reads `lecturescribe_lecture_summaries`, not `lecturescribe_course_summaries`.
- **"Unverified" model IDs in `backend/rag_engine.py`:** All 7 models in `DEFAULT_GROQ_MODELS` and `DEFAULT_GEMINI_MODELS` (`rag_engine.py:77-83`) are registered in `backend/llm_router.py:127-286` and covered by backend unit tests (live upstream availability should still be checked via runtime telemetry).
- **Caching raw truncated JSON on `max_tokens: 4096`:** Mid-JSON truncation fails `safe_json_loads_with_latex()` (`rag_engine.py:3897`) and triggers model fallback rather than caching broken JSON. The actual caching risk is valid-but-incomplete JSON passing the weak `if not exec_sum` gate (`rag_engine.py:3903-3905`).

---

## P0 — Immediate Zero-Risk Fixes

### 1. Fix `core_theories` vs `core_themes` Schema Mismatch
- **Files & Symbols:**
  - `backend/rag_engine.py` — `PineconeRAGEngine.generate_course_summary` (`system_prompt` at line 3862; `_clean_and_parse_course_summary_json` at line 3980)
  - `frontend/src/components/course/CourseSummary.jsx` — `handleCopyMarkdown` (line 138) and Thematic Modules renderer (line 718)
  - `frontend/src/components/course/__tests__/CourseSummary.test.jsx`
- **Problem:** The backend prompt asks the LLM for `thematic_modules[].core_theories` and passes it through unnormalized, while `CourseSummary.jsx` renders and exports `mod.core_themes`, leaving every module description blank.
- **Required Fix:**
  - Normalize `mod.core_themes || mod.core_theories` in both `CourseSummary.jsx` (rendering + Markdown export) and `_clean_and_parse_course_summary_json()` in `backend/rag_engine.py` (emitting one canonical key while tolerating legacy cached rows).
  - Add a non-mocked contract test asserting that a payload matching the backend prompt/parser schema (`core_theories`) renders non-empty module synthesis text in `CourseSummary.jsx` and appears in copied Markdown.
- **Acceptance Criteria:**
  - Existing cached summaries containing `core_theories` render module descriptions immediately without regeneration.
  - Newly generated summaries emit a single canonical field matching the UI and pass backend + frontend contract tests.

### 2. Fix Course-Rename Redis Invalidation & Eliminate Dual-Slug Writes
- **Files & Symbols:**
  - `backend/main.py` — `rename_course_endpoint` (line 3880) and `_execute_course_summary_pipeline` (lines 4533–4541)
  - `backend/redis_service.py` — `RedisCacheService.get_course_summary` (line 334), `set_course_summary` (line 357), and add `delete_course_summary(course_slug)`
- **Problem:** `rename_course` deletes `course_summary:{s}`, which is a silent no-op because `redis_service.py` stores keys under `ls:course_summary:{clean_slug}`. Meanwhile, `_execute_course_summary_pipeline` writes to both `canonical_slug` and `course_slug` when they differ, causing divergent Postgres rows and Redis keys.
- **Required Fix:**
  - Add a dedicated `redis_cache.delete_course_summary(slug)` helper using `ls:course_summary:{clean_slug}` and call it on course rename/delete.
  - Resolve `canonical_slug` before cache lookup and write to a single canonical slug in both PostgreSQL (`lecturescribe_course_summaries`) and Redis.
- **Acceptance Criteria:**
  - Renaming a course deletes `ls:course_summary:{old_slug}` and `ls:course_summary:{new_slug}` in Redis (verified by unit test).
  - Generating a course summary under an alias slug produces exactly one DB row and one Redis key under `canonical_slug`.

### 3. Stop Eager Background Generation on Course Selection
- **Files & Symbols:**
  - `frontend/src/hooks/useCourseSummary.js` — `useCourseSummary` `useEffect` (lines 131–144)
  - `frontend/src/components/views/HomeView.jsx` — `useCourseSummary(...)` call (lines 192–194) and secondary `useEffect` (lines 220–239)
- **Problem:** `HomeView.jsx` mounts `useCourseSummary` unconditionally on all tabs, and `useCourseSummary.js` fires `GET /api/course/{courseSlug}/summary/stream` on every `courseSlug` change—triggering full LLM synthesis on cache miss even when the user never opens the Summary tab.
- **Required Fix:**
  - Gate auto-fetch on `courseViewTab === 'summary'` (or add a cache-hit-only lookup mode such as `cache_only=true` that never invokes the LLM unless the user is on the Summary tab).
  - Remove the duplicate fetch trigger between `useCourseSummary.js` and `HomeView.jsx`.
- **Acceptance Criteria:**
  - Selecting a course while on the Lectures/Quiz/Assignments tab triggers zero LLM generation calls.
  - Opening the Course Summary tab loads cached summaries immediately or initiates generation once.

---

## P1 — Security, Concurrency & LLM Routing

### 4. Enforce Auth/RBAC & Prevent Cross-User Tenant Leakage
- **Files & Symbols:**
  - `backend/main.py` — `get_or_generate_course_summary` (lines 4569–4584), `stream_course_summary` (lines 4587–4646), `CourseSummaryRequest` (line 705)
  - `backend/database.py` — `get_course_details` (lines 5566–5640), `lecturescribe_course_summaries` (`UNIQUE (course_slug)` at lines 722–730)
  - `backend/redis_service.py` — `ls:course_summary:{clean_slug}` (lines 334, 357)
- **Problem:** Course summary endpoints lack FastAPI auth/RBAC dependencies (allowing unauthenticated/unrestricted `regenerate=true` LLM spend). Additionally, `get_course_details(clean_course, user_email=user_email)` merges private `lecturescribe_user_library` rows into the lecture list, which can then be persisted into the global `UNIQUE (course_slug)` DB row and global `ls:course_summary:{clean_slug}` Redis key.
- **Required Fix:**
  - Add server-side FastAPI auth/RBAC dependencies on summary endpoints (enforce role/rate-limit policy for `regenerate=true`, and forbid untrusted client-supplied `user_email` overrides; add `ConfigDict(extra="forbid")` to `CourseSummaryRequest`).
  - Strictly separate catalog lectures from per-user `lecturescribe_user_library` overlays: global course summaries must synthesize **only** catalog-scoped lectures, or else partition DB/Redis keys by tenant/user scope.
- **Acceptance Criteria:**
  - Negative tests confirm unauthorized or disallowed `regenerate=true` requests return `401`/`403`.
  - A private video in User A's `lecturescribe_user_library` cannot appear in a global course summary served to User B.

### 5. Add Single-Flight Redis Lock to Prevent Generation Stampedes
- **Files & Symbols:**
  - `backend/main.py` — `_execute_course_summary_pipeline` (lines 4322–4566)
  - `backend/redis_service.py` — lock acquisition/release helper (`SET ls:course_summary:lock:{slug} <token> NX EX 120`)
- **Problem:** Concurrent cache-miss requests for the same course launch parallel LLM synthesis calls simultaneously.
- **Required Fix:**
  - Acquire a per-`canonical_slug` Redis `SET NX EX` lock (with safe token-checked release in `finally`) before running LLM synthesis.
  - Concurrent waiters should either poll/wait briefly for the cached result or return a clear in-progress SSE status instead of spawning duplicate LLM calls.
- **Acceptance Criteria:**
  - Two simultaneous cache-miss requests for the same course invoke `generate_course_summary` exactly once, and both clients receive the completed summary.

### 6. Route Through `llm_router.invoke_chat`, Clean Prompt & Tighten Validation
- **Files & Symbols:**
  - `backend/rag_engine.py` — `PineconeRAGEngine.generate_course_summary` (lines 3743–4137), `_clean_and_parse_course_summary_json` (lines 3893–3985)
  - `backend/llm_router.py` — `LLMRouter.invoke_chat`, `TaskType`
- **Problem:** `generate_course_summary` bypasses `llm_router.py` via direct `requests.post` calls, caps output at `4,096` tokens while asking for 6 duplicated keys per formula (`term`/`name`, `formula_or_def`/`formula`, `significance`/`description`), and caches any response as long as `executive_summary` is non-empty.
- **Required Fix:**
  - Route generation through `llm_router.invoke_chat(...)` (benefiting from Redis cooldowns, token-fit selection, and unified observability).
  - Remove duplicated alias keys from the prompt schema (keep single canonical keys: `term`, `formula_or_def`, `significance`; keep alias normalization only in the read path for backward compatibility).
  - Increase the output token budget for course-level synthesis where supported by the selected model.
  - Gate Redis/PostgreSQL persistence on structural completeness (non-empty `executive_summary`, non-empty `thematic_modules` with non-empty descriptions, and minimum lecture coverage ratio relative to input lectures).
- **Acceptance Criteria:**
  - Zero direct `requests.post` calls remain in `generate_course_summary`.
  - Structurally incomplete JSON responses (e.g., empty `thematic_modules` or severely under-covered `lecture_summaries`) are rejected/retried and never persisted to PostgreSQL or Redis.
  - Structured logs record model, latency, input/output token estimates, lecture coverage ratio, and validation failures.

---

## P2 — Coverage & Freshness

### 7. Eliminate Hard Truncation, Replace `cues[:25]` Fallback & Add Source Fingerprinting
- **Files & Symbols:**
  - `backend/main.py` — `_execute_course_summary_pipeline` (lines 4455–4496)
  - `backend/rag_engine.py` — `PineconeRAGEngine.generate_course_summary` (lines 3816–3836)
  - `backend/database.py` — `find_course_summary_lecture_entry` (lines 88–127), `extract_lecture_topics` (lines 130–215), `save_course_summary` (lines 2748–2806)
- **Problem:**
  - `lsum[:2500]` and `[:24000]` silently drop lectures beyond ~9–10 in full-summary courses.
  - Lectures without saved summaries fall back to `cues[:25]` (only the first ~1–2 minutes of class).
  - Course slides/PDFs/resources are excluded.
  - No source fingerprint exists, so cached summaries go stale silently when new lectures or slides are added.
- **Required Fix:**
  - Replace `cues[:25]` with evenly sampled substantive transcript windows across the full lecture duration (beginning/middle/end) when a lecture summary is missing.
  - Compute and store a deterministic `source_fingerprint` (hash of sorted `lecture_ids`, lecture summary `updated_at` timestamps, and included slide/resource IDs) in `summary_json` so the UI can display a non-blocking staleness indicator ("Outdated — new materials added").
  - When telemetry confirms single-shot context/output limits are exceeded, introduce a two-stage digest (Stage 1: concise per-lecture + slide digest; Stage 2: course-wide synthesis) while **preserving** the `lecture_summaries[].topics`, `synopsis`, and `key_points` contract consumed by `database.py` (`find_course_summary_lecture_entry`, `extract_lecture_topics`) and `main.py` (lines 3423–3445).
- **Acceptance Criteria:**
  - A 15+ lecture course includes all lectures in synthesis without dropping later lectures.
  - Adding a new lecture or updating a lecture summary marks the existing course summary as stale via `source_fingerprint` mismatch.
  - Existing lecture-card topic tag extraction in `database.py` and `main.py` continues to pass all tests without regression.

---

## P3 — UX Polish

### 8. Persist Checklist State & Fix Overview Timestamp Handler
- **Files & Symbols:**
  - `frontend/src/components/course/CourseSummary.jsx` — `checkedItems` state (line 53), `MarkdownWithTimestamps` in Executive Overview (lines 668–669)
  - `frontend/src/components/views/HomeView.jsx` — `handleSelectLecture` callback (lines 1050–1057)
- **Problem:**
  - `checkedItems` is stored only in ephemeral `useState({})` and resets on reload or tab switch.
  - `CourseSummary.jsx` passes `null` as `video_id` to `handleSelectLecture(null, courseName, ts)`, which `HomeView.jsx` ignores via `if (vid)`, making overview timestamp clicks silent no-ops.
- **Required Fix:**
  - Persist checklist progress keyed by `courseSlug` (e.g., `localStorage` initially, or per-user DB state if cross-device sync is needed).
  - Either resolve a valid `lecture_id` for cross-lecture citations in `executive_summary` or remove the dead `null`-`video_id` timestamp click handler so users are not shown non-functional clickable links.
- **Acceptance Criteria:**
  - Checked exam items survive page reloads and tab switches.
  - No clickable timestamp in `CourseSummary` silently fails to navigate.

---

## Default Recommendation (General Engineering Rule)

**Start with targeted fixes and contract tests, not a big-bang rewrite.** Ship P0/P1 reliability, isolation, and validation fixes first, keep backward-compatible adapters for existing callers (especially `lecture_summaries[].topics` in `database.py` and `main.py`), and only introduce two-stage map-reduce synthesis once telemetry (lecture coverage ratio, JSON retry/truncation rates, and cache-miss latency) proves single-shot synthesis is failing on real courses.
