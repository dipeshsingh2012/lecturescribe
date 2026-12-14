# LectureScribe Notebook Co-Pilot Agent Pipeline Upgrade — Design Document

## 1. Goals & Non-Goals

### Goals
1. **Expose Workspace Helper Code & Text Schemas (`get_dataset_schema_context`)**: Preview `.py`, `.json`, `.md`, `.txt`, and `.yaml`/`.yml` workspace files (bounded to `<= 6,000` characters per `.py` file and `<= 16,000` characters total workspace context) alongside existing `.csv`/`.tsv` schemas so uploaded helper modules (e.g., `simclr_given.py`) are visible to the LLM.
2. **Pin Full Assignment Brief Untruncated**: Prevent multi-part lab briefs from getting sliced off at `[:800]` characters on follow-up turns by pinning the session's `problem_statement` or the earliest long user brief (`>= 600` chars, up to `16,000` chars) at the top of `colab_notebook_chat` and agent prompts.
3. **Complexity-Aware Frontier Model Routing**: Upgrade `_resolve_session_pinned_model` so multi-part lab prompts (`>= 900` chars or containing `3+` sub-task markers like `1a`, `Task 2`, `from scratch`) automatically route to `NOTEBOOK_AGENT_MODEL` (default `gemini-4-carbon`, falling back cleanly through `llm_router.ASSIGNMENT_RECOMMENDED_MODELS`) with an appropriate timeout (`120s`) rather than pinning `gemini-3.8-flash` on a `60s` single-shot budget.
4. **Iterative Observe-Execute-Verify SSE Agent Endpoint (`/notebook/agent-stream`)**: Add a Colab-beating multi-step execution agent (`POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/agent-stream`) that decomposes multi-part prompts into logical steps, executes each generated Python cell directly inside `colab_kernel_manager`, inspects real stdout/tables/tracebacks, auto-repairs runtime errors or `NaN` outputs (up to 2 repair attempts per step), and writes post-execution Markdown interpretation cells that quote verified numbers from the live run—streaming collapsible `{type: "step", step: {...}}` SSE trace events plus incremental `notebook_json` updates.
5. **`Agent Run: AUTO / ON / OFF` Mode in `LectureScribeNotebook.jsx`**: Default to `AUTO` so quick 1-line prompts stay on fast suggest-only `POST /notebook/chat`, while multi-part lab briefs (`>= 900` chars or `3+` sub-part markers like `1a`, `1b`, `2a`, `Task 1..3`) automatically engage `/notebook/agent-stream` (`Agent Run: AUTO (Active)`) with a collapsible live SSE step trace inside the Co-Pilot panel—still clickable anytime to force `ON` or `OFF`.
6. **Unified Standards Across All 3 Notebook Entrypoints**:
   - **Notebook Co-Pilot & Cell Assist** (`colab_notebook_chat`, `colab_cell_assist`, `stream_notebook_agent_run`)
   - **Free-Text Studio Notebook Mode** (`generate_first_draft(is_notebook=True)` + `compile_studio_ipynb` executing inside `get_session_work_dir(session_id)` after GCS file rehydration)
   - **PDF-Upload Assignment Solver** (`_uploaded_dataset_context` `.py` `source_preview` + `generate_notebook_solution` Markdown part headings & human N-sentence answers)

### Non-Goals
- No database DDL/table/column migrations (reuses existing `notebook_json`, `draft_markdown`, `problem_statement`, `chat_history`, and `selected_model` columns in `lecturescribe_assignments`).
- No arbitrary shell execution or relaxation of `colab_kernel_service` sandbox limits (`_resolve_contained_workspace_path`, stripped API keys, memory/CPU caps remain strictly enforced).
- No changes to non-notebook Free-Text Assignment Studio academic research-paper workflows.

---

## 2. Layer Boundaries & Reuse Audit

