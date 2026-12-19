# Run All: Live-Output Markdown Sync Design

## 1. Goals
Ensure that clicking **Run All** in LectureScribe Notebook not only executes every Python code cell top-to-bottom, but also keeps **output-dependent Markdown cells** (interpretations, normality comments, summary tables, Q8 comparisons) accurate and synchronized with the latest executed kernel outputs.

## 2. Reuse & Existing Primitives
- Reuse `handleRunAll`, `cellsRef`, `commitCells`, and `RunAllProgressBanner` in [ColabNotebookEditor.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/ColabNotebookEditor.jsx).
- Reuse `_summarize_cell_outputs`, `_call_studio_llm`, and `_get_cached_notebook_course_context` in [assignment_studio_service.py](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py).
- Reuse `_get_current_user` and `_require_studio_session_access` in [main.py](file:///home/dipes/projects/lecturescribe/backend/main.py).

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    RA[Run All in ColabNotebookEditor] -->|1. Execute all Python cells| K[Colab Kernel]
    K -->|All code cells ok| SYNC[POST .../notebook/sync-markdown]
    SYNC --> RBAC[_require_studio_session_access]
    RBAC --> SVC[sync_markdown_cells_with_outputs]
    SVC -->|Filter prose MD cells after code| LLM[Fast LLM JSON diff]
    LLM -->|Only stale/mismatched MD cells| RA
    RA -->|commitCells + RunAll summary| UI[Updated Notebook & Banner]
```

## 4. API Contract
### `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/sync-markdown`
- **Request (`ColabSyncMarkdownRequest`, `ConfigDict(extra="forbid")`)**:
  ```json
  {
    "cells": [{ "id": "cell_...", "cell_type": "code|markdown", "source": "...", "outputs": [...] }],
    "model_name": null
  }
  ```
- **Response (`200 OK`)**:
  ```json
  {
    "status": "success",
    "updates": [
      {
        "cell_index": 13,
        "cell_id": "cell_c2411d2c",
        "updated_source": "## 8. Comparison of Z-test and t-test\n...",
        "reason": "Updated Task 4 p-value from 0.042 to 0.038 to match latest execution."
      }
    ],
    "checked_count": 3,
    "updated_count": 1,
    "model_used": "gemini-3.8-flash",
    "response_time_ms": 1450,
    "request_id": "..."
  }
  ```

## 5. Edge Cases & Safety
- **Pure section headers**: Markdown cells that are only 1–2 heading lines (e.g. `## 5. Two Independent Samples`) or appear before the first code cell are skipped (`checked_count: 0` → 0ms, zero LLM call).
- **Stopped / errored Run All**: If any code cell fails or the user cancels Run All, Markdown sync does NOT run (avoiding syncing against incomplete/broken outputs).
- **Fail-open**: If `/sync-markdown` fails, times out, or returns non-200, Run All still succeeds with all Python cell outputs intact.
- **No-op preservation**: Already-accurate Markdown cells are left untouched (no gratuitous rewrites).
- **RBAC**: Enforces `_require_studio_session_access` with negative `403` test.

## 6. Verification Plan
- **Backend**: `py_compile` + `pytest backend/tests/test_notebook_style_checker.py -q` (testing pure-heading skip, stale-number update, fail-open, and `403` RBAC).
- **Frontend**: `npx vitest run src/components/course/__tests__/ColabNotebookEditor.test.jsx` (testing Run All executes code cells and applies synced Markdown updates).
