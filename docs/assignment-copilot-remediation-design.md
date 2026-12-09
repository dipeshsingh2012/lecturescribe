# Design Doc: Academic Assignment Copilot Security, Reliability & UX Remediation

## 1. Goals & Non-Goals

### Goals
Remediate all P0–P3 findings from the Academic Assignment Copilot audit across four structured sprints without breaking live study flows or restarting running servers:
1. **Sprint 0 — Security Containment & Auth/RBAC:** Eliminate in-process `exec()` RCE, lock all ~30 assignment/studio/notebook/grading/role endpoints behind server-derived Bearer authentication (`get_current_user` / `require_teacher_user`) with strict ownership/IDOR checks, fix dataset path traversal & symlink escape, and block WeasyPrint SSRF/LFI.
2. **Sprint 1 — Kernel Hardening & Backend Reliability:** Harden `colab_kernel_service.py` with `RLIMIT_*`, `start_new_session`/`killpg`, shell-magic opt-in gate, background idle reaper, max kernel cap, and `selectors` streaming; fix Postgres connection pool leak, LLM fallback draft overwrite, and notebook RAG cache key (`formatted_context`).
3. **Sprint 2 — Pipeline, Verifier & Persistence Integrity:** Establish single source of truth between `draft_markdown` and `notebook_json`, fail cleanly on GCS upload failure, harden `studio_verification_service.py` (DOI title/author matching, `json_mode=True`, parallel HTTP checks, constraint verifier hook), enforce `ConfigDict(extra="forbid")`, and fix DB `COALESCE`/FK/index gaps.
4. **Sprint 3 — Frontend Races, Decomposition, Mobile UX & A11y:** Fix cell-run stale closures, `applyActionsBatch` output wipe, SSE `AbortController`/EOF handling, `javascript:` URL & DOMPurify hardening, fail-closed `isTutor = false`, `<900px` mobile layouts, MUI v7 `slotProps`, 21 missing `aria-label`s, deep-linking/Back navigation, and decompose the 4 monolithic components into hooks & shared sub-components.

### Non-Goals
- Deploying Docker/gVisor/Firecracker container infrastructure (not installed on this host; Sprint 1 hardens the subprocess kernel with OS rlimits, process-group isolation, and shell-magic restrictions, with containerization documented as an infra follow-up for multi-tenant cloud).
- Implementing full LangGraph/external agent orchestration frameworks (we keep zero-extra-dep Python services routed via `llm_router.invoke_chat`).
- Running `npm run build`, modifying `vite.config.js`, or restarting Uvicorn/Vite.

---

## 2. Reuse & Layer Boundaries

- **Auth & RBAC:** Reuse `backend/auth_dependencies.py` (`get_current_user`, `require_teacher_user`, `create_session_token`). Add a focused `require_course_tutor_or_owner` helper in `backend/assignment_auth.py` (or `backend/auth_dependencies.py`) so `backend/main.py` routes stay thin.
- **Frontend Auth Helper:** Reuse `localStorage.getItem('lecturescribe_session_token')` (same key managed by `frontend/src/hooks/useGoogleAuth.js`) via a small shared `frontend/src/utils/authHeaders.js` helper attached to all assignment/studio/colab `fetch()` calls.
- **Notebook Execution:** Route all Python execution (`compile_studio_ipynb`, `submit_studio_notebook_to_lms`, `approve`, `regenerate`) through `backend/colab_kernel_service.py` instead of `assignment_service.execute_code_cells()`'s in-process `exec()`.
- **HTML Sanitization:** Reuse stdlib `html.parser` (strict tag/attribute allowlist sanitizer) for backend `text/html` notebook outputs and WeasyPrint input, plus strict `DOMPurify.sanitize(html, { FORBID_TAGS: ['style', 'form', 'input', 'iframe', 'object', 'embed'], FORBID_ATTR: ['style'] })` on the frontend.
- **Frontend Notebook Primitives:** Consolidate duplicated nbformat/markdown/export helpers into `frontend/src/utils/notebookUtils.js` and shared cell-output rendering into `frontend/src/components/course/NotebookCellOutputs.jsx`.

```mermaid
flowchart TD
    UI["React Components<br/>(CourseAssignments, AssignmentStudio,<br/>ColabNotebookEditor, LectureScribeNotebook)"]
    -->|"Bearer Token + Hooks"| API["FastAPI Routes (main.py)<br/>Depends(get_current_user / require_teacher_user)<br/>Pydantic v2 extra=forbid"]
    API -->|"Ownership & Course RBAC"| SVC["Services<br/>(assignment_service, assignment_studio_service,<br/>studio_verification_service)"]
    SVC -->|"All Code Execution"| KERNEL["Hardened Subprocess Kernel<br/>(colab_kernel_service: rlimits, killpg,<br/>no shell magics, symlink-safe work_dir)"]
    SVC -->|"Restrictive url_fetcher"| PDF["WeasyPrint PDF Compiler<br/>(data:image/* only + allowlisted HTML)"]
    SVC -->|"llm_router.invoke_chat"| LLM["LLM Router"]
    SVC -->|"Returned Pooled Conn"| DB[("Neon Postgres + GCS")]
```

---

## 3. Contract Changes (API, RBAC, DB)

