# Workspace Document Reading (AI) & In-Notebook File Viewer Design

## 1. Goals
1. **AI Workspace Document Grounding**: Enable Notebook Co-Pilot, Notebook Agent, Cell Assist, and Assignment Studio AI to read uploaded `.pdf`, `.pptx`, and `.docx` workspace files (fixing request `46121c0f4825492a9e4f7f075403b438`, where `Assignment_10.pdf` was listed by filename/size only with zero extracted text).
2. **In-Notebook Assignment, Note & Dataset Viewer**: Give students a one-click modal viewer directly from the Notebook Workspace Files drawer to inspect:
   - **PDFs** (embedded browser PDF viewer via authenticated Blob URL + toggleable Extracted Text / AI View),
   - **Docs & Notes** (`.md` rendered with GFM/LaTeX math, `.txt`/`.py`/`.json`/`.yaml`/`.docx`/`.pptx` formatted text/code viewer with Copy),
   - **Datasets** (`.csv`, `.tsv`, `.xlsx`/`.xls` rendered as a sticky-header scrollable table with row/column counts and quick search filter),
   - **Images** (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif` via authenticated Blob URL).
3. **Auth-Safe Downloads & Restart Resilience**: Fix raw `<a href>` file downloads to use authenticated `fetch` + Blob download, and rehydrate GCS-backed workspace files before AI context assembly.

---

## 2. Reuse & Existing Primitives
- **Document parsing**: Reuse `backend.slide_parser.parse_slide_document` + `format_slides_for_llm` for `.pdf` and `.pptx` (canonical project parser per `AGENTS.md`). Add lightweight stdlib `zipfile` + `xml.etree.ElementTree` extraction for `.docx` (`word/document.xml`) with zero new dependencies.
- **Workspace storage & containment**: Reuse `_resolve_contained_workspace_path`, `list_session_files`, `get_session_file_bytes`, and `rehydrate_session_files_from_gcs` in [colab_kernel_service.py](file:///home/dipes/projects/lecturescribe/backend/colab_kernel_service.py).
- **RBAC**: Reuse `_get_current_user` and `_require_studio_session_access(clean_course, session_id, current_user)` in [main.py](file:///home/dipes/projects/lecturescribe/backend/main.py).
- **Frontend Markdown & UI**: Reuse `ReactMarkdown` + `remarkGfm` + `remarkMath` + `rehypeKatex` + `sanitizeMarkdownMath` (same stack as [NotebookReportModal.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/NotebookReportModal.jsx)) and MUI v7 `Dialog` / `Table` primitives.

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    U[User in LectureScribe Notebook] -->|Upload / Click File| UI[ColabNotebookEditor Files Drawer]
    UI -->|Open Preview| Hook[useWorkspaceFilePreview Hook]
    Hook -->|GET .../files/name/preview| API_P[FastAPI Preview Endpoint]
    Hook -->|GET .../files/name?inline=true| API_B[FastAPI File Bytes Endpoint]
    API_P --> RBAC[_require_studio_session_access]
    API_B --> RBAC
    RBAC --> SVC[colab_kernel_service]
    SVC -->|PDF / PPTX| SP[slide_parser.parse_slide_document]
    SVC -->|DOCX| DOCX[stdlib zipfile + ElementTree]
    SVC -->|CSV / TSV / XLSX| TBL[preview_workspace_file]
    Hook --> Modal[WorkspaceFileViewerModal]

    U -->|Ask AI to read PDF| Chat[colab_notebook_chat / notebook_agent]
    Chat -->|1. rehydrate_session_files_from_gcs| GCS[(GCS Backup)]
    Chat -->|2. get_dataset_schema_context| SVC
    SVC -->|Cached text + doc previews| Chat
```

---

## 4. API & Service Contracts

### 4.1 Enhanced `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/files/{filename}`
- **Query param**: `inline: bool = Query(default=False)` (backward-compatible default `False`).
- **RBAC**: `_get_current_user` + `_require_studio_session_access`.
- **Behavior**:
  - When `inline=False`: preserves existing `application/octet-stream` + `Content-Disposition: attachment; filename="..."`.
  - When `inline=True`: resolves safe MIME type (`application/pdf`, `image/png`, `image/jpeg`, `image/webp`, `image/gif`, `text/plain; charset=utf-8`, `text/csv; charset=utf-8`), sets `Content-Disposition: inline; filename="..."` and `X-Content-Type-Options: nosniff`.
  - **XSS guard**: `.html`, `.htm`, `.svg`, `.js` are NEVER served as executable inline HTML/SVG; they are served as `text/plain; charset=utf-8` when `inline=True`.

### 4.2 New `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/files/{filename}/preview`
- **RBAC**: `_get_current_user` + `_require_studio_session_access`.
- **Query params**: `max_rows: int = Query(default=100, ge=1, le=200)`.
- **Response JSON**:
  ```json
  {
    "status": "success",
    "filename": "Assignment_10.pdf",
    "extension": ".pdf",
    "size_bytes": 68887,
    "kind": "pdf | table | markdown | text | document | image | binary",
    "page_count": 1,
    "has_text_layer": true,
    "content": "extracted text or markdown/code content",
    "columns": ["A", "B", "C", "D", "E"],
    "rows": [["51.2", "72.0", "..."]],
    "total_rows": 200,
    "truncated": false
  }
  ```
  (Type-specific fields are populated according to `kind`; all error paths return `400` for invalid path/symlink, `403` for unauthorized session, `404` for missing file.)

### 4.3 Service Layer (`backend/colab_kernel_service.py`)
- `_preview_workspace_document_file(filepath: str, max_chars: int = 12000) -> Optional[str]`
  - Supports `.pdf`, `.pptx`, `.docx`.
  - Bounded in-memory cache keyed by `(filepath, mtime_ns, size_bytes, max_chars)` (max 128 entries).
  - Returns explicit diagnostic string when a `.pdf`/`.pptx`/`.docx` has 0 extractable chars (e.g. scanned/encrypted PDF).
- `get_dataset_schema_context(session_id: str) -> str`
  - Preserves 1-argument signature (keeps all existing test mocks compatible).
  - Increases `MAX_TOTAL_WORKSPACE_CONTEXT_CHARS` from `16000` to `24000` and includes `#### Workspace Document Content: \`{fname}\`` blocks for `.pdf`/`.pptx`/`.docx`.
- `get_workspace_file_preview(session_id: str, course_name: str, filename: str, max_rows: int = 100) -> Optional[Dict[str, Any]]`
  - Rehydrates from GCS if missing locally, validates path containment, and returns the structured preview dict.

---

## 5. Edge Cases & Security
- **Path traversal & symlinks**: All file reads go through `_resolve_contained_workspace_path(work_dir, filename)`.
- **Scanned / image-only or encrypted PDFs**: AI receives an explicit diagnostic marker instead of hallucinating; UI still renders the embedded PDF via `<iframe>` while showing a clear notice in the "Extracted Text" tab.
- **Large files**: CSV/TSV/XLSX preview caps at `max_rows` (default 100, max 200) and `40` columns; text/code/markdown preview caps at `100,000` chars with `truncated: true` banner; PDF inline Blob fetch only happens when the user opens the viewer.
- **Memory leaks in browser**: `useWorkspaceFilePreview` revokes any created `URL.createObjectURL` blob URL on file change or unmount and cancels stale requests with `AbortController`.
- **XSS prevention**: HTML/SVG files are never rendered via raw `iframe` MIME execution; Markdown uses `ReactMarkdown` (safe AST rendering without `rehype-raw`).
- **RBAC**: Both `GET .../files/{filename}` and `GET .../files/{filename}/preview` enforce `_require_studio_session_access`, with negative `403`/`404` tests.

---

## 6. Verification Plan
- **Backend**:
  - `.venv/bin/python -m py_compile backend/colab_kernel_service.py backend/assignment_studio_service.py backend/notebook_agent_service.py backend/main.py`
  - `.venv/bin/pytest backend/tests/test_colab_studio.py backend/tests/test_colab_notebook_chat.py backend/tests/test_assignment_security_rbac.py backend/tests/test_parsers_and_utilities.py -q`
  - Verify `get_dataset_schema_context("asgn_studio_nb_1e4da4cc4719")` returns full text of `Assignment_10.pdf` + `hypothesis_testing_assignment.csv` schema.
- **Frontend**:
  - `cd frontend && npx vitest run src/components/course/__tests__/ColabNotebookEditor.test.jsx src/components/course/__tests__/WorkspaceFileViewerModal.test.jsx`
