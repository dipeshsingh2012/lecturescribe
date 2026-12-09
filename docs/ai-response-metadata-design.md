# AI Response Metadata (Model, Timestamp, Time Taken) — Design Document

## 1. Goals & Non-Goals

### Goals
- Mark **every AI response across LectureScribe** (all 25 frontend surfaces and ~29 backend endpoints) with three standardized metadata fields:
  1. **Model** — human-friendly display name (e.g., `Gemini 3.8 Flash`, `Gemini 4 Neon`, `Groq GPT-OSS 120B`, or `Heuristic` for non-LLM rule-based generators).
  2. **Timestamp** — UTC ISO-8601 `generated_at` stored on the backend, rendered as a local short timestamp (e.g., `Dec 8, 6:20 PM`) with full ISO/UTC tooltip on hover.
  3. **Time Taken** — `response_time_ms` (positive integer ms), formatted as `380ms`, `1.8s`, or `1m 12.4s`.
- **Persist all three fields** in PostgreSQL and Redis (and GCS sidecar for podcasts) so reloading a page or hitting a cache shows the **original generation metadata** (`model`, `generated_at`, `response_time_ms`) alongside a subtle `cached` indicator rather than overwriting latency with cache-lookup time or overwriting model with `"Cached"`.
- **Unified UI primitive**: Introduce `AIResponseMetaBadge` (`frontend/src/components/common/AIResponseMetaBadge.jsx`) rendering a single compact pill (`Model · Timestamp · Time taken [· cached]`) alongside existing `ResponseIdBadge`.

### Non-Goals
- Refactoring direct LLM calls in `rag_engine.py` / `reading_extractor.py` to route through `llm_router.invoke_chat` (tracked separately; we will still normalize and attach metadata to their outputs).
- Backfilling historical database rows that predate this change (legacy rows gracefully render whichever subset of the 3 fields is present).
- Changing any authentication, RBAC, or billing behavior.

---

## 2. Layer Boundaries & Reuse

| Layer | Reused Components | New / Extended Primitives |
|---|---|---|
| **LLM Router** | `backend/llm_router.py` (`ModelSpec.display_name`, `invoke_chat`) | `LLMRouter.get_model_display_name(raw_name)` + `contextvars`-backed `get_last_call_meta()` / `reset_last_call_meta()` (preserves `invoke_chat` return signature). |
| **Metadata Helper** | `backend/llm_audit.py` (`new_request_id`) | `backend/ai_metadata.py`: `utc_now_iso()`, `resolve_model_display_name()`, `build_ai_metadata()`, `attach_ai_metadata()`. |
| **Persistence & Cache** | `backend/database.py` (`_init_postgres_schema`), `backend/redis_service.py` (`set_query`/`get_query`), `backend/podcast_service.py` | Additive nullable `ADD COLUMN IF NOT EXISTS` DDL on 9 tables; preserve `model`, `generated_at`, `response_time_ms`, `request_id` in Redis `set_query` and GCS podcast metadata. |
| **API Routes** | `backend/main.py`, `backend/assignment_service.py`, `backend/assignment_studio_service.py`, `backend/rag_engine.py`, `backend/quick_solver_service.py`, `backend/transcript_correction.py`, `backend/calendar_ai_service.py`, `backend/mentioned_links_extractor.py`, `backend/summary_generator.py` | Uniform `{ model, generated_at, response_time_ms, cached? }` on all JSON and SSE `done`/`result` payloads; preserve original metadata on Redis/Postgres/GCS cache hits. |
| **Frontend Utils** | `frontend/src/utils/formatters.js` (`formatResponseTime`) | `formatLocalTimestamp(iso)`, `formatFullTimestampTooltip(iso)`, `formatModelDisplayName(raw)` in `formatters.js`. |
| **Frontend UI** | `ResponseTimeBadge.jsx`, `ResponseIdBadge.jsx`, `DetailedExplanationAccordion.jsx`, `quizHelpers.js` | `AIResponseMetaBadge.jsx` (unified pill with `data-testid="ai-response-meta"` and inner `data-testid="ai-response-time"` for full test compatibility). |

