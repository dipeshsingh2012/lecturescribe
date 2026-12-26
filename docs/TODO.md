# LectureScribe — Engineering & Product TODO Backlog

Central index of planned features, deferred improvements, and follow-up tasks.  
To pick up any item in a future session, reference its linked plan doc directly (e.g., *"Implement `docs/notebook-copilot-smart-paste-plan.md`"*).

---

## Planned / Ready to Implement

| Priority | Status | Item | Area | Plan / Design Doc |
| :---: | :---: | :--- | :--- | :--- |
| **P1** | `TODO` | Distinguish expired/invalid Bearer token from unauthenticated guest in `get_optional_current_user` so expired sessions prompt re-login instead of silently hiding `studio` assignments | Backend Auth / Frontend | — *(see `backend/auth_dependencies.py` & `backend/main.py`)* |
| **P2** | `TODO` | Course Summary two-stage digest & slide/PDF/assignment ingestion (gated on live telemetry from P0/P1 rollout) | Backend RAG / Course Summary | [course-summary-fixes.md](course-summary-fixes.md) |

---

## Completed Recently
- [x] **Course Summary Hardening (P0–P3)** — `core_themes` normalization, Redis rename invalidation & canonical slug, tab-gated fetching, Bearer auth on `regenerate=true`, catalog-only isolation, single-flight Redis lock, `llm_router.invoke_chat` migration + completeness gate, evenly sampled cues + `source_fingerprint` staleness, checklist persistence ([course-summary-hardening-design.md](course-summary-hardening-design.md))
- [x] **Notebook Button & CTA Contrast** — scoped `notebookDarkTheme` `ThemeProvider` and high-contrast loading/disabled/active CTA states across notebook workspace & modals (`frontend/src/utils/notebookDarkTheme.js`)
- [x] **Smart Code-Paste Formatting in Notebook AI Copilot Chat** — `vscode-editor-data`, HTML `<pre>/<code>`, and multi-line code heuristic auto-fencing with dedent and fence-nesting protection ([notebook-copilot-smart-paste-plan.md](notebook-copilot-smart-paste-plan.md))
