# Non-Notebook Assignment Co-Pilot (Assignment Studio) — Flow Audit & Enhancement Proposals

**Date:** 2026-12-09  
**Scope:** Free-text / Research & Theory Assignment Studio (`AssignmentStudio.jsx`, `backend/main.py`, `backend/assignment_studio_service.py`, `backend/studio_verification_service.py`).

---

## 1. Current End-to-End Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as AssignmentStudio.jsx
    participant API as FastAPI (main.py)
    participant SVC as assignment_studio_service.py
    participant RAG as Pinecone / Postgres / Crossref
    participant LLM as llm_router

    User->>UI: Submits Title + Problem Prompt
    UI->>API: POST /assignments/studio/start (Bearer token)
    API->>SVC: start_studio_session()
    SVC->>RAG: gather_course_knowledge() (Pinecone cues + 2 Postgres queries)
    SVC->>LLM: _call_studio_llm(max_tokens=1400) -> Outline + Scoping Questions
    SVC->>RAG: create_studio_assignment(status="discussing", draft="")
    API-->>UI: {session_id, chat_history[2], citations}
    UI-->>User: Split View (45% Chat / 55% Empty Preview)

    User->>UI: Sends Chat Turn (or clicks "Preview")
    UI->>API: POST /assignments/studio/{id}/chat (blocking POST)
    API->>SVC: studio_chat_turn()
    SVC->>RAG: gather_course_knowledge() AGAIN + persist user msg
    alt Case A: action=="generate_draft" OR is_draft_generation_intent()
        SVC->>RAG: gather_verified_literature_context() (Crossref/OpenAlex)
        SVC->>LLM: generate_first_draft() (monolithic full draft)
    else Case B: current_draft already exists
        SVC->>LLM: refine_existing_draft() (rewrites ENTIRE draft)
    else Case C: no draft yet
        SVC->>LLM: Scoping discussion reply (max_tokens=1000)
    end
    SVC->>RAG: update_studio_session(chat_history, draft_markdown, status)
    API-->>UI: {reply, draft_markdown, chat_history}
