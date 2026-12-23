# Design Doc: Optional User-in-the-Loop Prompt Enhancer (`✨ Enhance`)

## 1. Goals & Non-Goals

### Goals
- Add an optional, one-click **`✨ Enhance`** button to both **Notebook Chat** (`LectureScribeNotebook.jsx`) and **Assignment Studio Chat** (`AssignmentStudio.jsx`).
- Expand casual natural-language input into a clean, editable structured prompt (**Goal, Context, Constraints, Expected Output**) directly inside the textarea so the user can review, tweak, or **Undo** before sending.
- Strictly preserve every user intent and negation (e.g., *"don't write code yet, let's discuss"* stays an explicit constraint).
- Keep normal messages 100% untouched and zero-overhead when `Enhance` is not clicked.

### Non-Goals
- Never auto-rewrite prompts on Send.
- No database migrations or persistence of intermediate enhanced drafts.

---

## 2. API Contract

### `POST /api/course/{course_name}/assignments/studio/{session_id}/enhance-prompt`
- **Auth & RBAC**: `Depends(_get_current_user)` + `_require_studio_session_access(clean_course, clean_sid, current_user, allow_missing=True)`.
- **Request Body (`EnhancePromptRequest`, `ConfigDict(extra="forbid")`)**:
  ```json
  {
    "prompt": "help me analyze theft dataset with resnet, dont write code yet",
    "mode": "notebook",
    "model_name": null
  }
  ```
- **Response (`200 OK`)**:
  ```json
  {
    "status": "success",
    "enhanced_prompt": "**Goal:** Analyze the theft dataset using a ResNet approach.\n**Constraints:** Do not generate code yet—focus on discussion and planning first.\n**Expected Output:** Proposed preprocessing, model architecture trade-offs, and evaluation plan.",
    "model": "Gemini 3.8 Flash",
    "response_time_ms": 840
  }
  ```

---

## 3. Layer Boundaries & Reuse
- **Backend**:
  - `backend/assignment_studio_service.py`: `enhance_copilot_prompt(...)` reusing `_call_studio_llm` (fast `thinking_budget=0`, `timeout=20`, `total_deadline_sec=25.0`), workspace filename summary, and `[PromptEnhance]` structured logging.
  - `backend/main.py`: Thin FastAPI route + Pydantic v2 `EnhancePromptRequest` (`extra="forbid"`).
- **Frontend**:
  - `frontend/src/hooks/usePromptEnhancer.js` *(new, ≤ 70 lines)*: Handles `POST .../enhance-prompt`, loading state, error handling, and 1-click `Undo` back to the user's original text.
  - `LectureScribeNotebook.jsx` & `AssignmentStudio.jsx`: Add compact `✨ Enhance` + conditional `Undo` button in the prompt composer bar.

---

## 4. Verification Plan
- **Backend**: `backend/tests/test_prompt_enhancer.py` (happy path, negation preservation contract, `422` extra field rejection, `403` RBAC guard).
- **Frontend**: `frontend/src/hooks/__tests__/usePromptEnhancer.test.js` (enhance + undo) + regression runs on `ColabNotebookEditor.test.jsx` and `AssignmentStudio.test.jsx`.
