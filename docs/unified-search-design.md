# Design Doc: Course Resources Search (Slides, Assignments, Notebooks, Readings, Links & Notes)

## 1. Goals & Non-Goals

### Goals
- Add fast, zero-latency search filtering across all course resource tabs by extending the existing course search bar (`librarySearch` in `HomeView.jsx`) and adding clean in-tab filtering:
  1. **Slides & Files** (`CourseLibrary.jsx` — `courseResources`): search by title, filename, file type, and linked lecture.
  2. **Readings** (`CourseLibrary.jsx` — `courseReadings`): search by title, author, category, reading type, and source context.
  3. **Mentioned Links** (`CourseLibrary.jsx` — `courseLinks`): sync with existing `linkSearchQuery` / `filterAndGroupLinks`.
  4. **Assignments & Notebooks** (`CourseAssignments.jsx` — `assignments`): search by title, source filename, type (`notebook` vs `studio`), status, and problem statement, plus compact `All | Notebooks | Studio` filter chips.
  5. **Course Notes** (`CourseNotesTab.jsx` & `CourseLibrary.jsx` — `courseNotes`): search by note title.
- Update the existing course omnibar placeholder dynamically based on the active tab (`Search slides, readings & links...`, `Search assignments & notebooks...`, `Search notes...`, `Search lectures...`).
- Show clear match counts and a one-click **Clear search** empty state when a query has no matches.

### Non-Goals
- No new backend API endpoints, no database migrations, and no global `Cmd+K` modal.
- No changes to RBAC/auth (all resource arrays are already fetched through existing authenticated, RBAC-scoped course endpoints).

---

## 2. Architecture & Reuse

| Layer | File | Responsibility | Reuse |
|---|---|---|---|
| **Pure Filter Utility** | `frontend/src/utils/resourceSearch.js` *(new, ≤ 80 lines)* | Tokenized case-insensitive matching (`matchesSearchTokens`) + `filterCourseResources`, `filterCourseReadings`, `filterCourseAssignments`, `filterCourseNotes` | Mirrors `filterAndGroupLinks` in `frontend/src/utils/linkCategories.js` |
| **Course Header / Tabs** | `frontend/src/components/views/HomeView.jsx` | Pass `searchQuery={librarySearch}` + `onClearSearch={handleClearOmnibar}` to `CourseLibrary`, `CourseAssignments`, and `CourseNotesTab`; tab-aware omnibar placeholder | Reuses existing `librarySearch` / `setLibrarySearch` omnibar state |
| **Library Tab** | `frontend/src/components/course/CourseLibrary.jsx` | Filter Slides, Readings, Notes, and Links using `searchQuery` (syncing with `linkSearchQuery`), show filtered counts on sub-tabs & clear-search empty state | Reuses `filterAndGroupLinks` |
| **Assignments Tab** | `frontend/src/components/course/CourseAssignments.jsx` | Filter Assignments & Notebooks via `searchQuery` + `All | Notebooks | Studio` filter chips + inline search/clear empty state | Reuses existing card list & notebook/studio launchers |
| **Notes Tab** | `frontend/src/components/course/CourseNotesTab.jsx` | Filter `courseNotes` via `searchQuery` + clear-search empty state | Reuses existing note list |

---

## 3. Verification Plan
- **Unit tests**:
  - New `frontend/src/utils/__tests__/resourceSearch.test.js` (multi-token matching, case insensitivity, slides/readings/assignments/notebooks/notes filtering, type filter).
  - Existing regression suites: `CourseAssignments` / `CourseLibrary` / `HomeView` Vitest tests.
