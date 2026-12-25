# Course Summary Pipeline Hardening — Design Document

> **Feature Slug:** `course-summary-hardening`  
> **Status:** Proposed (awaiting plan approval)  
> **Reference Audit:** [`docs/course-summary-fixes.md`](course-summary-fixes.md)

---

## 1. Goals & Non-Goals

### Goals (P0–P3 Targeted Hardening)
1. **P0 — Immediate Reliability & Contract Fixes:**
   - Normalize `thematic_modules[].core_themes` / `core_theories` across backend parser, UI rendering, and Markdown export, backed by a non-mocked contract test.
   - Fix course-rename Redis invalidation (`ls:course_summary:{slug}`) and eliminate dual-slug Postgres/Redis writes by canonicalizing to one `canonical_slug`.
   - Gate `useCourseSummary` auto-fetch on the Summary tab (`enabled: courseViewTab === 'summary'`) so selecting a course never triggers background LLM generation.
2. **P1 — Security, Concurrency & LLM Routing:**
   - Enforce server-derived Bearer authentication on `regenerate=true` (`CourseSummaryRequest` with `ConfigDict(extra="forbid")`), and stop passing client `user_email` into global catalog `get_course_details()` so private `lecturescribe_user_library` videos cannot leak into global `ls:course_summary:{slug}` / `lecturescribe_course_summaries`.
   - Add a Redis single-flight lock (`SET ls:course_summary:lock:{slug} <token> NX EX 120`) around `_execute_course_summary_pipeline` to prevent cache-miss stampedes.
   - Route `generate_course_summary` through `llm_router.invoke_chat(task_type=TaskType.COMPREHENSIVE_SUMMARY, ...)`, remove duplicated formula keys from the prompt, raise the output token budget (`max_tokens=8192` on Gemini, `4096` cap respected on Groq), and gate caching on structural completeness (not just non-empty `executive_summary`).
3. **P2 — Coverage & Freshness (Targeted, Telemetry-First):**
   - Replace `cues[:25]` fallback with evenly sampled substantive transcript windows (start / middle / end) when a lecture lacks a saved summary.
   - Compute and store a deterministic `source_fingerprint` (SHA-256 of sorted catalog `lecture_ids` + summary `updated_at` timestamps) in `summary_json` and return `is_stale: bool` so the UI can show a non-blocking staleness banner.
   - Preserve `lecture_summaries[].topics`, `synopsis`, and `key_points` compatibility for `database.py` (`find_course_summary_lecture_entry`, `extract_lecture_topics`) and `main.py:3423-3445`.
4. **P3 — UX Polish:**
   - Persist `checkedItems` checklist progress per `courseSlug` in `localStorage`.
   - Remove the dead `null`-`video_id` timestamp click handler in `CourseSummary.jsx` Executive Overview.

### Non-Goals
- **No big-bang two-stage map-reduce rewrite yet:** Per the reconciled engineering rule, ship P0–P3 targeted fixes + structured telemetry (lecture coverage ratio, JSON retry rate, cache-miss latency) first; only introduce map-reduce if live telemetry shows single-shot synthesis failing on large courses.
- **No Neon DDL schema changes required:** `source_fingerprint` lives inside the existing `lecturescribe_course_summaries.summary_json` `JSONB` column (100% backward compatible).
- **No changes to `backend/assignment_studio_service.py`** (confirmed not coupled to `lecturescribe_course_summaries`).

---

## 2. Layer Boundaries & Existing Primitives Reused

