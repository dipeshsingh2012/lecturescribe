---
name: smart-modular-commit
description: Analyze a large multi-feature dirty Git working tree, group related changes into logical feature-specific modular commits, get user approval on the commit plan, and commit cleanly using Conventional Commits without pushing unless asked. Do NOT use for single-file commits, one-liner commit requests, or non-Git uses of the word "commit".
---

# Smart Modular Commit Skill

Use this skill whenever the user asks to commit a large set of uncommitted changes, organize a dirty working tree into clean commits, or run a modular commit pass after an extended coding session.

---

## Core Principles
1. **Never make one giant catch-all commit** when multiple distinct features, bugfixes, refactors, or chores exist.
2. **Preview before committing**: Always present the proposed commit breakdown and wait for user confirmation before running `git commit`.
3. **Never push automatically**: Only run `git push` if the user explicitly asks.
4. **Protect secrets & artifacts**: Never stage `.env*`, credentials, API keys, `node_modules/`, `dist/`, `__pycache__/`, `.pyc`, or scratch/temp files.

---

## Step-by-Step Procedure

### Step 0: Pre-Flight Review Gate
Before staging or proposing commits, check whether `@lecturescribe-reviewer` has audited and approved the current `git diff`. If not, remind the user to run `@lecturescribe-reviewer` first so any `P0`/`P1` security, RBAC, or architecture findings are fixed prior to committing—proceed without it only if the user explicitly overrides.

### Step 1: Audit the Working Tree
Run read-only Git commands to inspect all modified, deleted, and untracked files:
```bash
git status --short
git diff --stat
```
- Flag any sensitive files (`.env`, `*.pem`, `*secret*`, `*credentials*`) or generated build/cache artifacts and exclude them from the plan.
- For modified files with substantial changes, inspect `git diff <file>` (or `git diff -U1 <file>`) to understand every logical change inside each file—especially large shared files (e.g., `backend/main.py`, `backend/database.py`, `frontend/src/App.jsx`).

### Step 2: Cluster Changes into Modular Feature Commits
Group changes by **cohesive intent** (feature, bugfix, refactor, docs, or chore), keeping each commit self-contained and passing:
- Pair implementation files with their matching unit tests in the same commit (e.g., `backend/lms_quiz_parser.py` + `backend/tests/test_lms_quiz_parser.py` + `ImportLmsQuizModal.jsx` + `ImportLmsQuizModal.test.jsx`).
- Order commits logically so earlier commits don't depend on later ones:
  1. Shared utilities / DB schema / parser foundations
  2. Individual features & bugfixes (one commit per feature/fix)
  3. Refactors / UI polish / dead-code annotations
  4. Docs & workspace agent/skill config (`chore` / `docs`)
- **Mixed-feature files**:
  - Never hand-craft raw unified diff headers for `git apply --cached` (which risks corrupt patches or misapplied offsets).
  - Either group tightly coupled changes in a shared file into a single combined commit (and note it in the plan), or split cleanly via a temporary full-file backup in the scratch directory: save the full working file, temporarily restore only Commit A's edits on disk, `git add` & commit, then restore the full working file for Commit B.
- Follow the **Conventional Commits 1.0.0** specification strictly (see below).

### Conventional Commits Standard
Every commit message MUST follow:
```text
<type>(<scope>): <short imperative summary>

[optional concise body explaining why, wrapped at 72 chars]

[optional footer(s), e.g., BREAKING CHANGE: <details>]
```

- **Allowed types**:
  - `feat`: A new user-facing feature or capability
  - `fix`: A bug fix
  - `refactor`: Code restructuring without behavior change
  - `perf`: Performance improvement
  - `style`: Formatting, CSS/UI polish, or lint fixes with no logic change
  - `test`: Adding or updating tests only
  - `docs`: Documentation or plan updates only
  - `build`: Build system or dependency changes
  - `ci`: CI/CD configuration changes
  - `chore`: Tooling, workspace agent/skill config, or maintenance
- **Formatting rules**:
  - **Scope**: Short lowercase noun naming the module/area (e.g., `quiz`, `player`, `summary`, `library`, `notebook`, `routing`, `agents`).
  - **Subject**: Imperative present tense (`add`, `fix`, `preserve`, `extract`—never `added` or `fixing`), lowercase start, no trailing period, **≤ 72 characters** total header length.
  - **Breaking changes**: Append `!` after `<type>(<scope>)` (e.g., `feat(api)!: ...`) and include a `BREAKING CHANGE:` footer.
  - **Body**: Optional; use brief `-` bullets when a commit spans backend + frontend or fixes a non-obvious root cause.

### Step 3: Present the Commit Plan & Wait for Approval
Show a concise table before staging or committing anything:

| # | Commit Message | Files / Hunks Included |
|---|---|---|
| 1 | `fix(player): preserve actual playhead progress on reload` | `useLecturePlayer.js`, `useLecturePlayer.test.js` |
| 2 | `feat(summary): stream course summary thinking trace via SSE` | `rag_engine.py` (summary hunks), `main.py` (stream route), `useCourseSummary.js`, `CourseSummary.jsx` |
| ... | ... | ... |

Also list any **excluded/untracked files** left unstaged and why. Ask the user to confirm (or adjust groupings/messages).

### Step 4: Execute Commits Sequentially
Once approved:
1. Ensure the index starts clean (`git reset` if anything was pre-staged unexpectedly).
2. For each commit in order:
   - Stage only that commit's files (using temporary backup/restore if splitting a mixed-feature file).
   - Verify staged scope with `git diff --cached --stat`.
   - Commit using a clear subject (and brief body if helpful):
     ```bash
     git commit -m "<type>(<scope>): <summary>"
     ```
3. Do **not** use `--no-verify` unless the user explicitly asks. If a pre-commit hook fails, report it and fix the issue before retrying.

### Step 5: Final Verification & Summary
After all commits complete:
```bash
git log --oneline -n <commit_count>
git status --short
```
Report the created commit hashes/messages and confirm whether the working tree is clean (or list any intentionally unstaged files).
