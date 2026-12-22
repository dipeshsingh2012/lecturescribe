# Assignment Studio: Full-Page Workspace Experience Design

## 1. Goals & Non-Goals

### Goals
- Give **Assignment Studio** (`?tab=assignments&studio=...`, both active sessions and `studio=new` setup) the exact same calm, edge-to-edge `100vh` full-page experience as **LectureScribe Notebook** (`?tab=assignments&notebook=...`):
  - Collapses the outer app `<Header>` (`App.jsx`) and course banner/tabs + outer padding/maxWidth (`HomeView.jsx`) on first paint with zero flicker.
  - Expands the active split-pane Studio (Co-Pilot chat + Live Document Preview) to fill `100vh` when chrome is collapsed, and dynamically fits the remaining viewport height when the user expands the navigation header.
  - Provides a one-click **Show / Hide navigation header** (`ChevronDown` / `ChevronUp`) toggle button in both the Studio setup view and active Studio top bar.
  - Restores the outer app and course navigation chrome cleanly when returning to Assignments or navigating to another route.
- **Strict DRY reuse**: Reuse `useNotebookChromeStore` ([notebookChromeStore.js](file:///home/dipes/projects/lecturescribe/frontend/src/store/notebookChromeStore.js)) directly—zero new Zustand stores and zero duplicate collapse containers in `App.jsx` or `HomeView.jsx`.

### Non-Goals
- No backend or database changes.
- Does not collapse the course navigation tabs on the Assignments overview list (`?tab=assignments` with no active `studio=` or `notebook=`), so users can still switch between Lectures, Notes, Quiz, Tutor, and Assignments freely. (Can be extended if desired.)

---

## 2. Reuse & Layer Boundaries

- **Shared Chrome Store (`frontend/src/store/notebookChromeStore.js`)**:
  - Update `isNotebookUrlActive()` so it returns `true` when `tab=assignments` AND either `notebook` or `studio` query param is non-empty.
  - Keep all existing export names and actions (`useNotebookChromeStore`, `isNotebookUrlActive`, `enterNotebookMode`, `exitNotebookMode`, `toggleOuterChrome`, `resetChrome`) 100% backward-compatible.
  - Because `App.jsx` ([L299-L306](file:///home/dipes/projects/lecturescribe/frontend/src/App.jsx#L299-L306)) and `HomeView.jsx` ([L152-L153](file:///home/dipes/projects/lecturescribe/frontend/src/components/views/HomeView.jsx#L152-L153), [L291-L362](file:///home/dipes/projects/lecturescribe/frontend/src/components/views/HomeView.jsx#L291-L362)) already read `useNotebookChromeStore` and `isNotebookUrlActive()`, both automatically support Assignment Studio full-page mode with zero edits!
- **Shared Viewport Height Hook (`frontend/src/hooks/useFullPageWorkspaceHeight.js`)** *(optional small helper `<= 35` lines)*:
  - Extracts the `ResizeObserver` / `resize` + settle-timer viewport height measurement used in `LectureScribeNotebook.jsx` ([L940-L959](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/LectureScribeNotebook.jsx#L940-L959)) so `AssignmentStudio.jsx` uses the exact same height calculation when the outer header is toggled open.
- **Assignment Studio (`frontend/src/components/course/AssignmentStudio.jsx`)**:
  - Subscribe to `useNotebookChromeStore` (`isOuterChromeCollapsed`, `enterNotebookMode`, `exitNotebookMode`, `toggleOuterChrome`).
  - Call `enterNotebookMode()` on mount and `exitNotebookMode()` on unmount.
  - Active Studio root container uses `height: isChromeCollapsed ? '100vh' : expandedHeight` (replacing hardcoded `calc(100vh - 120px)`).
  - Add the `Show navigation header` / `Hide navigation header` (`ChevronDown` / `ChevronUp`) `IconButton` with `aria-label` and `Tooltip` in:
    1. Setup screen header row (opposite `Back to Assignments`), and
    2. Active Studio top action bar (far right, matching Notebook's exact placement).

---

## 3. Flow Diagram

```mermaid
flowchart LR
  URL["URL: ?tab=assignments&studio=..."] -->|First paint| STORE["isNotebookUrlActive() -> true<br/>useNotebookChromeStore"]
  MOUNT["AssignmentStudio mounts"] --> ENTER["enterNotebookMode()"]
  ENTER --> STORE
  STORE -->|isOuterChromeCollapsed=true| APP["App.jsx collapses Header<br/>HomeView.jsx collapses course tabs & padding"]
  STORE -->|100vh layout| STUDIO["AssignmentStudio fills full viewport"]
  TOGGLE["User clicks Show/Hide nav header"] --> STORE
  BACK["User clicks Back to Assignments / navigates away"] --> EXIT["exitNotebookMode() restores Header & tabs"]
```

---

## 4. Edge Cases

| Scenario | Expected Behavior |
|---|---|
| Direct reload / deep-link to `?tab=assignments&studio=new` or `?tab=assignments&studio=<id>` | `isNotebookUrlActive()` returns `true` on initial store creation → zero flash of outer header |
| Browser Back from `?tab=assignments&studio=<id>` to `?tab=assignments` | `AssignmentStudio` unmounts → `exitNotebookMode()` restores outer header & course tabs |
| User toggles "Show navigation header" while inside Studio | Outer header & course tabs slide open; Studio height smoothly adjusts to `window.innerHeight - top` with no overflow clipping |
| User clicks "Full Page" preview toggle inside Studio (`isFullPagePreview`) | Still hides left Co-Pilot chat pane and expands right Markdown preview to 100% width; `Esc` exits preview expansion without breaking outer chrome state |
| Mobile / narrow viewport (`<= 899px`) | `minHeight: 540` with vertical scroll preserved cleanly |

---

## 5. Verification Plan
- **Frontend Unit Tests**:
  - `frontend/src/store/__tests__/notebookChromeStore.test.jsx`: add test verifying `isNotebookUrlActive()` returns `true` for `?tab=assignments&studio=new` and `?tab=assignments&studio=asgn_123`, and `false` for `?tab=assignments` alone.
  - `frontend/src/components/course/__tests__/AssignmentStudio.test.jsx`: add test verifying `AssignmentStudio` enters full-page chrome mode on mount, toggles outer chrome via the `Show navigation header` / `Hide navigation header` button, and restores chrome on unmount.
- Run `cd frontend && npx vitest run src/store/__tests__/notebookChromeStore.test.jsx src/components/course/__tests__/AssignmentStudio.test.jsx`.
