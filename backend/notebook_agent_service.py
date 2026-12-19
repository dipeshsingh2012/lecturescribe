"""
Iterative Observe-Execute-Verify Notebook Agent Service for LectureScribe Colab.

Decomposes multi-part notebook briefs into ordered task groups, executes each generated
Python cell inside the session sandbox kernel, auto-repairs runtime tracebacks or NaN
numeric collapses, and synthesizes post-execution Markdown answers grounded in live outputs.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Generator, List, Optional, Tuple

from backend.assignment_service import build_ipynb_structure
from backend.assignment_studio_service import (
    _call_studio_llm,
    _extract_pinned_assignment_brief,
    _get_cached_notebook_course_context,
    _persist_session_pinned_model,
    _resolve_session_pinned_model,
    _source_to_str,
    _str_to_source_lines,
    _summarize_cell_outputs,
    notebook_json_to_markdown,
)
from backend.colab_kernel_service import (
    DEFAULT_CELL_TIMEOUT_SEC,
    colab_kernel_manager,
    get_dataset_schema_context,
    get_kernel_environment_context,
    rehydrate_session_files_from_gcs,
)
from backend.database import db_manager
from backend.llm_router import TaskType

logger = logging.getLogger("lecturescribe.notebook_agent")

MAX_REPAIR_ATTEMPTS = 2
MAX_AGENT_STEPS = 10
AGENT_CELL_TIMEOUT_SEC = min(DEFAULT_CELL_TIMEOUT_SEC, 120)
_SUSPICIOUS_NAN_TOKENS = ("loss: nan", "loss = nan", "mse: nan", "mse = nan", "ari: nan")


def _sse_frame(payload: Dict[str, Any]) -> str:
    """Serialize a structured event dict as an SSE data frame."""
    return f"data: {json.dumps(payload)}\n\n"


def _step_event(step_id: str, label: str, status: str, detail: str = "") -> str:
    """Build a standard collapsible UI step trace SSE event."""
    return _sse_frame({
        "type": "step",
        "step": {"id": step_id, "label": label, "status": status, "detail": detail[:260]},
    })


def _parse_llm_json_dict(raw_text: str) -> Dict[str, Any]:
    """Parse JSON from an LLM response safely, stripping outer markdown fences if present."""
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        first_nl = txt.find("\n")
        txt = txt[first_nl + 1:] if first_nl != -1 else txt[3:]
        if txt.endswith("```"):
            txt = txt[:-3].strip()
    try:
        from backend.latex_utils import repair_latex_in_structure, safe_json_loads_with_latex

        parsed = repair_latex_in_structure(safe_json_loads_with_latex(txt))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        try:
            parsed = json.loads(txt)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


def _strip_code_fences(code_text: str) -> str:
    """Remove accidental outer ```python fences from generated Python cell source."""
    txt = (code_text or "").strip()
    if txt.startswith("```"):
        nl = txt.find("\n")
        txt = txt[nl + 1:] if nl != -1 else txt[3:]
    if txt.endswith("```"):
        txt = txt[:-3]
    return txt.strip()


