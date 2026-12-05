# LLM Model Analyser — Python Package & Sidecar Architecture (`llmaudit`)

> **Goal:** Extract LectureScribe's LLM performance auditing and rolling analytics into a standalone, reusable Python package that runs **New Relic / Datadog APM-style** — a thin in-process auto-instrumentation agent paired with a lightweight sidecar daemon and embedded rolling-analysis dashboard.

---

## 1. Motivation & Design Principles

Modern AI apps route requests across multiple LLM providers (Gemini, Groq, OpenAI, Anthropic) with fallback chains, tight timeouts, and rate-limit cooldowns. Embedding telemetry directly into every app creates boilerplate and couples business logic to database writes.

A **Python Agent + Sidecar** design solves this cleanly:
- **Zero-boilerplate instrumentation:** Auto-patch HTTP/SDK clients (`requests`, `httpx`, `openai`, `groq`, `google-genai`, `anthropic`) via a 1-line `llmaudit.init()` or a New Relic-style launcher (`llmaudit-run uvicorn ...`).
- **Zero-impact failure mode:** The host app fires JSON events over `localhost` on a bounded background queue with short timeouts (`50ms`). If the sidecar is down or the DB is slow, events drop silently without affecting app latency or reliability.
- **Process & storage isolation:** Batching, retries, DB persistence, rolling aggregations, and the dashboard UI run in the sidecar — never competing with the main app's event loop or memory.
- **Portable across environments:** Works identically in local dev (SQLite + CLI sidecar), Docker Compose, Kubernetes, and **Google Cloud Run multi-container sidecars**.

---

## 2. High-Level Architecture

```mermaid
flowchart LR
    subgraph Host["Host Python Process (e.g. LectureScribe API)"]
        App["App / LLM Router"]
        Ctx["llmaudit.context() (contextvars)"]
        Agent["Auto-Patcher Agent (requests / httpx / SDKs)"]
        Q["Bounded In-Memory Queue"]
        App --> Ctx --> Agent --> Q
    end

    subgraph Sidecar["llmaudit-sidecar Process / Container (localhost:4318)"]
        Ingest["POST /v1/events (Batch Ingest)"]
        Buf["Batch Writer + SIGTERM Drain"]
        API["Rolling Analytics & Export API"]
        UI["Embedded React Rolling Dashboard"]
        Ingest --> Buf
    end

    subgraph Storage["Storage Backend"]
        DB["PostgreSQL (Prod) / SQLite (Local)"]
    end

    Q -- "Local HTTP / Unix Socket" --> Ingest
    Buf --> DB
    API --> DB
    UI --> API
```

---

## 3. Package Layout (`pyproject.toml`)

A single PyPI-ready package ships both the minimal agent and the optional sidecar/dashboard via extras:

```text
llmaudit/
├── pyproject.toml
├── README.md
├── src/
│   └── llmaudit/
│       ├── __init__.py              # init(), context(), trace(), mark_parse_error()
│       ├── config.py                # env vars & runtime config
│       ├── context.py               # contextvars for task_type, trace_id, attempt_index, custom tags
│       ├── redaction.py             # API key / Bearer token scrubber
│       ├── transport.py             # non-blocking local HTTP / Unix socket sender + ring buffer
│       ├── providers/
│       │   ├── base.py              # URL matcher & response metadata interface
│       │   ├── gemini.py            # usageMetadata, finishReason, safetyRatings
│       │   ├── groq.py              # usage, x_groq, x-ratelimit-* headers
│       │   ├── openai.py            # usage, reasoning_tokens, cached_tokens
│       │   └── anthropic.py         # input/output/cache tokens, stop_reason
│       ├── instrumentation/
│       │   ├── patch_requests.py    # wraps requests.Session.request
│       │   ├── patch_httpx.py       # wraps httpx.Client.send & AsyncClient.send
│       │   └── bootstrap.py         # sitecustomize / llmaudit-run CLI hook
│       └── sidecar/                 # installed via pip install "llmaudit[sidecar]"
│           ├── app.py               # FastAPI/Starlette ingest + analytics + static UI server
│           ├── cli.py               # `llmaudit-sidecar` & `llmaudit-run` entrypoints
│           ├── writer.py            # batched async writer + SIGTERM graceful drain
│           ├── pricing.py           # versioned per-1M token cost catalog
│           ├── storage/
│           │   ├── base.py          # abstract storage interface
│           │   ├── postgres.py      # PostgreSQL adapter (psycopg / asyncpg)
│           │   └── sqlite.py        # zero-config local SQLite adapter
│           └── static/              # pre-built Vite bundle of the rolling dashboard UI
└── ui/                              # React/Vite source for the rolling dashboard
```

