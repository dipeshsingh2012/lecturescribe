# Design Doc: Data-Backed Quiz Model Routing & Two-Pass Direct-First Solver

- **Status**: Approved & Implementing
- **Date**: 2026-12-14
- **Scope**: `backend/llm_router.py`, `backend/quiz_solver_service.py`, `extension/background/background.js`, `extension/content/quizScanner.js`, `extension/popup/popup.js`, `scripts/mock_moodle_quiz.py`, tests

---

## 1. Goals
1. **Eliminate 10–50s wasted retries on degraded models**: Saved `llm_audit` telemetry (`window=30d&task_type=quiz`) shows `priority=1` models (`gemini-3.8-flash` at 23.4% / 19.5s avg, `gemini-4-hydrogen` at 40%, `gemini-4-carbon`/`neon`/`argon` at 0%) were being tried before healthy, fast models (`gemini-flash-lite-latest` at 98.15% / 3.38s avg, `openai/gpt-oss-120b` at 2.47s avg / 174 tok/s overall).
2. **Data-backed + convention ranking + Provider-Sharded 1.5s Hedging**: Combine cached rolling `llm_audit` reliability/latency metrics with convention priors (JSON support, TPM headroom), shard concurrent batches across top healthy providers (Groq + Gemini), and fire a 1.5s staggered hedge to the backup provider if a batch stalls.
3. **Two-pass Direct-First with Automatic RAG Fallback & Concise Output**:
   - **Pass 1 (Fast Direct LLM, `concise=True`)**: Skip GCS slide parsing and `gather_course_knowledge` RAG queries; solve directly from LLM training data in 10-question batches with compact reasoning across 3 parallel workers.
   - **Pass 2 (Automatic RAG Fallback)**: Only if Pass 1 leaves any questions unsolved/errored (and `rag_fallback=True`), gather Course RAG + slides and retry **only those remaining question IDs** in grounded 5-question batches.
4. **Simplified Extension UI & Sticky Removable Overlay**:
   - 2 primary actions (**Quick Solve & Mark**, **Overlay Only** / **Remove Overlay**) + compact utility row (**Save**, **Open**) + collapsed-by-default Q&A panel.
   - Overlay-only mode stays active as the user clicks Next across 1-question-per-page quizzes and is cleanly removable from either the page banner or the popup.

---

## 2. Reuse & Existing Primitives
- **Telemetry source**: `db_manager.get_llm_audit_dashboard(window="30d", task_type="quiz")` and `window="7d"` (already backed by `llm_audit` Postgres table).
- **LLM Router**: `llm_router.get_candidate_models(TaskType.QUIZ, est_tokens=..., preferred_model=...)` in `backend/llm_router.py`.
- **Quiz Solver**: `stream_solve_quiz_record`, `_compute_batch_solution`, `_merge_batch_solution`, `_gather_slide_context`, `_build_batch_context` in `backend/quiz_solver_service.py`.
- **Extension Quick Solve**: `solveImportedQuizWithAi` in `extension/background/background.js`.

---

## 3. Architecture & Flow

```mermaid
flowchart TD
    EXT["Extension Quick Solve\nuse_rag=false, rag_fallback=true"] --> API["POST /api/course/{course}/quiz/history/{id}/solve"]
    API --> P1["Pass 1: Direct LLM (No RAG/Slides)\n10 Qs/batch × up to 3 parallel workers"]
    P1 --> RTR["llm_router (TaskType.QUIZ)\nCached 5m llm_audit stats + convention priors"]
    RTR -->|"1st: gemini-flash-lite-latest / gpt-oss-120b"| LLM["LLM Providers"]
    LLM --> CHK{"All target Qs solved?"}
    CHK -->|"Yes (Fast Path ~2-4s)"| DONE["Persist & emit SSE done"]
    CHK -->|"No & rag_fallback=true"| P2["Pass 2: Course RAG + Slides\n5 Qs/batch for unsolved Qs only"]
    P2 --> RTR
    P2 --> DONE
```

---

## 4. API & Scoring Contracts

### 4.1 `SolveQuizRequest` (`backend/quiz_solver_service.py`)
Backward-compatible extension (`ConfigDict(extra="forbid")` preserved):
```python
class SolveQuizRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)
    force_resolve: bool = False
    preferred_model: str | None = Field(default=None, max_length=128)
    include_slides: bool = True
    auto_select_answers: bool = True
    use_rag: bool = True
    rag_fallback: bool = True
```
- **Web app default (`use_rag=True`)**: unchanged behavior (runs Course RAG + slides immediately).
- **Extension Quick Solve**: sends `{ auto_select_answers: true, use_rag: false, include_slides: false, rag_fallback: true }`.
- **SSE Events**:
  - When `use_rag=False`: emits `step` `{ id: "direct_mode", label: "Solving directly with AI (fast mode)", status: "done" }` instead of running `rag_context` up front.
  - Only when Pass 1 leaves `remaining_targets` and `rag_fallback=True`: emits `step` `{ id: "rag_fallback", label: "Retrying N unsolved question(s) with Course RAG", status: "running" | "done" }`, loads slides/RAG, and retries `remaining_targets`.