```

---

## 2. Audit Findings in the Current Flow

| # | Severity | Finding | Location |
| :---: | :---: | :--- | :--- |
| **F1** | **High** | **Offline fallback sentinel leaks outside Case B:** `__STUDIO_OFFLINE_FALLBACK__:` is handled in `refine_existing_draft()`, but `start_studio_session()`, `generate_first_draft()`, and Case C discussion do not strip/handle it, risking raw sentinel text in chat or first drafts when all LLMs fail. | `backend/assignment_studio_service.py:108, 337, 949` |
| **F2** | **High** | **No pure Q&A path once a draft exists:** `elif current_draft.strip():` forces *every* post-draft message (even conceptual questions like *"Why did you use KL divergence?"*) into `refine_existing_draft()`, rewriting the entire multi-page document. | `backend/assignment_studio_service.py:925-937` |
| **F3** | **Medium** | **Over-eager draft trigger heuristics:** `is_draft_generation_intent()` matches bare substrings `"proceed"`, `"go ahead"`, `"looks good"` without negation checks (e.g., *"Don't proceed with drafting yet"* prematurely triggers full draft synthesis). | `backend/assignment_studio_service.py:510-558` |
| **F4** | **Medium** | **Blocking synchronous POSTs with no SSE progress trace:** `/studio/start` and `/studio/{id}/chat` (15–45s during RAG + Crossref/OpenAlex + full-paper synthesis) show only an indeterminate spinner instead of SSE `{type: "step", step: {...}}` milestones. | `backend/main.py:7764-7825`, `frontend/src/components/course/AssignmentStudio.jsx:390-528` |
| **F5** | **Medium** | **Redundant per-turn RAG + contradictory citation rules:** `gather_course_knowledge()` hits Pinecone + 2 Postgres queries on every turn. Meanwhile, `start_studio_session()` tells the Co-Pilot to cite lecture timestamps in the outline (`L320`), while `generate_first_draft()` forbids course names and timestamps (`L623-624`). | `backend/assignment_studio_service.py:311, 320, 623-624, 859` |
| **F6** | **Medium** | **Manual-only verification & whole-document rewrites:** `run_constraint_verifier()` / `verify_draft_content()` are not automatically hooked into draft/refine turns, and minor edits regenerate the entire document instead of patching targeted sections. | `backend/assignment_studio_service.py:586-805` |

---

## 3. User Queries — Architecture Analysis & Proposed Design

### Q1 & Q2. Gather Course Info Once & Reuse Throughout the Session (Redis + In-Memory Cache)
- **Why it currently re-fetches:** `studio_chat_turn()` calls `gather_course_knowledge(cname, f"{problem_statement} {clean_msg}")` unconditionally on every turn (`L859`), re-running Pinecone search, Postgres cues fallback, Postgres lecture summaries, and course resources lookup even for short follow-ups.
- **Proposed Two-Tier Caching Architecture:**
  1. **Course-Static Knowledge Cache** (`ls:studio_course_static:{course_slug}`, Redis 60m TTL + in-memory LRU): caches **lecture summaries + course slides/resources** once per course (invalidated when resources or summaries are uploaded/regenerated).
  2. **Session Knowledge Cache** (`ls:studio_session_ctx:{session_id}`, Redis 2h TTL + in-memory cache): populated **once** in `start_studio_session()` with broader `top_cues=12` transcript cues for the problem statement + the course-static bundle, and optionally enriched once with the verified Crossref/OpenAlex literature pool on first draft.
  3. **Smart Re-Fetch Trigger:** Subsequent `studio_chat_turn()` calls read from the session cache in `~0–2ms` and only run an incremental Pinecone query if the user explicitly references a new topic/lecture not covered in the cached cues.

### Q3. Making Assignments Non-AI-Looking (Prose Naturalness & Publication Typography)
AI-generated academic documents stand out due to formulaic phrasing, uniform sentence cadence, excessive bullet lists, and markdown-styled PDFs.
- **Proposed Improvements:**
  1. **Anti-AI-Cliché Writing Rules** in `generate_first_draft()` & `refine_existing_draft()`:
     - Ban cliché openers/fillers (*"delve into"*, *"in conclusion"*, *"it is worth noting"*, *"multifaceted"*, *"comprehensive framework"*, *"plays a pivotal role"*, *"tapestry"*, *"landscape"*).
     - Enforce continuous scholarly prose paragraphs over bold-lead bullet dumps, varied sentence length, restrained em-dash usage, and domain-authentic technical voice.
     - Allow an optional writing-style calibration (e.g., *Concise Technical*, *Graduate Seminar Essay*, *IEEE/ACM Paper*) during scoping.
  2. **Deterministic Style Linter** inside `run_constraint_verifier()`: flag overuse of AI cliché phrases, raw markdown dividers (`---`), or repetitive bullet-list walls before presenting the draft.
  3. **LaTeX-Inspired PDF Typography** in `render_academic_document_to_html()`: serif body font (`Georgia` / `Liberation Serif` / `Times New Roman`), classic academic margins (`1in`), numbered section headers, muted monochrome/ink palette, justified body text with subtle hyphenation, and clean citation hanging indents.

### Q4. Full-Page Preview Mode
- **Current State:** The split workspace in `AssignmentStudio.jsx` (`L1203-1395`) fixes the left Chat pane at `45%` and the right Preview pane at `55%`; `editorMode` (`preview` / `edit` / `split`) only operates within the right 55% container.
- **Proposed UX:**
  - Add a **Full Page Preview** toggle button (`Maximize2` / `Minimize2`, `aria-label="Toggle full-page preview"`) in the Studio toolbar (plus `Esc` to exit full-page mode).
  - When active: collapse the left Chat pane (`display: none`), expand the Preview pane to `100%` width, and render the document inside a centered A4/Letter-proportioned paper sheet (`maxWidth: 860px`, subtle elevation, generous padding) with quick toolbar actions for **Back to Split Chat**, **Edit Raw**, **Verify**, and **Compile PDF**.

### Q5. Per-Message Copy Action & Message IDs (User and AI)
- **Current State:** Only assistant messages store `request_id`; user messages have no ID, and there is no per-message copy button (only a top-bar "Copy full markdown draft").
- **Proposed Contract & UI:**
  - **Backend (`start_studio_session` & `studio_chat_turn`):** Assign every message (both `user` and `assistant`) a stable `message_id` (e.g., `msg_<8-hex>`) and sequential turn index (`#1`, `#2`, ...), retaining `request_id` on assistant turns. Legacy messages without `message_id` derive a deterministic display label (`#1`, `#2`, ...) in the UI.
  - **Frontend (`AssignmentStudio.jsx`):** Render a compact action strip on every User and AI chat bubble showing:
    - **Message ID pill** (e.g., `#4 · msg_a1b2c3d4`, clickable to copy the ID or insert a reference into the chat box),
    - **Copy button** (`Copy` → `Check` for 2s, `aria-label="Copy message"`, safe `.catch()` clipboard call),
    - Existing AI metadata (`model`, `response_time_ms`) on assistant bubbles.

---

## 4. Recommended Next Steps
If approved, implement these as a single scoped feature (`docs/non-notebook-studio-enhancements-plan.md`) covering:
1. Two-tier Redis + in-memory course/session knowledge cache (eliminating per-turn RAG latency).
2. Intent routing fix (add `ASK_QUESTION` vs `REFINE_DRAFT` + negation-safe `is_draft_generation_intent` + strip offline fallback sentinel everywhere).
3. Non-AI prose prompt & style verifier + LaTeX-like PDF typography.
4. Full-page Preview toggle + per-message Copy & Message ID badges in `AssignmentStudio.jsx`.
5. Optional SSE step streaming on `/studio/start` and `/studio/{id}/chat`.
