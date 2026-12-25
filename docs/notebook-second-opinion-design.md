# Notebook Second Opinion (Independent Assignment Audit & Clean-Room Re-Verification)

## 1. Goals & Non-Goals

### Goals
- Provide a **1-click independent "Second Opinion"** inside `LectureScribeNotebook` that replaces the manual workflow of downloading `.ipynb` and uploading it to Google Colab for re-verification.
- Support an optional **Clean-Room Fresh Kernel Re-Run** (`fresh_kernel_rerun: true`): restarts the session kernel and executes every code cell top-to-bottom to expose hidden state bugs (stale variables from deleted cells, missing imports, out-of-order execution, runtime warnings/errors).
- Enforce **independent cross-model review** (zero sycophancy): automatically selects a strong reviewer model from a *different* model family than the authoring model (when available), with an optional manual reviewer model override, and sends **no authoring chat history**.
- Audit the entire notebook (code, markdown, real execution outputs, and attached assignment brief + multi-sheet dataset schema) across 4 dimensions:
  1. **Rubric & Brief Completeness** (every task, sub-question, significance level, and dataset sheet).
  2. **Methodology, Math & Code Correctness** (statistical assumptions, formulas, edge cases).
  3. **Output Grounding** (written markdown claims match actual printed numbers; flags empty/stub cells).
  4. **Reproducibility & Visual Polish** (clean-room pass/fail, warnings, plot readability).
- Stream live progress via SSE (`ThinkingStepsTrace`) and provide **Jump to Cell** + **1-click "Send to Co-Pilot to Fix"** directly inside LectureScribe.

### Non-Goals
- No new database tables or schema migrations (audit reports are returned live via SSE; optional fresh-run notebook outputs reuse existing `_persist_live_notebook`).
- No automatic mutation of notebook cells during the audit itself (unless `fresh_kernel_rerun=true` refreshes execution outputs); fixes are explicitly triggered by the user via the Co-Pilot handoff button.
- No modification to existing `verify_studio_session_draft` (essay citation audit) or `NotebookStyleCheckModal` (AI-style detector).

## 2. Architecture & Reuse

```mermaid
flowchart LR
    UI["LectureScribeNotebook Toolbar\n(Second Opinion button)"] --> Modal["NotebookSecondOpinionModal.jsx\n(MUI v7 + ThinkingStepsTrace)"]
    Modal --> Hook["useNotebookSecondOpinion.js\n(SSE client + AbortController)"]
    Hook -->|POST .../notebook/second-opinion/stream| Route["backend/main.py\n(thin route + Pydantic v2 + RBAC)"]
    Route --> Svc["backend/notebook_second_opinion_service.py"]
    Svc -->|optional fresh_kernel_rerun| Kernel["colab_kernel_manager\n(restart + execute_cell)"]
    Svc --> Context["rehydrate_session_files_from_gcs\n+ get_dataset_schema_context"]
    Svc --> Router["llm_router / _call_studio_llm\n(cross-family reviewer selection)"]
    Modal -->|Fix in Co-Pilot| Agent["LectureScribeNotebook\nsendNotebookAgentMessage()"]
```

### Reused Primitives
- **Backend**:
  - `_require_studio_session_access(clean_course, clean_sid, current_user)` (`backend/main.py`) for server-side RBAC/ownership enforcement.
  - `colab_kernel_manager.restart_kernel` & `colab_kernel_manager.execute_cell` (`backend/colab_kernel_service.py`).
  - `rehydrate_session_files_from_gcs`, `get_dataset_schema_context`, `get_kernel_environment_context` (`backend/colab_kernel_service.py`).
  - `_call_studio_llm`, `_extract_pinned_assignment_brief` (`backend/assignment_studio_service.py` / `backend/notebook_agent_service.py`), `llm_router` (`backend/llm_router.py`), `resolve_model_display_name` (`backend/ai_metadata.py`).
  - `_normalize_existing_cells`, `_format_notebook_digest`, `_persist_live_notebook`, `_parse_llm_json_dict` (`backend/notebook_agent_service.py`).
