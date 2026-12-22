# Assignment Studio: Multi-PDF Upload & Optional Problem Statement Design

## 1. Goals & Non-Goals

### Goals
- Make the **Problem Statement / Prompt** field optional in the Assignment Studio setup form whenever at least one PDF/document is attached.
- Allow students and tutors to upload **multiple PDFs** (and `.docx`/`.pptx`/`.md`/`.txt`) directly in the Assignment Studio setup screen across two clear slots:
  - **Question / Assignment PDF(s)** (`question_files`) — one or more PDFs containing the assignment questions, rubric, or instructions.
  - **Sample / Reference PDF(s)** (`sample_files`) — optional one or more PDFs containing sample solutions, templates, or formatting exemplars.
- **Reuse the existing Notebook Workspace Files infrastructure** (`colab_kernel_service.py`, `slide_parser.py`, `/notebook/files` endpoints, and `WorkspaceFileViewerModal.jsx`) so uploaded files are:
  - Persisted in the session workspace and backed up to GCS (`upload_session_file`),
  - Rehydrated automatically on restart (`rehydrate_session_files_from_gcs`),
  - Viewable inline inside Assignment Studio via `WorkspaceFileViewerModal` and uploadable/removable mid-session,
  - Grounded automatically in initial scoping (`start_studio_session`), follow-up chat (`studio_chat_turn`), and draft generation (`generate_draft`).
- Keep the initial user chat bubble concise (showing user instructions + attached filenames rather than raw extracted PDF text).
- Keep existing JSON `POST /api/course/{course_name}/assignments/studio/start` 100% backward-compatible.

### Non-Goals
- No Neon Postgres schema migration (reuses `lecturescribe_course_assignments.problem_statement` and `chat_history` plus existing session workspace + GCS file storage).
- No OCR for scanned image-only PDFs beyond existing `slide_parser.parse_slide_document` / `pypdf` extraction.
- No changes to the separate tutor-only `/assignments/upload` auto-solver pipeline.

---

## 2. Reuse & Layer Boundaries

- **Existing Notebook Workspace Infrastructure (Reused Directly)**:
  - `backend/colab_kernel_service.py`: `upload_session_file`, `list_session_files`, `rehydrate_session_files_from_gcs`, `get_dataset_schema_context`, `_preview_workspace_document_file`.
  - `backend/slide_parser.py`: `parse_slide_document` + `format_slides_for_llm` (canonical PDF/PPTX parser per `AGENTS.md`).
  - `backend/main.py`: existing `/api/course/{course_name}/assignments/studio/{session_id}/notebook/files` (`GET`/`POST`/`DELETE`/preview/download) already enforce `_require_studio_session_access` for **all** studio sessions (not just notebooks).
  - `frontend/src/components/course/WorkspaceFileViewerModal.jsx`: embedded PDF viewer + extracted text + table preview modal.
- **Route layer (`backend/main.py`)**:
  - Keep `POST /api/course/{course_name}/assignments/studio/start` unchanged (strict Pydantic `StudioStartRequest` with `ConfigDict(extra="forbid")`).
  - Add `POST /api/course/{course_name}/assignments/studio/start-with-files` (`multipart/form-data`) using existing `_get_current_user`, `_is_course_tutor`, `_sanitize_safe_filename`, `_read_upload_sync_bounded`, and `MAX_PDF_UPLOAD_BYTES`.
- **Service layer (`backend/assignment_studio_service.py`)**:
  - Add small helpers (`<= 50` lines each):
    - `_ingest_studio_uploaded_files(session_id, course_name, question_files_data, sample_files_data)` — saves each file via `upload_session_file` and extracts bounded text via `parse_slide_document` + `format_slides_for_llm` (for `.pdf`/`.pptx`) or UTF-8/DOCX extraction.
    - `_build_studio_prompt_from_documents(prompt, question_docs, sample_docs)` — returns `(composite_problem_statement, user_chat_summary, derived_title)`.
  - Extend `start_studio_session(...)` with optional `question_files_data` and `sample_files_data` (default `None`).
  - Remove the `is_notebook` gate on workspace file injection in `generate_draft` (`if session_id:` instead of `if is_notebook and session_id:`) so non-notebook Studio drafts also ground on workspace files uploaded either at start or mid-session.
  - Instruct the Co-Pilot system prompt to follow Sample/Reference PDFs as style/structure exemplars while solving the Question PDFs.
- **Frontend (`frontend/src/components/course/`)**:
  - Create `StudioPdfUploadSection.jsx` (`<= 200` lines) for selecting, listing, and removing Question PDFs and Sample/Reference PDFs in the setup form (MUI v7 compliant, explicit labels, `aria-label` on icon buttons).
  - Update `AssignmentStudio.jsx`:
    - Setup form: make `Problem Statement / Instructions` optional when at least one PDF is attached; submit `FormData` to `/studio/start-with-files` when files are attached, else JSON to `/studio/start`.
    - Active Studio top bar: add a `Files (N)` toggle button + collapsible workspace files drawer + `WorkspaceFileViewerModal` reusing the existing `/notebook/files` endpoints so users can inspect or upload more PDFs mid-session.

