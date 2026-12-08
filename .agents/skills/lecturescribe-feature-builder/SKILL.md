---
name: lecturescribe-feature-builder
description: 4-phase runbook for non-trivial LectureScribe features, DB/API schema changes, and multi-file bugfixes (inspect, design-doc/plan gate, atomic edits, verification + reviewer gate). Skip for single-file CSS/copy tweaks or pure Git commits.
---

# LectureScribe 4-Phase Feature Runbook

Follow `AGENTS.md` for all coding, security, MUI v7, and live-study rules.

1. **Phase 1 — Architecture, Reuse & Blast-Radius Audit**
   - Trace end-to-end flow (`UI → Hook/Store → FastAPI Route → Service → Postgres/Redis/LLM`).
   - List reused helpers, hooks, components, Pydantic models, and existing tests.
   - Check blast radius: impacted routes, queries, Redis keys, UI tabs, and RBAC/IDOR/validation risks.

2. **Phase 2 — Design-Doc & Plan Gate** *(required for DB/API/RBAC/route changes)*
   - Write `docs/<slug>-design.md` (goals/non-goals, layer boundaries, reuse, Mermaid flow, contracts, regression/security matrix, `[FeatureTag]` logs, verification).
   - Write plan artifact `<appDataDir>/brain/<conversation-id>/<feature>_plan.md` (`UserFacing: true, RequestFeedback: true`); wait for approval before editing production files.
   - Load `db-security-review` if touching auth, RBAC, profile/enrollment schemas, or Neon migrations.

3. **Phase 3 — Atomic Live-Study-Safe Implementation**
   - Apply all edits per file in one atomic `edit_file` call; obey all `AGENTS.md` rules (no restarts, no `npm run build`, `[FeatureTag]` logs, SSE trace for multi-second AI work).

4. **Phase 4 — Test Matrix, Docs & Pre-Commit Review Gate**
   - Update docstrings and `docs/` contracts.
   - Add tests for **(a)** happy path, **(b)** edge/boundary cases, **(c)** negative security/RBAC (`401`/`403`/`404`/`422`).
   - Run `py_compile`, targeted `pytest`, and targeted `vitest`; report results with `file://` links.
   - **Pre-commit gate**: Run `@lecturescribe-reviewer` on `git diff` and resolve all `P0`/`P1` findings before `smart-modular-commit`.
