"""
Course-Grounded Notebook AI-Signal & Style Checker Service.

Combines:
1. Layer 1 (Deterministic AST + Prose): detects tutorial narration comments,
   decorative print banners, over-engineered wrappers, unused imports/aliases,
   AI cliché vocabulary, boilerplate headers, and low sentence burstiness.
2. Layer 2 (Course-Alignment LLM Critic): compares notebook libraries, methods,
   and phrasing against cached course lecture/slide context (fail-open).
3. Remediation: deterministic Quick Clean + course-grounded single-cell Naturalize.
"""
from __future__ import annotations

import ast
import json
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from backend.notebook_hygiene import _collect_cell_ast_symbols, _strip_magic_lines

logger = logging.getLogger("lecturescribe.style_checker")

_TUTORIAL_COMMENT_RE = re.compile(
    r"^\s*#\s*(?:step\s*\d+\s*[:\-]|task\s*\d+\s*[:\-]|"
    r"(?:import|load|define|perform|calculate|compute|plot|visualize|create|initialize|print|display|check)\s+"
    r"(?:the\s+)?(?:necessary\s+|required\s+)?(?:libraries|packages|dataset|data|model|results?|histograms?|plots?)\b)",
    re.IGNORECASE,
)
_BANNER_PRINT_RE = re.compile(
    r"^\s*print\s*\(\s*[fFrR]?['\"][^'\"]*(?:={4,}|-{4,}|\*{4,}|#{4,})[^'\"]*['\"]\s*\)\s*$"
)
_EMOJI_PRINT_RE = re.compile(r"print\s*\([^\n]*[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_AI_CLICHE_TERMS = (
    "delve", "pivotal", "crucial", "comprehensive", "it is worth noting",
    "furthermore", "moreover", "underscores", "nuanced", "multifaceted",
    "tapestry", "leveraging", "robust", "in conclusion", "straightforward",
    "plays a vital role", "paramount", "notably", "meticulously",
)
_BOILERPLATE_HEADER_RE = re.compile(
    r"(?:^|\n)\s*\*\*(?:Reasoning|Interpretation|Conclusion|Key\s+Takeaways?|Summary|Observation)\s*:?\*\*",
    re.IGNORECASE,
)
_BOLD_BULLET_RE = re.compile(r"(?:^|\n)\s*[-*]\s+\*\*[^*\n]{2,40}\*\*\s*:")


def _source_to_str(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src or "")


def _risk_band_for_score(score: int) -> str:
    if score < 25:
        return "low"
    if score <= 55:
        return "moderate"
    return "high"


def _make_finding(
    cell_index: int,
    cell_id: str,
    cell_type: str,
    category: str,
    severity: str,
    signal: str,
    message: str,
    auto_cleanable: bool = False,
) -> Dict[str, Any]:
    return {
        "cell_index": cell_index,
        "cell_id": cell_id,
        "cell_type": cell_type,
        "category": category,
        "severity": severity,
        "signal": signal,
        "message": message,
        "auto_cleanable": auto_cleanable,
    }