---

## 3. Data & Request Flow

```mermaid
flowchart LR
  UI["AssignmentStudio Setup Form<br/>(Optional Prompt + Question PDFs + Sample PDFs)"]
  UI -->|No files| JSON["POST /studio/start<br/>(application/json)"]
  UI -->|Files attached| MP["POST /studio/start-with-files<br/>(multipart/form-data)"]
  MP --> VAL["Validate .pdf, size <= MAX_PDF_UPLOAD_BYTES,<br/>max 10 files, prompt or files present"]
  VAL --> WS["colab_kernel_service.upload_session_file()<br/>(Workspace + GCS backup)"]
  WS --> EXT["slide_parser.parse_slide_document()<br/>+ format_slides_for_llm()"]
  EXT --> COMP["Compose problem_statement<br/>+ concise chat summary + derived title"]
  JSON --> SVC["start_studio_session()"]
  COMP --> SVC
  SVC --> DB["create_studio_assignment()"]
  DB --> ACTIVE["Active Studio + Files Drawer<br/>(reuses /notebook/files & WorkspaceFileViewerModal)"]
```

---

## 4. API Contract

### New Endpoint: `POST /api/course/{course_name}/assignments/studio/start-with-files`
- **Auth**: `Depends(_get_current_user)` (same access policy as `/studio/start`).
- **Content-Type**: `multipart/form-data`
- **Fields**:
  - `question_files`: `List[UploadFile]` (optional, repeatable, `.pdf` only)
  - `sample_files`: `List[UploadFile]` (optional, repeatable, `.pdf` only)
  - `prompt`: `Optional[str]` (`Form`, max 50,000 chars)
  - `title`: `Optional[str]` (`Form`, max 300 chars)
  - `model_name`: `Optional[str]` (`Form`, max 120 chars)
- **Limits & Validation**:
  - Must provide non-empty `prompt` OR at least one PDF (`question_files` or `sample_files`), else `400`.
  - Maximum **10 PDFs** total per request, else `400`.
  - Every file must end with `.pdf` (case-insensitive after `_sanitize_safe_filename`), else `400`.
  - Each file bounded by `MAX_PDF_UPLOAD_BYTES` via `_read_upload_sync_bounded`; empty/tiny files (`< 10` bytes) rejected with `400`.
  - Extracted text capped at `20,000` chars per PDF and `60,000` chars total.
- **Response**: Identical JSON shape to `POST /api/course/{course_name}/assignments/studio/start`, plus `workspace_files: list` (from `list_session_files`).

---

## 5. Edge Cases, Security & Observability

| Scenario | Expected Behavior |
|---|---|
| Unauthenticated request to `/studio/start-with-files` | `401 Unauthorized` |
| Empty prompt + no PDFs | `400 Bad Request` |
| Non-PDF file (e.g. `.exe`, `.txt`, `.html`) | `400 Bad Request` |
| More than 10 PDFs uploaded | `400 Bad Request` |
| Empty / unreadable PDF (`< 10` bytes) | `400 Bad Request` |
| Duplicate filenames across Question & Sample PDFs | Disambiguated safely (e.g. `sample_<name>`) so `upload_session_file` never overwrites |
| Prompt omitted, 1+ Question PDFs + 1+ Sample PDFs | `200 OK`; files persisted in workspace + GCS; title derived from first question PDF; `problem_statement` separates Question vs Sample sections; chat bubble shows concise attachment summary |
| Mid-session file upload or preview in Assignment Studio | Reuses `/notebook/files` endpoints + `_require_studio_session_access` + `WorkspaceFileViewerModal`; `generate_draft` & `studio_chat_turn` read them via `get_dataset_schema_context` |

### Logging (`[Studio Start]`)
- `logger.info("[Studio Start] state=starting_with_files course=%s role=%s question_pdfs=%s sample_pdfs=%s has_prompt=%s model=%s", ...)`
- `logger.warning("[Studio Start] state=validation_failed course=%s reason=%s", ...)`
- `logger.exception("[Studio Start] state=pdf_extract_failed session_id=%s filename=%s error=%s", ...)`

---

## 6. Verification Plan
- **Backend**:
  - `.venv/bin/python -m py_compile backend/main.py backend/assignment_studio_service.py`
  - `.venv/bin/pytest backend/tests/test_assignment_studio.py backend/tests/test_assignment_security_rbac.py -q`
  - New tests covering: (a) question + sample PDFs with empty prompt (and workspace file persistence), (b) prompt + PDFs combined, (c) `generate_draft` injecting workspace files for non-notebook studio sessions, (d) empty prompt + no PDFs (`400`), (e) non-PDF rejection (`400`), (f) >10 files rejection (`400`), (g) unauthenticated `401`.
- **Frontend**:
  - `npx vitest run src/components/course/__tests__/AssignmentStudio.test.jsx`
  - New tests covering: attaching question & sample PDFs enables Launch without problem statement, sends `FormData` to `/studio/start-with-files`, removing attached files disables Launch when prompt is empty, and Files drawer in active Studio lists/previews workspace files.
