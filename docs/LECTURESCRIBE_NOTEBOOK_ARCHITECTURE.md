# LectureScribe Notebook — Architecture, Features & Operations Guide

> **Scope:** Complete technical and functional documentation of LectureScribe's interactive Google Colab-style Notebook environment, persistent Python execution kernel, multi-turn AI Co-Pilot, `.ipynb` / PDF pipelines, and verification suite.

---

## 1. Overview

**LectureScribe Notebook** embeds an interactive Jupyter/Colab-style coding and data-science workspace directly inside every course's **Assignments** tab. Students and tutors can:
- Create blank notebooks, import existing `.ipynb` files, or open any assignment that generated a notebook directly in the interactive Notebook view.
- Write and execute Python cells (`Shift+Enter` / `Ctrl+Enter`) against a **persistent per-session Python kernel** with inline `stdout`/`stderr`, Pandas `display()` HTML tables, and Matplotlib PNG figures.
- Upload and inspect workspace datasets (CSV/JSON/etc.) with automatic schema detection.
- Collaborate with a **multi-turn Colab-style AI Co-Pilot** that sees all notebook cells, execution outputs, tracebacks, uploaded dataset schemas, and course lecture context — proposing structured `insert_markdown`, `insert_code`, and `replace_cell` actions with one-click **Insert**, **Insert & Run**, **Apply to Cell #N**, **Insert All**, and **Insert All & Run**.
- Export executed `.ipynb` notebooks (`nbformat v4`), generate formatted PDF reports, and submit directly to the course LMS.

---

## 2. System Architecture

```mermaid
flowchart TB
    subgraph FE["Frontend (React + MUI)"]
        CA["CourseAssignments.jsx (Assignments Tab + Open in Notebook)"]
        LSN["LectureScribeNotebook.jsx (Colab Shell, Menu, TOC, AI Chat Sidebar)"]
        CNE["ColabNotebookEditor.jsx (Cells, Outputs, SSE Stream, Files Drawer)"]
        CA --> LSN --> CNE
    end

    subgraph API["Backend API (FastAPI - backend/main.py)"]
        NBAPI["Notebook REST & SSE Endpoints (/assignments/studio/.../notebook/*)"]
        SVC["assignment_studio_service.py (colab_notebook_chat, cell_assist, compile_ipynb)"]
        SOLVER["assignment_service.py (generate_notebook_solution, execute_code_cells, HTML/PDF)"]
        KERN["colab_kernel_service.py (ColabKernelManager & Subprocess Worker)"]
        NBAPI --> SVC
        NBAPI --> KERN
        SVC --> SOLVER
    end

    subgraph INFRA["Storage, LLM & Telemetry"]
        PG["PostgreSQL (lecturescribe_course_assignments, lecturescribe_llm_audit_logs)"]
        GCS["Google Cloud Storage (.ipynb, .pdf, workspace datasets)"]
        LLM["LLMRouter (Gemini / Groq + llm_audit.py)"]
        RAG["Course Knowledge (Lecture Cues, Summaries, Slides)"]
    end

    CNE -- "HTTP / SSE" --> NBAPI
    LSN -- "POST /notebook/chat" --> NBAPI
    SVC --> LLM
    SVC --> RAG
    SVC --> PG
    SVC --> GCS
    KERN --> GCS
```

---

## 3. Frontend Components & User Flows

