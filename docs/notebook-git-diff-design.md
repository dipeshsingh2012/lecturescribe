# Git-Style Notebook Changes & Inline Cell Diffs

## 1. Goals & Non-Goals

### Goals
- Whenever the **Notebook Agent / Co-Pilot** adds, modifies, or deletes cells, display **Google Colab-style Git diffs** directly in the notebook editor so the user can visually audit every change before keeping it.
- Provide **notebook-level controls** (**Keep All**, **Revert All**, **Show/Hide Diffs**) and **per-cell controls**:
  - **Modified cells**: red/green unified line diff (`InlineCellDiffView`) with **Keep** and **Revert Cell**.
  - **Added cells**: green accent border + `Added` badge with **Keep** and **Remove**.
  - **Removed cells**: compact red-tinted summary card showing removed cell diff with **Restore Cell**.
- Reuse existing `computeLineDiff`, `summarizeDiffStats` (`frontend/src/utils/lineDiff.js`), and `InlineCellDiffView` (`frontend/src/components/course/InlineCellDiffView.jsx`).

### Non-Goals
- No backend API, Postgres schema, or SSE contract changes — diffing runs instantaneously client-side by snapshotting `beforeCells` right before an Agent run and comparing against `afterCells` on completion.
- No change to `Ctrl+Z` / `Ctrl+Shift+Z` undo stack (Reverting integrates cleanly with `commitCells`).

## 2. Architecture & Data Flow

```mermaid
flowchart LR
    Agent["LectureScribeNotebook\nhandleSendAiPrompt (Agent run)"] -->|1. Snapshot beforeCells| Hook["Pending Diff State\n(beforeCells vs afterCells)"]
    Agent -->|2. On done: computeNotebookCellDiff| DiffUtil["frontend/src/utils/notebookDiff.js\n(reuses lineDiff.js)"]
    DiffUtil --> Bar["NotebookChangesBar.jsx\n(+A / -R · Keep All · Revert All · Toggle Diffs)"]
    DiffUtil --> Editor["ColabNotebookEditor.jsx\n(per-cell InlineCellDiffView + Keep/Revert/Restore)"]
```

### Diff Matching Strategy (`frontend/src/utils/notebookDiff.js`)
1. Match cells by stable `cell.id` first.
2. For cells whose IDs changed (e.g., backend `build_ipynb_structure` regenerated IDs during an agent run), fall back to positional/content similarity matching so unchanged cells stay `unchanged` and edited cells show a real red/green line diff instead of `removed + added`.
3. Return:
   - `cellChangesById`: `{ [cellId]: { status: 'added' | 'modified', oldSource, newSource, addedLines, removedLines } }`
   - `removedCells`: `[{ cell, originalIndex, removedLines }]`
   - `summary`: `{ addedCount, modifiedCount, removedCount, totalAddedLines, totalRemovedLines, hasChanges }`

## 3. Edge Cases
- **No actual changes** (e.g., `mode="discuss"`): `summary.hasChanges === false` -> no diff bar shown.
- **User edits a cell manually while diff is open**: clears that cell's pending diff entry so manual edits aren't overwritten.
- **Clear & Redo (`clear_existing_cells=true`)**: shows old cells in collapsible **Removed Cells** (1-click **Revert All** restores the entire pre-clear notebook!).
- **Large notebooks**: `InlineCellDiffView` already caps height (`maxHeight: 260`, scrollable) and the user can toggle **Hide Diffs** at any time.

## 4. Verification Plan
- **Unit tests**:
  - `frontend/src/utils/__tests__/notebookDiff.test.js`: added, modified, removed, unchanged, ID-preservation, and fallback matching.
  - `frontend/src/components/course/__tests__/NotebookChangesBar.test.jsx`: summary counts, Keep All, Revert All, Toggle Diffs, and Restore Removed Cell.
- Run `cd frontend && npx vitest run src/utils/__tests__/notebookDiff.test.js src/components/course/__tests__/NotebookChangesBar.test.jsx src/components/course/__tests__/InlineCellDiffView.test.jsx`.
