# Design Doc: Course Quiz Interactive Solve Mode & Course-RAG AI Solver

> **Status**: Implemented  
> **Scope**: FastAPI Backend (`backend/`), Course Quiz UI & Hooks (`frontend/`)

---

## 1. Goals & Non-Goals

### Goals
- **Interactive Solve Mode for Archived & Imported Quizzes**: Treat all quizzes in LectureScribe (imported Original LMS quizzes with or without answer keys, as well as past AI quizzes) as interactive test/practice quizzes that users can open in an editable **Solve** mode directly in LectureScribe — resuming saved selections, picking or clearing answers untimed at their own pace without read-only lock, and submitting when ready.
- **Course-RAG AI Quiz Solver (Single Question & Solve All)**: Provide both per-question **"Solve with AI"** (and re-solve) and batch **"Solve All with AI"** actions grounded in course lectures (transcript cues, lecture summaries, and parsed course slides via `parse_slide_document` + `format_slides_for_llm`).
- **Live Collapsible SSE Execution Trace**: Stream solving progress over Server-Sent Events (`StreamingResponse(..., media_type="text/event-stream")`) emitting `{type: "step", step: {...}}` events for a collapsible UI trace alongside live `{type: "question_solved", ...}` question updates.
- **Non-Destructive AI Solution Persistence**: Store AI predictions separately per question under `question.ai_solution` and quiz-level `quiz_json.ai_solve_meta` inside `lecturescribe_course_quiz_history.quiz_json` (**zero DDL/migration**). Never overwrite official `correct_index`. When `has_answer_key === false`, grade and summarize user answers against `ai_solution.predicted_index` clearly labeled **"AI Solved"**. When an official Moodle review is later re-imported (`review.php`), carry forward prior `ai_solution` entries so users can compare AI vs. Official answers.
- **Deep-Link Solve Support**: Support `/course/<slug>?tab=quiz&quiz=<quiz_id>&mode=solve` so unkeyed/in-progress LMS imports open straight into Interactive Solve Mode while preserving existing Review Mode behavior when `mode=solve` is omitted.

### Non-Goals
- **No automated Moodle interaction**: Never submit Moodle forms, click Moodle options, or inject answers back into an active LMS page.
- **No PostgreSQL schema DDL/migrations**: Reuse `lecturescribe_course_quiz_history.quiz_json` JSONB.
- **No changes to lecture-level quiz endpoints**: `/api/lecture/{video_id}/quiz*` remains untouched.

---

## 2. Architecture, Layer Boundaries & Reuse

