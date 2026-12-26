---
status: DONE
priority: P3
area: frontend / notebook-copilot
created: 2026-12-25
---

# TODO Plan: Smart Code-Paste Formatting in Notebook AI Copilot Chat

> **Status:** `DONE` (implemented & verified)  
> **Goal:** When a user copies a code snippet from VS Code, GitHub, a notebook cell, or a terminal and pastes it into the Notebook AI Copilot chat input (`LectureScribeNotebook.jsx`), automatically detect code metadata and wrap it cleanly in a language-tagged fenced Markdown block (`` ```python ... ``` ``) instead of dumping unformatted plain text.

---

## 1. Proposed Architecture (Zero External Dependencies)

### A. Pure Utility: `frontend/src/utils/clipboardCodePaste.js`
Create a small, testable pure helper `formatPastedCode(clipboardData, existingText, selectionStart, selectionEnd)`:
1. **Skip wrapping when already inside a fenced block:** Count odd/even occurrences of ```` ``` ```` before `selectionStart` so pasting inside an existing code fence inserts plain text cleanly.
2. **Detect code & language from `ClipboardEvent.clipboardData` (priority order):**
   - **VS Code / Monaco (`vscode-editor-data`):** Parse JSON (`{ mode }`) and map common modes (`python`, `javascript`, `typescript`, `sql`, `bash`, `json`, `r`, `markdown`).
   - **Rich HTML (`text/html`):** Parse via `DOMParser` (never `innerHTML`) and check for `<pre>` / `<code>` wrappers or language classes (`language-*`, `lang-*`, `highlight-source-*`).
   - **Multi-line code heuristic (fallback when only `text/plain` is present):** Only trigger on multi-line pastes (>= 2 lines) that look clearly like code (e.g., consistent indentation + Python/JS/SQL keywords or `def `/`import `/`SELECT `), avoiding false positives on normal English paragraphs.
3. **Skip single-line inline pastes** (e.g., pasting a single variable name or URL into a sentence) so normal typing stays frictionless.
4. **Return clean fenced insertion:**
   - Normalize CRLF -> LF and strip common leading indentation (dedent).
   - Wrap in ```` ```<lang>\n<code>\n``` ```` (using 4 backticks if the pasted code itself contains ```` ``` ````).
   - Insert at `(selectionStart, selectionEnd)` with surrounding newlines as needed and return `{ nextValue, nextCursorPos }`.

### B. Chat Input Wiring: `frontend/src/components/course/LectureScribeNotebook.jsx`
- Target: AI Copilot input at `aiInputRef` (`LectureScribeNotebook.jsx:2396-2410`).
- Add an `onPaste` handler that calls `formatPastedCode(e.clipboardData, aiInput, el.selectionStart, el.selectionEnd)`.
- Only call `e.preventDefault()` when `formatPastedCode` returns a formatted code insertion; otherwise allow native browser paste untouched.
- Restore cursor position via `requestAnimationFrame(() => el.setSelectionRange(nextCursorPos, nextCursorPos))`.
- Support `Shift+Ctrl+V` / `Shift+Cmd+V` (browser paste-as-plain-text) naturally since `text/html` and `vscode-editor-data` are absent.

### C. Chat Message Rendering Check
- Verify that user messages in the Notebook AI Copilot chat pane render fenced Markdown code blocks with syntax highlighting + a copy button (reusing existing Markdown/code renderer).

---

## 2. Implementation Checklist
- [x] Create `frontend/src/utils/clipboardCodePaste.js` (`<= 50` lines per helper).
- [x] Wire `onPaste` on the Copilot chat input in `frontend/src/components/course/LectureScribeNotebook.jsx`.
- [x] Verify user-sent fenced code blocks render cleanly in the Copilot chat thread.
- [x] Add unit tests in `frontend/src/utils/__tests__/clipboardCodePaste.test.js`:
  - [x] `vscode-editor-data` with `{ mode: "python" }` wraps in ```` ```python ````
  - [x] `text/html` with `<pre><code class="language-sql">` wraps in ```` ```sql ````
  - [x] Single-line paste or normal English prose is NOT wrapped (returns `null`)
  - [x] Pasting inside an existing ```` ``` ```` fence does NOT double-wrap
  - [x] Pasted code containing triple backticks uses a 4-backtick fence
  - [x] Dedents over-indented snippets cleanly
- [x] Run `cd frontend && npx vitest run src/utils/__tests__/clipboardCodePaste.test.js src/components/course/__tests__/ColabNotebookEditor.test.jsx`.

---

## 3. How to Resume Later
Start any future chat and say:
> *"Implement `docs/notebook-copilot-smart-paste-plan.md`"*
