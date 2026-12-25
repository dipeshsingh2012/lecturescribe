# Notebook Revisions (Versioned Checkpoints, Diff Preview & 1-Click Restore)

## 1. Goals & Non-Goals

### Goals
- Prevent accidental loss of working notebooks (e.g., when an Agent run clears cells or partially fails) by persisting **versioned notebook revisions** (`v1`, `v2`, …) in Neon Postgres.
- Automatically save a **pre-edit revision snapshot** before:
  1. Every Notebook Agent run (`stream_notebook_agent_run`) that modifies or clears cells.
  2. Manual **Save Checkpoint** button clicks (with optional custom label, e.g., `"Before Task 3 ANOVA"`).
  3. Restoring an older revision (saves a `"Before restore to vN"` safety checkpoint first so restores are 100% reversible!).
- Provide a **Revision History Modal** (`NotebookRevisionsModal.jsx`) accessible from the notebook toolbar (**History** button) that:
  - Lists all persisted revisions newest-first with version badge (`v3`), label/trigger (`Auto — Before AI Edit`, `Manual Checkpoint`, `Before Restore`), timestamp, and cell count.
  - Compares any selected revision against the current live notebook using our existing **Git-style cell diff engine** (`computeNotebookCellDiff` + `InlineCellDiffView`).
  - Offers **1-click Restore** (replaces live notebook cells, persists to DB, and updates editor state immediately).

### Non-Goals
- No separate Postgres table; revisions live in an idempotent JSONB column `notebook_revisions JSONB DEFAULT '[]'::jsonb` on `lecturescribe_course_assignments` (capped to the latest 25 revisions, stripping large base64 PNG outputs from historical snapshots to keep rows fast and compact).

## 2. Architecture & Reuse

```mermaid
flowchart LR
    UI["LectureScribeNotebook Toolbar\n(History button)"] --> Modal["NotebookRevisionsModal.jsx\n(Revision list + Git diff preview + Restore)"]
    Modal --> Hook["useNotebookRevisions.js\n(GET/POST/restore)"]
    Hook --> Route["backend/main.py\n(thin routes + Pydantic v2 + RBAC)"]
    Route --> DB["backend/database.py\n(get/append/restore notebook_revisions)"]
    Agent["backend/notebook_agent_service.py\n(auto-snapshot before execute/clear)"] --> DB
    Modal --> Diff["frontend/src/utils/notebookDiff.js\n+ InlineCellDiffView.jsx"]
```

## 3. Database & API Contracts

### Backward-Compatible Neon Postgres DDL
```sql
ALTER TABLE lecturescribe_course_assignments
ADD COLUMN IF NOT EXISTS notebook_revisions JSONB DEFAULT '[]'::jsonb;
```
Also lazily ensured via `_ensure_notebook_revisions_column(cursor)` so it works immediately without restarting FastAPI.

### Revision Entry Shape
```json
{
  "version": 2,
  "revision_id": "rev_a1b2c3d4",
  "label": "Auto: Before AI Edit",
  "source": "agent_auto | manual | pre_restore",
  "cell_count": 12,
  "created_at": "2026-12-23T17:30:00+00:00",
  "cells": [ ... ]
}
```
*(Base64 `image/png` blobs > 2 KB inside `outputs` are replaced with a lightweight placeholder inside historical snapshots so JSONB stays compact.)*

### Endpoints (all guarded by `_get_current_user` + `_require_studio_session_access`)
1. `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/revisions`
   - Returns `{"revisions": [...], "total_revisions": N}`.
2. `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/revisions`
   - Body (`CreateNotebookRevisionRequest`, `ConfigDict(extra="forbid")`): `{"cells": [...], "label": "Optional label", "source": "manual"}`.
   - Returns `{"revision": {...}, "revisions": [...]}`.
3. `POST /api/course/{course_name}/assignments/studio/{session_id}/notebook/revisions/{revision_id}/restore`
   - Body (`RestoreNotebookRevisionRequest`, `ConfigDict(extra="forbid")`): `{"current_cells": [...]}` (optional; saves `"Auto: Before Restore to vN"` first when non-empty).
   - Updates `notebook_json` & `draft_markdown` in DB and returns `{"restored_revision": {...}, "notebook_json": {...}, "draft_markdown": "...", "revisions": [...]}`.

## 4. Edge Cases & Security / RBAC
- Unauthorized user -> `403` via `_require_studio_session_access`; unknown `revision_id` -> `404`; extra body fields -> `422`.
- Empty notebook (`0` cells) -> skips redundant auto-snapshot before an Agent run so we don't clutter history with empty checkpoints.
- Identical consecutive snapshot -> deduplicates if the latest revision has identical cell sources (unless `source == "manual"`).

## 5. Observability (`[NotebookRevisions]`)
Logger: `logging.getLogger("lecturescribe.database")` / `lecturescribe.notebook_agent` with `state=revision_saved`, `state=revision_restored`, `state=revision_read_failed`, `session_id`, `version`, `revision_id`.

## 6. Verification Plan
- **Backend**: `py_compile` + `pytest backend/tests/test_notebook_revisions.py -q` covering monotonic versioning, base64 image stripping, deduplication, restore safety snapshot, `404` missing revision, `422` extra fields, and `403` RBAC.
- **Frontend**: `vitest` on `NotebookRevisionsModal.test.jsx` covering revision list rendering, Git-style diff preview vs current notebook, manual checkpoint save, and 1-click Restore callback.