def _normalize_existing_cells(raw_cells: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Normalize incoming cells, discarding a single blank starter code cell."""
    cleaned: List[Dict[str, Any]] = []
    for c in raw_cells or []:
        if not isinstance(c, dict):
            continue
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source"))
        if ctype == "code":
            cleaned.append({
                "cell_type": "code",
                "execution_count": c.get("execution_count"),
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "outputs": c.get("outputs") if isinstance(c.get("outputs"), list) else [],
                "source": _str_to_source_lines(src),
            })
        else:
            cleaned.append({
                "cell_type": "markdown",
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "source": _str_to_source_lines(src),
            })
    if len(cleaned) == 1 and cleaned[0]["cell_type"] == "code" and not _source_to_str(cleaned[0]["source"]).strip():
        return []
    return cleaned


def _format_notebook_digest(cells: List[Dict[str, Any]], max_cells: int = 28) -> str:
    """Summarize current executed notebook state so later steps reuse live variables and outputs."""
    if not cells:
        return "Notebook is currently empty."
    blocks: List[str] = []
    tail = cells[-max_cells:]
    offset = max(0, len(cells) - len(tail))
    for i, cell in enumerate(tail):
        idx = offset + i
        ctype = cell.get("cell_type", "code")
        src = _source_to_str(cell.get("source"))[:900]
        block = f"[Cell {idx} ({ctype})]\n{src}"
        if ctype == "code":
            out = _summarize_cell_outputs(cell.get("outputs"), max_chars=650)
            if out:
                block += f"\n[Executed Output]\n{out}"
        blocks.append(block)
    return "\n\n".join(blocks)


def _inspect_execution_failure(exec_res: Dict[str, Any]) -> Optional[str]:
    """Return an actionable diagnostic message if a cell failed or emitted NaN loss metrics."""
    outputs = exec_res.get("outputs") or []
    summary = _summarize_cell_outputs(outputs, max_chars=900)
    if exec_res.get("status") != "ok":
        return summary or f"Execution failed with status={exec_res.get('status')}"
    lower_sum = summary.lower()
    if any(tok in lower_sum for tok in _SUSPICIOUS_NAN_TOKENS):
        return f"Numeric NaN detected in cell output (check missing values / numerical stability):\n{summary}"
    return None


def plan_notebook_task_groups(
    course_name: str,
    full_brief: str,
    ds_ctx: str,
    existing_digest: str,
    max_steps: int,
    model_name: str,
    req_id: str,
    used_models: List[str],
    env_ctx: str = "",
) -> List[Dict[str, Any]]:
    """Ask the LLM to split a lab prompt into bounded, sequential task groups."""
    cap = max(1, min(max_steps, MAX_AGENT_STEPS))
    sys_prompt = (
        f"You are the LectureScribe Notebook Execution Planner for '{course_name}'.\n"
        f"Split the user's request into at most {cap} sequential execution groups.\n"
        "Group closely coupled sub-parts of the same task together (e.g. Task 1: ['1a', '1b']), "
        "preserving exact part labels and noting whether any sub-part requires a written explanation or manual math.\n"
        "Respect KERNEL SANDBOX & INSTALLED PACKAGES (only include `%pip install` steps when an explicitly required package is not preinstalled and pip installs are enabled).\n"
        'Return strict JSON: {"groups": [{"id": "step_1", "title": "Task 1 (1a, 1b)", '
        '"parts": ["1a", "1b"], "goal": "exact requirements", "needs_written_explanation": true}]}'
    )
    usr_prompt = (
        (f"{env_ctx}\n\n" if env_ctx else "")
        + f"WORKSPACE FILES:\n{ds_ctx or 'None'}\n\n"
        + f"EXISTING NOTEBOOK:\n{existing_digest}\n\n"
        + f"USER REQUEST / ASSIGNMENT BRIEF:\n{full_brief}\n\n"
        + "Return JSON with 'groups'."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=2048,
        preferred_model=model_name,
        model_out=used_models,
        timeout=60,
        request_id=req_id,
        course_name=course_name,
    )
    groups = _parse_llm_json_dict(raw).get("groups")
    if isinstance(groups, list) and groups:
        valid = [g for g in groups[:cap] if isinstance(g, dict) and (g.get("goal") or g.get("title"))]
        if valid:
            return valid
    return [{"id": "step_1", "title": "Execute Request", "parts": [], "goal": full_brief[:2000], "needs_written_explanation": False}]


def _parse_scaffolding_cells(raw_text: str) -> List[Dict[str, str]]:
    """Normalize JSON cell entries emitted by generate_group_scaffolding."""
    raw_cells = _parse_llm_json_dict(raw_text).get("cells")
    out: List[Dict[str, str]] = []
    for item in raw_cells if isinstance(raw_cells, list) else []:
        if not isinstance(item, dict):
            continue
        ctype = "code" if str(item.get("cell_type") or "").lower() == "code" else "markdown"
        src = _strip_code_fences(str(item.get("source") or "")) if ctype == "code" else str(item.get("source") or "").strip()
        if src:
            out.append({"cell_type": ctype, "source": src})
    return out


def generate_group_scaffolding(
    course_name: str,
    group: Dict[str, Any],
    full_brief: str,
    ds_ctx: str,
    course_ctx: str,
    notebook_digest: str,
    model_name: str,
    req_id: str,
    used_models: List[str],
    env_ctx: str = "",
) -> List[Dict[str, str]]:
    """Generate ordered markdown headings/derivations and runnable code cells for one task group."""
    sys_prompt = (
        f"You are an expert ML Engineer executing step '{group.get('title')}' inside a live Jupyter kernel for '{course_name}'.\n"
        "RULES:\n"
        "1. Put a clean Markdown heading cell with the exact part label (e.g. `## 1a`, `## 3c`) above each part's code cell.\n"
        "2. Reuse variables/cleaned DataFrames already in memory from EXISTING NOTEBOOK CELLS; never reload raw uncleaned CSVs mid-notebook.\n"
        "3. Import and call any provided workspace `.py` helper modules directly using their exact signatures in WORKSPACE FILES.\n"
        "4. Never leak test-set labels when choosing thresholds or degrees (use training CV / out-of-fold predictions).\n"
        "5. Do NOT write post-execution prose conclusions yet if they depend on numbers not yet computed—print clear tables/metrics in Python first.\n"
        "6. Strictly obey KERNEL SANDBOX & INSTALLED PACKAGES: never emit arbitrary shell commands (`!ls`, `%%bash`) when disabled, and install any required missing PyPI package via `%pip install -q <pkg>` only when enabled (otherwise use preinstalled libraries).\n"
        'Return strict JSON: {"cells": [{"cell_type": "markdown" | "code", "source": "..."}]}'
    )
    usr_prompt = (
        (f"{env_ctx}\n\n" if env_ctx else "")
        + f"WORKSPACE FILES:\n{ds_ctx or 'None'}\n\n"
        + (f"COURSE CONTEXT:\n{course_ctx}\n\n" if course_ctx else "")
        + f"FULL ASSIGNMENT BRIEF:\n{full_brief}\n\n"
        + f"EXISTING EXECUTED NOTEBOOK CELLS:\n{notebook_digest}\n\n"
        + f"CURRENT STEP TO IMPLEMENT NOW:\n{json.dumps(group)}\n\n"
        + "Return JSON with 'cells'."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt, user_prompt=usr_prompt, task_type=TaskType.ASSIGNMENT,
        json_mode=True, max_tokens=8192, preferred_model=model_name, model_out=used_models,
        timeout=90, request_id=req_id, course_name=course_name,
    )
    return _parse_scaffolding_cells(raw)


def repair_failed_code_cell(
    course_name: str,
    failed_code: str,
    failure_diag: str,
    full_brief: str,
    ds_ctx: str,
    notebook_digest: str,
    model_name: str,
    req_id: str,
    used_models: List[str],
    env_ctx: str = "",
) -> str:
    """Repair a Python cell that raised a traceback or produced NaN loss metrics."""
    sys_prompt = (
        f"You are debugging a Python cell in a live Jupyter kernel for '{course_name}'.\n"
        "Fix the root cause of the error or NaN output while strictly satisfying the assignment specification.\n"
        "Strictly obey KERNEL SANDBOX & INSTALLED PACKAGES: remove any disallowed shell commands (`!cmd`, `%%bash`), "
        "and for missing libraries either install them via `%pip install -q <pkg>` (if enabled) or rewrite using installed packages (`scikit-learn`, `numpy`, `scipy`).\n"
        'Return strict JSON: {"updated_source": "complete corrected Python code (no ``` fences)"}'
    )
    usr_prompt = (
        (f"{env_ctx}\n\n" if env_ctx else "")
        + f"WORKSPACE FILES:\n{ds_ctx or 'None'}\n\n"
        + f"ASSIGNMENT BRIEF:\n{full_brief[:6000]}\n\n"
        + f"PRIOR NOTEBOOK STATE:\n{notebook_digest}\n\n"
        + f"FAILING CELL CODE:\n{failed_code}\n\n"
        + f"EXECUTION DIAGNOSTIC / TRACEBACK:\n{failure_diag}\n\n"
        + "Return JSON with 'updated_source'."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=4096,
        preferred_model=model_name,
        model_out=used_models,
        timeout=60,
        request_id=req_id,
        course_name=course_name,
    )
    fixed = _strip_code_fences(str(_parse_llm_json_dict(raw).get("updated_source") or ""))
    return fixed or failed_code


def execute_and_verify_code_cell(
    session_id: str,
    course_name: str,
    code_src: str,
    full_brief: str,
    ds_ctx: str,
    cells_so_far: List[Dict[str, Any]],
    model_name: str,
    req_id: str,
    used_models: List[str],
    env_ctx: str = "",
) -> Tuple[Dict[str, Any], int, Optional[str]]:
    """Run one code cell in colab_kernel_manager with up to MAX_REPAIR_ATTEMPTS self-repairs."""
    current_code = code_src
    repairs_used = 0
    exec_res = colab_kernel_manager.execute_cell(session_id, current_code, timeout_sec=AGENT_CELL_TIMEOUT_SEC)
    diag = _inspect_execution_failure(exec_res)

    while diag and repairs_used < MAX_REPAIR_ATTEMPTS:
        repairs_used += 1
        logger.warning(
            "[NotebookAgent] Self-repair attempt=%s/%s session_id=%s req_id=%s diag=%r",
            repairs_used,
            MAX_REPAIR_ATTEMPTS,
            session_id,
            req_id,
            diag[:140],
        )
        repaired = repair_failed_code_cell(
            course_name=course_name,
            failed_code=current_code,
            failure_diag=diag,
            full_brief=full_brief,
            ds_ctx=ds_ctx,
            notebook_digest=_format_notebook_digest(cells_so_far, max_cells=14),
            model_name=model_name,
            req_id=req_id,
            used_models=used_models,
            env_ctx=env_ctx,
        )
        if not repaired or repaired == current_code:
            break
        current_code = repaired
        exec_res = colab_kernel_manager.execute_cell(session_id, current_code, timeout_sec=AGENT_CELL_TIMEOUT_SEC)
        diag = _inspect_execution_failure(exec_res)

    cell_obj = {
        "cell_type": "code",
        "execution_count": exec_res.get("execution_count"),
        "metadata": {},
        "outputs": exec_res.get("outputs", []),
        "source": _str_to_source_lines(current_code),
    }
    return cell_obj, repairs_used, diag


def synthesize_grounded_explanations(
    course_name: str,
    group: Dict[str, Any],
    full_brief: str,
    step_executed_cells: List[Dict[str, Any]],
    model_name: str,
    req_id: str,
    used_models: List[str],
) -> List[str]:
    """Write concise post-execution Markdown explanations quoting real numbers from just-executed cells."""
    if not group.get("needs_written_explanation"):
        return []
    step_digest = _format_notebook_digest(step_executed_cells, max_cells=12)
    sys_prompt = (
        f"You are writing concise, authentic engineering interpretations for '{course_name}' AFTER seeing real execution outputs.\n"
        "RULES:\n"
        "1. Honor exact sentence-count limits in the brief (e.g. 'In 2 sentences...').\n"
        "2. Every written answer MUST quote concrete numeric evidence from EXECUTED STEP OUTPUTS.\n"
        "3. Write directly in plain engineering prose—never use AI filler ('delve', 'pivotal', 'it is worth noting') or '**Reasoning**:' headers.\n"
        'Return strict JSON: {"markdown_cells": ["markdown string 1", ...]} (return [] if no written answer is needed).'
    )
    usr_prompt = (
        f"FULL ASSIGNMENT BRIEF:\n{full_brief}\n\n"
        f"CURRENT STEP:\n{json.dumps(group)}\n\n"
        f"EXECUTED STEP CELLS & REAL OUTPUTS:\n{step_digest}\n\n"
        "Return JSON with 'markdown_cells'."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=2048,
        preferred_model=model_name,
        model_out=used_models,
        timeout=45,
        request_id=req_id,
        course_name=course_name,
    )
    md_list = _parse_llm_json_dict(raw).get("markdown_cells")
    if not isinstance(md_list, list):
        return []
    return [str(m).strip() for m in md_list if str(m or "").strip()]


def _persist_live_notebook(session_id: str, cells: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], str]:
    """Build nbformat v4 object, sync draft_markdown, and persist to DB best-effort."""
    nb_obj = build_ipynb_structure(cells)
    synced_md = notebook_json_to_markdown(nb_obj)
    try:
        db_manager.update_studio_session(
            assignment_id=session_id,
            notebook_json=nb_obj,
            draft_markdown=synced_md,
        )
    except Exception as exc:
        logger.warning(f"[NotebookAgent] Persist notice for session_id={session_id}: {exc}")
    return nb_obj, synced_md


def _run_draft_cells(
    draft_cells: List[Dict[str, str]],
    ctx: Dict[str, Any],
    cells: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Append markdown cells and execute/repair code cells for a planned group."""
    step_added: List[Dict[str, Any]] = []
    code_ran = repairs = errs = 0
    for item in draft_cells:
        if item["cell_type"] == "markdown":
            md_cell = {"cell_type": "markdown", "metadata": {}, "source": _str_to_source_lines(item["source"])}
            cells.append(md_cell)
            step_added.append(md_cell)
        else:
            c_obj, rep_cnt, diag = execute_and_verify_code_cell(
                ctx["session_id"], ctx["course_name"], item["source"], ctx["full_brief"],
                ctx["ds_ctx"], cells, ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
                env_ctx=ctx.get("env_ctx", ""),
            )
            cells.append(c_obj)
            step_added.append(c_obj)
            code_ran += 1
            repairs += rep_cnt
            errs += int(bool(diag))
    return step_added, code_ran, repairs, errs


def _execute_planned_group(
    idx: int,
    total_groups: int,
    group: Dict[str, Any],
    ctx: Dict[str, Any],
    cells: List[Dict[str, Any]],
) -> Generator[str, None, Tuple[int, int, int]]:
    """Generate, run, repair, explain, and persist a single planned task group."""
    step_id = str(group.get("id") or f"step_{idx}")
    label = str(group.get("title") or f"Step {idx}")
    yield _step_event(step_id, f"[{idx}/{total_groups}] {label}", "running", "Generating & executing code…")

    draft_cells = generate_group_scaffolding(
        ctx["course_name"], group, ctx["full_brief"], ctx["ds_ctx"], ctx["course_ctx"],
        _format_notebook_digest(cells), ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
        env_ctx=ctx.get("env_ctx", ""),
    )
    step_added, code_ran, repairs, errs = _run_draft_cells(draft_cells, ctx, cells)
    for md_txt in synthesize_grounded_explanations(
        ctx["course_name"], group, ctx["full_brief"], step_added,
        ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
    ):
        cells.append({"cell_type": "markdown", "metadata": {}, "source": _str_to_source_lines(md_txt)})

    nb_obj, synced_md = _persist_live_notebook(ctx["session_id"], cells)
    yield _sse_frame({"type": "notebook_update", "notebook_json": nb_obj, "draft_markdown": synced_md})
    detail = f"Ran {code_ran} code cell(s)" + (f" ({repairs} auto-repaired)" if repairs else "")
    yield _step_event(step_id, f"[{idx}/{total_groups}] {label}", "warning" if errs else "done", detail)
    return code_ran, repairs, errs


def _build_done_event(
    session_id: str,
    cells: List[Dict[str, Any]],
    n_groups: int,
    stats: Tuple[int, int, int],
    pinned_model: str,
    should_pin: bool,
    used_models: List[str],
    t0: float,
    req_id: str,
    user_message_id: str = "",
) -> str:
    """Persist final state and format the terminal SSE done frame."""
    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
    from backend.assignment_studio_service import _new_message_id, append_studio_chat_message

    tot_code, tot_repairs, tot_errs = stats
    actual_model = used_models[-1] if used_models else pinned_model
    if should_pin and actual_model == pinned_model:
        _persist_session_pinned_model(session_id, actual_model)
    nb_obj, synced_md = _persist_live_notebook(session_id, cells)
    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    gen_at = utc_now_iso()
    assistant_message_id = _new_message_id()
    summary = (
        f"Executed **{n_groups}** step group(s) (**{tot_code}** Python cell(s) run"
        + (f", **{tot_repairs}** auto-repaired" if tot_repairs else "")
        + (f", **{tot_errs}** needing review" if tot_errs else ", **0** errors")
        + ") with outputs grounded in the live kernel."
    )
    append_studio_chat_message(
        session_id,
        {
            "message_id": assistant_message_id,
            "role": "assistant",
            "content": summary,
            "response_time_ms": elapsed_ms,
            "request_id": req_id,
            "model_used": actual_model,
            "timestamp": gen_at,
        },
    )
    logger.info("[NotebookAgent] state=done session_id=%s code=%s repairs=%s errs=%s ms=%s", session_id, tot_code, tot_repairs, tot_errs, elapsed_ms)
    return _sse_frame({
        "type": "done", "status": "completed_with_warnings" if tot_errs else "success",
        "reply": summary, "notebook_json": nb_obj, "draft_markdown": synced_md,
        "model": resolve_model_display_name(actual_model) or actual_model, "model_used": actual_model,
        "pinned_model": pinned_model, "response_time_ms": elapsed_ms, "generated_at": gen_at, "request_id": req_id,
        "user_message_id": user_message_id, "assistant_message_id": assistant_message_id,
    })


def stream_notebook_agent_run(
    session_id: str,
    course_name: str,
    message: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
    initial_cells: Optional[List[Dict[str, Any]]] = None,
    model_name: Optional[str] = None,
    max_steps: int = 8,
    restart_kernel_first: bool = False,
    replace_history: bool = False,
) -> Generator[str, None, None]:
    """Stream SSE trace steps and live notebook updates across an observe-execute-verify run."""
    from backend.ai_metadata import utc_now_iso
    from backend.assignment_studio_service import _new_message_id, append_studio_chat_message
    from backend.llm_audit import new_request_id

    t0 = time.perf_counter()
    req_id = new_request_id()
    clean_msg = (message or "").strip()
    user_message_id = _new_message_id() if clean_msg else ""
    if clean_msg:
        append_studio_chat_message(
            session_id,
            {"message_id": user_message_id, "role": "user", "content": clean_msg, "timestamp": utc_now_iso()},
            fallback_history=chat_history,
            replace_existing=replace_history,
        )
    if restart_kernel_first:
        colab_kernel_manager.restart_kernel(session_id)

    try:
        rehydrate_session_files_from_gcs(session_id, course_name)
    except Exception as rehyd_err:
        logger.warning("[NotebookAgent] state=rehydrate_failed session_id=%s error=%s", session_id, rehyd_err)
    ds_ctx = get_dataset_schema_context(session_id)
    env_ctx = get_kernel_environment_context()
    course_ctx = _get_cached_notebook_course_context(course_name, clean_msg)
    pinned = _extract_pinned_assignment_brief(session_id, clean_msg, chat_history) or clean_msg
    doc_marker = "#### Workspace Document Content:"
    ws_doc_brief = ds_ctx[ds_ctx.find(doc_marker):] if (ds_ctx and doc_marker in ds_ctx) else ""
    if ws_doc_brief and len(pinned) < 400:
        full_brief = f"{ws_doc_brief}\n\nCURRENT REQUEST:\n{clean_msg}"
    else:
        full_brief = pinned if clean_msg in pinned else f"{pinned}\n\nCURRENT REQUEST:\n{clean_msg}"

    pinned_model, should_pin = _resolve_session_pinned_model(session_id, model_name, prompt_hint=full_brief)
    used_models: List[str] = []
    cells = _normalize_existing_cells(initial_cells)

    logger.info(
        "[NotebookAgent] Start session_id=%s model=%s max_steps=%s req_id=%s",
        session_id, pinned_model, max_steps, req_id,
    )
    yield _step_event("plan", "Decomposing brief & reading workspace files", "running")
    groups = plan_notebook_task_groups(
        course_name, full_brief, ds_ctx, _format_notebook_digest(cells), max_steps, pinned_model, req_id, used_models,
        env_ctx=env_ctx,
    )
    yield _step_event("plan", f"Planned {len(groups)} execution group(s)", "done", ", ".join(str(g.get("title", "")) for g in groups))

    ctx = {
        "session_id": session_id, "course_name": course_name, "full_brief": full_brief,
        "ds_ctx": ds_ctx, "env_ctx": env_ctx, "course_ctx": course_ctx,
        "pinned_model": pinned_model, "req_id": req_id, "used_models": used_models,
    }
    tot_code = tot_repairs = tot_errs = 0
    for idx, grp in enumerate(groups, 1):
        c_cnt, r_cnt, e_cnt = yield from _execute_planned_group(idx, len(groups), grp, ctx, cells)
        tot_code += c_cnt
        tot_repairs += r_cnt
        tot_errs += e_cnt

    yield _build_done_event(
        session_id, cells, len(groups), (tot_code, tot_repairs, tot_errs),
        pinned_model, should_pin, used_models, t0, req_id, user_message_id=user_message_id,
    )
