# Design Doc: Notebook-to-Academic-Report Generator (PDF & Markdown)

## 1. Goals & Problem Statement
Academic ML/data-science assignments (e.g., DermaMNIST Case Study Assignment 1) commonly require **two deliverables** from the same notebook session:
1. An executable Jupyter/Colab notebook (`.ipynb`).
2. A structured **3–4 page academic report (PDF)** containing Methodology, Experiments & Results (quoting real execution metrics), Explainability/Visualizations (embedding actual Matplotlib/Grad-CAM PNG outputs), Discussion, and **Appendix-A** (exact GenAI tool/model version and user prompts used).

Currently, `Export PDF` in `LectureScribeNotebook.jsx` invokes `compile_studio_pdf`, which dumps raw notebook cells (`render_notebook_to_html`) rather than synthesizing an academic report.

### Non-Goals
- No new database tables or schema migrations (report PDF reuses existing `pdf_blob_name` / GCS upload + download path, or returns a dedicated report PDF download).
- No server restarts or Vite config changes.

---

## 2. Reuse of Existing Primitives
- **LLM routing**: `backend/assignment_studio_service.py::_call_studio_llm` with `TaskType.ASSIGNMENT` (now hardened against `flash-lite` downgrade).
- **Brief & history extraction**: `_extract_pinned_assignment_brief(session_id, ...)` and `db_manager.get_assignment_by_id(session_id)` (`chat_history`, `notebook_json`, `selected_model`).
- **Academic HTML & PDF compilation**: `render_academic_document_to_html(...)` + WeasyPrint (`safe_weasyprint_url_fetcher`) + ReportLab fallback + `gcs_storage_service.upload_bytes(...)`.
- **Auth & RBAC**: `_get_current_user` + `_require_studio_session_access(clean_course, session_id, current_user)` in `backend/main.py`.
- **Frontend**: `LectureScribeNotebook.jsx` File menu & toolbar + MUI v7 `Dialog` (`slotProps={{ paper: ... }}`) for previewing/editing/downloading the generated report.

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    U[User clicks Generate Report] --> FE[LectureScribeNotebook.jsx]
    FE -->|POST /notebook/generate-report| API[backend/main.py]
    API -->|RBAC check| SVC[generate_studio_notebook_report]
    SVC --> EXT[Extract cells, stdout metrics,<br/>PNG figures fig_1..fig_N,<br/>pinned brief & chat_history]
    EXT --> LLM[_call_studio_llm TaskType.ASSIGNMENT<br/>synthesize Markdown + figure://fig_N refs]
    LLM --> APP[Deterministic Appendix-A builder<br/>exact models + user prompts from chat_history]
    APP --> HTML[render_academic_document_to_html<br/>inline base64 figures + LaTeX math]
    HTML --> PDF[WeasyPrint -> PDF bytes + GCS upload]
    PDF --> FE
    FE --> MODAL[Report Preview Modal<br/>Copy/Download .md & Download .pdf]
```

---

## 4. API & Data Contracts

### New Endpoint: `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/generate-report`
- **Auth / RBAC**: `Depends(_get_current_user)` + `_require_studio_session_access(clean_course, session_id, current_user)`.
- **Request Body (`ColabGenerateReportRequest`, Pydantic v2 `extra="forbid"`)**:
  ```json
  {
    "title": "Case Study Assignment 1 Report",
    "author": "Student Name",
    "target_pages": "3-4",
    "include_appendix_a": true,
    "notebook_json": { "cells": [...] }
  }
  ```
  - `title`, `author`, `target_pages`, `notebook_json` are all optional (defaults pulled from DB session record).
- **Response (`200 OK`)**:
  ```json
  {
    "status": "success",
    "session_id": "asgn_studio_nb_...",
    "title": "Case Study Assignment 1 Report",
    "report_markdown": "# ...",
    "figures_embedded": 4,
    "executed_cells_count": 8,
    "has_execution_outputs": true,
    "pdf_base64": "JVBERi0xL...",
    "pdf_filename": "Case_Study_Assignment_1_Report.pdf",
    "model_used": "gemini-4-carbon",
    "response_time_ms": 6420
  }
  ```
  - Returning `pdf_base64` (plus optionally persisting to GCS when available) guarantees instant client-side Blob download without overwriting the raw notebook's `pdf_blob_name` or failing when GCS is disabled locally.

### Dedicated Service Module / Functions
- Isolate report extraction, Appendix-A assembly, figure embedding, and PDF rendering into `backend/notebook_report_service.py` (keeping `backend/main.py` thin and each function ≤ 50 lines):
  - `extract_notebook_report_evidence(notebook_json)` → structured cell summaries, real stdout/text metrics, and ordered figure catalog `{"fig_1": {"b64": ..., "cell_index": ..., "context": ...}}`.
  - `build_appendix_a_markdown(chat_history, model_used)` → deterministic Appendix-A listing actual GenAI tool/model versions and exact user prompts from `chat_history` (never hallucinated by the LLM).
  - `generate_studio_notebook_report(...)` → orchestrates extraction, LLM synthesis, Appendix-A append, HTML rendering with inline base64 `<figure>` blocks, WeasyPrint PDF compilation, and structured `[NotebookReport]` logging.
- Extend `render_academic_document_to_html(..., figures: Optional[Dict[str, str]] = None)` to render `![Caption](figure://fig_N)` lines into `<figure class="academic-figure"><img src="data:image/png;base64,..." /><figcaption>Caption</figcaption></figure>` (strict allowlist: only keys in `figures`, base64-only, HTML-escaped caption).

---

## 5. Edge Cases & Safeguards
1. **Unexecuted notebook (`executed_cells_count == 0`)**: Still generates the report structure + Methodology + Appendix-A, explicitly marks result tables with `[Pending execution — run notebook cells to populate metrics]`, and returns `has_execution_outputs: false` so the UI shows a non-blocking warning banner suggesting **Run All** first.
2. **Large number of figures**: Cap embedded figures at 8 (preferring last/evaluation/Grad-CAM figures + representative dataset figures) so the PDF stays within 3–4 pages and payload stays bounded.
3. **SSRF / XSS safety**: `figure://fig_N` only resolves against the in-memory `figures` dict extracted from `notebook_json`; external URLs are never fetched by WeasyPrint (`safe_weasyprint_url_fetcher`). Captions are `html.escape()`d.
4. **RBAC**: Unauthorized users / cross-session access rejected with `403` / `404` via `_require_studio_session_access`.
5. **Observability**: Structured `[NotebookReport]` logs at `info` (`state=start`, `state=llm_done`, `state=pdf_done`) and `warning`/`exception` on WeasyPrint fallback or failure.

---

## 6. Verification Plan
- **Backend unit tests** (`backend/tests/test_notebook_report.py`):
  - Evidence extraction pulls stdout metrics + `image/png` figures into `fig_1..fig_N`.
  - Deterministic `build_appendix_a_markdown` includes exact user prompts and model names from `chat_history`.
  - `render_academic_document_to_html` resolves `![Caption](figure://fig_1)` into `<figure>` with `data:image/png;base64,...` and ignores unknown/arbitrary URLs.
  - Endpoint `POST .../notebook/generate-report` returns valid PDF bytes (`%PDF-`) and enforces `403` on unauthorized access.
- **Frontend**: Add **Generate Report (PDF)** to `LectureScribeNotebook.jsx` File menu + toolbar and a dedicated presentational `NotebookReportModal.jsx` (≤ 200 lines, MUI v7 `slotProps`, explicit `aria-label`s) to preview Markdown, download `.pdf`, or download `.md`, plus a focused Vitest test.


---

## 7. DB Persistence for Edited Reports (Revision)
### Schema Change (Backward-Compatible Neon DDL)
- Add nullable column to `lecturescribe_course_assignments` in `backend/database.py`:
  ```sql
  ALTER TABLE lecturescribe_course_assignments ADD COLUMN IF NOT EXISTS report_markdown TEXT DEFAULT NULL;
  ```
- Extend `db_manager.update_studio_session(..., report_markdown: Optional[str] = None)` and `get_assignment_by_id` to persist and return `report_markdown`.

### Save & Reload Flow
1. `generate_studio_notebook_report` saves the newly generated `report_markdown` to `lecturescribe_course_assignments.report_markdown`.
2. `compile_edited_notebook_report_pdf` persists the user's edited `report_markdown` to `lecturescribe_course_assignments.report_markdown` before returning the compiled PDF.
3. New lightweight save endpoint `PUT /api/course/{course_name}/assignments/studio/{session_id}/notebook/report` (`ColabSaveReportRequest`, `extra="forbid"`, RBAC-protected) persists in-place edits directly (triggered by a **Save** button and debounced auto-save in `NotebookReportModal.jsx`).
4. Opening **Generate Report** when `report_markdown` already exists on the loaded session opens the saved report immediately (with figures extracted from `notebook_json`), without burning an LLM call unless the user explicitly clicks **Regenerate**.