### 3.1 Assignments Tab Entry (`CourseAssignments.jsx` & `HomeView.jsx`)
- **Clean Tab Navigation**: Clicking the **Assignments** tab in [`HomeView.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/views/HomeView.jsx#L713-L716) increments `assignmentsResetSignal` and resets any open Studio/Notebook session so the user always lands on the Assignments overview page ([`CourseAssignments.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/CourseAssignments.jsx#L92-L105)).
- **Universal "Open in Notebook" Discovery**: Any assignment card with `has_notebook`, `notebook_blob_name`, `notebook_json`, `asgn_studio_nb_*` ID, or fenced Python code in `draft_markdown` surfaces an **Open in Notebook** button alongside **Open in Studio** (for Studio sessions) and **Download .ipynb** ([`CourseAssignments.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/CourseAssignments.jsx#L1090-L1178)).

### 3.2 Notebook Workspace Shell (`LectureScribeNotebook.jsx`)
Located at [`frontend/src/components/course/LectureScribeNotebook.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/LectureScribeNotebook.jsx):
- **Colab Dark Top Bar & Menus**: Editable `.ipynb` filename, `File` (New, Import `.ipynb`, Download `.ipynb`, Download PDF, Submit to LMS), `Edit`, `Insert` (`+Code`, `+Markdown`), and `Runtime` (`Run All`, `Interrupt`, `Restart Kernel`, `Clear Outputs`).
- **Collapsible Table of Contents (Left)**: Automatically parses `# / ## / ###` headings from Markdown cells.
- **Multi-Turn Co-Pilot Sidebar (Right)**:
  - Sends `{ message, chat_history, cells }` to `POST /notebook/chat` (including execution outputs and error tracebacks).
  - Persists `chat_history` on the session via `PUT /notebook/state`.
  - Renders structured action cards:
    - Single action: **Insert into Notebook** / **Insert & Run**, **Insert Markdown Cell**, or **Apply to Cell #N** / **Apply & Run** (with green `"Applied"` confirmation state).
    - Multi-action replies (`>1` cell): Top batch bar with **Insert All (N cells)** and **Insert All & Run** (`handleApplyAllChatActions`).
  - Includes a **Clear AI Chat** button (`handleClearAiChat`) and starter prompt chips.

### 3.3 Interactive Cell Editor (`ColabNotebookEditor.jsx`)
Located at [`frontend/src/components/course/ColabNotebookEditor.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/ColabNotebookEditor.jsx):
- **Cell Controls**: Add/delete/reorder/copy code & Markdown cells, inline LaTeX math (`remark-math` + `rehype-katex`), Python syntax highlighting, line numbers, `Shift+Enter` / `Ctrl+Enter` execution, and inline **Fix with Co-Pilot** / **Explain** / **Undo** on errors.
- **Streaming Execution**: Uses `POST /execute-cell-stream` (SSE) with automatic fallback to `POST /execute-cell`, rendering incremental `stdout`/`stderr`, `execute_result`, sanitized `text/html` DataFrames (`DOMPurify`), and base64 `image/png` plots.
- **Imperative Ref API (`useImperativeHandle`)**: Exposes `runAll`, `addCell`, `addAndRunCell`, `replaceCell`, `replaceAndRunCell`, `applyActionsBatch`, `clearOutputs`, `restartKernel`, `interruptKernel`, `toggleFiles`, `flushSave`, `getNotebookJson`, `getMarkdown`, and `getCells` to `LectureScribeNotebook.jsx`.
- **Workspace Files Drawer**: Upload, preview columns, download, and delete datasets stored in the session workspace + GCS.

---

## 4. Backend API Reference

All routes are mounted in [`backend/main.py`](file:///home/dipes/projects/lecturescribe/backend/main.py) under `/api/course/{course_name}/assignments/studio`:

| Method & Path | Purpose |
| :--- | :--- |
| `POST .../notebook/new` | Create a blank standalone notebook session (`asgn_studio_nb_*`) |
| `GET .../{session_id}` | Load session metadata, `chat_history`, `draft_markdown`, and `notebook_json` (auto-hydrates from `notebook_blob_name` in GCS if `notebook_json` is null) |
| `PUT .../{session_id}/notebook/state` | Autosave `notebook_json`, `draft_markdown`, `title`, and `chat_history` |
| `POST .../{session_id}/execute-cell` | Synchronous single-cell execution in persistent kernel |
| `POST .../{session_id}/execute-cell-stream` | Streaming SSE cell execution |
| `POST .../{session_id}/kernel/restart` | Restart session kernel subprocess (clears RAM variables) |
| `POST .../{session_id}/kernel/interrupt` | Send `SIGINT` to interrupt a long-running cell |
| `GET .../{session_id}/kernel/status` | Kernel state (`stopped` / `idle` / `running`), `execution_count`, `idle_seconds` |
| `GET / POST / DELETE .../{session_id}/files` | List, upload, download, and delete workspace dataset files (synced to GCS) |
| `POST .../{session_id}/notebook/chat` | **Multi-turn Colab AI Co-Pilot** (`colab_notebook_chat`) |
| `POST .../{session_id}/notebook/cell-assist` | Single-cell inline actions (`fix`, `explain`, `visualize`, `optimize`, `generate`) |
| `POST .../{session_id}/notebook/import-ipynb` | Upload and parse an external `.ipynb` into the session |
| `POST .../{session_id}/compile-ipynb` | Parse Markdown/cells, execute all cells, build `nbformat v4`, upload to GCS |
| `POST .../{session_id}/notebook/submit-lms` | Submit finalized notebook to course LMS gradebook |

---

## 5. Persistent Python Kernel & Security Isolation

Implemented in [`backend/colab_kernel_service.py`](file:///home/dipes/projects/lecturescribe/backend/colab_kernel_service.py):
- **Session Persistence**: `ColabKernelManager` manages per-session `ColabKernelSession` subprocesses (`_sessions`) communicating over JSON-lines `stdin`/`stdout`, with automatic idle-TTL cleanup.
- **IPython-Compatible Runtime**:
  - Preprocesses `!shell` magics (including `!pip install` into a session-isolated `.ls_site_packages` directory), `%%writefile`, and `%matplotlib inline`.
  - Captures Matplotlib figures automatically (`MPLBACKEND=Agg`) as base64 `image/png` `display_data` outputs.
  - Provides `display(...)` supporting Pandas DataFrames (`_repr_html_()`), HTML, and plain text.
- **Strict Allowlist Secret Isolation (`_build_kernel_env`)**:
  - Uses an explicit **allowlist** (`_KERNEL_ALLOWED_ENV_KEYS`: `PATH`, `TMPDIR`, `LANG`, `LC_ALL`, `TZ`, `VIRTUAL_ENV`, `SSL_CERT_*`, BLAS/OMP thread vars) rather than a denylist.
  - Sets `HOME` and `MPLCONFIGDIR` inside the session's own `work_dir` and restricts `PYTHONPATH` to `.ls_site_packages`.
  - Guarantees `DATABASE_URL`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `PINECONE_API_KEY`, Redis/Algolia/GCS credentials, and any future secrets are **never** exposed to user Python code.
- **Dataset Schema Introspection (`get_dataset_schema_context`)**: Automatically scans uploaded CSV/TSV/JSON files in the session directory and summarizes filenames, shapes, columns, and sample rows for AI prompts.

---

## 6. Multi-Turn Colab AI Co-Pilot (`colab_notebook_chat`)

Implemented in [`backend/assignment_studio_service.py`](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py#L2213-L2400):
- **Full Context Assembly**:
  1. **Workspace datasets** (`get_dataset_schema_context(session_id)`)
  2. **Course lecture grounding** (`gather_course_knowledge(course_name, message)`)
  3. **All notebook cells (up to 40)** with 0-based `Cell N` index, cell type, source, and summarized execution outputs (`stdout`, `stderr`, `error` tracebacks, `execute_result`, and `[image/png chart rendered]`)
  4. **Conversation history** (last 12 turns including prior action summaries)
- **Fast Interactive Routing**: Defaults to `NOTEBOOK_CHAT_MODEL` (`gemini-3.8-flash`) with `max_tokens=16384` for fast responses without thinking-token truncation, falling back automatically across `LLMRouter` candidates.
- **Structured Output Contract**:
  ```json
  {
    "status": "success",
    "reply": "Markdown explanation or conceptual answer",
    "actions": [
      {
        "type": "insert_markdown | insert_code | replace_cell",
        "cell_index": 2,
        "title": "Short action label",
        "content": "Cell source (plain Python or Markdown)"
      }
    ]
  }
  ```
- **Presentation & ML Hygiene Standards**: Alternates Markdown headers with Code cells for multi-step labs, plots data early, uses `display(pd.DataFrame(...))` for comparison tables, and applies `train_test_split`, `StandardScaler()`, and cross-validated regularization (`RidgeCV`/`LassoCV`).
- **LaTeX-Safe Parsing & Truncation Recovery**: Uses `safe_json_loads_with_latex` + `repair_latex_in_structure` so `\mu`, `\sigma`, `\sin`, `\alpha` stay intact; if an upstream model ever truncates JSON mid-stream, recovers `"reply"` cleanly instead of showing raw JSON syntax.
- **Full LLM Telemetry**: Every LLM attempt is recorded non-blockingly by [`backend/llm_audit.py`](file:///home/dipes/projects/lecturescribe/backend/llm_audit.py) and surfaced on `/llm-audit`.

---

## 7. `.ipynb` Compilation, Persistence & Export Pipelines

- **Studio Compilation (`compile_studio_ipynb`)**: Parses Markdown + fenced Python blocks (`parse_markdown_to_notebook_cells`), executes every code cell (`execute_code_cells`), builds `nbformat v4` (`build_ipynb_structure`), uploads `.ipynb` bytes to GCS (`upload_blob_bytes`), and updates PostgreSQL (`notebook_blob_name`, `notebook_json`).
- **Classic Solver (`generate_notebook_solution`)**: Generates student-style Python cells from uploaded assignment PDFs, executes them in the workspace, builds `nbformat v4`, renders HTML (`render_notebook_to_html`), and converts to PDF (`convert_html_to_pdf`).
- **Database Columns (`lecturescribe_course_assignments`)**: Stores `notebook_json` (`JSONB`), `notebook_blob_name`, `pdf_blob_name`, `draft_markdown`, and `chat_history` (`JSONB`). `get_course_assignments` returns a lightweight `has_notebook` boolean while `get_assignment_by_id` returns full `notebook_json` (with GCS `.ipynb` fallback in `get_studio_session_endpoint`).

---

## 8. Verification & Test Suite

| Test Suite | Command | What It Verifies |
| :--- | :--- | :--- |
| **Colab Studio & Kernel** | `./.venv/bin/pytest backend/tests/test_colab_studio.py -q` | Kernel execution, SSE streaming, state persistence, files drawer, all inline `cell-assist` actions, LMS submission |
| **Multi-Turn Notebook Chat & Hardening** | `./.venv/bin/pytest backend/tests/test_colab_notebook_chat.py -q` | Multi-turn history, error traceback grounding, `replace_cell` / `insert_code` / `insert_markdown`, fast default model, truncated-JSON recovery, strict `_build_kernel_env` secret allowlist |
| **Assignment 08 E2E Benchmark** | `./.venv/bin/pytest backend/tests/test_assignment08_colab_eval.py -v` | Live kernel execution of polynomial regression (deg 9/13/15) + Lasso/Ridge CV with PNG charts, 3-turn chat generate → explain → debug/patch, `compile_studio_ipynb`, `generate_notebook_solution` + opt-in live LLM eval (`RUN_LIVE_LLM_EVAL=1`) |
| **Frontend Notebook & Editor** | `npm --prefix frontend test -- --run src/components/course/__tests__/ColabNotebookEditor.test.jsx` | Cell execution, inline plots/DataFrames, Fix/Explain/Undo, TOC, `.ipynb` import/export, PDF download, multi-turn chat persistence |
| **Frontend Assignments Tab** | `npm --prefix frontend test -- --run src/components/course/__tests__/CourseAssignments.test.jsx` | Assignments overview, tab reset behavior, Open in Notebook & download buttons |

---

## 9. Known Limitations & Next Steps for Multi-Tenant Production

1. **Untrusted Multi-Tenant Code Sandboxing**: `_build_kernel_env` blocks all secret env vars, but subprocess execution still shares the host container OS/filesystem/network. Before opening arbitrary Python execution to untrusted external users, offload kernel execution to an isolated microVM/container sandbox (e.g., E2B, Modal, gVisor, or a network-isolated Cloud Run sandbox worker).
2. **Multi-Instance Cloud Run Kernel Affinity**: In-memory kernel variables (`colab_kernel_manager._sessions`) live on one container instance. Pin `max-instances=1` for single-node beta or route kernel execution to a stateful sandbox worker service.
3. **Token-Streaming Chat UI**: Upgrade `POST /notebook/chat` to optionally stream SSE progress/reply tokens so multi-cell generations provide immediate visual feedback.