| Layer | Module | Responsibility & Reused Primitives |
|---|---|---|
| **Workspace Context & Kernel** | `backend/colab_kernel_service.py` | Reuses `list_session_files`, `_resolve_contained_workspace_path`, `_preview_csv_file`, and `colab_kernel_manager.execute_cell`. Adds `_preview_text_or_code_file` (`<= 6000` chars) inside `get_dataset_schema_context`. |
| **Agent & Co-Pilot Service** | `backend/notebook_agent_service.py` & `backend/assignment_studio_service.py` | Reuses `_call_studio_llm` (`llm_router.invoke_chat(task_type=TaskType.ASSIGNMENT, ...)`), `_summarize_cell_outputs`, `build_ipynb_structure`, `notebook_json_to_markdown`, and `db_manager.update_studio_session`. Also passes `work_dir=get_session_work_dir(session_id)` + `rehydrate_session_files_from_gcs` in `compile_studio_ipynb`. Keeps every helper `<= 50` lines. |
| **PDF-Upload Solver** | `backend/assignment_service.py` | `_uploaded_dataset_context` reuses `_preview_workspace_text_file` (`source_preview`) for `.py`/`.txt`/`.md`/`.json` helpers; `generate_notebook_solution` emits alternating `"markdown"` part headings/explanations and `"code"` cells without `====` AI banners. |
| **HTTP / Auth / Validation** | `backend/main.py` | Thin route `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/agent-stream` enforcing `_get_current_user`, `_require_studio_session_access`, and strict Pydantic v2 `ColabNotebookAgentRequest` (`ConfigDict(extra="forbid")`). |
| **Frontend Hook & UI** | `frontend/src/hooks/useNotebookAgentStream.js` *(new)* & `frontend/src/components/course/LectureScribeNotebook.jsx` | Isolates `fetch` SSE streaming, step-trace state, and incremental `notebook_json` synchronization in `useNotebookAgentStream.js`; keeps UI toggle & collapsible step trace presentational with MUI v7 `slotProps` and `aria-label`s. |

---

## 3. End-to-End Architecture Flow

```mermaid
sequenceDiagram
    participant U as Student (LectureScribeNotebook)
    participant H as useNotebookAgentStream Hook
    participant API as FastAPI /notebook/agent-stream
    participant A as notebook_agent_service
    participant K as colab_kernel_manager (Sandbox)
    participant L as llm_router (TaskType.ASSIGNMENT)

    U->>H: Submit multi-part prompt (Agent Mode ON)
    H->>API: POSTColabNotebookAgentRequest (Bearer token)
    API->>API: _get_current_user + _require_studio_session_access
    API->>A: stream_notebook_agent_run(...)
    A->>K: get_dataset_schema_context (CSV schemas + .py source previews)
    A-->>H: SSE {type: "step", step: {id: "plan", status: "running"}}
    A->>L: Decompose brief into ordered task groups (JSON)
    A-->>H: SSE {type: "step", step: {id: "plan", status: "done"}}
    loop Each Task Group (bounded max_steps <= 10)
        A-->>H: SSE {type: "step", step: {id: "task_k", status: "running"}}
        A->>L: Generate headings + Python cells (with pinned full brief & prior real outputs)
        A->>K: execute_cell(code)
        alt Traceback or NaN loss detected (up to 2 retries)
            A->>L: Repair code with exact traceback/stdout
            A->>K: Re-execute repaired cell
        end
        opt Task group requires written explanation quoting evidence
            A->>L: Write exact N-sentence Markdown answer quoting real stdout numbers
        end
        A->>A: Persist updated notebook_json & draft_markdown
        A-->>H: SSE {type: "notebook_update", notebook_json, cells_added}
        A-->>H: SSE {type: "step", step: {id: "task_k", status: "done"}}
    end
    A-->>H: SSE {type: "done", reply, notebook_json, model_used}
    H->>U: Live cells + executed outputs + collapsible trace rendered
```

---

## 4. API & Data Contracts

### 4.1 Request Model (`ColabNotebookAgentRequest` in `backend/main.py`)
```python
class ColabNotebookAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(..., min_length=1, max_length=30000)
    chat_history: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=50)
    cells: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=200)
    model_name: Optional[str] = Field(default=None, max_length=120)
    max_steps: int = Field(default=8, ge=1, le=10)
    restart_kernel_first: bool = Field(default=False)
```

### 4.2 SSE Event Stream (`text/event-stream`)
Each SSE frame is `data: <json>\n\n` with one of three event payloads:
1. **Step Trace Event** (matches `AGENTS.md` §3 collapsible UI trace standard):
   ```json
   {
     "type": "step",
     "step": {
       "id": "step_1",
       "label": "Task 1 (1a, 1b): Execute & verify outputs",
       "status": "running | done | warning | error",
       "detail": "Clean df=(3985, 37), F1=0.3475 in 412ms"
     }
   }
   ```
