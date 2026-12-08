# Student & Teacher Profile Management — Technical Design

## 1. Problem Statement, Goals & Non-Goals

### Problem
LectureScribe currently stores only basic login metadata (`email`, `username`, `name`, `picture_url`, `system_role`, `active_view_role`) in `lecturescribe_users` and has no dedicated Profile Management view or persona-specific academic metadata for **Students** vs **Teachers/Tutors**. Furthermore, protected endpoints need server-derived session authentication (`Authorization: Bearer <token>`) rather than trusting client-supplied `email` or `role`.

### Goals
- Provide a dedicated `/profile` experience supporting both **Student** and **Teacher/Tutor** personas with role-specific academic profiles, bio/social links, enrolled course overview, and account security (password setup/change).
- Enforce server-side identity, IDOR prevention, role-based access control (`student` vs `tutor`), and strict Pydantic v2 mass-assignment protection (`ConfigDict(extra="forbid")`).
- Keep `backend/main.py` thin by isolating auth dependencies (`backend/auth_dependencies.py`) and profile business logic + DB/Redis orchestration (`backend/profile_service.py`).
- Keep React components small and presentational (`≤ 180 lines`) using MUI v7 (`slotProps`, `<Grid size={{ xs: 12, md: 6 }}>`) and explicit accessibility labels.

### Non-Goals
- No third-party JWT/auth dependencies (uses Python stdlib `hmac` + `hashlib.sha256` + `base64` signed session tokens).
- No file-upload avatar storage in v1 (uses existing Google avatar URL or validated HTTPS `avatar_url`).

---

## 2. Component & Layer Boundaries (Decoupling)