def _analyze_code_cell(idx: int, cell: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
    """Return (cell_ai_points, findings) for a single Python code cell."""
    src = _source_to_str(cell.get("source"))
    cid = str(cell.get("id") or f"cell_{idx}")
    lines = [ln for ln in src.splitlines() if ln.strip()]
    if not lines:
        return 0, []

    findings: List[Dict[str, Any]] = []
    pts = 0
    comment_lines = [ln for ln in lines if ln.lstrip().startswith("#")]
    tutorial_hits = [ln for ln in comment_lines if _TUTORIAL_COMMENT_RE.match(ln)]
    if tutorial_hits:
        pts += min(28, 12 + 6 * len(tutorial_hits))
        findings.append(_make_finding(
            idx, cid, "code", "code_style", "medium", "tutorial_comments",
            f"Contains {len(tutorial_hits)} tutorial-style narration comment(s) (e.g. '# Step 1:' / '# Load the dataset').",
            auto_cleanable=True,
        ))
    elif len(lines) >= 6 and (len(comment_lines) / len(lines)) > 0.35:
        pts += 14
        findings.append(_make_finding(
            idx, cid, "code", "code_style", "low", "high_comment_ratio",
            f"High comment density ({len(comment_lines)}/{len(lines)} lines are comments).",
        ))

    banner_hits = [ln for ln in lines if _BANNER_PRINT_RE.match(ln)]
    if banner_hits or _EMOJI_PRINT_RE.search(src):
        pts += 18
        findings.append(_make_finding(
            idx, cid, "code", "code_style", "medium", "decorative_print_banner",
            "Uses decorative '===' divider or emoji print banners typical of LLM output.",
            auto_cleanable=bool(banner_hits),
        ))

    _, chained_aliases, _, _ = _collect_cell_ast_symbols(src)
    if chained_aliases:
        pts += 14
        findings.append(_make_finding(
            idx, cid, "code", "code_style", "low", "chained_alias",
            "Contains redundant chained assignment alias (e.g. a = b = expr).",
            auto_cleanable=True,
        ))

    try:
        tree = ast.parse(_strip_magic_lines(src))
        verbose_docs = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and ast.get_docstring(node) and len(node.body) <= 5
        )
        if verbose_docs:
            pts += 12
            findings.append(_make_finding(
                idx, cid, "code", "code_style", "low", "over_documented_helper",
                f"Includes formal docstring(s) on {verbose_docs} tiny helper function(s).",
            ))
    except SyntaxError:
        pass

    return min(100, pts), findings


