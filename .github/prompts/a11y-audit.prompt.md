---
mode: agent
description: Run a focused WCAG 2.1 AA accessibility and semantic HTML audit on LectureScribe React components and CSS.
---

# LectureScribe — Accessibility Audit Prompt

Audit the target component(s) or view(s) in `frontend/src/` against WCAG 2.1 AA and this repo's UI conventions. (Note: `eslint-plugin-jsx-a11y`, Stylelint, and `vitest-axe` are not installed, so perform a thorough manual static + test audit.)

## Audit Checklist

1. **Landmarks & Semantic Structure**
   - Are `<header>`, `<nav>`, `<main>`, `<section>`, `<form>`, `<button>`, and `<a>` (via `frontend/src/components/common/LinkBehavior.jsx`) used instead of clickable `<div>`/`<span>`?
   - Is heading hierarchy logical (`h1` -> `h2` -> `h3`) without skipped levels?

2. **Interactive Controls & Keyboard Navigation**
   - Every icon-only `<IconButton>` / `<button>` has a clear, unique `aria-label` (compare with `frontend/src/components/course/CellOutputToolbar.jsx`).
   - All actions are reachable via `Tab` / `Shift+Tab`, activatable via `Enter` / `Space`, and have a visible `:focus-visible` indicator.
   - Custom modals/overlays (e.g., anything using `frontend/src/components/common/ModalShell.jsx` instead of MUI `<Dialog>`) handle `Escape`, focus trapping, `role="dialog"`, `aria-modal="true"`, and focus restoration on close.

3. **Forms & Status Feedback**
   - Every `<TextField>`, `<Select>`, and `<input>` has an explicit visible `label` or `aria-label` (compare with `frontend/src/components/profile/GeneralProfileForm.jsx`).
   - Validation errors, loading spinners, and async toast/banner updates use MUI `<Alert>`, `aria-invalid`, `aria-describedby`, or `role="status"` / `aria-live="polite"`.

4. **Color Contrast, Themes & Motion**
   - Text and interactive states meet WCAG AA (`>= 4.5:1` text, `>= 3:1` UI controls) across all themes in `frontend/src/store/themeStore.js` (`academic`, `canvas`, `moodle_boost`, `coursera`, `blackboard`) and dark notebook surfaces.
   - CSS animations/transitions in `frontend/src/index.css` respect `@media (prefers-reduced-motion: reduce)`.

5. **Responsive & Mobile Touch Targets**
   - Non-desktop layouts (`max-width: 899px`) preserve `>= 44x44px` tap targets, safe-area insets (`--safe-top`, `--safe-bottom`), and no horizontal overflow (`min-width: 0` on flex/grid children).

6. **MUI v7+ & Test Coverage**
   - Flag any deprecated MUI props (`InputProps`, `PaperProps`, `SelectProps`, `<Grid item>`).
   - Check matching `__tests__/*.test.jsx` files for accessible queries (`getByRole`, `getByLabelText`) and missing keyboard/error-state assertions.

## Output Format
Group findings by severity (`P0 Blocker`, `P1 High`, `P2 Medium`, `Nit`) with `file:line`, WCAG criterion or repo rule, user impact, and a minimal fix snippet.
