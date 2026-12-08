# Username/Email & Password Authentication — Technical Design

## 1. Problem Statement & Goals

### Problem
On restricted college networks and lab machines, Google OAuth (`accounts.google.com`) is blocked, preventing students from signing into LectureScribe and accessing their saved courses, progress, quizzes, and notes.

### Goals
- Provide a fast, zero-external-dependency **Username/Email + Password** authentication flow (`Register`, `Sign In`, and `Set/Update Password`) that works completely offline from Google's servers.
- Reuse the existing `lecturescribe_users` table and frontend `googleUser` session state so password-authenticated users seamlessly share the exact same courses, lecture progress, quizzes, notes, and role settings (including linking to an existing Google account by email).
- Keep Google Sign-In working alongside password login (and fix the Incognito popup-blocker bug by prefetching `client_id` on mount + wiring `error_callback`).

### Non-Goals
- No third-party auth libraries (`bcrypt`/`passlib`/`pyjwt`) — uses Python stdlib `hashlib.scrypt` + `secrets` + `hmac.compare_digest`.
- No email-verification SMTP pipeline in v1.

---

## 2. Reused Architecture & Shared Modules

| Layer | Reused Module | Reuse / Extension |
|---|---|---|
| Password Hashing | `backend/password_auth.py` *(new stdlib helper)* | `hash_password()` / `verify_password()` using `hashlib.scrypt` (`n=16384, r=8, p=1`) + constant-time `hmac.compare_digest`. |
| Persistence | [backend/database.py](file:///home/dipes/projects/lecturescribe/backend/database.py) | Additive `ALTER TABLE lecturescribe_users` (`username`, `password_hash`) + `register_password_user()`, `authenticate_password_user()`, `update_user_password()`. |
| API Routes | [backend/main.py](file:///home/dipes/projects/lecturescribe/backend/main.py) | Add `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/set-password` next to existing `/api/auth/session`. |
| Auth Hook | [frontend/src/hooks/useGoogleAuth.js](file:///home/dipes/projects/lecturescribe/frontend/src/hooks/useGoogleAuth.js) | Add `handlePasswordLogin`, `handlePasswordRegister`, `handleSetPassword`, plus prefetching `/api/cloud/gdrive/status` on mount & `error_callback`. |
| UI | `frontend/src/components/modals/AuthModal.jsx` *(new)*, [Header.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/layout/Header.jsx), [App.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/App.jsx) | Sign In / Create Account modal triggered from Header `"Sign In"` button; `"Set / Change Password"` option in signed-in profile menu. |

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    BTN["Header 'Sign In' Button"] --> MODAL["AuthModal.jsx<br/>(Sign In / Register tabs)"]
    MODAL -->|POST /api/auth/login| API["backend/main.py"]
    MODAL -->|POST /api/auth/register| API
    API --> HASH["backend/password_auth.py<br/>(stdlib hashlib.scrypt)"]
    API --> DB["lecturescribe_users<br/>(email, username, password_hash)"]
    DB --> SESSION["Frontend useGoogleAuth<br/>localStorage + userRole + course library"]
```

---

## 4. Data Model & API Contracts

### Schema Extension (`lecturescribe_users`) — Backward-Compatible
```sql
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS username VARCHAR(64);
ALTER TABLE lecturescribe_users ADD COLUMN IF NOT EXISTS password_hash TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower
    ON lecturescribe_users (LOWER(username)) WHERE username IS NOT NULL;
```

### API Endpoints
- **`POST /api/auth/register`**
  - Request: `{ "username": "dipesh", "email": "dipesh@example.com", "password": "...", "name": "Dipesh" }`
  - Validation: `username` (3–32 chars, alphanumeric/`_`/`-`/`.`), valid `email`, `password` (≥ 8 chars).
  - Behavior: If `email` already exists with a `password_hash`, returns `409 Conflict`. If `email` already exists from Google OAuth (`password_hash IS NULL`), links the `username` & `password_hash` to that existing user row so their library/progress carry over. If `username` is taken by another user, returns `409 Conflict`.
  - Response: `{ "status": "success", "user": { "email", "username", "name", "picture", "auth_provider": "password" }, "effective_role", "system_role", "course_roles" }`.
- **`POST /api/auth/login`**
  - Request: `{ "identifier": "dipesh or dipesh@example.com", "password": "..." }`
  - Behavior: Looks up user by `LOWER(username)` or `LOWER(email)`, verifies `scrypt` hash in constant time, updates `last_login_at`. Invalid credentials return `401 Unauthorized` with a generic error message (no user enumeration).
  - Response: Same shape as `/api/auth/register`.
- **`POST /api/auth/set-password`**
  - Request: `{ "email": "...", "username": "...", "new_password": "...", "current_password": "..." (required if password already set) }`
  - Behavior: Allows an already signed-in Google or password user to set or update their password.

---

## 5. Edge Cases, Failure Modes & Observability
- **Constant-time verification**: Uses `hmac.compare_digest` and runs a dummy verification on unknown identifiers to avoid timing leaks.
- **Google-only account logging in with password**: Returns `401` with a clear hint to use Register / Set Password first if no password has been configured yet.
- **Offline/in-memory DB mode**: Full in-memory fallback in `RelationalDBManager` so pytest runs offline without PostgreSQL.
- **Observability**: Structured `[PasswordAuth]` logs on registration, login success/failure, and password updates (never logging raw passwords or hashes).

---

## 6. Verification Strategy
- **Backend (`pytest`)**: `backend/tests/test_password_auth.py` covering `scrypt` hashing/verification, registration, duplicate username/email rejection, Google-account linking by email, login by username and by email, wrong-password `401`, and `set-password`.
- **Frontend (`vitest`)**: Update `useGoogleAuth.test.js` and add `AuthModal.test.jsx` covering Sign In / Register form submission, validation, error display, and Incognito `client_id` prefetch.