def _analyze_markdown_cell(idx: int, cell: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
    """Return (cell_ai_points, findings) for a single Markdown prose cell."""
    src = _source_to_str(cell.get("source")).strip()
    cid = str(cell.get("id") or f"cell_{idx}")
    words = re.findall(r"[A-Za-z0-9']+", src)
    if len(words) < 12:
        return 0, []

    lower = src.lower()
    findings: List[Dict[str, Any]] = []
    pts = 0

    cliches = [t for t in _AI_CLICHE_TERMS if re.search(rf"\b{re.escape(t)}\b", lower)]
    if cliches:
        pts += min(35, 14 + 7 * len(cliches))
        findings.append(_make_finding(
            idx, cid, "markdown", "prose_style", "medium" if len(cliches) >= 2 else "low",
            "ai_cliche_phrases",
            f"Uses AI-typical phrasing: {', '.join(cliches[:4])}.",
        ))

    if _BOILERPLATE_HEADER_RE.search(src):
        pts += 18
        findings.append(_make_finding(
            idx, cid, "markdown", "prose_style", "medium", "boilerplate_headers",
            "Uses formulaic bold headers (e.g. '**Reasoning**:' / '**Interpretation**:').",
        ))

    bold_bullets = _BOLD_BULLET_RE.findall(src)
    if len(bold_bullets) >= 3:
        pts += 16
        findings.append(_make_finding(
            idx, cid, "markdown", "prose_style", "low", "bold_lead_bullets",
            f"Repeats '- **Label**: ...' bullet template {len(bold_bullets)} times.",
        ))

    em_dashes = src.count("—")
    if em_dashes >= 3:
        pts += 12
        findings.append(_make_finding(
            idx, cid, "markdown", "prose_style", "low", "em_dash_density",
            f"High em-dash count ({em_dashes}) in a single note cell.",
        ))

    sentences = [s.strip() for s in re.split(r"[.!?]+", src) if len(s.strip().split()) >= 4]
    if len(sentences) >= 4:
        lengths = [len(s.split()) for s in sentences]
        mean_l = sum(lengths) / len(lengths)
        std_l = math.sqrt(sum((x - mean_l) ** 2 for x in lengths) / len(lengths))
        if mean_l > 0 and (std_l / mean_l) < 0.22:
            pts += 12
            findings.append(_make_finding(
                idx, cid, "markdown", "prose_style", "low", "uniform_sentence_length",
                "Very uniform sentence lengths (low natural burstiness).",
            ))

    return min(100, pts), findings


def _format_cells_for_critic(cells: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    for idx, c in enumerate(cells[:35]):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or f"cell_{idx}")
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source"))[:900]
        blocks.append(f"[Cell {idx} | id={cid} | {ctype}]\n{src}")
    return "\n\n".join(blocks)


def _parse_json_dict(raw: str) -> Dict[str, Any]:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        nl = txt.find("\n")
        txt = txt[nl + 1:] if nl != -1 else txt[3:]
        if txt.endswith("```"):
            txt = txt[:-3].strip()
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _run_course_alignment_critic(
    course_name: str,
    cells: List[Dict[str, Any]],
    course_ctx: str,
    static_findings: List[Dict[str, Any]],
    model_name: Optional[str],
    req_id: str,
) -> Tuple[Optional[int], str, List[Dict[str, Any]], str]:
    """Run an LLM critic comparing notebook style & libraries against course lectures."""
    from backend.assignment_studio_service import _call_studio_llm
    from backend.llm_router import TaskType

    sys_prompt = (
        f"You are a pragmatic university TA/professor reviewing a student Jupyter notebook for '{course_name}'.\n"
        "Evaluate how natural/human-written the notebook feels and how well its libraries, methods, and phrasing "
        "align with the COURSE LECTURE CONTEXT.\n"
        "Flag concrete tells: untaught/out-of-syllabus libraries, sudden coding-style jumps across cells, or overly "
        "polished LLM prose.\n"
        'Return strict JSON: {"course_alignment_ai_score": 0-100 (0=fully course-aligned/natural, 100=obvious AI/out-of-syllabus), '
        '"summary": "1-2 sentence overall assessment", '
        '"findings": [{"cell_index": int, "cell_id": "str", "category": "course_alignment" | "code_style" | "prose_style", '
        '"severity": "low" | "medium" | "high", "signal": "short_snake_case", "message": "specific actionable observation"}]}'
    )
    usr_prompt = (
        f"COURSE LECTURE CONTEXT:\n{course_ctx or 'No course lecture context indexed yet; evaluate general student naturalness.'}\n\n"
        f"STATIC FINDINGS ALREADY DETECTED:\n{json.dumps(static_findings[:12])}\n\n"
        f"NOTEBOOK CELLS:\n{_format_cells_for_critic(cells)}\n\n"
        "Return strict JSON (at most 6 high-value findings)."
    )
    used_models: List[str] = []
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=1600,
        preferred_model=model_name or "gemini-3.8-flash",
        model_out=used_models,
        timeout=25,
        groq_timeout=20,
        thinking_budget=0,
        total_deadline_sec=35.0,
        request_id=req_id,
        course_name=course_name,
    )
    parsed = _parse_json_dict(raw)
    raw_score = parsed.get("course_alignment_ai_score")
    score = max(0, min(100, int(raw_score))) if isinstance(raw_score, (int, float)) else None
    summary = str(parsed.get("summary") or "").strip()
    critic_findings: List[Dict[str, Any]] = []
    for item in (parsed.get("findings") or [])[:8]:
        if not isinstance(item, dict) or not item.get("message"):
            continue
        c_idx = item.get("cell_index")
        if not isinstance(c_idx, int) or c_idx < 0 or c_idx >= len(cells):
            continue
        cell_obj = cells[c_idx]
        critic_findings.append(_make_finding(
            cell_index=c_idx,
            cell_id=str(item.get("cell_id") or cell_obj.get("id") or f"cell_{c_idx}"),
            cell_type="code" if cell_obj.get("cell_type") == "code" else "markdown",
            category=str(item.get("category") or "course_alignment"),
            severity=str(item.get("severity") or "medium"),
            signal=str(item.get("signal") or "course_drift"),
            message=str(item.get("message")).strip()[:260],
            auto_cleanable=False,
        ))
    model_used = used_models[-1] if used_models else (model_name or "gemini-3.8-flash")
    return score, summary, critic_findings, model_used


