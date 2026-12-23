# Design Doc: LLM-Driven Intent & Thinking-Model Routing (Remove Regex Heuristics)

## 1. Goals & Non-Goals

### Goals
- **Eliminate regex and heuristic intent guessing** in Notebook Chat, Notebook Agent auto-trigger, and Assignment Studio Chat so the user's raw message is passed verbatim to a **thinking-capable model** to decide what to do.
- **Respect explicit user instructions literally** (e.g. *"do not generate code yet, let's discuss first"*):
  - Remove frontend `isMultiPartLabBrief` / `DOC_SOLVE_INTENT_RE` auto-hijack in `useNotebookAgentStream.js` — Agent Mode (`notebook/agent-stream`) only runs when the user explicitly turns **Agent Mode ON** (never auto-triggered by regex!).
  - Remove `_is_workspace_doc_solve_intent` and `_is_complex_multipart_notebook_prompt` regex/length heuristics from `colab_notebook_chat` routing decisions.
  - Pass the raw user message + workspace documents + notebook cells to a **thinking model** that returns structured JSON `{"mode": "discuss" | "edit_notebook", "reply": "...", "actions": [...]}` — when `mode == "discuss"`, `actions` is strictly `[]` and the co-pilot engages in a thorough, collaborative discussion.
  - Replace regex intent classifiers (`is_draft_generation_intent`, `is_explicit_regenerate`, `_is_conceptual_question_only`) in `studio_chat_turn` with a lightweight structured LLM intent decision (except when the user clicks an explicit UI action button like `action="generate_draft"`).
- **Use a thinking model by default** for Notebook & Studio co-pilot turns (with an appropriate `thinking_budget=1024` for rich reasoning/discussion rather than a starved 256-token cap, while still keeping `total_deadline_sec` bounded).
- **Show which model ran the first task (and every step)** in both `colab_notebook_chat` and `notebook_agent_service.py` (`plan` + every `step_k` trace event includes `Model: <friendly_name>` and `duration_ms`).

### Non-Goals
- No database schema changes or new endpoints.
- Keep deterministic non-intent utilities untouched (e.g. code-fence stripping, LaTeX JSON repair, file extension checks, and Pydantic validation).

---

## 2. Removed Heuristics & Replacements

| File | Removed Heuristic / Regex | Clean LLM-Driven Replacement |
|---|---|---|
| `frontend/src/hooks/useNotebookAgentStream.js` | `MULTIPART_SUBPART_TOKENS`, `DOC_SOLVE_INTENT_RE`, `DOC_EXT_RE`, `isMultiPartLabBrief()` | Explicit user toggle only (`isAgentMode === true` runs `notebook/agent-stream`; default `false` sends raw message to thinking-model `notebook/chat/stream`). |
| `backend/assignment_studio_service.py` (`colab_notebook_chat`) | `_WORKSPACE_DOC_SOLVE_INTENT_RE`, `_is_workspace_doc_solve_intent()`, `_is_complex_multipart_notebook_prompt()` routing branch | Always send raw user message + workspace docs + notebook context verbatim to a thinking-capable model (`thinking_budget=1024`). Model returns structured `{"mode": "discuss" \| "edit_notebook", "reply": "...", "actions": [...]}`. When `mode == "discuss"`, enforce `actions = []` and skip hygiene/audit passes. |
| `backend/assignment_studio_service.py` (`studio_chat_turn`) | `is_draft_generation_intent()`, `is_explicit_regenerate` regex, `_is_conceptual_question_only()` | Honor explicit UI button `action="generate_draft"` directly; for free-text turns, call a lightweight structured LLM classifier (`_classify_studio_turn_intent(...)`) returning `{"intent": "discuss" \| "conceptual_qa" \| "generate_draft" \| "regenerate_draft" \| "refine_draft"}` — zero regex guessing. |
| `backend/notebook_agent_service.py` (`stream_notebook_agent_run`) | Omitted model name & duration on `plan` and `step_1..N` events | Track `t_step = time.perf_counter()` and `used_models[-1]` on `plan` and every task group step so the UI explicitly displays which model executed Task 1 and each subsequent task. |

---

## 3. End-to-End Flow

```mermaid
sequenceDiagram
    autonumber
    participant User as Student / Tutor
    participant UI as LectureScribeNotebook
    participant API as POST .../notebook/chat/stream
    participant Svc as colab_notebook_chat
    participant LLM as Thinking Model (llm_router)

    User->>UI: "Here is my brief — do NOT generate code yet, let's discuss first"
    UI->>API: Send raw message as-is (no frontend regex hijack)
    API->>Svc: colab_notebook_chat(message, cells, ...)
    Svc-->>UI: step(routing): Target thinking model + budget=1024
    Svc->>LLM: Raw user text + workspace docs + notebook cells (json_mode=True)
    LLM-->>Svc: {"mode": "discuss", "reply": "Detailed discussion...", "actions": []}
    Svc-->>UI: step(llm): Model: <actual_model> · mode=discuss · 0 actions
    Svc-->>UI: result payload (reply + persisted thinking_steps)
```

---

## 4. Model & Thinking-Budget Policy
- `_resolve_session_pinned_model` selects the top healthy **thinking-capable** assignment model from `llm_router.get_candidate_models(TaskType.ASSIGNMENT)` (prioritizing reasoning-tier Gemini models like `gemini-4-hydrogen` / `gemini-4-carbon` / `gemini-helium` / `gemini-3.8-flash` instead of forcing non-thinking SLMs).
- Default `thinking_budget=1024` for Notebook chat turns (enough depth for real architectural discussion and planning without the 30–60s unbounded stall we saw earlier) with `total_deadline_sec=90.0`.
- First-task model attribution:
  - In `colab_notebook_chat`: `routing` step shows the candidate chain top model, and `llm` step shows `Model: <actual_model> · mode=<discuss|edit_notebook>` (plus failover notice if it switched).
  - In `notebook_agent_service.py`: `plan` step shows `Model: <actual_model>` + `duration_ms`, and **Task 1** (`step_1`) and every subsequent task show `Model: <actual_model>` + `duration_ms`.

---

## 5. Verification Plan
- **Backend**:
  - `py_compile` on `backend/assignment_studio_service.py` and `backend/notebook_agent_service.py`.
  - Update & run `backend/tests/test_copilot_thinking_steps.py`, `backend/tests/test_colab_notebook_chat.py`, and `backend/tests/test_assignment_studio.py` verifying:
    - `mode="discuss"` returns `actions == []` and skips hygiene/audit even when a `.docx` brief is attached.
    - `studio_chat_turn` routes via structured LLM intent without regex.
    - `notebook_agent_service.py` emits model name and duration on `plan` and Task 1.
- **Frontend**:
  - Update & run `ColabNotebookEditor.test.jsx` verifying standard chat does NOT auto-hijack into Agent Mode on long prompts unless Agent Mode is explicitly toggled ON.