### Existing Modules Reused
| Layer | Module | Reused Symbols / Capabilities |
| :--- | :--- | :--- |
| Backend DB | [`backend/database.py`](file:///home/dipes/projects/lecturescribe/backend/database.py) | `save_course_quiz_history(..., overwrite_quiz_json=True)`, `get_course_quiz_history`, `get_course_quiz_history_by_id`, `get_course_resources`, `to_course_slug`, `resolve_course_canonical_name` |
| Backend Auth | [`backend/auth_dependencies.py`](file:///home/dipes/projects/lecturescribe/backend/auth_dependencies.py) | `get_current_user` (Bearer token -> verified `email` & `is_tutor`) |
| Backend LLM | [`backend/llm_router.py`](file:///home/dipes/projects/lecturescribe/backend/llm_router.py) | `llm_router.invoke_chat(task_type=TaskType.QUIZ, ...)` |
| Backend RAG | [`backend/assignment_studio_service.py`](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py) | `gather_course_knowledge(course_name, query, user_email=..., top_cues=8)` |
| Backend Slides | [`backend/slide_parser.py`](file:///home/dipes/projects/lecturescribe/backend/slide_parser.py), [`backend/gcs_storage.py`](file:///home/dipes/projects/lecturescribe/backend/gcs_storage.py) | `parse_slide_document`, `format_slides_for_llm(parsed_slides, max_chars=12000)`, `gcs_storage_service.get_blob_bytes` |
| Backend Import | [`backend/lms_quiz_service.py`](file:///home/dipes/projects/lecturescribe/backend/lms_quiz_service.py) | Preserve `ai_solution` & `ai_solve_meta` on `review.php` upgrade; append `&mode=solve` to `deep_link_path` when unkeyed or `in_progress` |
| Frontend Auth | [`frontend/src/utils/authHeaders.js`](file:///home/dipes/projects/lecturescribe/frontend/src/utils/authHeaders.js) | `getAuthHeaders` |
| Frontend UI | [`frontend/src/components/common/MarkdownWithTimestamps.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/common/MarkdownWithTimestamps.jsx), [`frontend/src/components/common/ResponseTimeBadge.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/common/ResponseTimeBadge.jsx) | Math/timestamp markdown rendering and model/latency badge |

### New & Modified Modules (Size Caps: `<= 50` lines/function, `<= 200` lines/React component)
1. **`backend/quiz_solver_service.py` *(new service)*:**
   - Defines Pydantic v2 `SolveQuizRequest` (`ConfigDict(extra="forbid")`), enforces ownership/RBAC (`owner == current_user` or `is_tutor`), gathers Course RAG context (`gather_course_knowledge`) plus parsed slide excerpts (`parse_slide_document` + `format_slides_for_llm`), invokes `llm_router.invoke_chat(task_type=TaskType.QUIZ, ...)` in bounded batches, validates `predicted_index` bounds (`0 <= idx < len(options)`), persists `ai_solution` + `ai_solve_meta` via `save_course_quiz_history(..., overwrite_quiz_json=True)`, and yields SSE frames (`step`, `question_solved`, `done`, `error`).
2. **`backend/main.py` *(modified — thin route)*:**
   - Exposes `POST /api/course/{course_name}/quiz/history/{quiz_id}/solve` delegating immediately to `quiz_solver_service` with `Depends(get_current_user)` and returning `StreamingResponse(..., media_type="text/event-stream")`.
3. **`backend/database.py` *(modified)*:**
   - Projects `ai_solved_count` from `quiz_json->'ai_solve_meta'->>'solved_count'` (default `0`) in `get_course_quiz_history(...)` across both in-memory and PostgreSQL paths (zero DDL).
4. **`backend/lms_quiz_service.py` *(modified)*:**
   - Before overwriting an existing quiz on `review.php` re-import, merges any existing per-question `ai_solution` (matched by `id` or normalized question stem) and `ai_solve_meta` into the updated `quiz_data`.
   - Sets `deep_link_path = f"/course/{course_slug}?tab=quiz&quiz={quiz_id}&mode=solve"` when `not has_answer_key` or `req.attempt_mode == "in_progress"`.
5. **`frontend/src/hooks/useQuizSolverStream.js` *(new hook)*:**
   - Mirrors [`useNotebookAgentStream.js`](file:///home/dipes/projects/lecturescribe/frontend/src/hooks/useNotebookAgentStream.js): provides `solveAllQuestions`, `solveSingleQuestion`, `cancelSolve`, `solvingQuiz`, `solvingQuestionId`, `solverSteps`, `isTraceExpanded`, `setIsTraceExpanded`, and `solverError`. Uses `getAuthHeaders` and `AbortController`.
6. **`frontend/src/hooks/useCourseQuiz.js` *(modified)*:**
   - Adds `solveMode` state, `loadPastQuiz(quizId, 'solve')`, `enterSolveMode()`, `?mode=solve` URL deep-link sync/parsing, `applyAiSolution(questionId, aiSolution, meta)`, `hasOfficialAnswerKey`, `aiSolvedCount`, and `aiScore`.
   - Guards `isCompleted` so answering all questions while `solveMode === true` does not prematurely lock the quiz before the user clicks **Finish Quiz** / **Submit Exam**.
7. **New Presentational Quiz Solver Components *(each `<= 200` lines, MUI v7 `slotProps`)*:**
   - `frontend/src/components/course/quiz/QuizSolverToolbar.jsx`: Top Solve Mode banner with **Manual Solve**, **Clear Answers**, **Hide/Show AI Hints**, **Solve All with AI**, **Cancel AI Solve**, **AI Solved X/Y** chip, and **Apply AI Answers** action.
   - `frontend/src/components/course/quiz/QuizSolverTraceAccordion.jsx`: Collapsible SSE execution trace panel displaying live solver steps (`running` / `completed` / `error`).
   - `frontend/src/components/course/quiz/QuizAiSolutionCard.jsx`: Per-question AI solution panel with **Solve with AI** / **Re-solve**, predicted option pill, confidence badge, reasoning markdown, clickable lecture/slide citations, **Use AI Answer** button, and AI vs. Official comparison status when official key exists.
8. **Modified Quiz UI Components:**
   - `frontend/src/components/course/CourseQuiz.jsx`: Wires `QuizSolverToolbar`, `QuizSolverTraceAccordion`, and `QuizAiSolutionCard`, enables option selection when `solveMode` is active, and passes solver state cleanly.
   - `frontend/src/components/course/quiz/PastQuizzesAccordion.jsx`: Adds **Solve** action button alongside **Review** and **Replay**, and displays `AI Solved X/Y` chip when `ai_solved_count > 0`.
   - `frontend/src/components/course/quiz/QuizQuestionPalette.jsx`: Reflects `solveMode` and `ai_solution` status badges cleanly.
   - `frontend/src/components/course/quiz/QuizResultsSummary.jsx`: When `hasOfficialAnswerKey === false` and AI solutions exist, renders **"Graded vs. AI Solution (No Official Key)"** instead of treating unkeyed questions as `0%`.
   - `frontend/src/components/views/HomeView.jsx`: Passes new `courseQuiz` solve/AI-solver props to `CourseQuiz`.

---

## 3. End-to-End Flow

```mermaid
flowchart LR
    UI["CourseQuiz UI & PastQuizzesAccordion"] -->|"loadPastQuiz / Solve"| HOOK["useCourseQuiz & useQuizSolverStream"]
    HOOK -->|"POST .../solve (Bearer + JSON)"| ROUTE["backend/main.py (thin SSE route)"]
    ROUTE -->|"Depends(get_current_user) + RBAC"| SVC["backend/quiz_solver_service.py"]
    SVC -->|"gather_course_knowledge"| RAG["Transcripts & Summaries"]
    SVC -->|"parse_slide_document"| SLIDES["Course Slides (GCS)"]
    RAG --> LLM["llm_router.invoke_chat (TaskType.QUIZ)"]
    SLIDES --> LLM
    LLM -->|"Validate predicted_index & citations"| SVC
    SVC -->|"save_course_quiz_history (overwrite_quiz_json=True)"| DB["Postgres: lecturescribe_course_quiz_history"]
    SVC -->|"SSE: step / question_solved / done"| HOOK
    HOOK -->|"Live trace + AI solution cards"| UI
```

---

## 4. API, SSE & Data Contracts

### 4.1 HTTP Endpoint: `POST /api/course/{course_name}/quiz/history/{quiz_id}/solve`
- **Auth & Ownership / RBAC**:
  - `Depends(get_current_user)` resolves verified `email` and `is_tutor`.
  - Returns `401` if Bearer token is missing, invalid, or expired.
  - Returns `404` if `quiz_id` does not exist or its `course_slug` does not match `to_course_slug(course_name)`.
  - Returns `403` if the stored quiz record has a non-empty `user_email` differing from `current_user["email"]` and `not current_user.get("is_tutor")`.
- **Request Body (`SolveQuizRequest`, `ConfigDict(extra="forbid")`)**:
  ```python
  class SolveQuizRequest(BaseModel):
      model_config = ConfigDict(extra="forbid")
      question_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)
      force_resolve: bool = False
      preferred_model: str | None = Field(default=None, max_length=128)
      include_slides: bool = True
      auto_select_answers: bool = True
  ```
  - Field validator ensures every item in `question_ids` (when provided) satisfies `1 <= qid <= 1000`.
  - Rejects unknown fields (`user_email`, `role`, etc.) with `422`.
- **Response (`200 OK`, `text/event-stream`)**:
  Headers: `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`.
  SSE frame shapes (`data: <json>\n\n`):
  1. **Step update**:
     ```json
     {"type": "step", "step": {"id": "rag_context", "label": "Gathering lecture transcripts, summaries & slides", "status": "running", "detail": ""}}
     ```
  2. **Per-question solved update**:
     ```json
     {
       "type": "question_solved",
       "question_id": 1,
       "ai_solution": {
         "predicted_index": 2,
         "confidence": "high",
         "reasoning": "ELIZA was developed by Joseph Weizenbaum in the 1960s...",
         "citations": [{"source_type": "lecture", "title": "Lecture 1", "ref": "04:12"}],
         "model": "Gemini 4 Neon",
         "response_time_ms": 840,
         "solved_at": "2026-12-14T18:30:00Z"
       }
     }
     ```
  3. **Completion**:
     ```json
     {"type": "done", "quiz_id": "lms_attempt_14677_cmid_3838", "solved_count": 10, "total_questions": 10, "ai_solve_meta": {"model": "Gemini 4 Neon", "solved_count": 10, "total_questions": 10, "solved_at": "2026-12-14T18:30:02Z", "elapsed_ms": 2150}, "answers": {"1": 2}}
     ```
  4. **Terminal error**:
     ```json
     {"type": "error", "error": "Unable to solve quiz questions right now."}
     ```

### 4.2 Persisted JSON Contract (`lecturescribe_course_quiz_history.quiz_json`)
- **Zero DDL/migration**: Stored inside existing `quiz_json` JSONB column.
- Per-question optional object (`questions[i].ai_solution`):
  - `predicted_index`: `int` (`0 <= predicted_index < len(options)`)
  - `confidence`: `"high" | "medium" | "low"`
  - `reasoning`: `str`
  - `citations`: `list[{"source_type": "lecture" | "summary" | "slide", "title": str, "ref": str}]`
  - `model`: `str`
  - `response_time_ms`: `int`
  - `solved_at`: UTC ISO-8601 string
- Quiz-level optional object (`quiz_json.ai_solve_meta`):
  - `model`: `str`
  - `solved_count`: `int`
  - `total_questions`: `int`
  - `solved_at`: UTC ISO-8601 string
  - `elapsed_ms`: `int`
- Official `correct_index` and `has_answer_key` are **never** mutated by the solver.

### 4.3 Quiz History Projection & Deep-Link Contract
- `GET /api/course/{course_name}/quiz/history` items include `ai_solved_count: int` (default `0`).
- Deep-link URLs:
  - `/course/<slug>?tab=quiz&quiz=<quiz_id>&mode=solve` opens directly in Interactive Solve Mode.
  - `/course/<slug>?tab=quiz&quiz=<quiz_id>` preserves Review Mode.
  - `import_extension_lms_quiz(...)` sets `deep_link_path` with `&mode=solve` whenever `not has_answer_key` or `attempt_mode == "in_progress"`.

---

## 5. Edge Cases, Security/RBAC Matrix & Observability

| Risk / Edge Case | Mitigation |
| :--- | :--- |
| **Unauthenticated solve request** | `Depends(get_current_user)` rejects missing/invalid/expired Bearer tokens with `401`. |
| **Cross-user IDOR** | Service checks `stored_owner` (`user_email`) against `current_user["email"]`; rejects mismatch with `403` unless `current_user["is_tutor"]` is true. |
| **Missing quiz or wrong course** | Returns `404` if `quiz_id` does not exist or `to_course_slug(course_name)` does not match `stored["course_slug"]`. |
| **Forbidden / invalid request fields** | `SolveQuizRequest` uses `ConfigDict(extra="forbid")` and `1 <= qid <= 1000` validation (`422`). |
| **LLM out-of-range index or malformed JSON** | Validate `0 <= predicted_index < len(options)` and clamp `confidence` to `{"high", "medium", "low"}`; skip invalid predictions gracefully without corrupting existing `quiz_json`. |
| **Empty course materials (no lectures/slides)** | Gracefully fall back to general domain reasoning with `citations: []` and emit a step note in the SSE trace. |
| **User cancels mid-stream** | `AbortController` aborts client fetch; already-solved questions persisted per completed batch remain available on reload. |
| **Official `review.php` re-import after AI solve** | `lms_quiz_service.import_extension_lms_quiz` preserves existing `ai_solution` (matched by `id` or normalized stem) and `ai_solve_meta` while updating `correct_index`, `has_answer_key`, and official scores. |
| **UI stuck loading state** | `useQuizSolverStream` resets `solvingQuiz` and `solvingQuestionId` in `finally` blocks on completion, cancel, or error. |

### Observability (`[QuizSolver]`)
- Logger: `logging.getLogger("lecturescribe.quiz_solver")` using `%s` placeholder formatting (no f-string interpolation, no secrets logged).
- `logger.info("[QuizSolver] state=start request_id=%s quiz_id=%s course=%s user=%s target_count=%s force=%s", ...)`
- `logger.info("[QuizSolver] state=context_ready request_id=%s quiz_id=%s cues=%s slides=%s", ...)`
- `logger.info("[QuizSolver] state=batch_done request_id=%s quiz_id=%s batch=%s solved=%s elapsed_ms=%s", ...)`
- `logger.info("[QuizSolver] state=persisted request_id=%s quiz_id=%s total_ai_solved=%s elapsed_ms=%s", ...)`
- `logger.warning("[QuizSolver] state=auth_denied request_id=%s quiz_id=%s user=%s reason=%s", ...)`
- `logger.exception("[QuizSolver] state=failed request_id=%s quiz_id=%s error=%s", ...)`

---

## 6. Verification & Test Matrix

| Check | Command / Scope | Expected Outcome |
| :--- | :--- | :--- |
| Python syntax check | `/home/dipes/projects/lecturescribe/.venv/bin/python -m py_compile backend/quiz_solver_service.py backend/lms_quiz_service.py backend/database.py backend/main.py` | Exit `0` |
| Backend solver & security tests | `/home/dipes/projects/lecturescribe/.venv/bin/pytest backend/tests/test_quiz_solver.py backend/tests/test_extension_quiz_import.py -q` | All pass: batch & single-question SSE stream, course RAG + slides grounding, `ai_solution` persistence without overwriting `correct_index`, invalid LLM index handling, empty course fallback, `force_resolve`, `review.php` upgrade preserving `ai_solution`, and negative `401`/`403`/`404`/`422` tests |
| Frontend hook & UI tests | `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run src/hooks/__tests__/useCourseQuiz.test.js src/hooks/__tests__/useQuizSolverStream.test.js src/components/course/__tests__/CourseQuiz.test.jsx` | All pass: Interactive Solve Mode (resume answers, edit/clear without lock, `?mode=solve` deep-link), SSE trace + live `question_solved` updates, `Use AI Answer`, AI vs. Official comparison, and `Graded vs. AI Solution` summary |