def analyze_notebook_ai_style(
    session_id: str,
    course_name: str,
    cells: List[Dict[str, Any]],
    include_course_critic: bool = True,
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute 3-pillar AI-signal scorecard (Code, Prose, Course Alignment) with per-cell findings."""
    from backend.assignment_studio_service import _get_cached_notebook_course_context
    from backend.llm_audit import new_request_id

    t0 = time.perf_counter()
    req_id = new_request_id()
    safe_cells = [c for c in (cells or []) if isinstance(c, dict)]
    if not safe_cells:
        return {
            "status": "success",
            "overall_ai_score": 0,
            "risk_band": "low",
            "breakdown": {"code_score": 0, "prose_score": 0, "course_alignment_score": None},
            "course_context_used": False,
            "summary": "Notebook has no cells to analyze.",
            "findings": [],
            "model_used": None,
            "response_time_ms": 1,
            "request_id": req_id,
        }

    code_pts: List[int] = []
    prose_pts: List[int] = []
    findings: List[Dict[str, Any]] = []
    for idx, cell in enumerate(safe_cells):
        if cell.get("cell_type") == "code":
            p, f = _analyze_code_cell(idx, cell)
            code_pts.append(p)
            findings.extend(f)
        else:
            p, f = _analyze_markdown_cell(idx, cell)
            prose_pts.append(p)
            findings.extend(f)

    code_score = round(sum(code_pts) / len(code_pts)) if code_pts else 0
    prose_score = round(sum(prose_pts) / len(prose_pts)) if prose_pts else 0

    course_score: Optional[int] = None
    course_context_used = False
    summary = ""
    model_used: Optional[str] = None
    if include_course_critic:
        query_hint = " ".join(_source_to_str(c.get("source"))[:120] for c in safe_cells[:5])
        course_ctx = _get_cached_notebook_course_context(course_name, query_hint)
        course_context_used = bool(course_ctx and course_ctx.strip())
        try:
            course_score, summary, critic_findings, model_used = _run_course_alignment_critic(
                course_name, safe_cells, course_ctx, findings, model_name, req_id,
            )
            findings.extend(critic_findings)
        except Exception as exc:
            logger.warning(
                "[StyleCheck] state=critic_failed session_id=%s request_id=%s error=%s",
                session_id, req_id, exc,
            )

    if course_score is not None:
        overall = round(0.40 * code_score + 0.30 * prose_score + 0.30 * course_score)
    else:
        overall = round(0.55 * code_score + 0.45 * prose_score)
    overall = max(0, min(100, overall))

    if not summary:
        summary = (
            f"Detected {len(findings)} style signal(s) across {len(safe_cells)} cell(s)."
            if findings
            else "Notebook looks concise and natural with no obvious AI style tells."
        )

    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    logger.info(
        "[StyleCheck] state=done session_id=%s request_id=%s overall=%s code=%s prose=%s course=%s findings=%s ms=%s",
        session_id, req_id, overall, code_score, prose_score, course_score, len(findings), elapsed_ms,
    )
    return {
        "status": "success",
        "overall_ai_score": overall,
        "risk_band": _risk_band_for_score(overall),
        "breakdown": {
            "code_score": code_score,
            "prose_score": prose_score,
            "course_alignment_score": course_score,
        },
        "course_context_used": course_context_used,
        "summary": summary,
        "findings": findings,
        "model_used": model_used,
        "response_time_ms": elapsed_ms,
        "request_id": req_id,
    }


def _is_valid_python_syntax(code: str) -> bool:
    """Return True when Python code (with IPython magics stripped) parses cleanly."""
    try:
        ast.parse(_strip_magic_lines(code or ""))
        return True
    except SyntaxError:
        return False


def _collect_downstream_loaded_names(cells: List[Dict[str, Any]], cell_index: int) -> List[str]:
    """Collect variable/symbol names referenced by code cells after cell_index."""
    loaded_union: set = set()
    for cell in (cells or [])[cell_index + 1:]:
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        _, _, _, loaded = _collect_cell_ast_symbols(_source_to_str(cell.get("source")))
        loaded_union.update(loaded)
    return sorted(loaded_union)[:40]


def quick_clean_notebook_cells(cells: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministically strip tutorial narration comments and decorative '===' print banners without altering logic."""
    updated_cells: List[Dict[str, Any]] = []
    changes_count = 0
    for cell in cells or []:
        if not isinstance(cell, dict):
            continue
        item = dict(cell)
        if item.get("cell_type") == "code":
            orig = _source_to_str(item.get("source"))
            kept_lines: List[str] = []
            removed_here = 0
            for ln in orig.splitlines():
                if _TUTORIAL_COMMENT_RE.match(ln) or _BANNER_PRINT_RE.match(ln):
                    removed_here += 1
                    continue
                kept_lines.append(ln)
            cleaned = "\n".join(kept_lines).strip()
            if removed_here and cleaned != orig.strip() and _is_valid_python_syntax(cleaned):
                item["source"] = cleaned
                changes_count += removed_here
        updated_cells.append(item)
    return {"status": "success", "updated_cells": updated_cells, "changes_count": changes_count}


def naturalize_notebook_cell(
    session_id: str,
    course_name: str,
    cells: List[Dict[str, Any]],
    cell_index: int,
    findings: Optional[List[Dict[str, Any]]] = None,
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Rewrite a single flagged cell in natural student voice aligned with course lectures."""
    from backend.assignment_studio_service import _call_studio_llm, _get_cached_notebook_course_context
    from backend.llm_audit import new_request_id
    from backend.llm_router import TaskType

    if cell_index < 0 or cell_index >= len(cells):
        raise ValueError(f"Invalid cell_index: {cell_index}")
    target = cells[cell_index]
    ctype = "code" if target.get("cell_type") == "code" else "markdown"
    orig_src = _source_to_str(target.get("source"))
    cid = str(target.get("id") or f"cell_{cell_index}")
    req_id = new_request_id()
    course_ctx = _get_cached_notebook_course_context(course_name, orig_src[:200])
    downstream_names = _collect_downstream_loaded_names(cells, cell_index) if ctype == "code" else []

    sys_prompt = (
        f"You are helping a student refine a single Jupyter {ctype} cell for '{course_name}' so it reads like "
        "clean, authentic student work aligned with their course lectures.\n"
        "RULES:\n"
        "1. Preserve ALL exact mathematical logic, statistical tests, variable names used by later cells, and numeric results.\n"
        "2. Remove AI tells (tutorial fluff comments, '===' banners, cliché prose like 'delve'/'crucial'/'comprehensive', boilerplate '**Reasoning**:' headers).\n"
        "3. For Markdown prose: convert repeated '- **Label**: ...' bold-lead bullet lists into natural prose paragraphs, replace em-dashes ('—') with commas or periods, and vary sentence length naturally.\n"
        "4. Prefer libraries and conventions taught in COURSE LECTURE CONTEXT when equivalent.\n"
        'Return strict JSON: {"updated_source": "complete rewritten cell text (no ``` fences)", "explanation": "1-sentence summary of changes"}'
    )
    downstream_block = (
        f"DOWNSTREAM VARIABLES REFERENCED BY LATER CELLS (DO NOT RENAME OR DROP): {', '.join(downstream_names)}\n\n"
        if downstream_names
        else ""
    )
    usr_prompt = (
        f"COURSE LECTURE CONTEXT:\n{course_ctx or 'None'}\n\n"
        f"{downstream_block}"
        f"FLAGGED ISSUES FOR THIS CELL:\n{json.dumps(findings or [])}\n\n"
        f"TARGET CELL ({ctype}, id={cid}):\n{orig_src}\n\n"
        "Return valid JSON with 'updated_source' and 'explanation'."
    )
    used_models: List[str] = []
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=4096,
        preferred_model=model_name or "gemini-3.8-flash",
        model_out=used_models,
        timeout=25,
        groq_timeout=20,
        thinking_budget=0,
        total_deadline_sec=35.0,
        request_id=req_id,
        course_name=course_name,
    )
    parsed = _parse_json_dict(raw)
    candidate_src = str(parsed.get("updated_source") or "").strip() or orig_src
    syntax_valid = True
    reverted = False
    if ctype == "code" and not _is_valid_python_syntax(candidate_src):
        logger.warning(
            "[StyleFix] state=syntax_rejected session_id=%s cell_index=%s cell_id=%s request_id=%s",
            session_id, cell_index, cid, req_id,
        )
        candidate_src = orig_src
        syntax_valid = False
        reverted = True
    explanation = (
        "Kept original cell because the proposed rewrite failed Python syntax validation."
        if reverted
        else str(parsed.get("explanation") or "Naturalized cell style.").strip()
    )
    model_used = used_models[-1] if used_models else (model_name or "gemini-3.8-flash")
    logger.info(
        "[StyleFix] state=naturalized session_id=%s cell_index=%s cell_id=%s syntax_valid=%s request_id=%s",
        session_id, cell_index, cid, syntax_valid, req_id,
    )
    return {
        "status": "success",
        "cell_index": cell_index,
        "cell_id": cid,
        "updated_source": candidate_src,
        "explanation": explanation,
        "syntax_valid": syntax_valid,
        "reverted": reverted,
        "model_used": model_used,
        "request_id": req_id,
    }


def _is_output_dependent_markdown_cell(cell: Dict[str, Any], seen_code_cell: bool) -> bool:
    """Return True for prose/conclusion/table Markdown cells appearing after at least one code cell."""
    if not seen_code_cell or cell.get("cell_type") != "markdown":
        return False
    lines = [ln.strip() for ln in _source_to_str(cell.get("source")).splitlines() if ln.strip()]
    if not lines:
        return False
    non_heading_lines = [ln for ln in lines if not re.match(r"^#{1,6}\s+", ln)]
    return len(non_heading_lines) > 0


def sync_markdown_cells_with_outputs(
    session_id: str,
    course_name: str,
    cells: List[Dict[str, Any]],
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Refresh output-dependent Markdown cells whose numbers/conclusions drifted from freshly executed Python outputs."""
    from backend.assignment_studio_service import _call_studio_llm, _summarize_cell_outputs
    from backend.llm_audit import new_request_id
    from backend.llm_router import TaskType

    t0 = time.perf_counter()
    req_id = new_request_id()
    safe_cells = [c for c in (cells or []) if isinstance(c, dict)]

    seen_code = False
    candidate_indices: List[int] = []
    notebook_blocks: List[str] = []
    for idx, c in enumerate(safe_cells[:45]):
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        cid = str(c.get("id") or f"cell_{idx}")
        src = _source_to_str(c.get("source"))[:1200]
        if ctype == "code":
            seen_code = True
            out = _summarize_cell_outputs(c.get("outputs"), max_chars=3000)
            block = f"[Cell {idx} | id={cid} | code]\n{src}"
            if out:
                block += f"\n[LIVE EXECUTED OUTPUT]\n{out}"
            notebook_blocks.append(block)
        else:
            is_cand = _is_output_dependent_markdown_cell(c, seen_code)
            if is_cand:
                candidate_indices.append(idx)
            tag = "markdown — CHECK FOR STALE NUMBERS" if is_cand else "markdown (heading/context)"
            notebook_blocks.append(f"[Cell {idx} | id={cid} | {tag}]\n{src}")

    if not candidate_indices:
        return {
            "status": "success",
            "updates": [],
            "checked_count": 0,
            "updated_count": 0,
            "model_used": None,
            "response_time_ms": 1,
            "request_id": req_id,
        }

    sys_prompt = (
        f"You are verifying Markdown interpretation/summary cells in a freshly executed Jupyter notebook for '{course_name}'.\n"
        "RULES:\n"
        "1. Inspect ONLY cells marked `markdown — CHECK FOR STALE NUMBERS`.\n"
        "2. Compare every quoted number, statistic, p-value, decision, or table entry against the `[LIVE EXECUTED OUTPUT]` blocks above it.\n"
        "3. ONLY include a cell in `updates` if its numbers, decisions, or placeholders are missing or contradict the live executed outputs.\n"
        "4. If a cell is already accurate, DO NOT include it in `updates`. Preserve the student's prose voice and headings—no AI filler.\n"
        "5. NEVER replace a Markdown cell with meta-commentary, reviewer critiques, or instructions about truncated stdout/display limits; if a `[LIVE EXECUTED OUTPUT]` preview appears truncated, skip that cell and do NOT include it in `updates`.\n"
        'Return strict JSON: {"updates": [{"cell_index": int, "cell_id": "str", "updated_source": "complete updated markdown", "reason": "short 1-line diff"}]}'
    )
    usr_prompt = (
        f"CANDIDATE MARKDOWN CELL INDICES: {candidate_indices}\n\n"
        f"NOTEBOOK STATE & LIVE EXECUTED OUTPUTS:\n" + "\n\n".join(notebook_blocks) + "\n\n"
        "Return strict JSON with 'updates' ([] if all Markdown cells are already accurate)."
    )

    used_models: List[str] = []
    updates: List[Dict[str, Any]] = []
    try:
        raw = _call_studio_llm(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            task_type=TaskType.ASSIGNMENT,
            json_mode=True,
            max_tokens=3072,
            preferred_model=model_name or "gemini-3.8-flash",
            model_out=used_models,
            timeout=30,
            groq_timeout=22,
            request_id=req_id,
            course_name=course_name,
        )
        parsed = _parse_json_dict(raw)
        allowed = set(candidate_indices)
        for item in (parsed.get("updates") or []):
            if not isinstance(item, dict):
                continue
            c_idx = item.get("cell_index")
            new_src = str(item.get("updated_source") or "").strip()
            if not isinstance(c_idx, int) or c_idx not in allowed or not new_src:
                continue
            orig_src = _source_to_str(safe_cells[c_idx].get("source")).strip()
            if new_src == orig_src:
                continue
            updates.append({
                "cell_index": c_idx,
                "cell_id": str(item.get("cell_id") or safe_cells[c_idx].get("id") or f"cell_{c_idx}"),
                "updated_source": new_src,
                "reason": str(item.get("reason") or "Synced with latest execution outputs.").strip()[:200],
            })
    except Exception as exc:
        logger.warning(
            "[MarkdownSync] state=failed_open session_id=%s request_id=%s error=%s",
            session_id, req_id, exc,
        )

    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    model_used = used_models[-1] if used_models else (model_name or "gemini-3.8-flash")
    logger.info(
        "[MarkdownSync] state=done session_id=%s request_id=%s checked=%s updated=%s ms=%s",
        session_id, req_id, len(candidate_indices), len(updates), elapsed_ms,
    )
    return {
        "status": "success",
        "updates": updates,
        "checked_count": len(candidate_indices),
        "updated_count": len(updates),
        "model_used": model_used,
        "response_time_ms": elapsed_ms,
        "request_id": req_id,
    }