| Layer | File | Reused Primitives / Responsibilities |
| :--- | :--- | :--- |
| **Auth / RBAC** | `backend/auth_dependencies.py` | Reuse `get_optional_current_user` (and `get_current_user` / `require_teacher_user`) — zero new token logic. |
| **API Routes** | `backend/main.py` | Thin HTTP/SSE adapters (`get_or_generate_course_summary`, `stream_course_summary`), Pydantic v2 `CourseSummaryRequest` with `ConfigDict(extra="forbid")`. |
| **Cache & Locking** | `backend/redis_service.py` | Extend `RedisCacheService` with `delete_course_summary(slug)` and single-flight lock helpers (`acquire_course_summary_lock` / `release_course_summary_lock`). |
| **LLM Synthesis** | `backend/rag_engine.py`, `backend/llm_router.py` | Replace raw `requests.post` loops with `llm_router.invoke_chat(task_type=TaskType.COMPREHENSIVE_SUMMARY, ...)`, `safe_json_loads_with_latex`, and `repair_latex_in_structure`. |
| **Persistence** | `backend/database.py` | Reuse `db_manager.get_saved_course_summary`, `save_course_summary`, `get_course_details(clean_course, user_email=None)` (catalog-only), `find_course_summary_lecture_entry`, `extract_lecture_topics`. |
| **Frontend Auth & Hook** | `frontend/src/utils/authHeaders.js`, `frontend/src/hooks/useCourseSummary.js` | Reuse `getAuthHeaders` on summary requests; add `{ enabled = true }` option to `useCourseSummary`. |
| **Frontend UI** | `frontend/src/components/views/HomeView.jsx`, `frontend/src/components/course/CourseSummary.jsx` | Pass `{ enabled: courseViewTab === 'summary' }`; normalize `core_themes \|\| core_theories`; persist checklist in `localStorage`; render optional stale banner. |

---

## 3. Target Pipeline Flow

```mermaid
flowchart TD
    UI["HomeView (tab === summary)"] -->|"useCourseSummary(course, { enabled })"| Hook["useCourseSummary + getAuthHeaders()"]
    Hook -->|"GET / POST /api/course/{slug}/summary/stream"| Route["FastAPI SSE Route (get_optional_current_user)"]
    Route -->|"regenerate=true & no auth"| Err401["401 Unauthorized"]
    Route --> Canon["Resolve canonical_slug"]
    Canon -->|"!regenerate"| Redis["Redis GET ls:course_summary:{canonical_slug}"]
    Redis -->|Hit| FP["Compare source_fingerprint -> attach is_stale"] --> Return["Return JSON + SSE Trace"]
    Redis -->|Miss| PG["Postgres lecturescribe_course_summaries"]
    PG -->|Hit| Warm["Warm Redis (24h)"] --> FP
    PG -->|Miss / regenerate| Lock["Redis SET ls:course_summary:lock:{canonical_slug} NX EX 120"]
    Lock -->|Contended| Wait["Poll Redis briefly for winner's result"] --> Return
    Lock -->|Acquired| Catalog["Load catalog-only lectures (user_email=None) + evenly sampled cue fallback"]
    Catalog --> Router["llm_router.invoke_chat (COMPREHENSIVE_SUMMARY, clean schema)"]
    Router --> Validate["Structural validation: executive_summary + modules + coverage ratio"]
    Validate -->|Valid| Persist["Save canonical_slug to Postgres + Redis (24h) + release lock"] --> Return
    Validate -->|Invalid| Fail["Log [CourseSummary] warn/error, release lock, do NOT cache"]
```

---

## 4. Contracts

### 4.1 Request / Response Contract
- **`CourseSummaryRequest` (`backend/main.py`):**
  ```python
  class CourseSummaryRequest(BaseModel):
      model_config = ConfigDict(extra="forbid")
      regenerate: bool = False
  ```
  *(Removes untrusted client `user_email` from request body; identity comes strictly from Bearer token via `get_optional_current_user`.)*
- **AuthZ Rules:**
  - `GET /api/course/{course_name}/summary` and `/summary/stream` with `regenerate=false`: allowed for signed-in users (and read-only catalog access if session optional).
  - `regenerate=true` (query or body): requires verified Bearer session (`401` if unauthenticated). *(Open option in Plan: restrict further to `require_teacher_user` -> `403` for students if desired.)*
- **Response Additions (backward compatible):**
  - `thematic_modules[].core_themes`: always populated (normalized from `core_theories` if present in legacy rows or model output).
  - `source_fingerprint: str` (16-char SHA-256 prefix stored in `summary_json`).
  - `is_stale: bool` (computed on read when live catalog fingerprint differs from `summary_json.source_fingerprint`).
  - `lecture_summaries[].topics`, `synopsis`, `key_points`: preserved verbatim for `database.py` and `main.py` topic-tag callers.

