# Notebook AI-Signal & Course-Alignment Style Checker Design

## 1. Goals
Give students a transparent, actionable **AI-Signal / Naturalness Checker** for their Jupyter notebook (code + Markdown cells) grounded in their actual **course lectures and slides**:
1. Compute an explainable **Estimated AI-Signal Score (0–100%)** (`low` < 25, `moderate` 25–55, `high` > 55) decomposed into three pillars:
   - **Code Style (`code_score`)**: deterministic Python AST + static tells (tutorial narration comments, `===` print banners, emoji prints, over-engineered wrappers/docstrings, unused imports/chained aliases).
   - **Prose / Markdown (`prose_score`)**: AI cliché vocabulary density, boilerplate headers (`**Reasoning**:`, `**Conclusion**:`), bold-lead bullet overuse, em-dash density, and low sentence-length variation ("burstiness").
   - **Course Alignment (`course_alignment_score`)**: LLM critic pass comparing notebook imports, APIs, notation, and explanations against cached course lecture/slide context to flag out-of-syllabus libraries or style drift.
2. Pin every finding to a specific **`cell_id` + 0-based `cell_index`** (`#idx · cell_xxxxxxxx`) so the student can click to jump directly to the cell.
3. Provide two safe remediation actions:
   - **Quick Clean (Deterministic)**: strips safe static tells (tutorial fluff comments, decorative `===` banners, unused imports) without altering computation logic.
   - **Naturalize Cell (Course-Grounded Rewrite)**: rewrites a single flagged cell in natural student style using libraries/conventions covered in the course's lectures.

---

## 2. Reuse & Existing Primitives
- **Static AST inspection**: Reuse `_strip_magic_lines` and `_collect_cell_ast_symbols` from [notebook_hygiene.py](file:///home/dipes/projects/lecturescribe/backend/notebook_hygiene.py).
- **Course context**: Reuse `_get_cached_notebook_course_context(course_name, query)` from [assignment_studio_service.py](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py) (0ms on warm cache, fail-open when no lectures exist).
- **LLM routing**: Route the optional LLM critic & cell naturalizer via `llm_router.invoke_chat(task_type=TaskType.ASSIGNMENT, ...)` (strict JSON mode).
- **RBAC**: Reuse `_get_current_user` and `_require_studio_session_access(clean_course, session_id, current_user)` in [main.py](file:///home/dipes/projects/lecturescribe/backend/main.py).
- **Cell IDs**: Reuse persistent nbformat v4.5 `cell.id` (`#idx · cell_xxxxxxxx`) and `data-cell-id` attributes in [ColabNotebookEditor.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/ColabNotebookEditor.jsx).

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    UI[LectureScribeNotebook Toolbar] -->|POST .../notebook/style-check| API[FastAPI Endpoint]
    API --> RBAC[_require_studio_session_access]
    RBAC --> SVC[notebook_style_checker_service.py]
    SVC --> L1[Layer 1: Static AST + Prose Analyzer]
    L1 --> HYG[notebook_hygiene AST helpers]
    SVC -->|include_course_critic=true| CTX[_get_cached_notebook_course_context]
    CTX --> L2[Layer 2: LLM Course-Alignment Critic]
    L1 --> SCORE[Calibrated 0-100% Scorecard + Per-Cell Findings]
    L2 --> SCORE
    SCORE --> MODAL[NotebookStyleCheckModal]
    MODAL -->|Jump to cell_id| ED[ColabNotebookEditor]
    MODAL -->|Quick Clean / Naturalize Cell| API_FIX[POST .../notebook/style-fix]
```

---

## 4. API & Service Contracts

### 4.1 `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/style-check`
- **Request (`ColabStyleCheckRequest`, `ConfigDict(extra="forbid")`)**:
  ```json
  {
    "cells": [{ "id": "cell_9ac03195", "cell_type": "code", "source": "..." }],
    "include_course_critic": true,
    "model_name": null
  }
  ```
- **Response (`200 OK`)**:
  ```json
  {
    "status": "success",
    "overall_ai_score": 42,
    "risk_band": "moderate",
    "breakdown": {
      "code_score": 48,
      "prose_score": 35,
      "course_alignment_score": 40
    },
    "course_context_used": true,
    "summary": "2 code cells use decorative banners/tutorial comments and Cell #4 uses statsmodels.ztest instead of the lecture's numpy/scipy formula.",
    "findings": [
      {
        "cell_index": 4,
        "cell_id": "cell_cf210a0a",
        "cell_type": "code",
        "category": "course_alignment",
        "severity": "medium",
        "signal": "out_of_syllabus_import",
        "message": "Uses statsmodels.stats.weightstats.ztest; course lectures taught manual Z = (x_bar - mu0) / (sigma / sqrt(n)).",
        "auto_cleanable": false
      }
    ],
    "model_used": "gemini-3.8-flash",
    "response_time_ms": 1820,
    "request_id": "..."
  }
  ```

### 4.2 `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/style-fix`
- **Request (`ColabStyleFixRequest`, `ConfigDict(extra="forbid")`)**:
  ```json
  {
    "mode": "quick_clean | naturalize_cell",
    "cells": [...],
    "cell_index": 4,
    "cell_id": "cell_cf210a0a",
    "findings": [...],
    "model_name": null
  }
  ```
- **Behavior**:
  - `mode="quick_clean"`: Pure deterministic cleanup across all cells (strips `# Step N:` / tutorial narration comments, `print("====")` banners, unused imports via `notebook_hygiene`, without changing logic). Returns `{ status, updated_cells, changes_count }`.
  - `mode="naturalize_cell"`: Rewrites the single target cell (`cell_index`) in natural student voice aligned with cached course context. Returns `{ status, cell_index, cell_id, updated_source, explanation, model_used, request_id }`.

---

## 5. Edge Cases & Guardrails
- **Empty / tiny notebooks**: Returns `overall_ai_score: 0, risk_band: "low", findings: []` without calling the LLM.
- **No course lectures indexed yet**: `course_context_used: false`; Layer 2 falls back to general student-style naturalness review and notes that course context was unavailable rather than failing.
- **LLM failure / timeout**: Fail-open to Layer 1 deterministic scorecard (`course_context_used: false`, `llm_critic_skipped: true`) with structured `logger.warning`, never blocking the student with a 500.
- **Safety on Quick Clean**: Never deletes code statements, assignments, assertions, or plot calls — only strips standalone boilerplate comments, decorative divider `print()` lines, and AST-verified unused imports.
- **RBAC**: Both endpoints enforce `_get_current_user` + `_require_studio_session_access`, with negative `403` tests.
- **Honest UI framing**: Display clearly as *"Estimated AI-Signal Score (heuristic + course-fit analysis, not a formal plagiarism detector)"*.

---

## 6. Verification Plan
- **Backend**:
  - `.venv/bin/python -m py_compile backend/notebook_style_checker_service.py backend/main.py`
  - `.venv/bin/pytest backend/tests/test_notebook_style_checker.py backend/tests/test_assignment_security_rbac.py -q`
- **Frontend**:
  - `cd frontend && npx vitest run src/components/course/__tests__/NotebookStyleCheckModal.test.jsx src/components/course/__tests__/ColabNotebookEditor.test.jsx`
