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
    subgraph FE["Frontend (React + MUI v7)"]
        CA["CourseAssignments.jsx (Assignments Tab + Open in Notebook)"]
        LSN["LectureScribeNotebook.jsx (Colab Shell, Menu, TOC, AI Chat Sidebar)"]
        HOOK["useNotebookAgentStream.js (AUTO/ON/OFF Agent Mode + SSE Trace)"]
        CNE["ColabNotebookEditor.jsx (Cells, Outputs, SSE Stream, Files Drawer)"]
        CA --> LSN --> CNE
        LSN --> HOOK
    end

    subgraph API["Backend API (FastAPI - backend/main.py)"]
        NBAPI["Notebook REST & SSE Endpoints (/assignments/studio/.../notebook/*)"]
        AGENT["notebook_agent_service.py (Plan -> Execute -> Repair -> Grounded Prose)"]
        SVC["assignment_studio_service.py (colab_notebook_chat, cell_assist, compile_ipynb)"]
        SOLVER["assignment_service.py (generate_notebook_solution, execute_code_cells, HTML/PDF)"]
        KERN["colab_kernel_service.py (ColabKernelManager, CSV + .py Helper Context)"]
        NBAPI --> AGENT
        NBAPI --> SVC
        NBAPI --> KERN
        AGENT --> KERN
        AGENT --> SVC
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
    HOOK -- "SSE POST /notebook/agent-stream" --> NBAPI
    AGENT --> LLM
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
- **Multi-Turn Co-Pilot Sidebar & `Agent Run` Mode (Right)** (backed by [`frontend/src/hooks/useNotebookAgentStream.js`](file:///home/dipes/projects/lecturescribe/frontend/src/hooks/useNotebookAgentStream.js)):
  - **`Agent Run: AUTO / ON / OFF` Toggle Chip**: Defaults to `AUTO`—quick conversational or single-cell prompts route to fast `POST /notebook/chat`, whereas multi-part lab briefs (`>= 900` chars or `3+` sub-part markers such as `1a`, `1b`, `2a`, `Task 1..3`) automatically light up `Agent Run: AUTO (Active)` and invoke `POST /notebook/agent-stream`. Users can click the chip anytime to force `ON` or `OFF`.
  - **Collapsible Live Execution Trace (`notebook-agent-step-trace`)**: Streams `{type: "step", step: {...}}` progress cards inside the Co-Pilot panel and pushes `{type: "notebook_update"}` cells + executed outputs straight into `ColabNotebookEditor` without polluting the `.ipynb` with `**Reasoning**:` meta-cells.
  - **Suggest-Only Chat Mode (`POST /notebook/chat`)**: Sends `{ message, chat_history, cells, active_cell_index }`, persists `chat_history` via `PUT /notebook/state`, and renders structured action cards:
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
| `GET / POST / DELETE .../{session_id}/notebook/files` | List, upload, download, and delete workspace dataset & `.py` helper files (synced to GCS) |
| `POST .../{session_id}/notebook/chat` | **Multi-turn Colab AI Co-Pilot** (`colab_notebook_chat` — fast suggest-only actions with pinned full brief) |
| `POST .../{session_id}/notebook/agent-stream` | **Iterative Observe-Execute-Verify SSE Agent** (`stream_notebook_agent_run` — plans, runs in kernel, auto-repairs errors/`NaN`s, and grounds prose in live outputs) |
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
- **Dataset & Helper-Module Introspection (`get_dataset_schema_context` & `_preview_workspace_text_file`)**:
  - Automatically scans uploaded `.csv`/`.tsv` files in the session directory for column headers and sample rows.
  - Also previews uploaded helper source/text files (`.py`, `.txt`, `.md`, `.json`, `.yaml`, `.yml`) via `_resolve_contained_workspace_path`, rejecting NUL-byte binary masquerades and bounding previews to `<= 6,000` characters per file (`<= 16,000` characters total workspace context) so starter modules (e.g., `simclr_given.py`) are visible with exact function signatures before code generation.

---

## 6. Notebook AI Co-Pilot & Iterative Execution Agent

### 6.1 Suggest-Only Multi-Turn Co-Pilot (`colab_notebook_chat`)
Implemented in [`backend/assignment_studio_service.py`](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py):
- **Full Context Assembly**:
  1. **Workspace datasets & `.py` helpers** (`get_dataset_schema_context(session_id)`)
  2. **Pinned Assignment Brief (`_extract_pinned_assignment_brief`)**: Retains the full original multi-part problem statement (`<= 16,000` chars, persisted to `problem_statement`) untruncated across all follow-up turns so later tasks never fall off the chat history window
  3. **Course lecture grounding** (`_get_cached_notebook_course_context(course_name, message)` — 30m in-memory + Redis TTL cache)
  4. **All notebook cells (up to 40)** with 0-based `Cell N` index, active-cell marker, cell type, source (`<= 1,200` chars), and summarized execution outputs (`<= 700` chars)
  5. **Conversation history** (last 12 turns at `<= 1,200` chars/turn plus prior action summaries)
- **Complexity-Aware Model Routing (`_resolve_session_pinned_model`)**: Short interactive turns default to `NOTEBOOK_CHAT_MODEL` (`gemini-3.8-flash`, `60s` timeout), while multi-part lab briefs (`>= 900` chars or `3+` sub-part markers / `"from scratch"`) automatically upgrade to `NOTEBOOK_AGENT_MODEL` (`gemini-4-carbon`, `120s` timeout, `max_tokens=16384`) with automatic `LLMRouter` failover.
- **Structured Output Contract**:
  ```json
  {
    "status": "success",
    "reply": "Markdown explanation or conceptual answer",
    "actions": [
      {
        "type": "insert_markdown | insert_code | replace_cell",
        "cell_index": 2,
        "insert_after": null,
        "title": "Short action label",
        "content": "Cell source (plain Python or Markdown)"
      }
    ]
  }
  ```
- **Human-Grade Lab Engineering Standards**: Emits explicit Markdown headings per requested sub-part (`## 1a`, `## 3c`), reuses cleaned DataFrames across cells without reloading raw uncleaned CSVs, imports workspace `.py` helper modules directly, forbids test-set leakage during hyperparameter/threshold selection (enforcing training CV / out-of-fold predictions), and avoids meta-prompt clichés (`**Reasoning**:`, `# Step 1:`, `===` print banners).
- **LaTeX-Safe Parsing & Truncation Recovery**: Uses `safe_json_loads_with_latex` + `repair_latex_in_structure`; recovers `"reply"` cleanly if an upstream response truncates.
- **Full LLM Telemetry**: Recorded non-blockingly by [`backend/llm_audit.py`](file:///home/dipes/projects/lecturescribe/backend/llm_audit.py).

### 6.2 Iterative Observe-Execute-Verify SSE Agent (`stream_notebook_agent_run`)
Implemented in [`backend/notebook_agent_service.py`](file:///home/dipes/projects/lecturescribe/backend/notebook_agent_service.py) and served at `POST .../notebook/agent-stream`:
1. **Task-Group Planner (`plan_notebook_task_groups`)**: Splits multi-part briefs into `<= max_steps` (capped at `10`) ordered execution groups while tracking exact part labels and whether each group requires post-execution written explanations.
2. **Sequential Live Execution & Self-Repair (`execute_and_verify_code_cell`)**:
   - Generates Markdown part headings/derivations + runnable Python cells (`generate_group_scaffolding`), reusing variables already live in `colab_kernel_manager`.
   - Executes each Python cell in the persistent sandbox kernel (`timeout_sec <= 120s`).
   - Inspects outputs (`_inspect_execution_failure`) for **both** runtime tracebacks (`status != "ok"`) **and** silent numeric collapses (`Loss: nan`, `MSE: nan`, `ARI: nan`), running up to `MAX_REPAIR_ATTEMPTS = 2` targeted LLM repair turns before advancing.
3. **Post-Execution Evidence-Grounded Explanations (`synthesize_grounded_explanations`)**: Synthesizes concise human-style Markdown interpretation cells *after* seeing real stdout/tables, obeying exact sentence-count limits (e.g. *"In 2 sentences..."*) and quoting concrete run numbers.
4. **Live SSE Frame Protocol**: Emits `{type: "step", step: {...}}`, incremental `{type: "notebook_update", notebook_json, draft_markdown}`, and terminal `{type: "done", ...}` frames while persisting canonical `notebook_json` & `draft_markdown` to PostgreSQL after every group.

---

## 7. `.ipynb` Compilation, Persistence & Export Pipelines

- **Studio Draft & Compilation (`generate_first_draft` & `compile_studio_ipynb`)**:
  - When `is_notebook=True`, `generate_first_draft` injects `get_dataset_schema_context(session_id)`, enforces `_ANTI_AI_STYLE_RULE` + exact part headings + zero test leakage, and routes multi-part briefs to `NOTEBOOK_AGENT_MODEL` (`gemini-4-carbon`).
  - `compile_studio_ipynb` rehydrates any GCS-backed workspace files (`rehydrate_session_files_from_gcs`), executes all code cells directly inside `work_dir=get_session_work_dir(session_id)` (`execute_code_cells`), builds `nbformat v4`, uploads `.ipynb` bytes to GCS, and updates PostgreSQL.
- **PDF-Upload Solver (`generate_notebook_solution` in `backend/assignment_service.py`)**: Previews uploaded `.csv`/`.tsv` columns and `.py`/`.txt`/`.md`/`.json` `source_preview` helper modules (`_uploaded_dataset_context`), generates alternating `"markdown"` part-heading/explanation cells and `"code"` cells in authentic student style, executes them in `work_dir`, and compiles both `.ipynb` and formatted PDF outputs.
- **Database Columns (`lecturescribe_course_assignments`)**: Stores `notebook_json` (`JSONB`), `notebook_blob_name`, `pdf_blob_name`, `problem_statement`, `draft_markdown`, `selected_model`, and `chat_history` (`JSONB`).

---

## 8. Verification & Test Suite

| Test Suite | Command | What It Verifies |
| :--- | :--- | :--- |
| **Colab Studio, Kernel & SSE Agent** | `./.venv/bin/pytest backend/tests/test_colab_studio.py -q` | Kernel execution, SSE cell & `/notebook/agent-stream` streaming, `NaN`/traceback self-repair, `.py` helper previews, multi-turn pinned briefs, RBAC (`401`/`403`/`422`), LMS submission (`13 passed`) |
| **Multi-Turn Notebook Chat & Hardening** | `./.venv/bin/pytest backend/tests/test_colab_notebook_chat.py -q` | Multi-turn history, error traceback grounding, `replace_cell` / `insert_code` / `insert_markdown`, fast default model, truncated-JSON recovery, strict `_build_kernel_env` secret allowlist (`7 passed`) |
| **Studio & PDF Assignment Pipelines** | `./.venv/bin/pytest backend/tests/test_assignment_studio.py backend/tests/test_assignments.py -q` | Studio scoping/drafting, `compile_studio_ipynb` session `work_dir` execution, PDF solver `.py` helper `source_preview`, GD loss validation (`50 passed`) |
| **Assignment 08 E2E Benchmark** | `./.venv/bin/pytest backend/tests/test_assignment08_colab_eval.py -v` | Live kernel execution of polynomial regression (deg 9/13/15) + Lasso/Ridge CV with PNG charts, 3-turn chat generate → explain → debug/patch, `compile_studio_ipynb`, `generate_notebook_solution` |
| **Frontend Notebook, Editor & Agent Stream** | `cd frontend && npx vitest run src/components/course/__tests__/ColabNotebookEditor.test.jsx` | Cell execution, inline plots/DataFrames, Fix/Explain/Undo, TOC, `.ipynb` import/export, `Agent Run: AUTO (Active)` SSE trace & live cell sync (`19 passed`) |
| **Frontend Assignments Tab** | `cd frontend && npx vitest run src/components/course/__tests__/CourseAssignments.test.jsx` | Assignments overview, tab reset behavior, Open in Notebook & download buttons |

---

## 9. Known Limitations & Next Steps for Multi-Tenant Production

1. **Untrusted Multi-Tenant Code Sandboxing**: `_build_kernel_env` blocks all secret env vars and enforces memory/file-size resource caps, but subprocess execution still shares the host container OS. Before opening arbitrary Python execution to untrusted external users, offload kernel execution to an isolated microVM/container sandbox (e.g., gVisor, Modal, E2B, or a network-isolated sandbox worker).
2. **Multi-Instance Cloud Run Kernel Affinity**: In-memory kernel variables (`colab_kernel_manager._sessions`) live on one container instance. Pin `max-instances=1` for single-node deployments or route kernel execution to a session-affinitized stateful worker.
3. **GPU Compute & Bidirectional `ipywidgets` Comm Channel**: Heavy deep-learning workloads run on host CPU today, and visualization capture targets static Matplotlib/Seaborn PNGs + sanitized HTML tables rather than bidirectional WebSocket `ipywidgets`/3D Plotly comm channels.
