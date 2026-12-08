---
name: lecturescribe-feature-builder
description: End-to-end procedural runbook for non-trivial LectureScribe features, DB/API schema changes, and multi-file bugfixes (inspect, design-doc/plan gate, atomic live-study-safe edits, targeted verification). Do NOT use for single-file CSS tweaks, copy edits, or pure Git commit requests.
---

# LectureScribe Feature & Bugfix Runbook

Follow all workspace engineering, clean-code, security, MUI v7, and verification standards defined in `AGENTS.md`. This skill governs the **4-phase execution workflow** only.

## Phase 1: High-Level Design, Reuse & Blast-Radius Audit
Before proposing edits, inspect the relevant modules/tests and complete a brief internal or plan check covering:
1. **High-Level Architecture**: How the change fits the end-to-end data flow (`UI → Hook/Store → FastAPI Route → Service → Postgres/Redis/LLM`).
2. **Reuse Inventory**: Exact existing helpers, hooks, components, and Pydantic models being reused (and existing tests to preserve contracts).
3. **Regression, Impact & Security Blast Radius**: Which existing routes, DB queries, Redis cache keys, or UI tabs could break—plus RBAC (`student` vs `teacher`/`tutor`), IDOR, and input-validation risks.

## Phase 2: Design-Doc & Plan Gate
- **Required** whenever the task adds/alters a DB table or column, changes an API contract, adds RBAC/auth rules, or introduces a new UI route/tab (exempt: single-file bugfixes and internal refactors with unchanged contracts):
  1. Write a committed technical design doc at `docs/<feature-slug>-design.md` covering: goals/non-goals, **Component & Layer Boundaries (Decoupling)**, reused modules, Mermaid data-flow diagram, data/API contracts, **Regression & Security Impact Matrix**, observability tags, and verification plan.
  2. Create a concise plan artifact in `<appDataDir>/brain/<conversation-id>/<feature>_plan.md` (`UserFacing: true, RequestFeedback: true`) and wait for user approval before editing production files.
- If the task touches auth, RBAC, profile/enrollment schemas, or Neon migrations, also load the `db-security-review` skill before finalizing.

## Phase 3: Atomic Live-Study-Safe Implementation
1. **Batch edits atomically**: Apply all changes to each file in a single `edit_file` call (using `Edits`) to avoid repeated Vite HMR / Uvicorn reload churn. Never restart servers or run `npm run build` unless explicitly asked.
2. **Observability**: Add structured `logger.info` / `logger.warning` logs with a bracketed `[FeatureTag]`. For multi-second AI pipelines, expose an SSE `text/event-stream` route emitting `{type: "step", step: {...}}` events for a collapsible UI trace.
3. Obey all `AGENTS.md` clean-code, decoupling, size-cap, DRY, minimal-regex, RBAC, DB/cache, and MUI v7 rules.

## Phase 4: Documentation & Test Matrix Verification
1. Update relevant docstrings and `docs/` API contract docs to match the final implementation.
2. Add focused unit + regression tests covering: (a) **happy path**, (b) **edge/boundary cases**, and (c) **negative security/RBAC cases** (`403`/`404` on unauthorized access).
3. Run `py_compile` + targeted `pytest` (using `.venv/bin/`) for modified backend files, and targeted `npx vitest run` for modified frontend files.
4. Report results concisely with clickable `file://` links to changed lines, the design doc, and test counts.
5. **Mandatory Pre-Commit Review Gate**: Before running `smart-modular-commit`, instruct the user (or invoke `@lecturescribe-reviewer`) to audit the current `git diff` against `AGENTS.md` and `db-security-review`. Resolve any `P0`/`P1` findings before committing.
