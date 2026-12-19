---
mode: agent
description: Extract a reusable, tested, <=200-line React UI component in LectureScribe while preserving behavior and contracts.
---

# LectureScribe — Extract Component Prompt

Refactor or extract a focused UI component from an oversized file in `frontend/src/components/` without altering external API/URL contracts.

## Extraction Checklist

1. **Check Reuse First**
   - Search `frontend/src/components/common/`, `frontend/src/hooks/`, and `frontend/src/utils/` so you don't duplicate existing primitives (`LinkBehavior.jsx`, `ErrorBoundary.jsx`, `ResponseTimeBadge.jsx`, `DetailedExplanationAccordion.jsx`, `CellOutputToolbar.jsx`).

2. **Define Clean Boundaries**
   - Target `<= 200` lines for the extracted component and `<= 50` lines per function.
   - Keep the extracted component **presentational**: pass explicit, narrow props with safe defaults (`isSaving = false`, `items = []`) and callbacks (`onSave`, `onClose`) — mirror `frontend/src/components/profile/GeneralProfileForm.jsx`.
   - Move non-trivial API calls, polling, or URL query-param logic into `frontend/src/hooks/` (e.g., `useResources.js`, `useUserProfile.js`) or Zustand stores (`frontend/src/store/`).
   - Move pure formatting/parsing helpers into `frontend/src/utils/` (mirror `frontend/src/utils/notebookOutputUtils.js`).

3. **Enforce Styling, MUI v7+ & A11y**
   - Use MUI v7+ `slotProps` and `<Grid size={{ xs: 12, md: 6 }}>` (never `InputProps`, `PaperProps`, `SelectProps`, or `<Grid item>`).
   - Consume theme tokens from `frontend/src/index.css` (`var(--card-bg)`, `var(--border-color)`, `var(--text-primary)`, `var(--text-secondary)`) or `currentTheme.palette.*` from `frontend/src/store/themeStore.js`.
   - Preserve desktop `>= 900px` vs non-desktop `useMediaQuery('(max-width:899px)')` behavior.
   - Ensure explicit form labels, `aria-label` on icon-only `IconButton`s, and `LinkBehavior` for internal links.

4. **Safe Rollout & Verification**
   - Batch edits per file to minimize Vite HMR churn; do not restart Vite or run `npm run build` unless asked.
   - Add or update co-located Vitest + React Testing Library tests in `__tests__/<ComponentName>.test.jsx` using role/label queries (`getByRole`, `getByLabelText`).
   - Run `cd frontend && npx vitest run <new-and-existing-test-files>` and confirm all tests pass.
