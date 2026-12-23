# Design Doc: Co-Pilot Thinking Steps for Notebook & Assignment Studio Chat

## 1. Goals & Non-Goals

### Goals
- Add real-time, collapsible **Co-Pilot Thinking Steps** (inspired by modern AI co-pilots and LectureScribe's existing Course Summary thinking panel) to:
  1. **Assignment Studio Chat** (`AssignmentStudio.jsx` ↔ `studio_chat_turn`).
  2. **Notebook Chat** (`LectureScribeNotebook.jsx` ↔ `colab_notebook_chat`, plus unified UI with `notebook/agent-stream`).
- Stream genuine backend pipeline stages via Server-Sent Events (`text/event-stream`) with zero artificial delays or fake steps.
- Persist each turn's finalized `thinking_steps` on the assistant message inside the existing JSONB `chat_history` so users can expand `"Thought for X.Xs · N steps"` on any completed reply (including after page reload) and on Notebook Agent Mode turns (`agent_steps`).
- Maintain 100% backward compatibility with existing non-streaming JSON endpoints (`.../chat` and `.../notebook/chat`) and existing frontend/backend tests.

### Non-Goals
- No database DDL migration (reuses the existing JSONB `chat_history` array on `lecturescribe_assignments`).
- No token-by-token raw chain-of-thought exposure from LLM provider private reasoning tokens (only structured, grounded pipeline stages with timing and concise metadata).
- No changes to RBAC rules, course tutor chat, or quiz solver (though the shared `ThinkingStepsTrace` component can be adopted there later).

---

## 2. Layer Boundaries & Reuse

| Layer | File | Responsibility | Reuse / Existing Pattern |
|---|---|---|---|
| **Backend SSE Routes** | `backend/main.py` | Thin FastAPI routes (`POST .../chat/stream`, `POST .../notebook/chat/stream`), canonical course resolution, `_require_studio_session_access`, `StreamingResponse` with `queue.Queue` + daemon thread + 12s `: keepalive` | Mirrors `course_summary_stream` (`backend/main.py:4595`) & `colab_notebook_agent_stream_endpoint` (`backend/main.py:8488`) |
| **Backend Services** | `backend/assignment_studio_service.py` | Add small `_StepTracker` helper (~35 lines) and optional `progress_callback` parameter to `studio_chat_turn` and `colab_notebook_chat`; emit real stage transitions + durations; attach `thinking_steps` to `assistant_msg_obj` / `assistant_record` and response dict | Reuses `studio_chat_turn`, `colab_notebook_chat`, `append_studio_chat_message`, `db_manager.update_studio_session` |
| **Frontend Stream Hook** | `frontend/src/hooks/useCopilotChatStream.js` *(new)* | Shared SSE parser (`step`, `result`/`done`, `error`), `upsertStepList`, `AbortController`, graceful fallback to JSON response or legacy endpoint | Extracts common SSE pattern from `useNotebookAgentStream.js` & `useQuizSolverStream.js` |
| **Frontend Presentational UI** | `frontend/src/components/common/ThinkingStepsTrace.jsx` *(new)* | Collapsible Co-Pilot thinking panel (`live` expanded + `completed` collapsed summary `"Thought for X.Xs · N steps"`), supports `dark` (Notebook) and `light`/themed (Assignment Studio) variants, vertical timeline, status icons, per-step duration | Unifies visual language from `CourseSummary.jsx` (`renderThinkingPanel`) and `QuizSolverTraceAccordion.jsx` |
| **Frontend Consumers** | `frontend/src/components/course/AssignmentStudio.jsx`, `frontend/src/components/course/LectureScribeNotebook.jsx` | Wire `useCopilotChatStream` into send handlers, render live `<ThinkingStepsTrace isStreaming />` while in flight, and render persisted `<ThinkingStepsTrace steps={msg.thinking_steps || msg.agent_steps} />` inside completed assistant bubbles | Reuses existing chat history persistence & retry/rewind flows |

---

## 3. End-to-End Flow

```mermaid
sequenceDiagram
    autonumber
    participant UI as AssignmentStudio / LectureScribeNotebook
    participant Hook as useCopilotChatStream
    participant API as FastAPI (/chat/stream or /notebook/chat/stream)
    participant Svc as assignment_studio_service
    participant DB as Postgres (JSONB chat_history)
    participant LLM as llm_router

    UI->>Hook: streamChatTurn(url, fallbackUrl, body)
    Hook->>API: POST .../stream (Authorization + JSON body)
    API->>API: _get_current_user & _require_studio_session_access
    API->>Svc: Spawn worker thread with progress_callback -> queue
    Svc-->>API: step(running): Inspecting context / workspace
    API-->>Hook: SSE data: {"type":"step","step":{...}}
    Hook-->>UI: Live ThinkingStepsTrace updates
    Svc-->>API: step(done, duration_ms): Context ready
    Svc->>LLM: invoke_chat(TaskType.ASSIGNMENT, ...)
    Svc-->>API: step(running): Generating reply / draft / actions
    LLM-->>Svc: Model output
    Svc-->>API: step(done, duration_ms): Output ready
    Svc->>DB: Persist assistant_message with thinking_steps
    Svc-->>API: result payload (same schema as non-stream + thinking_steps)
    API-->>Hook: SSE data: {"type":"result","data":{...}}
    Hook-->>UI: Append assistant message; collapse ThinkingStepsTrace
```

---

## 4. API & Data Contracts

### 4.1 Step Object Schema
Every step emitted over SSE and persisted in `assistant_message.thinking_steps` follows:
```json
{
  "id": "knowledge",
  "label": "Gathering course lectures & workspace files",
  "status": "running",
  "detail": "12 lecture cues · 2 workspace files",
  "duration_ms": 380
}
```
- `status`: `"running" | "done" | "warning" | "error"` (UI normalizes `"warn"` → `"warning"` and `"title"` → `"label"` for compatibility with `CourseSummary` and `notebook_agent_service`).
- `detail`: concise string capped at 260 chars; never contains raw prompts, secrets, or tokens.
- `duration_ms`: integer elapsed milliseconds for that step (present on terminal states `done`/`warning`/`error`).

### 4.2 SSE Endpoints (New, Additive)
1. **`POST /api/course/{course_name}/assignments/studio/{session_id}/chat/stream`**
   - Request body: `StudioChatRequest` (`ConfigDict(extra="forbid")`) — unchanged.
   - Auth/RBAC: `_get_current_user` + `_require_studio_session_access(clean_course, session_id.strip(), current_user)`.
   - Validation: `400` if `payload.message.strip()` is empty.
   - SSE frames (`media_type="text/event-stream"`, headers `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`):
     - `data: {"type": "step", "step": {...}}\n\n`
     - `data: {"type": "result", "data": <studio_chat_turn return dict>}\n\n`
     - `data: {"type": "error", "status_code": 404|500, "error": "..."}\n\n`
     - `: keepalive\n\n` every 12 seconds while waiting on long LLM calls.

2. **`POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/chat/stream`**
   - Request body: `ColabNotebookChatRequest` (`ConfigDict(extra="forbid")`) — unchanged.
   - Auth/RBAC: `_get_current_user` + `_require_studio_session_access(clean_course, session_id.strip(), current_user, allow_missing=True)` (mirrors `/notebook/chat`).
   - SSE frames: identical envelope (`step`, `result`, `error`, `: keepalive`).

### 4.3 Backward-Compatible Non-Streaming Endpoints
- `POST .../chat` and `POST .../notebook/chat` remain unchanged in URL and request schema, and now also include `thinking_steps: List[Dict[str, Any]]` in their JSON response and persisted assistant message.

### 4.4 Pipeline Steps Emitted

**Assignment Studio Chat (`studio_chat_turn`)**
1. `session` — *Loading session & conversation state* (notes rewind index if retrying)
2. `knowledge` — *Gathering course lectures & workspace files* (cached vs fresh RAG + citation count + workspace schema)
3. `intent` — *Determining co-pilot action* (First Draft / Reuse Existing Draft / Conceptual Q&A / Iterative Draft Refinement / Scoping Discussion)
4. `llm` — *Synthesizing response* (stage-specific label + model name; skipped cleanly on draft reuse)
5. `persist` — *Saving draft & chat history* (draft length + studio status)

**Notebook Chat (`colab_notebook_chat`)**
1. `workspace` — *Inspecting workspace files & kernel environment* (rehydrated files, GPU/CPU hardware, dataset schemas)
2. `notebook` — *Reading notebook cells & execution outputs* (cell count, active cell `#N`, rubric spec detection)
3. `course` — *Loading course lecture context* (cache hit vs background warm)
4. `llm` — *Generating reply & notebook actions* (model name)
5. `hygiene` *(only when actions generated)* — *Checking code hygiene & rubric coverage* (action count, audit/repair summary)
6. `persist` — *Saving conversation turn*

---

## 5. Observability & `[FeatureTag]` Logging
- `[StudioChatStream]` and `[NotebookChatStream]` structured `logger.info` / `logger.warning` / `logger.exception` logs at stream start, worker completion, and error boundaries with `session_id`, `course_name`, `request_id`, and `step_count`.
- Never swallow exceptions inside the worker thread: log via `logger.exception(...)` and push `{"type": "error", "status_code": ..., "error": ...}` to the queue before sending `None` sentinel.

---

## 6. Security, RBAC & Regression Matrix

| Risk | Mitigation | Test Coverage |
|---|---|---|
| IDOR / cross-user session access on new `/stream` routes | Reuse `_get_current_user` + `_require_studio_session_access` before starting `StreamingResponse` | Backend `401`/`403`/`404` tests on both new stream endpoints |
| Extra/unexpected fields in request body | Reuse existing Pydantic v2 `StudioChatRequest` & `ColabNotebookChatRequest` (`extra="forbid"`) | Backend `422` test for forbidden extra field |
| Proxy/browser timeout during 30–120s LLM calls | 12s `: keepalive\n\n` SSE comments + `X-Accel-Buffering: no` | Unit test verifying stream termination and event framing |
| Legacy frontend tests mocking `/chat` or `/notebook/chat` | `useCopilotChatStream` falls back to non-streaming URL on `404`/`405` or non-SSE response, and handles JSON responses transparently | Run full existing `AssignmentStudio.test.jsx` & `ColabNotebookEditor.test.jsx` plus new streaming & trace tests |
| Agent Mode steps disappearing after completion | Render `msg.thinking_steps \|\| msg.agent_steps` in `LectureScribeNotebook.jsx` via `ThinkingStepsTrace` | Vitest assertion that completed assistant message keeps collapsible thinking trace |

---

## 7. Verification Plan
- **Backend**:
  - `.venv/bin/python -m py_compile backend/main.py backend/assignment_studio_service.py`
  - `.venv/bin/pytest backend/tests/test_colab_notebook_chat.py backend/tests/test_colab_studio.py -q` (plus new `backend/tests/test_copilot_thinking_steps.py`)
- **Frontend**:
  - `cd frontend && npx vitest run src/components/common/__tests__/ThinkingStepsTrace.test.jsx src/hooks/__tests__/useCopilotChatStream.test.js src/components/course/__tests__/AssignmentStudio.test.jsx src/components/course/__tests__/ColabNotebookEditor.test.jsx`
