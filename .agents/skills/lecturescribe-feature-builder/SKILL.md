---
name: lecturescribe-feature-builder
description: End-to-end runbook for designing, implementing, and verifying LectureScribe features and bugfixes using tech design doc prerequisites, plan-first artifacts, DRY/clean-code standards, single atomic edits, structured backend/UI thinking logs, and targeted pytest/vitest suites.
---

# LectureScribe Feature & Bugfix Runbook

Use this workflow when building a new feature or diagnosing a bug in LectureScribe (`/home/dipes/projects/lecturescribe`).

## Phase 1: Inspect & Reuse
1. Locate existing endpoints in `backend/main.py`, persistence methods in `backend/database.py`, and hooks/components in `frontend/src/hooks/` & `frontend/src/components/`.
2. Check existing unit tests (`backend/tests/` and `frontend/src/**/__tests__/`) to preserve exact payload/behavior contracts.
3. For bugs involving persisted state, inspect the exact DB/cache schema and trace both write and read paths before editing.

## Phase 2: Tech Doc & Plan Prerequisite (Mandatory for New Features)
1. **Tech / Implementation Doc prerequisite**: For any new feature, create a concise, committed technical design doc at `docs/<feature-slug>-design.md` covering:
   - Problem statement, goals, and non-goals
   - Reused architecture & shared modules (what already exists vs. what is new)
   - Architecture / data-flow diagram (Mermaid)
   - Data model & API contracts (request/response shapes, backward compatibility)
   - Edge cases, failure modes, and observability tags
   - Verification strategy (unit + regression tests)
2. **Plan artifact & approval**: Present a concise implementation plan artifact in `<appDataDir>/brain/<conversation-id>/<feature>_plan.md` with `UserFacing: true, RequestFeedback: true` referencing the tech doc and file-by-file changes.
3. Wait for user approval before editing production source files.

## Phase 3: Clean-Code & Atomic Implementation (Live-Study Safe)
Follow strict engineering craftsmanship on every line written:
- **Code Reuse & DRY**: Search for and reuse existing helpers, hooks, parsers, and UI components first. Extract repeated logic into a single shared helper/hook rather than duplicating across routes or views.
- **Idiomatic Naming**: Use clear, intention-revealing names (`snake_case` in Python, `camelCase`/`PascalCase` in React/JS; boolean flags prefixed with `is`/`has`/`can`/`should`). Avoid cryptic abbreviations or ambiguous names (`data2`, `tmp`, `x`).
- **High-Signal Comments & Docstrings**: Add brief docstrings to public functions/modules and inline comments explaining *why* (invariants, non-obvious edge cases, regex rules, browser/API quirks)—avoid redundant comments that restate the code.
- **Good Coding Practices**: Keep functions focused and small (single responsibility), use named constants instead of magic numbers, validate/guard inputs early, avoid silent `except: pass` where failures matter, and keep diffs strictly scoped.
- **Minimal Regex & No Manual NLP**: Prefer structured parsers (`urllib.parse`, `html.parser`, `json`, `pypdf` annotations, `python-pptx` hyperlinks) for structural data and `llm_router` structured JSON outputs for semantic extraction, entity/topic classification, or intent detection—avoid brittle regex chains and hand-rolled NLP/keyword heuristics. Reserve regexes only for narrow, strictly defined syntactic formats where no parser exists.

### Live-Study-Safe Edit Rules
1. **Backend**:
   - Add structured `logger.info` / `logger.warning` logs with a clear `[FeatureTag]`.
   - For slow AI/pipeline endpoints, expose a `text/event-stream` SSE route emitting `{type: "step", step: {...}}` events so the UI can render a live Copilot-style thinking trace.
   - Apply all changes to each file in a single `edit_file` call.
2. **Frontend**:
   - Batch all edits per file into a single atomic `edit_file` call to avoid repeated Vite HMR reloads.
   - Keep desktop (`>= 900px`) vs non-desktop (`<= 899px`) consistent via `useMediaQuery('(max-width:899px)')`.
   - Do **not** restart servers or run `npm run build` unless explicitly requested.

## Phase 4: Targeted Verification
1. Run backend syntax check + targeted pytest:
   ```bash
   /home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile <modified_files>
   /home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/<test_file>.py -q
   ```
2. Run targeted Vitest suites:
   ```bash
   cd /home/dipes/projects/lecturescribe/frontend && npx vitest run <test_files>
   ```
3. Report results concisely with clickable `file://` links to changed lines, the tech doc, and test counts.