| Layer | Module | Responsibility (Strict Boundary) |
|---|---|---|
| **Auth Dependencies** | `backend/auth_dependencies.py` *(new)* | Signed HMAC-SHA256 session token creation/verification; FastAPI dependencies `get_current_user` (`401`) and `require_teacher_user` (`403`). Zero SQL queries inside token helpers. |
| **Profile Service** | `backend/profile_service.py` *(new)* | Pydantic v2 `ConfigDict(extra="forbid")` schemas (`StudentProfileUpdateRequest`, `TeacherProfileUpdateRequest`), URL/field validation, IDOR checks, and coordinated DB + Redis invalidation. |
| **Repository / DB** | [backend/database.py](file:///home/dipes/projects/lecturescribe/backend/database.py) | Idempotent Neon PostgreSQL schema additions on `lecturescribe_users` + parameterized `get_user_profile()`, `update_user_profile()`, and in-memory fallback. |
| **HTTP Routes (Thin)** | [backend/main.py](file:///home/dipes/projects/lecturescribe/backend/main.py) | Thin FastAPI routes (`≤ 15 lines` each) delegating to `auth_dependencies` + `profile_service`; attach `session_token` to existing `/api/auth/*` responses. |
| **Frontend Hook** | `frontend/src/hooks/useUserProfile.js` *(new)* | Fetches/updates `/api/profile/me*` with `Bearer` token, manages loading/saving/error state, and syncs updated user fields to `useGoogleAuth`. |
| **Frontend Views** | `ProfileView.jsx`, `GeneralProfileForm.jsx`, `PersonaProfileForm.jsx` *(new, ≤ 160 lines each)* | Purely presentational MUI v7 components (`slotProps`, `<Grid size={...}>`, explicit form labels). |
| **Routing & Shell** | [routing.js](file:///home/dipes/projects/lecturescribe/frontend/src/utils/routing.js), [Header.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/layout/Header.jsx), [App.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/App.jsx) | `/profile` route via `isProfilePath()`, Header `"My Profile"` link (`LinkBehavior`), and `session_token` persistence in `useGoogleAuth.js`. |

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    UI["ProfileView + Forms<br/>(Presentational MUI v7)"] --> HOOK["useUserProfile.js<br/>(Bearer token + state)"]
    HOOK --> ROUTE["backend/main.py<br/>(Thin FastAPI Routes)"]
    ROUTE --> DEP["auth_dependencies.py<br/>get_current_user / require_teacher_user"]
    DEP --> SVC["profile_service.py<br/>Pydantic extra='forbid' + IDOR + RBAC"]
    SVC --> DB["database.py<br/>lecturescribe_users (Neon PG)"]
    SVC --> REDIS["redis_service.py<br/>invalidate_user(email)"]
```

---

## 4. Data Model & API Contracts

### Backward-Compatible Neon PostgreSQL Migration (`lecturescribe_users`)
All columns are nullable or specify explicit server `DEFAULT`s with `IF NOT EXISTS`:
```sql
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS bio TEXT DEFAULT '';
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS institution VARCHAR(255) DEFAULT '';
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS department VARCHAR(255) DEFAULT '';
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS timezone VARCHAR(64) DEFAULT 'UTC';
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS social_links JSONB DEFAULT '{}'::jsonb;
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS student_profile JSONB DEFAULT '{}'::jsonb;
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS teacher_profile JSONB DEFAULT '{}'::jsonb;
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
```

### API Contracts
- **Auth Token Issuance** (backward-compatible additive field):
  - `POST /api/auth/session`, `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/set-password` now include `"session_token": "<hmac-signed-token>"` in their JSON response.
- **`GET /api/profile/me`** *(Requires `Authorization: Bearer <token>`)*:
  - Returns full profile for the server-verified user: `{ status, profile: { email, username, name, picture_url, bio, institution, department, timezone, social_links, student_profile, teacher_profile, system_role, active_view_role, effective_role, is_tutor, has_password, course_roles, created_at, updated_at } }`. Never includes `password_hash`.
- **`PATCH /api/profile/me/student`** *(Requires `get_current_user`; Pydantic `extra="forbid"`)*:
  - Allowed fields: `name`, `username`, `bio`, `picture_url`, `institution`, `department`, `timezone`, `social_links` (`linkedin`, `github`, `website`), `student_id`, `program`, `semester`, `graduation_year`, `learning_goals`.
  - Rejects privileged fields (`role`, `system_role`, `is_admin`, `password_hash`, `email`) with `422`.
- **`PATCH /api/profile/me/teacher`** *(Requires `require_teacher_user`; Pydantic `extra="forbid"`)*:
  - Allowed fields: common base fields + `faculty_title`, `office_hours`, `office_location`, `research_interests`, `specializations`.
  - Returns `403 Forbidden` if called by a `student`.
- **`GET /api/profile/user/{target_email}`** *(Requires `get_current_user`)*:
  - Returns target profile ONLY if `target_email == current_user.email` OR `current_user.is_tutor`; otherwise returns `403 Forbidden` (IDOR guard).

---

## 5. Regression & Security Impact Matrix

| Area / Risk | Blast Radius | Mitigation & Verification |
|---|---|---|
| **Mass Assignment (`role`, `is_admin`, `password_hash`)** | Profile `PATCH` endpoints | Strict Pydantic v2 `ConfigDict(extra="forbid")` + role-specific field allowlists → `422` test. |
| **IDOR (Cross-User Access)** | `GET /api/profile/user/{email}` & `PATCH /api/profile/me/*` | Identity derived exclusively from HMAC-verified `Bearer` token; cross-student access → `403` test. |
| **Privilege Escalation (`student` → `teacher`)** | `PATCH /api/profile/me/teacher` | `require_teacher_user` FastAPI dependency checks server DB role → `403` test for students. |
| **Stale Cache After Mutation** | `lecturescribe_users` + Redis user keys | `profile_service.py` calls `db_manager.invalidate_user_cache(email)` + `redis_cache.invalidate_user(email)` in the same flow. |
| **Existing Auth / Header Tests** | `test_password_auth.py`, `Header.test.jsx`, `useGoogleAuth.test.js` | Additive `session_token` field + optional `onNavigateProfile` prop preserve 100% backward compatibility. |
| **Observability** | Auth & Profile routes | Structured `[ProfileService]` and `[AuthToken]` logs (never logging tokens or password hashes). |

---

## 6. Verification Plan
- **Backend (`pytest`)**: `backend/tests/test_profile_management.py` covering:
  - Happy path: `GET /api/profile/me`, student profile update, teacher profile update, Redis + memory cache invalidation.
  - Edge cases: invalid/expired token (`401`), duplicate username (`409`), non-HTTPS social URLs (`400`/`422`).
  - Negative RBAC & Security: `401` unauthenticated, `403` student calling `PATCH /api/profile/me/teacher`, `403` student reading another student's profile (IDOR), `422` extra/privileged fields (`role`, `system_role`, `is_admin`, `password_hash`).
- **Frontend (`vitest`)**: `frontend/src/components/profile/__tests__/ProfileView.test.jsx` + existing `Header.test.jsx` & `useGoogleAuth.test.js` verifying Student vs Teacher tabs, form submission, MUI v7 zero-warning rendering, and accessibility labels.