2. **Incremental Notebook Sync Event**:
   ```json
   {
     "type": "notebook_update",
     "notebook_json": { "nbformat": 4, "nbformat_minor": 5, "cells": [...] },
     "draft_markdown": "..."
   }
   ```
3. **Terminal Completion Event**:
   ```json
   {
     "type": "done",
     "status": "success",
     "reply": "Executed and verified 7 task groups (20 code cells, 0 errors).",
     "notebook_json": { ... },
     "draft_markdown": "...",
     "model": "Gemini 4 Carbon",
     "model_used": "gemini-4-carbon",
     "response_time_ms": 34210,
     "request_id": "req_..."
   }
   ```

### 4.3 Backward-Compatible Upgrades to Existing `colab_notebook_chat`
- `get_dataset_schema_context(session_id)` appends bounded source previews for `.py` / `.txt` / `.md` / `.json` workspace files (skipping binaries, `.ipynb`, and hidden files, and reading strictly via `_resolve_contained_workspace_path`).
- `_extract_pinned_assignment_brief(session_id, message, chat_history)` preserves the full initial problem statement (up to `16,000` chars) in a dedicated `PINNED ASSIGNMENT BRIEF (UNTRUNCATED)` prompt block even on Turn 5+.
- Prompt rules updated so multi-part assignments emit one heading per requested sub-part label (e.g., `## 3c`), avoid leaking internal prompt jargon (`"Proper hygiene"`), and explicitly distinguish pre-execution code scaffolding from post-execution evidence-grounded explanations.

---

## 5. Edge Cases, Security & Observability Matrix

| Risk / Edge Case | Mitigation |
|---|---|
| **IDOR / Cross-User Session Access** | `_require_studio_session_access(clean_course, session_id.strip(), current_user)` enforced before streaming starts; unauthenticated -> `401`, wrong student -> `403`, missing session -> `404`, extra JSON fields -> `422`. |
| **Malicious or Binary `.py` Upload / Symlink Escape** | `_preview_workspace_text_file` resolves paths through `_resolve_contained_workspace_path`, decodes UTF-8 with `errors="replace"`, rejects NUL-byte binary masquerades, and caps at `6,000` chars/file (`16,000` chars total). |
| **Infinite Repair Loop or Runaway Kernel** | Hard cap `max_steps <= 10` and `MAX_REPAIR_ATTEMPTS = 2` per cell; each cell runs under `colab_kernel_manager.execute_cell(..., timeout_sec=120)`. Client disconnect cancels iteration cleanly. |
| **Silent `NaN` Output (like `NT-Xent Loss: nan`)** | Output inspector flags both `status != "ok"` tracebacks *and* suspicious `nan`/`inf` loss lines in stdout so the self-repair turn fixes uncleaned `NaN` inputs before advancing. |
| **Structured Observability** | `[NotebookAgent]` and `[NotebookContext]` `logger.info` / `logger.warning` tags with `session_id`, `request_id`, `step_id`, `elapsed_ms`, and `repair_attempts`. |

---

## 6. Verification Results (Shipped)
1. **Backend syntax & unit/API suites (`71 passed, 1 skipped`)**:
   - `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile backend/colab_kernel_service.py backend/assignment_studio_service.py backend/assignment_service.py backend/notebook_agent_service.py backend/main.py` — clean (`0` errors)
   - `/home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/test_colab_studio.py backend/tests/test_colab_notebook_chat.py backend/tests/test_assignment_studio.py backend/tests/test_assignments.py backend/tests/test_assignment08_colab_eval.py -q` — **`71 passed, 1 skipped`**:
     - `.py` helper file preview in `get_dataset_schema_context` and `_uploaded_dataset_context` + NUL-byte binary rejection
     - Untruncated pinned assignment brief retention & `gemini-4-carbon` upgrade across multi-turn `colab_notebook_chat`
     - `/notebook/agent-stream` SSE happy path + auto-repair on traceback / `Loss: nan` output + grounded post-execution prose
     - `compile_studio_ipynb` executing inside `get_session_work_dir(session_id)` so uploaded workspace files resolve natively
     - Negative security tests: `401` unauthenticated, `403` cross-student IDOR, `422` `extra="forbid"` rejection
2. **Frontend Vitest (`19 passed`)**:
   - `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run src/components/course/__tests__/ColabNotebookEditor.test.jsx` — **`19 passed`**, verifying `Agent Run: AUTO (Active)` multi-part detection, live SSE step trace rendering, and incremental `notebook_json` synchronization.
