---
applyTo: "frontend/src/components/**/*.{js,jsx}"
---

# LectureScribe — React UI Component Instructions

Applies to all UI components under `frontend/src/components/`. (No ESLint or `eslint-plugin-jsx-a11y` is configured in `frontend/package.json`; enforce every check below during authoring and review.)

## 1. Semantic HTML & MUI v7+ Conventions
- **Semantic HTML first**: Use `<button>`, `<form>`, `<nav>`, `<main>`, `<header>`, `<section>`, and `<a>` (via `frontend/src/components/common/LinkBehavior.jsx`) instead of clickable `<div>`/`<span>` elements.
- **MUI v7+ APIs only**:
  - Use `slotProps` (`slotProps={{ input: ..., paper: ..., select: ..., inputLabel: ... }}`) — never `InputProps`, `PaperProps`, or `SelectProps`.
  - Use `<Grid container spacing={2}><Grid size={{ xs: 12, md: 6 }}>` — never `<Grid item>`.
  - Use MUI `sx` with theme tokens (`var(--card-bg)`, `var(--border-color)`, `currentTheme.palette.*`) instead of inline `style={{}}` event-handler hover hacks.
- **Golden patterns to mirror**:
  - Presentational forms & grid layout: `frontend/src/components/profile/GeneralProfileForm.jsx`
  - Overlays, menus, dialogs & icon a11y: `frontend/src/components/course/CellOutputToolbar.jsx`

## 2. Props, Size Caps & State/Effect Boundaries
- **Component size cap**: Keep components `<= 200` lines and helper functions `<= 50` lines. Extract sub-components or pure helpers into `frontend/src/utils/` as soon as a file grows past the cap.
- **Presentational components**: Keep `fetch()` calls, URL query-param sync, polling, and multi-step orchestration in `frontend/src/hooks/` (e.g., `useResources.js`, `useUserProfile.js`) or Zustand stores (`frontend/src/store/`).
- **Props**: Destructure props with explicit defaults (`isSaving = false`, `assignments = []`). Pass narrow data + callback props (`onSave`, `onClose`) instead of entire hook bags where practical.
- **Effects**: Avoid `useEffect` for derived values (compute inline or with `useMemo`). Every subscription, timer, or listener in `useEffect` must return a cleanup function. Never rely on `window.dispatchEvent` custom events for parent/child mount sync — use a Zustand store (see `frontend/src/store/notebookChromeStore.js`).
- **Deep-linking & responsive rules**: Surface sub-view state in URL query params (cleaned up in `frontend/src/hooks/useResources.js`). Match desktop `>= 900px` / non-desktop `useMediaQuery('(max-width:899px)')`.

## 3. Keyboard Navigation & ARIA
- Every icon-only `<IconButton>` or `<button>` must have a descriptive `aria-label` (never rely on `<Tooltip>` alone).
- Every form field (`<TextField>`, `<Select>`, `<input>`) must have an explicit `label` or `aria-label`.
- Dialogs and drawers must support `Escape` close (`onClose`), trap focus (MUI `<Dialog>` / `<Drawer>` handle this automatically), and have an accessible title (`<DialogTitle>` or `aria-labelledby`).
- Dynamic status updates (save errors, upload progress, live counts) should use MUI `<Alert>` or `role="status"` / `aria-live="polite"`.
- Sanitize any rendered HTML with `dompurify` (`frontend/package.json` includes `dompurify`); never inject unsanitized HTML via `dangerouslySetInnerHTML`.

## 4. Testing Expectations (Vitest + RTL)
- Co-locate tests in `__tests__/<ComponentName>.test.jsx` using Vitest (`frontend/vitest.config.js`), `@testing-library/react`, and `@testing-library/user-event`.
- Query by accessibility roles and labels first (`getByRole`, `getByLabelText`, `getByText`) — use `data-testid` only for structural layout containers with no implicit role.
- For every new component or bugfix, test: happy path interaction, keyboard/disabled/loading/error states, and ARIA attributes. Run with `cd frontend && npx vitest run <test-file>`.
