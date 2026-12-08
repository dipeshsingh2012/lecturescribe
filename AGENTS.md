---
description: Workspace rules and pair-programming workflow for LectureScribe (plan-first, atomic edits, live-study-safe no-restart discipline, architecture reuse, and targeted tests).
---

# LectureScribe Workspace Agent Rules

Follow these rules in every conversation inside `/home/dipes/projects/lecturescribe`.

## 1. Workflow & Live-Study Safety (Critical)
- **Design-doc & plan-first gate (contract surface)**: Before implementing any task that adds/alters a DB table or column, changes an API request/response contract, adds RBAC/auth rules, or introduces a new UI route/tab, create a committed technical design doc in `docs/<feature-slug>-design.md` (goals, reused components, data/API contracts, edge cases, Mermaid diagram, verification) and a concise implementation plan artifact (`RequestFeedback: true`)—wait for user approval before writing production code. *Exempt*: single-file bugfixes and internal refactors with unchanged contracts.
- **Do NOT restart running servers**: Never restart FastAPI/Uvicorn or Vite dev servers unless the user explicitly asks.
- **Avoid unnecessary hot-reload disruption**:
  - Batch all edits to a given file into **one single atomic `edit_file` call** (using `Edits`) instead of multiple incremental writes.
  - Do **not** run `npm run build` or modify `vite.config.js` unless explicitly requested.
- **Ask when intent is ambiguous**: Clarify product/UX decisions briefly before assuming.

## 2. Code Craftsmanship, Reuse & Codebase Conventions
Always inspect and reuse existing patterns before introducing new tables, libraries, or endpoints:

### Clean-Code Standards (All Languages)
- **Match Local Coding Style & Idioms**: Before writing new code, read the surrounding module/component to mirror its exact patterns, error-handling conventions, state management (Zustand store slices/hooks), and naming style so changes read as if written in one continuous human session.
- **Reuse First & DRY**: Search `backend/` helpers (`llm_router.py`, `database.py`, parsers) and `frontend/src/hooks/` & `components/` before creating new functions, hooks, or UI primitives; extract repeated logic into shared modules.
- **Strict Decoupling & Extensibility**:
  - *Backend*: Keep `backend/main.py` routes thin (HTTP parsing, dependency injection, status codes only); isolate business logic, RBAC checks, and DB/Redis orchestration in dedicated service/repository functions. Never couple LLM prompts directly to SQL queries.
  - *Frontend*: Keep UI components presentational; extract API calls, query-param syncing, and multi-step state transitions into custom hooks (`frontend/src/hooks/`) or Zustand stores. Design props and schemas for future roles/features without premature over-engineering.
- **Hard Size & Readability Caps**: Target **≤ 40–50 lines per function** and **≤ 150–200 lines per React component**; decompose immediately into sub-components, custom hooks, or helpers when exceeding this.
- **Idiomatic Naming & High-Signal Comments**: Use descriptive, domain-accurate names (`snake_case` in Python, `camelCase`/`PascalCase` in React/JS; boolean predicates prefixed with `is`/`has`/`can`/`should`). Add concise docstrings on public functions/modules and explain *why* (invariants, edge cases, external quirks)—never restate obvious syntax.
- **Good Practices**: Replace magic numbers with named constants, validate/guard edge cases early, and handle errors explicitly.
- **Minimal Regex & No Manual NLP**: Prefer structured parsers (`urllib.parse`, `html.parser`, `json`, `pypdf`/`python-pptx` metadata) for syntax and `llm_router` structured outputs for semantic extraction/classification—avoid brittle regex chains and hand-rolled NLP heuristics.

