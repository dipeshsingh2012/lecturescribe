---
name: lecturescribe-feature-builder
description: End-to-end runbook for designing, implementing, and verifying LectureScribe features and bugfixes using plan-first artifacts, single atomic edits, structured backend/UI thinking logs, and targeted pytest/vitest suites.
---

# LectureScribe Feature & Bugfix Runbook

Use this workflow when building a new feature or diagnosing a bug in LectureScribe (`/home/dipes/projects/lecturescribe`).

## Phase 1: Inspect & Reuse
1. Locate existing endpoints in `backend/main.py`, persistence methods in `backend/database.py`, and hooks/components in `frontend/src/hooks/` & `frontend/src/components/`.
2. Check existing unit tests (`backend/tests/` and `frontend/src/**/__tests__/`) to preserve exact payload/behavior contracts.
3. For bugs involving persisted state, inspect the exact DB/cache schema and trace both write and read paths before editing.

## Phase 2: Plan (For Multi-File Features)
1. Write a concise plan artifact in `<appDataDir>/brain/<conversation-id>/<feature>_plan.md` with `UserFacing: true, RequestFeedback: true`.
2. Include: Goal, Reused Architecture, Architecture Diagram (Mermaid), File-by-File Changes, and Verification Plan.
3. Wait for user approval before editing source files.

## Phase 3: Atomic Implementation (Live-Study Safe)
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
3. Report results concisely with clickable `file://` links to changed lines and test counts.