- **Frontend**:
  - `ThinkingStepsTrace` (`frontend/src/components/course/ThinkingStepsTrace.jsx`).
  - `getAuthHeaders`, `API_BASE` (`frontend/src/utils/auth.js` / `config.js`).
  - `editorRef.current?.scrollToCell?.(cellId)` and `editorRef.current?.getCells()` (`ColabNotebookEditor.jsx`).

## 3. API & SSE Contract

### Endpoint
`POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/second-opinion/stream`

### Request Body (`NotebookSecondOpinionRequest`, `ConfigDict(extra="forbid")`)
```json
{
  "cells": [{ "id": "cell_a1b2c3d4", "cell_type": "code", "source": "...", "outputs": [] }],
  "fresh_kernel_rerun": false,
  "reviewer_model": null,
  "author_model": "gemini-3-flash-preview",
  "focus_notes": "Double check Shapiro-Wilk per group and alpha=0.0001"
}
```

### SSE Events (`text/event-stream`)
1. `{"type": "step", "step": {"id": "...", "label": "...", "status": "running|done|warning|error", "detail": "...", "duration_ms": 120}}`
   - `context`: Load assignment brief & dataset schema (all sheets/files)
   - `fresh_run` *(when `fresh_kernel_rerun=true`)*: Restart kernel & execute all code cells top-to-bottom
   - `audit`: Independent cross-family model audit
2. `{"type": "notebook_update", "notebook_json": {...}, "draft_markdown": "..."}` *(only emitted when `fresh_kernel_rerun=true` updates executed outputs)*
3. `{"type": "done", "report": { ... }}`:
```json
{
  "verdict": "ready | minor_fixes | major_issues",
  "overall_score": 84,
  "summary": "Concise 2-3 sentence independent executive verdict.",
  "reviewer_model": "Groq GPT-OSS 120B",
  "reviewer_model_raw": "openai/gpt-oss-120b",
  "author_model": "Gemini 3 Flash Preview",
  "independent_family": true,
  "fresh_run": {
    "performed": true,
    "total_code_cells": 6,
    "passed_cells": 5,
    "failed_cells": 1,
    "failures": [{ "cell_index": 4, "cell_id": "cell_98c93b19", "error": "NameError: ..." }]
  },
  "rubric_checklist": [
    { "requirement": "Task 1: Shapiro-Wilk normality per group", "status": "met | partial | missing", "cell_id": "cell_fc6e781a", "note": "..." }
  ],
  "issues": [
    {
      "id": "iss_1",
      "severity": "critical | warning | suggestion",
      "category": "missing_task | math_stats | code_bug | output_mismatch | reproducibility | visualization",
      "title": "Task 3 One-Way ANOVA missing from notebook",
      "cell_id": null,
      "cell_index": null,
      "evidence": "Brief requires ANOVA across all 6 features at alpha=0.05, 0.001, 0.0001; no cell computes Task 3.",
      "suggested_fix": "Add a code cell running scipy.stats.f_oneway for Features 1-6 across Healthy/Disease/Recovered and report significance at all three alpha thresholds."
    }
  ],
  "strengths": ["All 3 Excel sheets correctly merged into 450 rows."],
  "response_time_ms": 6420,
  "request_id": "..."
}
```
4. `{"type": "error", "error": "..."}` on unrecoverable failure.

## 4. Edge Cases & Security / RBAC Matrix
- **Unauthenticated / unauthorized user**: `_get_current_user` + `_require_studio_session_access` rejects with `401` / `403` / `404`.
- **Extra/unknown body fields**: `ConfigDict(extra="forbid")` rejects with `422`.
- **Empty notebook (0 cells)**: Returns immediate structured report (`verdict: "major_issues"`, `overall_score: 0`, critical issue noting notebook has no cells) without wasting an LLM call.
- **Cross-family model selection**:
  - Maps model names to families (`gemini`, `openai`, `qwen`, `llama`, `claude`, `gemma`).
  - Excludes `author_model`'s family when picking the preferred reviewer candidate from `llm_router` healthy models; falls back cleanly to the strongest available model if only one family is configured (`independent_family: false` disclosed transparently in the UI).
