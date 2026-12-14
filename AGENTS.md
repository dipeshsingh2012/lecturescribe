---
description: Core workspace rules for LectureScribe (plan-first gate, atomic live-study-safe edits, craftsmanship, security/RBAC, MUI v7, verification).
---

# LectureScribe Workspace Rules (`/home/dipes/projects/lecturescribe`)

## 1. Workflow & Live-Study Safety
- **Contract-surface gate**: Before adding/altering a DB table/column, API request/response contract, RBAC/auth rule, or UI route/tab, write `docs/<slug>-design.md` (goals, reuse, contracts, edge cases, Mermaid, verification) + plan artifact (`RequestFeedback: true`) and wait for approval. *Exempt*: single-file bugfixes & internal refactors with unchanged contracts.
- **No server restarts**: Never restart FastAPI/Uvicorn or Vite unless explicitly asked.
- **Minimal HMR churn**: Batch all edits per file into **one atomic `edit_file`** (`Edits`). Never run `npm run build` or modify `vite.config.js` unless asked.
- **Ambiguity**: Clarify product/UX decisions briefly before assuming.

## 2. Craftsmanship & Size Caps
- **Style & reuse**: Mirror local module idioms, error handling, and Zustand/hook patterns. Search `backend/` (`llm_router.py`, `database.py`, parsers) and `frontend/src/hooks/` & `components/` before adding new helpers/primitives.
- **Decoupling**: Keep `backend/main.py` routes thin (HTTP/DI/status only); isolate business logic, RBAC, and DB/Redis in services; never couple LLM prompts to SQL. Keep React components presentational; put API calls, query-param sync, and multi-step state in hooks (`frontend/src/hooks/`) or Zustand.
- **Size caps**: **≤ 50 lines/function**, **≤ 200 lines/React component**—decompose immediately when exceeded.
- **Naming & comments**: `camelCase`/`PascalCase` (JS); named constants over magic numbers; guard edge cases early (see `.agents/rules/python-style.md` for Python naming, typing, and docstrings).
- **Minimal regex / no manual NLP**: Use `urllib.parse`, `html.parser`, `json`, `pypdf`/`python-pptx`, or `llm_router` structured outputs instead of regex chains or hand-rolled heuristics.

## 3. Backend (`backend/`)
- **Env**: Use `/home/dipes/projects/lecturescribe/.venv/bin/python` and `.venv/bin/pytest` (prefer Python stdlib over extra deps).
- **LLM & slides**: Route LLM calls via `llm_router.invoke_chat(task_type=TaskType.<TYPE>, ...)` (never invent helpers). Parse slides via `parse_slide_document(raw_bytes, filename=fname)` + `format_slides_for_llm(parsed_slides, max_chars=12000)`.
- **Course quizzes**: Store in `lecturescribe_course_quiz_history` (`source`: `"ai_generated"` | `"ai_lms_pattern"` | `"original_lms"` + `is_original_lms: true`). Key `answers` by 1-based `str(question["id"])`, never 0-based index.
- **Observability & SSE**: Add structured `logger.info`/`warning` with `[FeatureTag]`. Multi-second AI pipelines expose SSE (`StreamingResponse(..., media_type="text/event-stream")`) emitting `{type: "step", step: {...}}` for a collapsible UI trace.
- **Auth, RBAC & validation**: Ban untyped `dict` bodies; require Pydantic v2 `BaseModel` with `model_config = ConfigDict(extra="forbid")` + role field allowlists (never mass-assign `role`, `system_role`, `is_admin`). Enforce server-side ownership & role (`student` vs `teacher`/`tutor`) via FastAPI dependencies—never trust client `user_id`/`email`/`role`. Add negative `403`/`404` tests when touching auth/profile/enrollment.
- **DB & cache**: Backward-compatible Neon Postgres DDL (nullable or explicit server `DEFAULT`, `IF NOT EXISTS`). Invalidate matching Redis cache keys in the same service flow on profile/role/enrollment writes.

## 4. Frontend (`frontend/src/`)
- **Responsive**: Desktop `>= 900px`; non-desktop `useMediaQuery('(max-width:899px)')` (matches `.mobile-bottom-nav`). Keep `QuickSnapModal` non-desktop only.
- **MUI v7 & a11y**: Use `slotProps` (`input`, `paper`, `select`) and `<Grid size={{ xs: 12, md: 6 }}>`—ban `InputProps`, `PaperProps`, `SelectProps`, and `<Grid item>`. Require explicit form labels and `aria-label` on icon-only `IconButton`s.
- **Deep-linking**: Surface active sub-views in query params (`?tab=quiz&quiz=<id>`, `?tab=assignments&notebook=...`) and clean them up in `useResources.js` on tab switch.
- **Video progress**: Save actual `last_seconds` on playback/cue clicks; snap to duration only on genuine `ended`; guard against `0s` overwrites on mount/`src` swap.
- **Links**: Use MUI `LinkBehavior` for native right/middle/Ctrl+click.

## 5. Observability & Logging
- **Required on the first pass**: Every new or modified backend/service function must include structured logging for state transitions and external API or database boundaries at `info` level. Log retries, validation failures, HTTP/auth failures, and every `catch`/exception path at `error` or `warn` level. Include the error object and stack trace (prefer `logger.exception(...)`) plus relevant correlation context.
- **Project logger**: Use Python `logging`; import `logging`, then define `logger = logging.getLogger("lecturescribe.<module>")` (the existing API logger is `logging.getLogger("lecturescribe.api")`). Use `logger.info(...)`, `logger.warning(...)`, `logger.error(...)`, or `logger.exception(...)` with `%s` placeholder args rather than interpolating an f-string.
- **Standard context**: Prefer `request_id` (the project's correlation ID, also used as `req_id` in some flows), `session_id`, `course_name`, `assignment_id`, and an identity field such as `user_id` or `email`. Only include fields available to the function; redact secrets and never log credentials or tokens.
- **No silent failures**: Do not use raw `console.log` or `print`, do not swallow exceptions without logging, and do not log and discard an error without a return, fallback, or re-raise that the caller can observe.

```python
import logging
logger = logging.getLogger("lecturescribe.assignment_service")
try:
    logger.info("[Assignment] state=processing request_id=%s session_id=%s", request_id, session_id)
except Exception as exc:
    logger.exception("[Assignment] state=failed request_id=%s session_id=%s error=%s", request_id, session_id, exc)
```

## 6. Verification & Output
- **Backend**: `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile <files>` and `.venv/bin/pytest backend/tests/<test>.py -q`
- **Frontend**: `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run <tests>`
- **Regression**: Add a focused unit test reproducing every fixed bug.
- **Style**: Concise, scannable replies with clickable `file://` line links; report any extra bugs uncovered.
