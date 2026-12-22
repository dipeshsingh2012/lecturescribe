# LLM Latency & Timeout Resilience Architecture Plan

## 1. Empirical Baseline (from `lecturescribe_llm_audit_logs`)

Live audit telemetry reveals why requests feel slow and time out frequently:

| Model | Task | Status | Calls | Avg Latency | p95 Latency | Notes |
|---|---|---|---|---|---|---|
| `gemini-3.8-flash` | `quiz` / `summary_sections` | `timeout` | **39** | **48.3s** | **50.9s** | Hangs until full read timeout before fallback |
| `gemini-3.8-flash` | `quiz` / `summary_sections` | `rate_limited` / `http_error` | **61** | 4.9s | 13.7s | Wasted retries before falling back |
| `gemini-4-neon` / `gemini-4-carbon` | `summary` / `quiz` | `rate_limited` | **194** | 0.5s | 2.4s | Repeatedly probed despite quota exhaustion |
| `gemini-4-argon` | `summary_sections` | `http_error` | **25** | 0.5s | 0.8s | Consistently failing in candidate list |
| `gemini-4-hydrogen` | `quiz` / `studio` | `success` | 26+ | **9.7s–38s** | **33.4s+** | Unbounded `reasoning_tokens` inflates latency |
| `gemini-flash-lite-latest` | `assignment` / `quiz` / `summary` | `success` | **153+** | **3.3s–6.4s** | **6.5s–12.4s** | Consistently fast & reliable |
| `openai/gpt-oss-120b` (Groq) | `topic_tags` / `quiz` / `summary` | `success` | **117+** | **1.8s–4.3s** | **6.1s–6.4s** | Fastest low-latency fallback |

---

## 2. Root Causes
1. **No Global Request Deadline**: `LLMRouter.invoke_chat` applies `timeout` *per candidate* sequentially. Two hung attempts = 100–120s wait.
2. **Unbounded Thinking Tokens**: Reasoning models (`gemini-4-hydrogen`, `gemini-3.8-flash`) have no `thinkingConfig.thinkingBudget` cap on lightweight interactive turns (scoping, Q&A, style check).
3. **Blocking Non-Streaming UX**: Studio `start`, `chat`, `generate_first_draft`, and `refine_existing_draft` wait for the entire completion before sending byte 1.
4. **Weak Circuit Breaking on Timeouts & 429s**: Models with repeated 50s timeouts or 429 storms stay near the front of `get_candidate_models()`.
5. **Oversized Per-Turn Prompts**: Full course RAG + workspace PDFs + full draft are re-sent on every conversational turn, slowing TTFT and triggering Groq TPM limits.

---

## 3. Phased Plan

### Phase 1 — Router Hardening & Latency Cut (Immediate, High Impact)
- **Global Deadline & Split Timeouts (`backend/llm_router.py`)**:
  - Add `total_deadline_sec` to `invoke_chat` (default `45s` for interactive chat, `90s` for full drafts).
  - Use tuple timeouts `(connect=5, read=min(per_attempt, remaining_deadline))` so dead sockets fail in 5s and total wait is strictly bounded.
- **Task-Aware Thinking Budgets (`backend/llm_router.py`)**:
  - Add optional `thinking_budget: Optional[int]` parameter forwarded into Gemini `generationConfig.thinkingConfig.thinkingBudget`.
  - Defaults: `0` for `TOPIC_TAGS`, `QUICK_SOLVE`, `style_check`, and `scoping_chat`; `512` for `QUIZ` / `SUMMARY_SECTIONS`; `2048` for complex `ASSIGNMENT` drafts/derivations.
- **Timeout-Aware Circuit Breaker (`backend/llm_router.py`)**:
  - Exponential backoff cooldowns in Redis on consecutive timeouts/429s (`60s -> 180s -> 600s -> 1800s`).
  - Extend telemetry demotion to penalize **high timeout rate** (>25% timeouts) and **high p95 latency** (>25s) in addition to low success rate.
  - Remove or permanently deprioritize chronically failing models (`gemini-4-argon`).
- **Fast-by-Default Routing (`backend/assignment_studio_service.py`)**:
  - Default interactive scoping chat, Q&A, and style-check to fast tier (`gemini-flash-lite-latest` / `openai/gpt-oss-120b`), reserving heavy reasoning models (`gemini-4-hydrogen` / `gemini-4-carbon`) for first-draft synthesis and complex multi-part notebooks (or explicit user model override).

### Phase 2 — Native Token Streaming & Cancel Support (Perceived Latency → ~1s)
- **`LLMRouter.invoke_chat_stream(...)` (`backend/llm_router.py`)**:
  - Support Gemini `:streamGenerateContent?alt=sse` and Groq `stream: true` yielding `{type: "token", text: "..."}` and `{type: "meta", model, request_id, latency_ms}`.
- **Studio SSE Chat Endpoint (`backend/main.py` & `AssignmentStudio.jsx`)**:
  - Add `POST /api/course/{course_name}/assignments/studio/{session_id}/chat-stream` (`StreamingResponse(..., media_type="text/event-stream")`) emitting `{type: "step", step: ...}` (reusing the `AGENTS.md` SSE trace convention) + `{type: "token", delta: ...}` + `{type: "done", ...}`.
  - Frontend renders tokens live with an `AbortController` **Stop Generating** button.

### Phase 3 — Hedged Fallbacks & Prompt Context Optimization
- **First-Byte Hedged Fallback**: For interactive streaming calls, if the primary model produces zero bytes within `8s`, fire a hedged request to `gemini-flash-lite-latest` / `openai/gpt-oss-120b` and cancel the slower stream once the faster one begins yielding.
- **Prompt Budgeting & Context Caching**:
  - Send compact course-RAG summaries (~2k chars) on routine chat turns instead of full 12k-char dumps; reserve full RAG + PDF dumps for `start` and `generate_first_draft`.
  - Evaluate Gemini Explicit Context Caching for sessions with large uploaded PDFs (>32k tokens).

---

## 4. Target SLOs & Verification
- **Interactive chat TTFT**: `< 1.5s` (Phase 2 streaming), `< 6s` total completion (Phase 1 fast routing + thinking budget).
- **Hard timeout ceiling**: Zero requests exceeding `total_deadline_sec` (`45s` interactive / `90s` full draft).
- **Timeout rate**: `< 2%` across all tasks (verified via `lecturescribe_llm_audit_logs` query).
- **Tests**: Unit tests in `backend/tests/test_llm_router.py` for `total_deadline_sec`, `(connect, read)` tuple timeouts, `thinkingConfig.thinkingBudget`, exponential timeout cooldowns, and streaming fallback.
