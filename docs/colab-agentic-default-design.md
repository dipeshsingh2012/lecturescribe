# Design Doc: Surpassing Google Colab Chat (4-Phase Notebook Co-Pilot Upgrade)

## 1. Side-by-Side Comparison: Google Colab vs. LectureScribe Notebook

| Capability | Google Colab (Gemini / Data Science Agent) | LectureScribe Notebook (After Phases A–D) |
|---|---|---|
| **Default Co-Pilot Mode** | Agentic by default | **Phase A — `Agent: ON` by default**: single thinking-model turn decides `mode: "discuss"` (0 cells) vs `mode: "execute"` (plan → code → run → verify); `Chat Only` toggle for ask/propose-only |
| **Multi-Turn Memory** | Tracks prior discussion + cell outputs | Full recent `chat_history` + live cell code/stdout/errors + workspace files passed verbatim (zero regex heuristics) |
| **Multimodal Plot Critique** | Vision checks rendered figures | **Phase B — Vision Observe-Verify**: inspects `image/png` cell outputs via `llm_router` multimodal Gemini to catch blank axes, overlapping labels, or clipped legends and auto-refines (max 1 visual repair/cell) |
| **Inline Cell Diffs** | Red/green diff inside cell with Accept / Reject | **Phase C — Inline Unified Diff**: zero-dependency LCS line diff inside `ColabNotebookEditor.jsx` + chat `replace_cell` cards with one-click **Accept** / **Reject** |
| **Token-by-Token Streaming** | Streams prose replies live (~1s TTFT) | **Phase D — Live Token Streaming**: emits `{"type": "token", "delta": "..."}` SSE frames underneath `ThinkingStepsTrace` for sub-second perceived latency |
| **Transparency & Models** | Single opaque Gemini model | User-selectable models, collapsible/copyable `ThinkingStepsTrace` with exact `Model: <name>` & `duration_ms` on Task 1..N, **Stop** button, and Rewind/Retry |
| **Runtime & Hardware** | Cloud T4/L4 with RAM/GPU/Disk meters | Local **RTX 4050 CUDA** persistent kernel + per-notebook **ColabResourceMonitor** (Notebook RAM, GPU VRAM, CPU %, Workspace Disk) |
| **Academic Grounding** | Generic | Course lecture RAG, uploaded `.docx`/`.pdf` briefs, rubric specs, and AI Style Check |

---

## 2. Phase Breakdown & Layer Boundaries

### Phase A — Unified Agentic-by-Default Multi-Turn Loop
- **`backend/notebook_agent_service.py`**:
  - Pass formatted `chat_history` into `plan_notebook_task_groups(...)`.
  - Run planner with `thinking_budget=1024`, `max_tokens=4096`, returning strict JSON `{"mode": "discuss" | "execute", "reply": "...", "groups": [...]}`.
  - On `mode == "discuss"`: emit `step("plan", ..., "Model: <name> · mode=discuss")`, persist assistant reply + trace to `chat_history`, and emit `done` with **0 cells modified and 0 kernel calls**.
- **`frontend/src/hooks/useNotebookAgentStream.js`** & **`LectureScribeNotebook.jsx`**:
  - Default `agentPreference = true` (`Agent: ON`); clicking toggles to `Chat Only` (`false`).

### Phase B — Multimodal Visual Plot Inspection
- **`backend/llm_router.py`**:
  - Add optional `image_b64_list: Optional[List[str]] = None` parameter to `invoke_chat(...)`, attaching Gemini `inlineData` (`mimeType: "image/png"`) parts when routing to multimodal Gemini models.
- **`backend/notebook_agent_service.py`**:
  - Add `_inspect_rendered_plot_outputs(exec_res, group, req_id, used_models)` called after `execute_and_verify_code_cell` succeeds and produces `image/png` `display_data`.
  - Checks for blank/empty figures, overlapping tick labels, clipped titles/legends, or missing axis labels; if defective, triggers at most **1** targeted visual-repair pass and emits a `warning` → `done` thinking step.

### Phase C — Inline Red/Green Cell Diffs (`Accept` / `Reject`)
- **`frontend/src/utils/lineDiff.js`** *(new, ≤ 60 lines)*: Pure LCS line diff returning `[{ type: 'same' | 'remove' | 'add', text }]`.
- **`frontend/src/components/course/InlineCellDiffView.jsx`** *(new, ≤ 120 lines)*: Dark-mode unified red/green diff viewer with **Accept**, **Accept & Run**, and **Reject** controls.
- **`ColabNotebookEditor.jsx`** & **`LectureScribeNotebook.jsx`**:
  - Clicking **Preview Diff** (or applying a `replace_cell` action) renders `InlineCellDiffView` directly inside the target cell (or inline in the chat card) so users inspect exact line changes before committing.

### Phase D — Live Token-by-Token Reply Streaming
- **`backend/llm_router.py`**:
  - Add `invoke_chat_stream(...)` yielding text deltas from Gemini `streamGenerateContent?alt=sse` (and Groq `stream: true`), falling back cleanly to single-chunk `invoke_chat(...)` if streaming is unavailable.
- **`backend/main.py`**, **`useCopilotChatStream.js`**, **`useNotebookAgentStream.js`**, **`LectureScribeNotebook.jsx`**:
  - Support `{"type": "token", "delta": "..."}` SSE frames and render a live streaming Markdown bubble directly below `ThinkingStepsTrace` while generating.

---

## 3. End-to-End Flow (Full Target Architecture)

```mermaid
flowchart TD
    U["User sends message"] --> T{"Mode Toggle"}
    T -- "Agent: ON (Default)" --> A["POST .../notebook/agent-stream"]
    T -- "Chat Only" --> C["POST .../notebook/chat/stream"]
    A --> P["Thinking Planner (multi-turn chat_history + cells + files)"]
    P --> D{"Model decides mode"}
    D -- "discuss" --> S["Stream Markdown reply tokens\n0 cells touched"]
    D -- "execute" --> E["Task 1..N: Code -> Kernel Run (RTX 4050)"]
    E --> V{"Outputs?"}
    V -- "Traceback / NaN" --> F["Auto-repair code"]
    V -- "image/png plot" --> M["Multimodal Vision Plot Critic\n(1-pass visual polish if defective)"]
    F --> E
    M --> X["Grounded Markdown summary + notebook_update"]
    C --> C2["Thinking reply + Inline Red/Green Diff cards"]
```

---

## 4. Verification Plan
- **Phase A**: `pytest backend/tests/test_copilot_thinking_steps.py` (`mode="discuss"` 0-kernel-call test + `mode="execute"` multi-turn test) + `vitest ColabNotebookEditor.test.jsx`.
- **Phase B**: `pytest backend/tests/test_notebook_plot_vision.py` (mocked `image/png` output → vision critic detects overlap → 1 visual repair pass; clean plot skips repair).
- **Phase C**: `vitest src/utils/__tests__/lineDiff.test.js` + `InlineCellDiffView.test.jsx` + `ColabNotebookEditor.test.jsx`.
- **Phase D**: `pytest` SSE `token` frame test + `vitest useCopilotChatStream.test.js` token accumulation test.