### 4.2 Data-Backed `TaskType.QUIZ` Scoring (`backend/llm_router.py`)
- Cache `llm_audit` stats in memory for `QUIZ_TELEMETRY_TTL_SEC = 300` (5 min), protected by a lock; never blocks or fails if DB/Neon is unavailable (gracefully falls back to convention priors).
- Merge `quiz` 30d stats (`weight=0.75`) with `all` 7d stats (`weight=0.25`) using Bayesian smoothing (`prior_rate=0.70, prior_calls=4`):
  - **Degraded demotion**: if `total_calls >= 5` and `observed_success_rate < 0.40`, place in tier `2` (demoted below healthy models).
  - **Healthy tier (`tier = 0`)**: score = `0.55 * smoothed_success + 0.30 * speed_score + 0.15 * convention_fit`, where:
    - `speed_score = max(0.0, 1.0 - min(avg_latency_ms, 15000) / 15000.0)`
    - `convention_fit`: prefers `supports_json=True` and models with ample TPM headroom (`est_tokens <= tpm_limit * 0.70`; penalizes Groq when `est_tokens > 5500`).
  - **Cold-start convention priors** (when telemetry is absent): `gemini-flash-lite-latest`, `openai/gpt-oss-120b` (if prompt fits TPM), `gemini-3.5-flash-lite`, then `spec.priority`.
  - Explicit `preferred_model` still overrides ordering as before.

---

## 5. Edge Cases
- **DB unreachable / unit tests without Postgres**: `_get_quiz_telemetry_snapshot()` catches errors, logs at `warning` with `[LLMRouter]`, and returns `{}` so convention priors apply cleanly.
- **All Pass 1 batches fail (e.g., transient error or strict prompt)**: `remaining_targets` equals all `targets`, and Pass 2 automatically retries with Course RAG + slides before emitting a terminal `error` event.
- **No slides / no lectures in course (e.g. mock quiz)**: Pass 1 solves directly from training data with 0 RAG dependency! If Pass 2 triggers, `gather_course_knowledge` already falls back gracefully to empty context.
- **No DB migrations**: `quiz_json` schema and `lecturescribe_course_quiz_history` table are unchanged.

---

## 6. Verification Plan
- `py_compile` on `backend/llm_router.py` and `backend/quiz_solver_service.py`.
- `pytest backend/tests/test_quiz_solver.py backend/tests/test_extension_quiz_import.py backend/tests/test_lms_quiz_parser.py -q`:
  - Unit test: data-backed `TaskType.QUIZ` ranking demotes `<40%` models (`gemini-3.8-flash`, `gemini-4-carbon`) and ranks `gemini-flash-lite-latest` / `openai/gpt-oss-120b` first.
  - Unit test: `use_rag=False` skips `gather_course_knowledge` & `get_course_resources` when Pass 1 solves all questions.
  - Unit test: `use_rag=False, rag_fallback=True` automatically invokes Course RAG + slides in Pass 2 **only** for questions that failed Pass 1.
- Extension Vitest (`extensionQuizScanner.test.js`) + `scripts/package_extension.py`.

---

## 7. Stateless Zero-Persistence Quick Solve (`POST /api/extension/quick-solve`)
- **Goal**: Skip database persistence completely for **all** Quick Solve runs (both real Moodle quizzes and local test quizzes). Only explicit **💾 Save** writes to `lecturescribe_course_quiz_history`.
- **Auth**: `Depends(_ext_get_current_user)` (returns `401` if unauthenticated).
- **Request Model (`ExtensionQuickSolveRequest`, `ConfigDict(extra="forbid")`)**:
  ```python
  class QuickSolveQuestionInput(BaseModel):
      model_config = ConfigDict(extra="forbid")
      id: int = Field(ge=1, le=1000)
      question: str = Field(min_length=1, max_length=8000)
      options: list[str] = Field(min_length=2, max_length=12)

  class ExtensionQuickSolveRequest(BaseModel):
      model_config = ConfigDict(extra="forbid")
      course_name: str = Field(default="Course", max_length=256)
      quiz_title: str = Field(default="LMS Quiz", max_length=256)
      questions: list[QuickSolveQuestionInput] = Field(min_length=1, max_length=20)
      rag_fallback: bool = True
      preferred_model: str | None = Field(default=None, max_length=128)
  ```
- **Response (`200 OK`, JSON)**:
  ```json
  {
    "status": "success",
    "success": true,
    "model": "OpenAI GPT-OSS 120B",
    "used_rag_fallback": false,
    "elapsed_ms": 1120,
    "solutions": [
      {
        "id": 1,
        "predicted_index": 0,
        "confidence": "high",
        "reasoning": "Bagging averages bootstrap trees to reduce variance.",
        "model": "OpenAI GPT-OSS 120B"
      }
    ]
  }
  ```
- **Behavior**:
  - **Zero DB reads/writes** on Pass 1: calls `_solve_batch_hedged(..., concise=True)` directly on the visible question(s) (typically 1 question).
  - If any question fails Pass 1 and `rag_fallback=True`: retries only those failed question(s) using `gather_course_knowledge` (still **zero DB writes**).
  - Extension `background.js`: extracts visible questions directly from the active tab (`EXTRACT_VISIBLE_QUESTIONS`), calls `POST /api/extension/quick-solve` (caching solved pairs in `chrome.storage.session` for that tab only, never in Postgres), and applies/overlays immediately.
  - **Negative tests**: `401` unauthenticated, `422` extra/forbidden fields or `<2` options, and assertion that `save_course_quiz_history` is **never called** during quick-solve.