### 4.2 Redis Keys
- Summary cache: `ls:course_summary:{canonical_slug}` (TTL `86400s`)
- Single-flight lock: `ls:course_summary:lock:{canonical_slug}` (TTL `120s`, random UUID token, Lua/compare-and-delete release)
- Course rename invalidation (`backend/main.py`): calls `redis_cache.delete_course_summary(s)` -> deletes `ls:course_summary:{s}`.

### 4.3 Structural Completeness Gate (`_clean_and_parse_course_summary_json`)
Reject (return `None` so `llm_router` tries next candidate and partial outputs are never cached) when:
- `executive_summary` is empty, OR
- `thematic_modules` is empty (or all modules lack `module_title` / `core_themes`), OR
- `num_lectures > 0` and `len(lecture_summaries) < max(1, int(num_lectures * 0.6))` (minimum 60% lecture coverage).

---

## 5. Observability & `[CourseSummary]` Logging
- Use `logger = logging.getLogger("lecturescribe.course_summary")` with `%s` formatting (no f-strings, no `print`).
- Log on every state transition and boundary:
  - `[CourseSummary] state=cache_hit tier=%s slug=%s is_stale=%s`
  - `[CourseSummary] state=lock_acquired slug=%s` / `state=lock_contended slug=%s`
  - `[CourseSummary] state=synthesizing slug=%s lectures=%s est_tokens=%s`
  - `[CourseSummary] state=validation_failed slug=%s reason=%s returned_lectures=%s expected_lectures=%s`
  - `[CourseSummary] state=completed slug=%s model=%s duration_ms=%s coverage_ratio=%.2f`
  - `logger.exception(...)` on all unexpected error paths.

---

## 6. Security & Regression Test Matrix

| Area | Test Case | Expected Result |
| :--- | :--- | :--- |
| **Contract (P0)** | Payload with `thematic_modules[].core_theories` (from backend prompt) -> parser -> `CourseSummary.jsx` & Markdown copy | Module synthesis text renders and copies cleanly |
| **Cache Key (P0)** | `rename_course` invalidation calls `delete_course_summary` | Deletes `ls:course_summary:{old_slug}` and `ls:course_summary:{new_slug}` |
| **Single Slug (P0)** | Generate under alias slug -> `canonical_slug` | Single DB write & single Redis write under `canonical_slug` |
| **Lazy Fetch (P0)** | `useCourseSummary('Linear Algebra', { enabled: false })` | Zero `fetch` calls until `enabled` flips to `true` |
| **Auth / Validation (P1)** | `POST /summary` with `regenerate=true` and no Bearer token | `401 Unauthorized` |
| **Mass Assignment (P1)** | `POST /summary` with `{ "regenerate": true, "user_email": "victim@x.com" }` | `422 Unprocessable Entity` (`extra="forbid"`) |
| **Tenant Isolation (P1)** | Pipeline calls `get_course_details(clean_course, user_email=None)` | Private `lecturescribe_user_library` rows never enter global cache |
| **Stampede (P1)** | Two concurrent cache-miss calls for same `canonical_slug` | `generate_course_summary` invoked once; both callers succeed |
| **Validation Gate (P1)** | LLM returns JSON with empty `thematic_modules` or 1/10 lectures | Parser returns `None`; nothing persisted to Postgres/Redis |
| **LLM Router (P1)** | `generate_course_summary` invokes `llm_router.invoke_chat` | No direct `requests.post` calls |
| **Sampling & Freshness (P2)** | Unsummarized lecture with 200 cues; added lecture changes fingerprint | Sampled across start/middle/end; `is_stale=True` on read |
| **Downstream Compat (P2)** | `find_course_summary_lecture_entry` + `extract_lecture_topics` | Topic tags still extracted from `lecture_summaries[].topics` |
| **Checklist & Timestamps (P3)** | Toggle checklist item + remount `CourseSummary`; overview has no `null` `video_id` click handler | Checked state restored from `localStorage`; no dead click handler |

---

## 7. Verification Commands
- **Backend compile & tests:**
  - `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile backend/main.py backend/rag_engine.py backend/redis_service.py`
  - `/home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/test_course_summary_hardening.py -q`
- **Frontend tests:**
  - `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run src/hooks/__tests__/useCourseSummary.test.js src/components/course/__tests__/CourseSummary.test.jsx src/components/views/__tests__/HomeView.test.jsx`
