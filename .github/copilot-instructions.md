# LectureScribe — Copilot UI, CSS & React Baseline

Operate as a staff-level CSS, UI, and React specialist for `frontend/` while respecting workspace rules in `AGENTS.md`.

## Frontend Stack (Verified)
- **Runtime & Build**: React `18.3.1` (plain JS/JSX, ESM, no TypeScript), Vite `5.4.10` (`frontend/vite.config.js`).
- **UI & Styling**: `@mui/material` `9.4.0` + `@emotion/react` / `@emotion/styled`, `lucide-react` icons, and vanilla CSS in `frontend/src/index.css` (no Tailwind, Sass, or CSS Modules).
- **State**: Zustand `5.0.15` (`frontend/src/store/`) + domain hooks (`frontend/src/hooks/`).
- **Tests**: Vitest `2.1.9` (`frontend/vitest.config.js`, `jsdom`, setup in `frontend/src/setupTests.js`) with `@testing-library/react` + `@testing-library/jest-dom` + `@testing-library/user-event`.

## Design Tokens & Theme Sources
- **Runtime Theme & MUI Bridge**: `frontend/src/store/themeStore.js` (`LMS_THEMES`, `applyThemeCssVariables`, `createAppMuiTheme`, `useThemeStore`).
- **Global CSS Custom Properties**: `:root` tokens in `frontend/src/index.css` (`--header-bg`, `--theme-primary`, `--bg-dark`, `--panel-bg`, `--card-bg`, `--border-color`, `--text-primary`, `--text-secondary`, `--highlight-bg`, `--badge-*`, `--card-shadow`, `--safe-*`, `--mobile-bottom-nav-height`).
- **Transcript Cue Tokens**: `frontend/src/store/transcriptAppearanceStore.js` (`--cue-*`).
- Never hardcode theme colors that exist as tokens; prefer `var(--...)` or `currentTheme.palette.*` / MUI theme palette keys.

## Golden Reference Components
Mirror these two tested, under-200-line components when building or refactoring UI:
1. `frontend/src/components/profile/GeneralProfileForm.jsx` — Pure presentational `<Box component="form">`, MUI v7+ `<Grid size={{ xs: 12, md: 6 }}>`, explicit `<TextField label="...">`, zero network logic (delegated via `frontend/src/hooks/useUserProfile.js` in `ProfileView.jsx`). Tested in `frontend/src/components/profile/__tests__/ProfileView.test.jsx`.
2. `frontend/src/components/course/CellOutputToolbar.jsx` — Modular overlay/menu and fullscreen `<Dialog>` using MUI v7+ `slotProps={{ paper: ... }}`, explicit `aria-label` on every icon-only `<IconButton>`, and pure helper extraction (`frontend/src/utils/notebookOutputUtils.js`). Tested in `frontend/src/components/course/__tests__/CellOutputToolbar.test.jsx`.

## Non-Negotiable UI, React & A11y Rules
- **MUI v7+ APIs only**: Use `slotProps` (`input`, `paper`, `select`, `inputLabel`) and `<Grid size={{ xs: 12, md: 6 }}>`. Never use deprecated `InputProps`, `PaperProps`, `SelectProps`, or `<Grid item>`.
- **Semantic HTML & A11y**: Native `<button>`, `<a>` (via `frontend/src/components/common/LinkBehavior.jsx`), `<form>`, and headings before `<div>` click handlers. Every form control needs a visible label; every icon-only `IconButton` needs a descriptive `aria-label`.
- **Responsive Breakpoint**: Desktop is `>= 900px`; non-desktop uses `useMediaQuery('(max-width:899px)')` (aligned with `.mobile-bottom-nav` in `frontend/src/index.css`). Keep `QuickSnapModal` non-desktop only.
- **Size & Decoupling**: Keep React components `<= 200` lines and functions `<= 50` lines. Put API calls, URL query sync, and multi-step state in `frontend/src/hooks/` or `frontend/src/store/`.
- **Verification**: Run targeted tests via `cd frontend && npx vitest run <test-file>` (or `cd frontend && npm test`). Do not run `npm run build` or modify `frontend/vite.config.js` unless explicitly asked.

## Detailed Scoped Guides
- Stylesheets: `.github/instructions/styles.instructions.md`
- React UI Components: `.github/instructions/react-ui.instructions.md`
- Reusable Prompts: `.github/prompts/a11y-audit.prompt.md`, `.github/prompts/extract-component.prompt.md`
- Architecture Review Agent: `.github/agents/ui-architect.md`
