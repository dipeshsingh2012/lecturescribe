---
applyTo: "frontend/src/**/*.css"
---

# LectureScribe — Stylesheet Engineering Instructions

Applies to `frontend/src/index.css` and any future stylesheet under `frontend/src/`. (There is no Stylelint, Tailwind, or Sass configured; treat these rules as your manual lint gate.)

## 1. Design Tokens & Theming
- Keep `:root` CSS custom properties in `frontend/src/index.css` in sync with `applyThemeCssVariables` in `frontend/src/store/themeStore.js`.
- Always consume tokens (`var(--bg-dark)`, `var(--panel-bg)`, `var(--card-bg)`, `var(--border-color)`, `var(--text-primary)`, `var(--text-secondary)`, `var(--theme-primary)`, `var(--highlight-bg)`, `var(--safe-top/bottom/left/right)`, `var(--mobile-bottom-nav-height)`) instead of raw hex colors for theme-aware surfaces.
- Preserve dark-surface contrast when styling dark workspaces (e.g., Colab notebook dark surfaces) — verify WCAG AA (`>= 4.5:1` normal text, `>= 3:1` UI controls/large text).

## 2. Cascade Layers & Specificity
- Organize new global style sections inside explicit cascade layers (`@layer reset, tokens, base, layout, components, utilities;`) so global rules never fight MUI Emotion styles (`@emotion/react`).
- Keep selector specificity low (`0,1,0`–`0,2,0`). Avoid `!important` unless overriding third-party widget inline styles (e.g., `react-quill-new` / `katex`) and document why in a brief comment.

## 3. Logical Properties & Responsive Layouts
- Prefer CSS logical properties (`margin-block`, `margin-inline`, `padding-block`, `padding-inline`, `inset-inline`, `border-inline-start`, `inline-size`, `min-block-size`) over physical `left`/`right`/`top`/`bottom` equivalents in new rules.
- Match the app's responsive breakpoint: desktop `>= 900px`, non-desktop `@media (max-width: 899px)` (aligned with MUI `md` and `.mobile-bottom-nav`).
- Prefer **container queries** (`container-type: inline-size` + `@container (...)`) for reusable cards, toolbars, and split panes (e.g., transcript/chat/notebook panels) whose width depends on sidebars rather than viewport width.

## 4. Overflow, Scroll & CLS Discipline
- Always set `min-width: 0` / `min-inline-size: 0` on flex and grid children that contain text, code blocks, or tables to prevent horizontal page overflow.
- Use `overflow-wrap: anywhere` or `word-break: break-word` for user-generated URLs, filenames, and citations.
- Prevent Cumulative Layout Shift (CLS): reserve explicit dimensions or `aspect-ratio` on media/video containers and skeleton placeholders; prefer `max-height` + `opacity` or `grid-template-rows: 0fr -> 1fr` transitions over animating `top`/`margin`/`width`.
- Respect safe areas on mobile (`var(--safe-top)`, `var(--safe-bottom)`, `var(--mobile-bottom-nav-height)`).

## 5. Motion & Accessibility
- Add `@media (prefers-reduced-motion: reduce)` guards for all keyframe animations (`.spinner`, `.loading-pulse`, `fadeIn`, and any new transitions) — disable non-essential movement and shorten transitions to `0.01ms`.
- Never remove `:focus-visible` outlines without providing a high-contrast custom focus ring (`outline: 2px solid var(--theme-primary); outline-offset: 2px`).