### Backend (`backend/`)
- **Python environment**: Always use `/home/dipes/projects/lecturescribe/.venv/bin/python` and `/home/dipes/projects/lecturescribe/.venv/bin/pytest`.
- **LLM calls**: Route through `llm_router.invoke_chat(task_type=TaskType.<TYPE>, ...)` in `backend/llm_router.py` (never invent helper names like `call_with_fallback`).
- **Slide parsing**: Use `parse_slide_document(raw_bytes, filename=fname)` + `format_slides_for_llm(parsed_slides, max_chars=12000)`.
- **Course Quizzes**: Store AI-curated (`source: "ai_generated"`), LMS-pattern (`source: "ai_lms_pattern"`), and imported Moodle quizzes (`source: "original_lms"`, `is_original_lms: true`) in `lecturescribe_course_quiz_history`. Key `answers` by `str(question["id"])` (1-based), never by 0-based array index.
- **Streaming & Observability**: No blackboxes—add structured `logger.info` / `logger.warning` logs with bracketed tags (e.g., `[CourseSummary]`, `[MentionedLinks]`, `[LmsQuizImport]`). For multi-second AI pipelines, expose SSE (`StreamingResponse(..., media_type="text/event-stream")`) and surface a collapsible Copilot/thinking-style trace in the UI.
- **Zero-dependency preference**: Prefer Python stdlib (e.g., `html.parser`, `hashlib.scrypt`) when external packages like `bs4` are not installed.
- **Auth, RBAC & Input Validation**:
  - Ban untyped `dict` request bodies; require strict Pydantic v2 `BaseModel` schemas (`model_config = ConfigDict(extra="forbid")`) with role-specific field allowlists so `role`, `system_role`, or `is_admin` cannot be mass-assigned.
  - Enforce server-side ownership and role checks (`student` vs `teacher`/`tutor`) via FastAPI dependencies on every protected route—never trust client-supplied `user_id`, `email`, or `role` without server verification.
  - Add negative RBAC unit tests (`403`/`404` on cross-user or unauthorized role access) whenever touching auth, profile, or enrollment endpoints.
- **DB & Cache Hygiene**:
  - Keep Neon PostgreSQL schema changes backward-compatible (nullable or explicit server `DEFAULT` on new columns) with idempotent migration statements (`IF NOT EXISTS`).
  - Invalidate matching Redis cache keys in the same service/transaction flow whenever profile, role, or enrollment records are mutated.

### Frontend (`frontend/src/`)
- **Responsive breakpoint**: Desktop is `>= 900px`; non-desktop (mobile/tablet) is `(max-width:899px)` via MUI `useMediaQuery('(max-width:899px)')` (matching `.mobile-bottom-nav` in `index.css` and `LectureWorkspace.jsx`). Keep `QuickSnapModal` (Quick Solver) non-desktop only.
- **URL & Deep-Linking**: Surface active sub-views in query params (`?tab=quiz&quiz=<quiz_id>`, `?tab=assignments&notebook=...`) and clean them up in `useResources.js` when switching tabs.
- **Lecture Progress Safety**: Always save the actual playhead `last_seconds` during playback/cue clicks; only snap to full duration on genuine `ended` events. Guard against spurious `0s` overwrites on video mount/`src` swap.
- **Links**: Use MUI `LinkBehavior` for navigable links so right-click / middle-click / Ctrl+Click work natively.
- **MUI v7 & Accessibility**:
  - Use MUI v7 `slotProps` (e.g., `slotProps={{ input: ..., paper: ..., select: ... }}`)—ban deprecated `InputProps`, `PaperProps`, and `SelectProps`.
  - Use MUI v7 `<Grid size={{ xs: 12, md: 6 }}>` syntax—ban legacy `<Grid item xs={12}>`.
  - Require explicit labels on all form inputs and `aria-label` on all icon-only `IconButton` components.

## 3. Verification Discipline
Run targeted, offline-safe verification after every change:
- **Backend**:
  - `/home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/<relevant_test>.py -q`
  - `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile <modified_backend_files>`
- **Frontend**:
  - `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run <relevant_test_files>`
- **Regression tests**: Whenever fixing a bug, add a focused unit test that reproduces the failure mode.

## 4. Communication Style
- Keep responses concise and scannable.
- Always use clickable `file://` markdown links for referenced files and line ranges.
- Be transparent when checking code uncovers an additional bug; fix it and report it clearly.