---

## 3. End-to-End Flow

```mermaid
flowchart LR
    UI["React Surface (25 views)"] -->|HTTP / SSE| API["FastAPI Route (main.py)"]
    API --> Cache{"Redis / Postgres / GCS Cache?"}
    Cache -->|HIT| Preserve["Preserve original model, generated_at, response_time_ms + cached=true"]
    Cache -->|MISS| LLM["llm_router.invoke_chat / rag_engine / service"]
    LLM --> Meta["ai_metadata.build_ai_metadata()\n(friendly model, UTC ISO, elapsed_ms)"]
    Meta --> Store["Persist to Postgres + Redis / GCS"]
    Store --> Resp["JSON / SSE done payload"]
    Preserve --> Resp
    Resp --> Hook["Frontend Hook / State"]
    Hook --> Badge["AIResponseMetaBadge + ResponseIdBadge"]
```

---

## 4. Contracts

### 4.1 API Response Metadata Contract (Additive, Backward-Compatible)
Every AI response payload (and SSE `done` / `result` event, and persisted history item) includes:

```json
{
  "model": "Gemini 3.8 Flash",
  "generated_at": "2026-12-08T18:20:06Z",
  "response_time_ms": 1840,
  "cached": false
}
```

- Existing alias fields (`model_used`, `timestamp`, `created_at`, `responseTimeMs`, `request_id`) remain untouched so no existing consumers or tests break.
- On cache HIT (`Redis`, `PostgreSQL`, or `GCS`), `cached: true` is returned while `model`, `generated_at`, and `response_time_ms` reflect the **original generation**.
- For non-LLM heuristic endpoints (Syllabus AI Organize, Question Bank AI Generate, Rubrics AI Generate, Competencies AI Extract, Workshop Calibration), `model` is `"Heuristic"`.

### 4.2 Database Schema Changes (Backward-Compatible Neon Postgres DDL)
All alterations use `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` with nullable columns (zero lock-heavy rewrites, safe for live study):

| Table | New Nullable Columns |
|---|---|
| `lecturescribe_quiz_explanations` | `model VARCHAR(128)`, `response_time_ms INT`, `generated_at TIMESTAMP` |
| `lecturescribe_course_quiz_explanations` | `model VARCHAR(128)`, `response_time_ms INT`, `generated_at TIMESTAMP` |
| `lecturescribe_quick_solves` | `model VARCHAR(128)`, `response_time_ms INT` |
| `lecturescribe_course_assignments` | `model VARCHAR(128)`, `generated_at TIMESTAMP` |
| `lecturescribe_assignment_submissions` | `model VARCHAR(128)`, `ai_graded_at TIMESTAMP` |
| `lecturescribe_forum_replies` | `model VARCHAR(128)` |
| `lecturescribe_transcript_reviews` | `model VARCHAR(128)` |
| `lecturescribe_transcript_annotations` | `model VARCHAR(128)`, `ai_generated_at TIMESTAMP` |
| `lecturescribe_workshop_reviews` | `model VARCHAR(128)` |

JSONB-backed tables (`lecturescribe_quizzes`, `lecturescribe_course_quizzes`, `lecturescribe_course_quiz_history`, `lecturescribe_course_summaries`, `lecturescribe_course_assignments.chat_history`) store `{ model, generated_at, response_time_ms }` directly inside their JSONB payload.

### 4.3 Redis Cache Contract (`backend/redis_service.py`)
- `set_query(...)` preserves `model`, `generated_at`, `response_time_ms`, and `request_id` in the stored JSON object.
- `get_query(...)` returns those fields intact; callers set `cached = True` without replacing `response_time_ms` with the Redis lookup time.