- **Clean-room run crashes on cell N**: Records the exact error in `fresh_run.failures`, continues executing remaining cells (capped at 45s/cell) so the reviewer sees *all* reproducibility failures in one pass.
- **Malformed/truncated LLM JSON**: Safely parsed with `_parse_llm_json_dict`; falls back to a transparent warning report rather than crashing the SSE stream.

## 5. Observability (`[SecondOpinion]`)
Logger: `logging.getLogger("lecturescribe.second_opinion")`
- `INFO`: `state=started`, `state=fresh_run_complete`, `state=reviewer_selected`, `state=completed` with `request_id`, `session_id`, `course_name`, `reviewer_model`, `verdict`, `issues_count`, `ms`.
- `WARNING`/`EXCEPTION`: `state=fresh_run_cell_failed`, `state=json_parse_fallback`, `state=failed`.

## 6. Verification Plan
- **Backend**:
  - `py_compile` on `backend/notebook_second_opinion_service.py`, `backend/database.py`, and `backend/main.py`.
  - Unit tests (`backend/tests/test_notebook_second_opinion.py`):
    - Cross-family reviewer selection (`gemini` author -> selects non-gemini reviewer; manual override respected; single-family fallback sets `independent_family=False`).
    - Happy path SSE stream (`step` + `done` with parsed `rubric_checklist`, `issues`, `version`, `audit_id`, `created_at`, and persisted `history`).
    - Fresh kernel re-run path (restarts kernel, runs code cells, captures a failing cell in `fresh_run.failures`, emits `notebook_update`).
    - Empty notebook boundary case.
    - Versioned history persistence (monotonic `v1 -> v2`, cap at 25 versions, `GET .../second-opinion/history` returns persisted versions).
    - Negative validation/RBAC tests (`422` extra field, `403` unauthorized session access on both `POST .../stream` and `GET .../history`).
- **Frontend**:
  - Vitest tests (`frontend/src/components/course/__tests__/NotebookSecondOpinionModal.test.jsx`):
    - Renders verdict, score, independent reviewer badge, rubric checklist, and severity-grouped issues.
    - Switches between persisted versions (`v1` vs `v2`), displays score delta (`+10 vs v1`), and copies the currently selected version as Markdown.
    - Triggers `onJumpToCell(cellId)` and `onFixIssues(issues)` cleanly.
    - Toggles `fresh_kernel_rerun` and calls `onRunAudit` with updated options.

## 7. Versioned Audit Persistence (Postgres + API + UI)

### Database Schema (Backward-Compatible Neon Postgres DDL)
```sql
ALTER TABLE lecturescribe_course_assignments
ADD COLUMN IF NOT EXISTS second_opinion_history JSONB DEFAULT '[]'::jsonb;
```
Each element in `second_opinion_history` is a self-contained versioned audit snapshot (capped to the latest 25 versions):
- `version`: `int` (monotonic 1-based: `1, 2, 3, ...`)
- `audit_id`: `str` (`audit_<8hex>`)
- `created_at`: ISO-8601 UTC timestamp
- `cell_count`: `int` (notebook cell count at audit time)
- All fields of the Second Opinion report (`verdict`, `overall_score`, `summary`, `reviewer_model`, `author_model`, `independent_family`, `fresh_run`, `rubric_checklist`, `issues`, `strengths`, `response_time_ms`, `request_id`).

### History API Contract
- `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/second-opinion/history`
  - Auth/RBAC: `_get_current_user` + `_require_studio_session_access(clean_course, clean_sid, current_user)`.
  - Response: `{"history": [v1, v2, ...], "latest": vN | null, "total_versions": N}`.
- `POST .../notebook/second-opinion/stream` `done` frame now includes `"report": versioned_report` (with `version`, `audit_id`, `created_at`) and `"history": [...]`.

### UI Version Switcher
- On modal open (or session change), `useNotebookSecondOpinion` fetches `GET .../second-opinion/history` and automatically displays the latest persisted audit (`vN`) even across page refreshes.
- Modal shows a compact **Version Selector** (`v2 (Latest) · 94/100`, `v1 · 84/100`) and a **score delta chip** (e.g., `+10 vs v1`) so the user can track improvement after Co-Pilot fixes.
- **Copy Audit** copies the currently viewed version (including its version header `v2`).