### Installation Modes
```bash
# 1. Host application (minimal dependencies: stdlib + optional requests/httpx)
pip install llmaudit

# 2. Sidecar daemon + embedded dashboard UI
pip install "llmaudit[sidecar]"

# 3. Sidecar with PostgreSQL support
pip install "llmaudit[sidecar,postgres]"
```

---

## 4. In-Process Agent Design

### 4.1 Activation Patterns
**Option A — CLI Wrapper (zero code changes, New Relic style):**
```bash
LLMAUDIT_SERVICE=lecturescribe \
LLMAUDIT_SIDECAR_URL=http://127.0.0.1:4318 \
llmaudit-run uvicorn backend.main:app --port 8000
```
`llmaudit-run` injects a temporary `PYTHONPATH` shim containing `sitecustomize.py` that invokes `llmaudit.init()` before the target command imports `requests`/`httpx`.

**Option B — Explicit 1-line startup call:**
```python
import llmaudit

llmaudit.init(
    service="lecturescribe",
    environment="production",
    sidecar_url="http://127.0.0.1:4318",
)
```

### 4.2 What Auto-Patching Captures Automatically
By wrapping `requests.Session.request` and `httpx.(Async)Client.send`, every call to a recognized LLM host automatically records:
- **Provider & model name** (from URL path for Gemini, request JSON `model` field for Groq/OpenAI/Anthropic)
- **Outcome classification:** `success`, `timeout` (`ReadTimeout` / `ConnectTimeout` / HTTP `408`/`504`), `rate_limited` (`429`), `http_error` (`4xx`/`5xx`), `empty_response`, `network_error`, `exception`
- **Latency & timeout budget:** `latency_ms` (`time.perf_counter()`) alongside the configured `timeout_sec`
- **Exact token usage & throughput:** `prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens`, `cached_tokens`, `tokens_per_sec`
- **Provider diagnostics:** `finish_reason`, `retry-after`, `x-ratelimit-remaining-*`, `x-request-id`, `safety_ratings`
- **Payload sizing & config:** `prompt_chars`, `response_chars`, `temperature`, `max_tokens`, `json_mode`, `multimodal`
- **Secret redaction:** `?key=...`, `Bearer ...`, `AIza...`, `gsk_...`, `sk-...` are scrubbed before queuing

### 4.3 Optional Semantic Context (`contextvars`)
HTTP interception alone cannot see app-level intent, fallback chains, or post-HTTP JSON validation failures. A lightweight context manager fills that gap without polluting function signatures:

```python
with llmaudit.trace(task="comprehensive_summary", video_id=vid, user_email=email) as tr:
    for candidate in candidates:
        raw = call_model(candidate)  # auto-captured with shared request_id & auto-incremented attempt_index
        parsed = validate(raw)
        if parsed is None:
            tr.mark_last_attempt_failed("parse_error", "JSON schema mismatch")
            continue
        return parsed
```

---

## 5. Sidecar Daemon & Storage Design

### 5.1 Local Ingest & Flushing
- `POST http://127.0.0.1:4318/v1/events` accepts single events or batches (`{"events": [...]}`).
- Sidecar buffers events in memory and flushes to storage every **1–2 seconds** or **25 events** (whichever comes first).
- Handles `SIGTERM` / `SIGINT` by draining the in-memory buffer synchronously before exit — critical for Cloud Run scale-to-zero.

### 5.2 Event Schema (`llmaudit_events`)
| Group | Columns |
| :--- | :--- |
| **Identity** | `id`, `service_name`, `environment`, `request_id`, `attempt_index`, `created_at` |
| **Model & Task** | `provider`, `model_name`, `task_type`, `caller`, `preferred_model` |
| **Outcome** | `status`, `http_status_code`, `error_type`, `error_message`, `finish_reason` |
| **Latency** | `latency_ms`, `timeout_sec` |
| **Tokens & Cost** | `prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens`, `cached_tokens`, `prompt_chars`, `response_chars`, `tokens_per_sec`, `estimated_cost_usd` |
| **Config & Context** | `temperature`, `max_tokens`, `json_mode`, `multimodal`, `cooldown_triggered_sec`, `tags` (`JSONB` — e.g. `video_id`, `course_name`, `user_email`), `extra_metadata` (`JSONB` — rate-limit headers, safety ratings) |

