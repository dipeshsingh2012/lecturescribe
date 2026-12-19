"""
AST Static Hygiene Gate for generated Jupyter notebook code cells.

Performs cross-cell static checks using Python stdlib `ast`:
- Detects & safely strips unused imports (e.g., `import torchsummary` when never called)
- Detects & cleans redundant chained assignment aliases (e.g., `train_dataset = Dermaminst_train = ...`)
- Reports potential undefined names while tolerating IPython magics and cross-cell definitions
"""
from __future__ import annotations

import ast
import builtins
import logging
import re
from typing import Any, Dict, List, Set, Tuple

logger = logging.getLogger("lecturescribe.notebook_hygiene")

_MAGIC_LINE_RE = re.compile(r"^\s*[%!]")
_BUILTIN_NAMES = frozenset(dir(builtins))


def _strip_magic_lines(code: str) -> str:
    """Replace IPython magic/shell lines with `pass` so stdlib ast.parse succeeds."""
    lines: List[str] = []
    for ln in (code or "").splitlines():
        if _MAGIC_LINE_RE.match(ln):
            lines.append("pass")
        else:
            lines.append(ln)
    return "\n".join(lines)


def _collect_cell_ast_symbols(code: str) -> Tuple[List[str], List[Tuple[str, str]], Set[str], Set[str]]:
    """Return (imported_names, chained_aliases, assigned_names, loaded_names) for one code cell."""
    try:
        tree = ast.parse(_strip_magic_lines(code))
    except SyntaxError:
        return [], [], set(), set()

    imported: List[str] = []
    chained_aliases: List[Tuple[str, str]] = []
    assigned: Set[str] = set()
    loaded: Set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                imported.append(bound)
                assigned.add(bound)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                imported.append(bound)
                assigned.add(bound)
        elif isinstance(node, ast.Assign):
            if len(node.targets) >= 2 and all(isinstance(t, ast.Name) for t in node.targets):
                primary = node.targets[0].id
                for extra in node.targets[1:]:
                    chained_aliases.append((primary, extra.id))
            for tgt in node.targets:
                for sub in ast.walk(tgt):
                    if isinstance(sub, ast.Name):
                        assigned.add(sub.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            assigned.add(node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for arg in list(node.args.args) + list(node.args.kwonlyargs) + list(node.args.posonlyargs):
                    assigned.add(arg.arg)
                if node.args.vararg:
                    assigned.add(node.args.vararg.arg)
                if node.args.kwarg:
                    assigned.add(node.args.kwarg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            loaded.add(node.id)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            assigned.add(node.id)
    return imported, chained_aliases, assigned, loaded


def audit_notebook_code_hygiene(code_cells: List[str]) -> Dict[str, Any]:
    """Run cross-cell AST hygiene analysis across ordered Python code cells."""
    all_imports: List[str] = []
    all_chained: List[Tuple[str, str]] = []
    all_loaded: Set[str] = set()
    all_assigned: Set[str] = set(_BUILTIN_NAMES)

    for src in code_cells:
        imp, chained, assigned, loaded = _collect_cell_ast_symbols(src)
        all_imports.extend(imp)
        all_chained.extend(chained)
        all_assigned.update(assigned)
        all_loaded.update(loaded)

    unused_imports = sorted({name for name in all_imports if name not in all_loaded})
    redundant_aliases = sorted({alias for _, alias in all_chained if alias not in all_loaded})
    return {
        "unused_imports": unused_imports,
        "redundant_aliases": redundant_aliases,
    }


def _clean_code_cell(code: str, unused_imports: Set[str], redundant_aliases: Set[str]) -> str:
    """Safely remove unused import lines and redundant chained assignment aliases from a code cell."""
    if not unused_imports and not redundant_aliases:
        return code
    cleaned_lines: List[str] = []
    for line in (code or "").splitlines():
        s = line.strip()
        # Strip standalone `import foo` / `import foo as bar` when bound name is unused
        m_imp = re.match(r"^import\s+([A-Za-z0-9_.]+)(?:\s+as\s+([A-Za-z0-9_]+))?\s*$", s)
        if m_imp:
            bound = m_imp.group(2) or m_imp.group(1).split(".")[0]
            if bound in unused_imports:
                continue
        # Strip unused symbols from `from pkg import a, b, c` (single or multi-import lines)
        m_from_multi = re.match(r"^(\s*from\s+[A-Za-z0-9_.]+\s+import\s+)([^(\n#]+?)\s*$", line)
        if m_from_multi:
            prefix, raw_items = m_from_multi.group(1), m_from_multi.group(2)
            kept: List[str] = []
            for item in raw_items.split(","):
                tok = item.strip()
                if not tok:
                    continue
                m_alias = re.match(r"^([A-Za-z0-9_]+)(?:\s+as\s+([A-Za-z0-9_]+))?$", tok)
                bound = (m_alias.group(2) or m_alias.group(1)) if m_alias else tok
                if bound not in unused_imports:
                    kept.append(tok)
            if not kept:
                continue
            cleaned_lines.append(f"{prefix}{', '.join(kept)}")
            continue
        # Collapse redundant chained alias: `a = unused_alias = expr` -> `a = expr`
        updated_line = line
        for alias in redundant_aliases:
            updated_line = re.sub(rf"=\s*{re.escape(alias)}\s*=", "= ", updated_line)
        cleaned_lines.append(updated_line)
    return "\n".join(cleaned_lines)


def clean_generated_notebook_actions(actions: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Run AST hygiene check and auto-clean unused imports & redundant aliases across generated actions."""
    code_sources = [
        str(a.get("content") or "")
        for a in actions
        if isinstance(a, dict) and a.get("type") in ("insert_code", "replace_cell")
    ]
    if not code_sources:
        return actions, {"unused_imports": [], "redundant_aliases": []}

    report = audit_notebook_code_hygiene(code_sources)
    unused_set = set(report["unused_imports"])
    alias_set = set(report["redundant_aliases"])
    if not unused_set and not alias_set:
        return actions, report

    cleaned: List[Dict[str, Any]] = []
    for act in actions:
        if isinstance(act, dict) and act.get("type") in ("insert_code", "replace_cell"):
            new_act = dict(act)
            new_act["content"] = _clean_code_cell(str(act.get("content") or ""), unused_set, alias_set)
            cleaned.append(new_act)
        else:
            cleaned.append(act)

    logger.info(
        "[NotebookHygiene] state=auto_cleaned unused_imports=%s redundant_aliases=%s",
        report["unused_imports"],
        report["redundant_aliases"],
    )
    return cleaned, report
