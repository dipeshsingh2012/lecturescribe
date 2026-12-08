---
name: smart-modular-commit
description: Group a multi-feature dirty Git working tree into logical Conventional Commits, preview for user approval, and commit cleanly without pushing unless asked. Skip for single-file commits or non-Git uses.
---

# Smart Modular Commit

## Rules
- Never make one catch-all commit when distinct features/fixes/chores exist.
- Always preview the commit table and wait for user approval before `git commit`.
- Never run `git push` unless explicitly requested; never use `--no-verify` unless asked.
- Never stage `.env*`, credentials/keys, `node_modules/`, `dist/`, `__pycache__/`, `.pyc`, or scratch files.

## Procedure
0. **Pre-Flight Review Gate**: Verify `@lecturescribe-reviewer` has audited `git diff` (resolve `P0`/`P1` findings first; skip only on explicit user override).
1. **Audit**: Run `git status --short` and `git diff --stat`; inspect diffs of shared files (`main.py`, `database.py`, `App.jsx`) and exclude secrets/artifacts.
2. **Cluster & Order**: Pair implementation + tests per commit. Order: (1) shared utilities/schema, (2) features/bugfixes, (3) refactors/polish, (4) docs/agent config.
   - *Mixed-feature files*: Never hand-craft raw patches for `git apply --cached`. Either combine tightly coupled changes into one commit (note in plan) or split via temporary full-file backup in scratch dir.
3. **Preview & Confirm**: Present a table (`# | Commit Message | Files`) plus excluded files; wait for approval.
4. **Commit Sequentially**: Ensure clean index (`git reset` if needed), stage per commit, verify `git diff --cached --stat`, and run `git commit -m "<header>"`.
5. **Verify**: Run `git log --oneline -n <count>` and `git status --short`; report hashes and clean/unstaged status.

## Conventional Commits 1.0.0
- Header: `<type>(<scope>): <imperative lowercase summary>` (≤ 72 chars, no trailing period).
- Types: `feat`, `fix`, `refactor`, `perf`, `style`, `test`, `docs`, `build`, `ci`, `chore`.
- Breaking changes: append `!` after scope + `BREAKING CHANGE:` footer. Optional concise `-` bullet body (wrapped at 72 chars).