### 5.3 Sidecar API & Embedded Rolling UI
The sidecar exposes:
- `GET /health` — liveness & buffer stats
- `GET /api/dashboard?window=1h|6h|24h|7d|30d|90d&service=...&provider=...&task_type=...&model_name=...`
- `GET /api/events?window=...&status=...&model_name=...&limit=100`
- `GET /api/export?window=30d&format=csv|jsonl`
- `GET /` — serves the pre-built React rolling dashboard (KPIs, rolling outcome stacked bars, rolling p50/p95 latency trends, model leaderboard, fallback chain inspector, and CSV/JSONL export)

---

## 6. Deployment Patterns

### 6.1 Local Development (Zero Docker)
```bash
# Terminal 1: Start sidecar with local SQLite + dashboard on http://localhost:4318
llmaudit-sidecar --port 4318 --db sqlite:///./llmaudit.db

# Terminal 2: Launch app with auto-instrumentation
LLMAUDIT_SERVICE=lecturescribe llmaudit-run uvicorn backend.main:app --reload
```

### 6.2 Google Cloud Run Multi-Container Sidecar
Cloud Run natively supports sidecar containers sharing `localhost` in a single service revision:

```yaml
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: lecturescribe-api
spec:
  template:
    spec:
      containers:
        - name: app
          image: us-central1-docker.pkg.dev/lecturescribe-509611/services/lecturescribe-api:latest
          ports:
            - containerPort: 8080
          env:
            - name: LLMAUDIT_SERVICE
              value: lecturescribe-api
            - name: LLMAUDIT_SIDECAR_URL
              value: http://127.0.0.1:4318
          resources:
            limits:
              cpu: "1"
              memory: 1Gi

        - name: llmaudit-sidecar
          image: us-central1-docker.pkg.dev/lecturescribe-509611/services/llmaudit-sidecar:latest
          args: ["--port", "4318"]
          env:
            - name: LLMAUDIT_DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: DATABASE_URL
                  key: latest
          resources:
            limits:
              cpu: "0.25"
              memory: 256Mi
```

> **Cloud Run Tip:** Under default request-based CPU allocation, keep the sidecar's flush interval short (`1s`) and implement `SIGTERM` buffer draining so queued events are never lost when an instance scales down.

---

## 7. Migration Path from LectureScribe

Everything already built inside LectureScribe maps 1-to-1 into the new package:

| Existing LectureScribe File | Extracted Target in `llmaudit` |
| :--- | :--- |
| [`backend/llm_audit.py`](file:///home/dipes/projects/lecturescribe/backend/llm_audit.py) | `llmaudit/redaction.py`, `llmaudit/providers/{gemini,groq}.py`, `llmaudit/transport.py` |
| `lecturescribe_llm_audit_logs` & queries in [`backend/database.py`](file:///home/dipes/projects/lecturescribe/backend/database.py) | `llmaudit/sidecar/storage/postgres.py` + `sqlite.py` |
| `/api/llm-audit/*` in [`backend/main.py`](file:///home/dipes/projects/lecturescribe/backend/main.py) | `llmaudit/sidecar/app.py` |
| [`frontend/src/components/views/LLMAuditView.jsx`](file:///home/dipes/projects/lecturescribe/frontend/src/components/views/LLMAuditView.jsx) | `ui/` -> compiled into `llmaudit/sidecar/static/` |

Once extracted, LectureScribe replaces its custom audit hooks with `llmaudit.init(service="lecturescribe")` + `llmaudit.trace(...)` inside `LLMRouter.invoke_chat`.

---

## 8. Implementation Roadmap

1. **Phase 1 — Extract Core Package & Local Sidecar**
   - Scaffold `pyproject.toml`, `llmaudit.init()`, `requests` + `httpx` auto-patchers, `contextvars` trace helper, Gemini/Groq extractors, and `llmaudit-sidecar` with SQLite + PostgreSQL adapters.
   - Bundle `LLMAuditView.jsx` as the embedded sidecar UI.
2. **Phase 2 — Containerize & Cloud Run Sidecar**
   - Add slim `Dockerfile.sidecar` (`python:3.12-slim`, `<120MB`), `SIGTERM` drain, and Cloud Run multi-container service manifest.
   - Add `llmaudit-run` CLI wrapper for zero-code-change onboarding.
3. **Phase 3 — Advanced Model Intelligence**
   - Add OpenAI & Anthropic provider extractors + versioned token pricing (`estimated_cost_usd`).
   - Add fallback-chain waterfall view (inspect every attempt under a `request_id`).
   - Add webhook/Slack alerts for timeout or 429 spikes and an automated **"Best Model per Task"** routing advisor.