### 4.4 UI Component Contract (`AIResponseMetaBadge.jsx`)
```jsx
<AIResponseMetaBadge
  model={item.model || item.model_used}
  generatedAt={item.generated_at || item.timestamp || item.created_at}
  responseTimeMs={item.response_time_ms ?? item.responseTimeMs}
  cached={Boolean(item.cached)}
  requestId={item.request_id || item.requestId}
  size="xs" // or "sm"
/>
```
- Renders nothing if all three (`model`, `generatedAt`, `responseTimeMs`) are absent/invalid.
- Renders a compact pill (`data-testid="ai-response-meta"`) containing `Model · Local Timestamp · Duration [· cached]` with:
  - `data-testid="ai-response-model"`
  - `data-testid="ai-response-timestamp"` (with `title={fullIsoTooltip}`)
  - `data-testid="ai-response-time"` (preserving compatibility with existing Vitest assertions!)
  - `data-testid="ai-response-cached"` when `cached` is true.
- When `requestId` is passed, renders `<ResponseIdBadge id={requestId} size={size} />` inline beside the pill.

---

## 5. Edge Cases, Security & Regression Matrix

| Risk / Edge Case | Mitigation |
|---|---|
| **Legacy DB rows missing `model` or `response_time_ms`** | `AIResponseMetaBadge` renders only non-empty segments with clean `·` separators; never shows `undefined`, `NaN`, or `"Cached"` as model name. |
| **Cache HIT overwriting original latency** | Fixed in `redis_service.py:set_query`, `/api/rag/query`, `/api/chat`, and both quiz explanation cache paths (`main.py:1162`, `main.py:4575`). |
| **Client-side timing fallback on cached responses** | Frontend hooks only fall back to `performance.now() - t0` when `!data.cached` and `data.response_time_ms == null`. |
| **SQL injection / mass assignment** | All new DB reads/writes use 100% `%s`-parameterized `psycopg2` queries. Client payloads cannot spoof server-generated `model`/`response_time_ms` except on transcript annotation pin (validated optional metadata fields on existing Pydantic model). |
| **RBAC / Auth** | No auth/RBAC checks altered; existing session dependencies remain enforced on all endpoints. |
| **Existing test breakage** | `ResponseTimeBadge` remains exported & functional; `AIResponseMetaBadge` keeps `data-testid="ai-response-time"` on the duration span so existing assertions continue passing. |
| **Forum AI TA broken import (uncovered during audit)** | `backend/main.py:8815` currently imports nonexistent `backend.course_rag_service`; we will report this and keep fallback metadata clean (`model="Fallback"` unless wired to `pinecone_rag_engine.query_course_rag`). |

---

## 6. Observability
- Add structured `[AIMeta]` log messages in `backend/ai_metadata.py` / cache hit paths when metadata is normalized or preserved from cache.

---

## 7. Verification Plan
- **Backend compile**: `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile backend/ai_metadata.py backend/llm_router.py backend/database.py backend/redis_service.py backend/main.py ...`
- **Backend unit tests**: `.venv/bin/pytest backend/tests/test_ai_metadata.py backend/tests/test_llm_router_and_dry_helpers.py -q` covering:
  - Friendly model display name resolution & `contextvars` capture in `llm_router.invoke_chat`
  - `build_ai_metadata` & `attach_ai_metadata` (fresh vs cached preservation)
  - Redis `set_query` preserving `model`, `generated_at`, `response_time_ms`
  - Quiz explanation cache HIT returning original `model`/`generated_at`/`response_time_ms` + `cached: True`
- **Frontend unit tests**: `cd frontend && npx vitest run` targeting:
  - New `AIResponseMetaBadge` + `formatters` tests (all 3 fields, partial fields, cached indicator, ISO hover tooltip, friendly model cleanup)
  - Updated existing suites (`SharedPrimitives.test.jsx`, `AITutor.test.jsx`, `CourseTutor.test.jsx`, `useAITutor.test.js`, `useCourseTutor.test.js`, `SharedHooksAndUtils.test.js`, `ColabNotebookEditor.test.jsx`).
