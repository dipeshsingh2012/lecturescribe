---
name: db-security-review
description: Pre-merge security, RBAC, and Neon migration checklist for LectureScribe. Trigger when modifying auth, sessions, RBAC (student vs teacher/tutor), user/profile/enrollment schemas, or Postgres migrations. Skip for unrelated UI tweaks.
---

# DB, Auth & RBAC Security Checklist

Verify every item before finalizing auth, session, RBAC, profile/enrollment, or Neon DDL changes (in addition to `AGENTS.md`):

- [ ] **Identity & IDOR**: Protected routes derive identity from verified server session via FastAPI dependency—never trust client `user_id`/`email`/`role`. Verify `owner == current_user` (or verified `teacher`/`tutor`); reject cross-user access with `403`/`404`.
- [ ] **Server-side RBAC**: Enforce `teacher`/`tutor`-only mutations server-side, never UI-only.
- [ ] **Validation & mass assignment**: Pydantic v2 `BaseModel` with `ConfigDict(extra="forbid")` (no untyped `dict`); role-specific allowlists blocking writes to `role`, `system_role`, `is_admin`, `password_hash`, `id`.
- [ ] **SQL & credentials**: 100% `%s`-parameterized `psycopg2` queries (zero string interpolation). Passwords use `hashlib.scrypt` + random salt + `hmac.compare_digest`; never log/return secrets, tokens, or `password_hash`.
- [ ] **DDL & cache**: Nullable or explicit server `DEFAULT` + `IF NOT EXISTS` on new columns. Invalidate matching Redis & memory caches in the same write flow.
- [ ] **Negative security tests**: `pytest` coverage for `401` (unauth/invalid), `403`/`404` (IDOR), `403` (`student` on `teacher` route), and `422` (extra/privileged fields).
