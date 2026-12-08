---
name: db-security-review
description: Pre-merge security, RBAC, and database migration audit checklist for LectureScribe. Trigger whenever modifying authentication, session handling, RBAC (student vs teacher/tutor), user/profile/enrollment schemas, or Neon PostgreSQL migrations. Do NOT use for purely visual UI tweaks or unrelated frontend changes.
---

# Database, Auth & RBAC Security Audit

Run this checklist before finalizing any change that touches authentication, session state, role permissions, user/profile/enrollment endpoints, or Neon PostgreSQL schemas.

## 1. Authentication & IDOR Prevention
- [ ] **Server-derived identity**: Every protected endpoint derives the acting user from verified session/auth state via a FastAPI dependency—never trusts a client-supplied `user_id`, `email`, or `role` in body/query params for authorization.
- [ ] **Ownership & cross-user guards (IDOR)**: Resource reads/writes verify `record.owner == current_user` (or verified `teacher`/`tutor` enrollment in that course); unauthorized cross-user access returns `403` or `404`.
- [ ] **Role enforcement (`student` vs `teacher`/`tutor`)**: Instructor-only mutations (grading, course roster management, role grants) enforce role checks server-side, never UI-only.

## 2. Input Validation & Mass-Assignment Protection
- [ ] **Strict Pydantic v2 schemas**: All request bodies use `BaseModel` with `model_config = ConfigDict(extra="forbid")` (no untyped `dict` bodies).
- [ ] **Role-specific field allowlists**: Profile update schemas explicitly allow only user-editable fields—privileged columns (`role`, `system_role`, `is_admin`, `password_hash`, `id`) are never writable from profile endpoints.

## 3. SQL & Credential Hygiene
- [ ] **Parameterized SQL only**: Every `psycopg2` query passes user values via `%s` placeholders—zero string formatting (`f"..."` / `%` / `+`) of untrusted values into SQL.
- [ ] **Secret & password safety**: Passwords use stdlib `hashlib.scrypt` + random salt + `hmac.compare_digest` (constant-time verification). Never log plaintext passwords, password hashes, or OAuth tokens; never return `password_hash` in API responses.

## 4. Neon PostgreSQL Migration & Redis Cache Safety
- [ ] **Backward-compatible migrations**: New columns are nullable or specify an explicit server `DEFAULT`; all DDL uses idempotent guards (`IF NOT EXISTS`) so zero-downtime restarts succeed.
- [ ] **Atomic cache invalidation**: Any mutation to profile, role, or course enrollment invalidates matching Redis cache keys (and in-memory caches) in the same service/transaction flow.

## 5. Mandatory Negative Security Tests
- [ ] Add focused `pytest` cases asserting:
  - `401` on unauthenticated / invalid-credential access
  - `403` or `404` on cross-user (IDOR) profile/resource access
  - `403` when a `student` attempts a `teacher`/`tutor`-only action
  - `422` when extra/privileged fields (`role`, `is_admin`) are sent in a profile update payload