### 3.1 Auth, RBAC & Ownership Matrix
| Route Group | Auth Dependency | Ownership / Role Enforcement |
| :--- | :--- | :--- |
| `PATCH /api/auth/role`, `GET /api/auth/role` | `Depends(get_current_user)` | Caller may only view/update their own non-privileged preference; promoting `system_role` to `tutor` requires existing verified `teacher`/`tutor` (`Depends(require_teacher_user)`). |
| `POST .../members`, `PATCH .../publish`, `POST .../ai-grade`, `PATCH .../grade`, `POST .../assignments/upload`, `DELETE .../assignments/{id}`, `POST .../provide-dataset`, `POST .../skip-dataset`, `POST .../approve`, `POST .../regenerate`, `GET .../submissions`, `GET .../gradebook` | `Depends(require_teacher_user)` | Actor derived exclusively from `current_user["email"]`. Remove `actor_email` / `user_email` trust from request bodies/forms/queries. |
| `GET .../assignments`, `GET .../assignments/{id}`, `GET .../analysis`, `GET .../notebook`, `GET .../download/*`, `POST .../submit` | `Depends(get_current_user)` | `student_email` derived from `current_user["email"]` on submit; students can only access published assignments or their own studio/submission records. |
| All 20 `/assignments/studio/*` & `/notebook/*` routes | `Depends(get_current_user)` | Enforce `session.user_email == current_user["email"]` OR verified course tutor, AND `session.course_name == course_name`. Reject mismatches with `403`/`404`. |
| `GET/POST /api/llm/available-models` (`refresh=true`) | `Depends(require_teacher_user)` for refresh; `Depends(get_current_user)` for read | Prevents anonymous outbound LLM probing. |

### 3.2 Pydantic v2 Strictness
- Add `model_config = ConfigDict(extra="forbid")` to all assignment, studio, colab, grading, and role request models in `backend/main.py`.
- Replace untyped `Dict[str, Any]` payloads where practical with typed sub-models and bounded `Field(...)` constraints (`score >= 0`, `max_marks > 0`, `timeout_sec` capped at `1..120`, upload size caps).
- Remove client-supplied `actor_email` / `role` / `student_email` privilege fields (or ignore/reject them via `extra="forbid"` after updating frontend callers in the same change).

### 3.3 Backward-Compatible Neon Postgres DDL
- `ALTER TABLE lecturescribe_assignment_submissions`: add nullable/safe index on `(assignment_id, student_email)` and enforce referential cleanup in `delete_assignment()` (delete child submissions + GCS blobs in transaction).
- `lecturescribe_course_assignments` & `lecturescribe_assignment_submissions`: preserve backward compatibility (`IF NOT EXISTS`, nullable columns); update `update_studio_session` and `update_assignment` to use `COALESCE(%s, error_message)` unless an explicit `clear_error=True` flag is passed; remove stale memory-first read in `grade_assignment_submission()`.

---

## 4. Security & Regression Matrix

| Risk / Edge Case | Mitigation | Regression Test |
| :--- | :--- | :--- |
| Unauth / forged `actor_email` on grading, publish, members, role | `Depends(require_teacher_user)` + remove `actor_email` | `401` (no token), `403` (student token), `422` (extra/privileged fields) |
| Cross-student IDOR on `session_id` / `notebook` / `files` | Owner or tutor check on every studio/notebook route | `403`/`404` when Student B accesses Student A's `session_id` |
| In-process `exec()` RCE in `compile-ipynb` | Route execution through `colab_kernel_service` | Unit test verifying `execute_code_cells` is not called in-process |
| Path traversal (`../`, `/etc/passwd`) & symlink escape | `_safe_filename` + `os.path.islink` + `os.path.commonpath` | `400`/`403` on traversal & symlink file read/write |
| WeasyPrint SSRF (`http://169.254.169.254`, `file:///etc/passwd`) | Custom `url_fetcher` allowing only `data:image/*` + HTML sanitizer | Unit test confirming external & `file://` URLs are rejected |
| LLM exhaustion wiping `draft_markdown` | Raise/return error without overwriting `draft_markdown` | Unit test verifying prior draft preserved on LLM failure |
| Notebook RAG context empty / stale cache | Read `formatted_context` + never cache empty strings | `test_colab_notebook_chat.py` passes `59/59` |
| Frontend cell-run stale closure & `applyActionsBatch` wipe | Functional state updater / ref-backed latest cells | Vitest regression test for concurrent edit + batch run |

---

## 5. Observability & Verification

- **Structured Logging:** Use `[AssignmentAuth]`, `[ColabKernel]`, `[StudioVerifier]`, `[AssignmentStudio]` prefixes via `logger.info`/`warning` (replacing bare `print(...)` calls).
- **Backend Verification:**
  - `.venv/bin/python -m py_compile` on all modified backend modules.
  - `.venv/bin/pytest backend/tests/test_assignments.py backend/tests/test_assignment_studio.py backend/tests/test_colab_studio.py backend/tests/test_colab_notebook_chat.py backend/tests/test_assignment_security_rbac.py -q`
- **Frontend Verification:**
  - `cd /home/dipes/projects/lecturescribe/frontend && npx vitest run src/components/course/__tests__/AssignmentStudio.test.jsx src/components/course/__tests__/CourseAssignments.test.jsx src/components/course/__tests__/ColabNotebookEditor.test.jsx`
