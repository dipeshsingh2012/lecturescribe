"""
Iterative Observe-Execute-Verify Notebook Agent Service for LectureScribe Colab.

Decomposes multi-part notebook briefs into ordered task groups, executes each generated
Python cell inside the session sandbox kernel, auto-repairs runtime tracebacks or NaN
numeric collapses, and synthesizes post-execution Markdown answers grounded in live outputs.
"""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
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
MAX_AGENT_STEPS = 4
AGENT_CELL_TIMEOUT_SEC = min(DEFAULT_CELL_TIMEOUT_SEC, 120)
_SUSPICIOUS_NAN_TOKENS = ("loss: nan", "loss = nan", "mse: nan", "mse = nan", "ari: nan")


def _sse_frame(payload: Dict[str, Any]) -> str:
    """Serialize a structured event dict as an SSE data frame."""
    return f"data: {json.dumps(payload)}\n\n"


def _step_event(
    step_id: str,
    label: str,
    status: str,
    detail: str = "",
    duration_ms: Optional[int] = None,
) -> str:
    """Build a standard collapsible UI step trace SSE event."""
    step_obj: Dict[str, Any] = {
        "id": step_id,
        "label": label,
        "status": status,
        "detail": (detail or "")[:260],
    }
    if duration_ms is not None:
        step_obj["duration_ms"] = int(duration_ms)
    return _sse_frame({"type": "step", "step": step_obj})


def _parse_llm_json_dict(raw_text: str, repair_latex: bool = False) -> Dict[str, Any]:
    """Parse JSON from an LLM response safely, preserving Python string escapes in code cells."""
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        first_nl = txt.find("\n")
        txt = txt[first_nl + 1:] if first_nl != -1 else txt[3:]
        if txt.endswith("```"):
            txt = txt[:-3].strip()
    # Always try strict json.loads first so valid Python escape sequences (\n, \t, \r) inside code are never mangled.
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            if repair_latex:
                from backend.latex_utils import repair_latex_in_structure
                parsed = repair_latex_in_structure(parsed)
            return parsed if isinstance(parsed, dict) else {}
    except Exception:
        pass
    try:
        from backend.latex_utils import repair_latex_in_structure, safe_json_loads_with_latex

        parsed = safe_json_loads_with_latex(txt)
        if repair_latex and isinstance(parsed, dict):
            parsed = repair_latex_in_structure(parsed)
        return parsed if isinstance(parsed, dict) else {}
    except Exception as exc:
        logger.warning("[NotebookAgent] state=json_parse_failed chars=%s error=%s", len(txt), exc)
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


def _parse_strict_bool(val: Any) -> bool:
    """Coerce JSON boolean flags strictly so strings like 'false' never evaluate True."""
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() == "true"
    return False


_CLEAR_NOTEBOOK_PHRASES = (
    "clear all",
    "clear the notebook",
    "clear notebook",
    "clear existing",
    "clear every",
    "clear cells",
    "wipe",
    "delete all",
    "remove all",
    "reset notebook",
    "reset the notebook",
    "start over",
    "start fresh",
    "from scratch",
    "redo the whole",
    "redo the entire",
    "redo everything",
    "redo all",
    "rewrite the whole",
    "rewrite the entire",
    "rewrite all",
)
_PRESERVE_NOTEBOOK_PHRASES = (
    "don't clear",
    "do not clear",
    "dont clear",
    "without clearing",
    "keep existing",
    "keep the other",
    "don't wipe",
    "do not wipe",
)


def _user_explicitly_requested_clear(message: str) -> bool:
    """Return True only when the user's message explicitly asks to wipe/reset the whole notebook."""
    msg = (message or "").strip().lower()
    if not msg:
        return False
    if any(neg in msg for neg in _PRESERVE_NOTEBOOK_PHRASES):
        return False
    return any(phrase in msg for phrase in _CLEAR_NOTEBOOK_PHRASES)


def _normalize_existing_cells(raw_cells: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Normalize incoming cells, discarding a single blank starter code cell."""
    cleaned: List[Dict[str, Any]] = []
    for c in raw_cells or []:
        if not isinstance(c, dict):
            continue
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source"))
        cid = str(c.get("id") or (c.get("metadata") or {}).get("id") or "").strip()
        if ctype == "code":
            cell_item: Dict[str, Any] = {
                "cell_type": "code",
                "execution_count": c.get("execution_count"),
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "outputs": c.get("outputs") if isinstance(c.get("outputs"), list) else [],
                "source": _str_to_source_lines(src),
            }
            if cid:
                cell_item["id"] = cid
            cleaned.append(cell_item)
        else:
            cell_item = {
                "cell_type": "markdown",
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "source": _str_to_source_lines(src),
            }
            if cid:
                cell_item["id"] = cid
            cleaned.append(cell_item)
    if len(cleaned) == 1 and cleaned[0]["cell_type"] == "code" and not _source_to_str(cleaned[0]["source"]).strip():
        return []
    return cleaned


def _format_notebook_digest(cells: List[Dict[str, Any]], max_cells: int = 28, output_max_chars: int = 1800) -> str:
    """Summarize current executed notebook state with exact UI cell index & cell_id."""
    if not cells:
        return "Notebook is currently empty."
    blocks: List[str] = []
    tail = cells[-max_cells:]
    offset = max(0, len(cells) - len(tail))
    for i, cell in enumerate(tail):
        idx = offset + i
        ctype = cell.get("cell_type", "code")
        cid = str(cell.get("id") or (cell.get("metadata") or {}).get("id") or "").strip()
        id_tag = f" | id={cid}" if cid else ""
        src = _source_to_str(cell.get("source"))[:1100]
        block = f"[Cell #{idx}{id_tag} ({ctype})]\n{src}"
        if ctype == "code":
            out = _summarize_cell_outputs(cell.get("outputs"), max_chars=output_max_chars)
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


def _extract_png_outputs(exec_res: Dict[str, Any], max_images: int = 2) -> List[str]:
    """Extract up to max_images base64 PNG plots from a cell's execution outputs."""
    images: List[str] = []
    for out in (exec_res.get("outputs") or []):
        if not isinstance(out, dict):
            continue
        data = out.get("data") if isinstance(out.get("data"), dict) else {}
        png_b64 = data.get("image/png") or out.get("image_png")
        if isinstance(png_b64, str) and len(png_b64.strip()) > 100:
            images.append(png_b64.strip())
            if len(images) >= max_images:
                break
    return images


def _inspect_plot_visual_quality(
    png_b64_list: List[str],
    code_src: str,
    course_name: str,
    req_id: str,
    used_models: List[str],
) -> Optional[str]:
    """Multimodal vision critic: inspect rendered PNG plots for blank axes, overlap, or clipping."""
    if not png_b64_list:
        return None
    from backend.llm_router import llm_router

    sys_prompt = (
        "You are a strict scientific visualization QA reviewer inspecting rendered matplotlib/seaborn notebook figures.\n"
        "Check for genuine visual defects ONLY:\n"
        "1. Completely blank, empty, or all-white figure/axes.\n"
        "2. Severely overlapping tick labels, unreadable cramped text, or clipped titles/legends.\n"
        "3. Missing axis labels or broken colorbar/heatmap annotations.\n"
        "If the plot is clear and readable, return {\"ok\": true}.\n"
        "If a genuine defect exists, return {\"ok\": false, \"issue\": \"concise 1-sentence fix instruction (e.g. rotate x-tick labels 45 deg and call plt.tight_layout())\"}."
    )
    parts = [{"inlineData": {"mimeType": "image/png", "data": b64}} for b64 in png_b64_list[:2]]
    try:
        raw = llm_router.invoke_chat(
            task_type=TaskType.QUICK_SOLVE,
            system_prompt=sys_prompt,
            user_prompt=f"Inspect the attached rendered figure(s) produced by this Python cell:\n{code_src[:1800]}\nReturn strict JSON.",
            json_mode=True,
            max_tokens=300,
            thinking_budget=0,
            timeout=12,
            total_deadline_sec=15.0,
            multimodal=True,
            gemini_extra_parts_fn=lambda _spec: parts,
            request_id=req_id,
            course_name=course_name,
            caller="notebook_plot_vision_critic",
        )
        parsed = _parse_llm_json_dict(str(raw or ""))
        if parsed and parsed.get("ok") is False and str(parsed.get("issue") or "").strip():
            issue = str(parsed["issue"]).strip()[:240]
            logger.info("[NotebookAgent] state=visual_defect_detected req_id=%s issue=%r", req_id, issue)
            return f"Visual plot quality issue detected in rendered figure: {issue}"
    except Exception as exc:
        logger.debug("[NotebookAgent] state=visual_critic_skipped req_id=%s error=%s", req_id, exc)
    return None


def _format_agent_chat_history(chat_history: Optional[List[Dict[str, Any]]], max_turns: int = 10) -> str:
    """Format recent multi-turn conversation history for the agentic planner."""
    if not isinstance(chat_history, list) or not chat_history:
        return "No prior conversation turns."
    lines: List[str] = []
    for msg in chat_history[-max_turns:]:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").upper()
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        lines.append(f"{role}: {content[:1200]}")
    return "\n".join(lines) if lines else "No prior conversation turns."


def plan_notebook_agent_turn(
    course_name: str,
    full_brief: str,
    latest_message: str,
    chat_history: Optional[List[Dict[str, Any]]],
    ds_ctx: str,
    existing_digest: str,
    max_steps: int,
    model_name: str,
    req_id: str,
    used_models: List[str],
    env_ctx: str = "",
) -> Dict[str, Any]:
    """Thinking-model planner: decide multi-turn 'discuss' (no cells) vs 'execute' (task groups)."""
    cap = max(1, min(max_steps, MAX_AGENT_STEPS))
    sys_prompt = (
        f"You are the LectureScribe Agentic Notebook Co-Pilot for '{course_name}' (Google Colab Data Science Agent style).\n"
        "Read the user's LATEST MESSAGE literally (including negations!) together with the prior conversation history, "
        "workspace files, and current notebook cells, and decide which mode fits this turn:\n"
        "1. mode='discuss': Use when the user is asking a conceptual question, brainstorming, comparing approaches, "
        "reviewing a plan, asking for clarification, or explicitly asking NOT to generate/run code yet.\n"
        "   - Put a thorough, insightful, collaborative Markdown response in 'reply' and set 'groups': [].\n"
        "   - Set 'has_actionable_changes': true ONLY when your reply recommends concrete code/cell fixes, audit corrections, refactors, or an implementation plan that can be applied to the notebook; set false for pure conceptual Q&A or simple confirmations. When true, set 'action_label' to a concise 2–5 word button label (e.g. 'Apply 3 Audit Fixes', 'Implement Proposed Plan'); else ''.\n"
        "   - NEVER claim you edited/updated cells or write 'Since I cannot execute...' in mode='discuss'—if the user asked to make changes, you MUST use mode='execute'.\n"
        "   - Always reference specific cells using BOTH index and ID from EXISTING NOTEBOOK (e.g. `Cell #8 (cell_98c93b19)`).\n"
        "   - If the user ONLY asks to clear/reset the notebook with no new code, set 'clear_existing_cells': true, 'restart_kernel': true, 'mode': 'discuss', and confirm in 'reply'.\n"
        "2. mode='execute': Use when the user wants you to write, modify, fix, plot, or execute code/analysis in the notebook.\n"
        f"   - Use the MINIMUM number of cohesive execution groups (typically 1–3, strictly at most {cap}).\n"
        "   - Set 'clear_existing_cells': true and 'restart_kernel': true ONLY when the user explicitly asks to clear/wipe/delete ALL cells or start the ENTIRE notebook over from scratch. NEVER set 'clear_existing_cells': true when the user asks to add, fix, update, or redo a single task, part, or cell—keep both false to preserve all other cells.\n"
        "   - Specify 'depends_on': list of prior group IDs this group depends on (e.g. ['step_1'] after data loading). Independent groups sharing the same satisfied dependencies will be generated in parallel.\n"
        "   - Keep plots and tables inside their parent task group; NEVER create separate standalone groups for 'Summary', 'Visualization', 'Boxplot Overview', or 'Final Remarks'.\n"
        "   - Set 'needs_written_explanation': true ONLY if a task explicitly asks for written interpretation/proof (keep false for setup/loading/plotting steps to stay fast).\n"
        "   - Preserve exact part labels, respect KERNEL SANDBOX & INSTALLED PACKAGES, and honor any plan agreed in CONVERSATION HISTORY.\n"
        'Return strict JSON: {"mode": "discuss" | "execute", "clear_existing_cells": false, "restart_kernel": false, '
        '"has_actionable_changes": false, "action_label": "", '
        '"reply": "Markdown reply when mode=discuss else empty string", '
        '"groups": [{"id": "step_1", "title": "Task 1 (1a, 1b)", "parts": ["1a", "1b"], "depends_on": [], "goal": "exact requirements", "rubric_checks": ["verifiable output/plot check"], "needs_written_explanation": false}]}'
    )
    history_str = _format_agent_chat_history(chat_history)
    # Deduplicate planner context so PDF/brief and latest_message are never sent twice
    brief_clean = str(full_brief or "").strip()
    if latest_message and latest_message in brief_clean:
        brief_clean = brief_clean.replace(f"\n\nCURRENT REQUEST:\n{latest_message}", "").replace(latest_message, "").strip()
    doc_marker = "#### Workspace Document Content:"
    if ds_ctx and doc_marker in ds_ctx and doc_marker in brief_clean:
        brief_clean = brief_clean.split(doc_marker, 1)[0].strip()

    # Keep planner input lean (~4-6k chars) so Groq/Gemini plan in 2-5s instead of timing out on 25k-char prompts.
    # Full code, outputs, and PDF brief are passed to generate_group_scaffolding during execution.
    ds_plan = (ds_ctx or "None")
    if doc_marker in ds_plan:
        ds_head, ds_doc = ds_plan.split(doc_marker, 1)
        ds_plan = f"{ds_head.strip()[:1500]}\n{doc_marker}{ds_doc[:1500]}"
    else:
        ds_plan = ds_plan[:2500]

    usr_prompt = (
        (f"{env_ctx[:400]}\n\n" if env_ctx else "")
        + f"WORKSPACE FILES:\n{ds_plan}\n\n"
        + f"EXISTING NOTEBOOK:\n{(existing_digest or '')[:4500]}\n\n"
        + f"CONVERSATION HISTORY:\n{(history_str or '')[:1800]}\n\n"
        + (f"ASSIGNMENT BRIEF / CONTEXT:\n{brief_clean[:2000]}\n\n" if brief_clean and brief_clean != latest_message else "")
        + f"LATEST USER MESSAGE:\n{latest_message[:3000]}\n\n"
        + "Return strict JSON with 'mode', 'reply', and 'groups'."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=2048,
        preferred_model=model_name,
        model_out=used_models,
        timeout=25,
        groq_timeout=15,
        thinking_budget=256,
        total_deadline_sec=35.0,
        request_id=req_id,
        course_name=course_name,
        role="planner",
    )
    parsed = _parse_llm_json_dict(raw)
    if not parsed:
        logger.warning(
            "[NotebookAgent] state=planner_empty_retry req_id=%s raw_chars=%s",
            req_id, len(raw or ""),
        )
        compact_prompt = (
            f"EXISTING NOTEBOOK (compact):\n{(existing_digest or '')[:2200]}\n\n"
            + f"LATEST USER MESSAGE:\n{latest_message[:2000]}\n\n"
            + "Return strict JSON with 'mode', 'reply', and 'groups'."
        )
        raw_retry = _call_studio_llm(
            system_prompt=sys_prompt,
            user_prompt=compact_prompt,
            task_type=TaskType.ASSIGNMENT,
            json_mode=True,
            max_tokens=1536,
            preferred_model=None,
            model_out=used_models,
            timeout=18,
            groq_timeout=12,
            thinking_budget=0,
            total_deadline_sec=22.0,
            request_id=req_id,
            course_name=course_name,
            role="planner",
        )
        parsed = _parse_llm_json_dict(raw_retry)
        if parsed:
            raw = raw_retry
    raw_mode = str(parsed.get("mode") or "").strip().lower()
    raw_clear = _parse_strict_bool(parsed.get("clear_existing_cells"))
    if raw_clear and not _user_explicitly_requested_clear(latest_message):
        logger.warning(
            "[NotebookAgent] state=blocked_unexpected_clear req_id=%s mode=%s msg_preview=%s",
            req_id, raw_mode, (latest_message or "")[:120],
        )
        clear_existing = False
    else:
        clear_existing = raw_clear
    restart_kern = _parse_strict_bool(parsed.get("restart_kernel")) or clear_existing
    reply_txt = str(parsed.get("reply") or "").strip()
    groups = parsed.get("groups")
    valid_groups = []
    if isinstance(groups, list):
        for g_idx, g in enumerate(groups[:cap], 1):
            if isinstance(g, dict) and (g.get("goal") or g.get("title")):
                gid = str(g.get("id") or f"step_{g_idx}").strip()
                deps = g.get("depends_on")
                clean_deps = [str(d).strip() for d in deps if str(d or "").strip()] if isinstance(deps, list) else []
                valid_groups.append({**g, "id": gid, "depends_on": clean_deps})

    if raw_mode == "execute" and valid_groups:
        return {
            "mode": "execute",
            "clear_existing_cells": clear_existing,
            "restart_kernel": restart_kern,
            "reply": "",
            "groups": valid_groups,
        }
    if valid_groups and raw_mode != "discuss":
        return {
            "mode": "execute",
            "clear_existing_cells": clear_existing,
            "restart_kernel": restart_kern,
            "reply": "",
            "groups": valid_groups,
        }
    # Safe default: never blindly mutate/execute notebook cells when the planner returned
    # mode='discuss', plain conversational prose, or no explicit execution groups.
    fallback_reply = reply_txt
    if not fallback_reply and raw and not raw.lstrip().startswith("{"):
        fallback_reply = raw.strip()
    planner_failed = not fallback_reply and not clear_existing
    has_actionable = _parse_strict_bool(parsed.get("has_actionable_changes")) and not clear_existing and not planner_failed
    action_label = str(parsed.get("action_label") or "").strip()[:48] if has_actionable else ""
    return {
        "mode": "discuss",
        "clear_existing_cells": clear_existing,
        "restart_kernel": restart_kern,
        "planner_failed": planner_failed,
        "has_actionable_changes": has_actionable,
        "action_label": action_label,
        "reply": fallback_reply or (
            "Cleared all notebook cells and restarted the kernel."
            if clear_existing
            else "All available LLM models timed out or hit rate-limit/quota cooldowns — please wait a moment and retry (no cells were modified)."
        ),
        "groups": [],
    }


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
    """Backward-compatible wrapper returning planned execution groups."""
    plan = plan_notebook_agent_turn(
        course_name=course_name,
        full_brief=full_brief,
        latest_message=full_brief,
        chat_history=None,
        ds_ctx=ds_ctx,
        existing_digest=existing_digest,
        max_steps=max_steps,
        model_name=model_name,
        req_id=req_id,
        used_models=used_models,
        env_ctx=env_ctx,
    )
    return plan["groups"] or [{"id": "step_1", "title": "Execute Request", "parts": [], "goal": full_brief[:2000], "needs_written_explanation": False}]


def _parse_scaffolding_cells(raw_text: str) -> List[Dict[str, str]]:
    """Normalize JSON cell entries emitted by generate_group_scaffolding, with fenced-code salvage."""
    raw_cells = _parse_llm_json_dict(raw_text).get("cells")
    out: List[Dict[str, str]] = []
    for item in raw_cells if isinstance(raw_cells, list) else []:
        if not isinstance(item, dict):
            continue
        ctype = "code" if str(item.get("cell_type") or "").lower() == "code" else "markdown"
        src = _strip_code_fences(str(item.get("source") or "")) if ctype == "code" else str(item.get("source") or "").strip()
        if not src:
            continue
        action = "replace" if str(item.get("action") or "").strip().lower() == "replace" else "append"
        target_id = str(item.get("target_cell_id") or item.get("cell_id") or "").strip()
        entry: Dict[str, str] = {"cell_type": ctype, "source": src, "action": action}
        if target_id:
            entry["target_cell_id"] = target_id
        out.append(entry)
    if out:
        return out
    # Fallback: if the model ignored json_mode and emitted fenced ```python``` blocks, salvage them.
    text = str(raw_text or "").strip()
    if "```" in text:
        parts = text.split("```")
        for idx in range(1, len(parts), 2):
            block = parts[idx]
            nl = block.find("\n")
            lang = block[:nl].strip().lower() if nl != -1 else ""
            body = (block[nl + 1:] if nl != -1 else block).strip()
            if body and lang in ("", "python", "py"):
                out.append({"cell_type": "code", "source": body})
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
        "0. IN-PLACE EDITS (NO DUPLICATE CELLS): Inspect EXISTING EXECUTED NOTEBOOK CELLS first. Whenever a cell for that task, heading, or analysis already exists (e.g. `id=cell_e7e341c9`), you MUST set `\"action\": \"replace\"` and `\"target_cell_id\": \"<exact id>\"` to update it in place—NEVER append a duplicate copy of an existing task, heading, or code cell! Only use `\"action\": \"append\"` for genuinely new cells that do not yet exist.\n"
        "1. Put a descriptive Markdown heading cell mapping the exact part label to a concise question title (e.g. `## 1a: Load Dataset and Inspect Missing Values`, `## 3c: Compare Validation RMSE Across Models`) above each part's code cell—never emit bare number-only headings like `## 1a`.\n"
        "2. Reuse variables/cleaned DataFrames already in memory from EXISTING NOTEBOOK CELLS; never reload raw uncleaned CSVs mid-notebook.\n"
        "3. Import and call any provided workspace `.py` helper modules directly using their exact signatures in WORKSPACE FILES.\n"
        "4. Never leak test-set labels when choosing thresholds or degrees (use training CV / out-of-fold predictions).\n"
        "5. Do NOT write post-execution prose conclusions yet if they depend on numbers not yet computed—print clear tables/metrics in Python first.\n"
        "6. Strictly obey KERNEL SANDBOX & INSTALLED PACKAGES: never emit arbitrary shell commands (`!ls`, `%%bash`) when disabled, and install any required missing PyPI package via `%pip install -q <pkg>` only when enabled (otherwise use preinstalled libraries).\n"
        "7. Write clean modern Python (pandas/seaborn/scipy): drop NaNs before statistical tests, pass `hue=` when using `palette=` in seaborn, and call `warnings.filterwarnings('ignore')` in setup so harmless library deprecation warnings do not clutter cell output.\n"
        'Return strict JSON: {"cells": [{"action": "replace" | "append", "target_cell_id": "cell_id_when_replacing_else_empty", "cell_type": "markdown" | "code", "source": "..."}]}'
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
        timeout=40, thinking_budget=128, total_deadline_sec=50.0, request_id=req_id, course_name=course_name, role="coder",
    )
    cells = _parse_scaffolding_cells(raw)
    if cells:
        return cells

    logger.warning(
        "[NotebookAgent] state=scaffolding_empty_retry req_id=%s step=%s raw_chars=%s",
        req_id, group.get("id") or group.get("title"), len(raw or ""),
    )
    retry_prompt = (
        usr_prompt
        + "\n\nIMPORTANT: Keep the code concise and self-contained (1-2 clean Python cells max) "
        'so the JSON fits comfortably without truncation. Return strict JSON: {"cells": [...]}.'
    )
    raw_retry = _call_studio_llm(
        system_prompt=sys_prompt, user_prompt=retry_prompt, task_type=TaskType.ASSIGNMENT,
        json_mode=True, max_tokens=6144, preferred_model=None, model_out=used_models,
        timeout=30, thinking_budget=0, total_deadline_sec=38.0, request_id=req_id, course_name=course_name, role="coder",
    )
    return _parse_scaffolding_cells(raw_retry)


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
        timeout=35,
        thinking_budget=512,
        total_deadline_sec=45.0,
        request_id=req_id,
        course_name=course_name,
        role="coder",
    )
    fixed = _strip_code_fences(str(_parse_llm_json_dict(raw).get("updated_source") or ""))
    return fixed or failed_code


def _replay_prerequisite_code_cells(
    session_id: str,
    prereq_cells: List[Dict[str, Any]],
    req_id: str,
) -> int:
    """Warm up a cold kernel by replaying prior code cells in order before retrying a NameError."""
    prior_code = [
        _source_to_str(c.get("source")).strip()
        for c in (prereq_cells or [])
        if isinstance(c, dict) and c.get("cell_type") == "code" and _source_to_str(c.get("source")).strip()
    ][:20]
    if not prior_code:
        return 0
    replayed = 0
    for src in prior_code:
        try:
            colab_kernel_manager.execute_cell(session_id, src, timeout_sec=60)
            replayed += 1
        except Exception as exc:
            logger.warning(
                "[NotebookAgent] state=cold_kernel_warmup_cell_failed session_id=%s req_id=%s error=%s",
                session_id, req_id, exc,
            )
    logger.info(
        "[NotebookAgent] state=cold_kernel_warmup_replayed session_id=%s req_id=%s replayed=%s",
        session_id, req_id, replayed,
    )
    return replayed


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
    prereq_cells: Optional[List[Dict[str, Any]]] = None,
    warmed_state: Optional[Dict[str, bool]] = None,
) -> Tuple[Dict[str, Any], int, Optional[str]]:
    """Run one code cell in colab_kernel_manager with cold-kernel warmup and up to MAX_REPAIR_ATTEMPTS self-repairs."""
    current_code = code_src
    repairs_used = 0
    exec_res = colab_kernel_manager.execute_cell(session_id, current_code, timeout_sec=AGENT_CELL_TIMEOUT_SEC)
    diag = _inspect_execution_failure(exec_res)

    already_warmed = bool(warmed_state.get("warmed")) if isinstance(warmed_state, dict) else False
    if diag and "NameError" in diag and prereq_cells and not already_warmed:
        replayed = _replay_prerequisite_code_cells(session_id, prereq_cells, req_id)
        if isinstance(warmed_state, dict):
            warmed_state["warmed"] = True
        if replayed > 0:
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

    # Multimodal visual plot inspection: if the cell succeeded cleanly on first run and produced PNG figure(s),
    # run at most 1 visual-quality polish pass when a defect (blank axes, overlap, clipping) is detected.
    if not diag and repairs_used == 0:
        png_list = _extract_png_outputs(exec_res)
        if png_list:
            visual_diag = _inspect_plot_visual_quality(png_list, current_code, course_name, req_id, used_models)
            if visual_diag:
                repaired_plot = repair_failed_code_cell(
                    course_name=course_name,
                    failed_code=current_code,
                    failure_diag=visual_diag,
                    full_brief=full_brief,
                    ds_ctx=ds_ctx,
                    notebook_digest=_format_notebook_digest(cells_so_far, max_cells=10),
                    model_name=model_name,
                    req_id=req_id,
                    used_models=used_models,
                    env_ctx=env_ctx,
                )
                if repaired_plot and repaired_plot != current_code:
                    repairs_used += 1
                    current_code = repaired_plot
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
        "4. NEVER write meta-commentary, reviewer critiques, or instructions about truncated stdout/display limits inside a notebook Markdown cell—only write genuine student assignment interpretations.\n"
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
        timeout=30,
        thinking_budget=256,
        total_deadline_sec=35.0,
        request_id=req_id,
        course_name=course_name,
        role="writer",
    )
    md_list = _parse_llm_json_dict(raw, repair_latex=True).get("markdown_cells")
    if not isinstance(md_list, list):
        return []
    valid_cells: List[str] = []
    for item in md_list:
        txt = str(item or "").strip()
        if not txt:
            continue
        non_empty_lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        if non_empty_lines and all(ln.startswith("#") for ln in non_empty_lines):
            logger.warning(
                "[NotebookAgent] state=explanation_stub_discarded req_id=%s preview=%r",
                req_id,
                txt[:80],
            )
            continue
        valid_cells.append(txt)
    return valid_cells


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


def _extract_heading_part_key(md_source: str) -> str:
    """Extract normalized leading markdown heading part key (e.g. '1a', '2', '3c') for duplicate-heading dedupe."""
    first_line = (md_source or "").strip().splitlines()[0].strip() if (md_source or "").strip() else ""
    m = re.match(r"^#{1,3}\s+(?:(?:task|question|part)\s+)?(\d+[a-z]?)(?:[\s:.—–-]|$)", first_line, flags=re.I)
    return m.group(1).lower() if m else ""


def _find_replace_target_index(item: Dict[str, str], cells: List[Dict[str, Any]]) -> Optional[int]:
    """Resolve an existing cell index for in-place replacement (explicit target_cell_id or duplicate guard)."""
    target_id = str(item.get("target_cell_id") or "").strip()
    if target_id:
        for i, existing in enumerate(cells):
            if str(existing.get("id") or "").strip() == target_id:
                return i
    ctype = item.get("cell_type")
    src = str(item.get("source") or "").strip()
    if ctype == "markdown":
        part_key = _extract_heading_part_key(src)
        if part_key:
            for i, existing in enumerate(cells):
                if existing.get("cell_type") == "markdown":
                    if _extract_heading_part_key(_source_to_str(existing.get("source"))) == part_key:
                        return i
    elif ctype == "code" and src:
        for i, existing in enumerate(cells):
            if existing.get("cell_type") == "code" and _source_to_str(existing.get("source")).strip() == src:
                return i
    return None


def _run_draft_cells(
    draft_cells: List[Dict[str, str]],
    ctx: Dict[str, Any],
    cells: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], int, int, int, int, str]:
    """Apply markdown/code cells in place when replacing existing cells, or append genuinely new ones."""
    step_touched: List[Dict[str, Any]] = []
    code_ran = repairs = errs = replaced_count = 0
    last_diag = ""
    for item in draft_cells:
        target_idx = _find_replace_target_index(item, cells)
        existing_id = str(cells[target_idx].get("id") or "").strip() if target_idx is not None else ""
        if item["cell_type"] == "markdown":
            md_cell: Dict[str, Any] = {"cell_type": "markdown", "metadata": {}, "source": _str_to_source_lines(item["source"])}
            if existing_id:
                md_cell["id"] = existing_id
            if target_idx is not None:
                cells[target_idx] = md_cell
                replaced_count += 1
            else:
                cells.append(md_cell)
            step_touched.append(md_cell)
        else:
            prereq_slice = cells[:target_idx] if target_idx is not None else list(cells)
            warmed_state = ctx.setdefault("_kernel_warmed_state", {"warmed": False})
            c_obj, rep_cnt, diag = execute_and_verify_code_cell(
                ctx["session_id"], ctx["course_name"], item["source"], ctx["full_brief"],
                ctx["ds_ctx"], cells, ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
                env_ctx=ctx.get("env_ctx", ""),
                prereq_cells=prereq_slice,
                warmed_state=warmed_state,
            )
            if existing_id:
                c_obj["id"] = existing_id
            if target_idx is not None:
                cells[target_idx] = c_obj
                replaced_count += 1
            else:
                cells.append(c_obj)
            step_touched.append(c_obj)
            code_ran += 1
            repairs += rep_cnt
            if diag:
                errs += 1
                last_diag = str(diag).strip().splitlines()[-1][:110]
    return step_touched, code_ran, repairs, errs, replaced_count, last_diag


def _partition_execution_waves(groups: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group planned steps into topological waves based on depends_on for safe parallel scaffolding."""
    remaining = list(groups)
    known_ids = {str(g.get("id") or "") for g in groups}
    completed: set[str] = set()
    waves: List[List[Dict[str, Any]]] = []
    while remaining:
        ready = [
            g for g in remaining
            if all((d not in known_ids) or (d in completed) for d in (g.get("depends_on") or []))
        ]
        if not ready:
            # Break any cycle by running the next remaining group sequentially
            ready = [remaining[0]]
        waves.append(ready)
        for g in ready:
            completed.add(str(g.get("id") or ""))
            remaining.remove(g)
    return waves


def _execute_planned_group(
    idx: int,
    total_groups: int,
    group: Dict[str, Any],
    ctx: Dict[str, Any],
    cells: List[Dict[str, Any]],
    prefetched_draft_cells: Optional[List[Dict[str, str]]] = None,
    touched_out: Optional[List[Dict[str, Any]]] = None,
) -> Generator[str, None, Tuple[int, int, int]]:
    """Generate (or use prefetched parallel scaffolding), run, repair, explain, and persist one task group."""
    from backend.ai_metadata import resolve_model_display_name

    t_step = time.perf_counter()
    step_id = str(group.get("id") or f"step_{idx}")
    label = str(group.get("title") or f"Step {idx}")
    pinned_label = resolve_model_display_name(ctx.get("pinned_model")) or ctx.get("pinned_model") or "Auto Router"
    yield _step_event(step_id, f"[{idx}/{total_groups}] {label}", "running", f"Model: {pinned_label} · Generating & executing code…")

    models_before = len(ctx["used_models"])
    cells_before = len(cells)
    draft_cells = (
        prefetched_draft_cells
        if prefetched_draft_cells
        else generate_group_scaffolding(
            ctx["course_name"], group, ctx["full_brief"], ctx["ds_ctx"], ctx["course_ctx"],
            _format_notebook_digest(cells), ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
            env_ctx=ctx.get("env_ctx", ""),
        )
    )
    step_touched, code_ran, repairs, errs, replaced_count, last_diag = _run_draft_cells(draft_cells, ctx, cells)
    if touched_out is not None:
        touched_out.extend(step_touched)
    for md_txt in synthesize_grounded_explanations(
        ctx["course_name"], group, ctx["full_brief"], step_touched,
        ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
    ):
        md_obj = {"cell_type": "markdown", "metadata": {}, "source": _str_to_source_lines(md_txt)}
        cells.append(md_obj)
        if touched_out is not None:
            touched_out.append(md_obj)

    nb_obj, synced_md = _persist_live_notebook(ctx["session_id"], cells)
    yield _sse_frame({"type": "notebook_update", "notebook_json": nb_obj, "draft_markdown": synced_md})
    step_models = ctx["used_models"][models_before:]
    step_model_raw = step_models[0] if step_models else ctx.get("pinned_model")
    step_model_label = resolve_model_display_name(step_model_raw) or step_model_raw or pinned_label
    step_ms = max(1, int(round((time.perf_counter() - t_step) * 1000)))
    change_parts: List[str] = []
    if replaced_count > 0:
        change_parts.append(f"Updated {replaced_count} cell(s)")
    if len(cells) > cells_before:
        first_num = cells_before + 1
        last_num = len(cells)
        change_parts.append(f"Added Cell #{first_num}" if first_num == last_num else f"Added Cells #{first_num}–#{last_num}")
    change_note = f" · {' · '.join(change_parts)}" if change_parts else ""
    no_output_warn = (code_ran == 0 and len(cells) == cells_before and replaced_count == 0)
    detail = f"Model: {step_model_label} · Ran {code_ran} code cell(s){change_note}" + (f" ({repairs} auto-repaired)" if repairs else "")
    if errs and last_diag:
        detail += f" · Warning: {last_diag}"
    elif no_output_warn:
        detail += " · Warning: model returned no runnable cells (truncated or rate-limited)"
    yield _step_event(step_id, f"[{idx}/{total_groups}] {label}", "warning" if (errs or no_output_warn) else "done", detail, duration_ms=step_ms)
    return code_ran, repairs, errs


def _should_run_in_loop_self_audit(
    groups: List[Dict[str, Any]],
    full_brief: str,
    added_cells: List[Dict[str, Any]],
    clean_msg: str,
) -> bool:
    """Run in-loop self-audit on major multi-step builds/fixes; skip quick single-cell tweaks."""
    code_added = [c for c in added_cells if c.get("cell_type") == "code"]
    if not code_added:
        return False
    if len(groups) >= 2 or len(added_cells) >= 3:
        return True
    if any(isinstance(g.get("rubric_checks"), list) and len(g["rubric_checks"]) > 0 for g in groups):
        return True
    if len(full_brief or "") >= 600:
        return True
    msg_low = (clean_msg or "").lower()
    return any(tok in msg_low for tok in ("audit", "all fixes", "all tasks", "perfect score", "entire"))


def _detect_deterministic_notebook_gaps(added_cells: List[Dict[str, Any]]) -> List[str]:
    """Zero-LLM mechanical checks for truncated pandas tables, placeholders, or unresolved errors."""
    flags: List[str] = []
    for idx, c in enumerate(added_cells, 1):
        ctype = c.get("cell_type")
        if ctype == "markdown":
            src = _source_to_str(c.get("source"))
            low = src.lower()
            if any(marker in low for marker in ("tbd", "todo:", "[insert", "<insert", "placeholder")):
                flags.append(f"Added markdown cell #{idx} still contains placeholder text.")
        elif ctype == "code":
            for out in c.get("outputs") or []:
                if not isinstance(out, dict):
                    continue
                if out.get("output_type") == "error":
                    flags.append(f"Added code cell #{idx} still ended with runtime error: {out.get('ename')}.")
                elif out.get("output_type") == "stream":
                    txt = _source_to_str(out.get("text"))
                    if "\n...\n" in txt or ("rows x " in txt and "columns]" in txt):
                        flags.append(f"Added code cell #{idx} printed a truncated pandas table ('...' elision).")
    return flags


def _audit_generated_notebook(
    course_name: str,
    full_brief: str,
    rubric_checks: List[str],
    cells: List[Dict[str, Any]],
    det_flags: List[str],
    model_name: str,
    req_id: str,
    used_models: List[str],
) -> Dict[str, Any]:
    """Fast LLM rubric verifier checking executed outputs/figures against assignment requirements."""
    digest = _format_notebook_digest(cells, max_cells=28, output_max_chars=2400)
    sys_prompt = (
        f"You are auditing a freshly executed Jupyter notebook for '{course_name}' against the assignment rubric.\n"
        "Check ONLY concrete, verifiable gaps in the live executed outputs, plots, and Markdown answers:\n"
        "- Missing required sub-parts, plots, hypotheses (H0/H1), or significance thresholds\n"
        "- Truncated printed tables missing required rows/features\n"
        "- Markdown summaries with placeholders or missing live numbers\n"
        "If everything requested is genuinely present and executed, return passed=true.\n"
        "If concrete gaps exist, return passed=false with a concise targeted fix_goal (ONLY for the missing/broken items; never ask to wipe working cells).\n"
        'Return strict JSON: {"passed": true | false, "summary": "1-line verdict", "missing_items": ["..."], "fix_goal": "targeted fix instructions or empty string"}'
    )
    usr_prompt = (
        f"ASSIGNMENT BRIEF:\n{(full_brief or '')[:5000]}\n\n"
        + (f"PLANNED RUBRIC CHECKS:\n{json.dumps(rubric_checks)}\n\n" if rubric_checks else "")
        + (f"DETERMINISTIC PRE-CHECKS FLAGGED:\n{json.dumps(det_flags)}\n\n" if det_flags else "")
        + f"LIVE EXECUTED NOTEBOOK:\n{digest}\n\n"
        + "Return strict JSON verdict."
    )
    try:
        raw = _call_studio_llm(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            task_type=TaskType.ASSIGNMENT,
            json_mode=True,
            max_tokens=1024,
            preferred_model=model_name,
            model_out=used_models,
            timeout=20,
            groq_timeout=15,
            thinking_budget=0,
            total_deadline_sec=25.0,
            request_id=req_id,
            course_name=course_name,
            role="auditor",
        )
        parsed = _parse_llm_json_dict(raw)
        if not parsed:
            return {"passed": True, "summary": "Audit skipped (empty response)", "missing_items": [], "fix_goal": ""}
        passed = _parse_strict_bool(parsed.get("passed"))
        missing = parsed.get("missing_items") if isinstance(parsed.get("missing_items"), list) else []
        missing_clean = [str(m).strip() for m in missing if str(m or "").strip()][:6]
        fix_goal = str(parsed.get("fix_goal") or "").strip()
        summary = str(parsed.get("summary") or "").strip() or ("All rubric checks passed" if passed else f"Found {len(missing_clean) or 1} gap(s)")
        return {"passed": passed, "summary": summary, "missing_items": missing_clean, "fix_goal": fix_goal}
    except Exception as exc:
        logger.warning("[NotebookAgent] state=self_audit_failed req_id=%s error=%s", req_id, exc)
        return {"passed": True, "summary": "Audit skipped", "missing_items": [], "fix_goal": ""}


def _run_in_loop_self_audit_and_fix(
    groups: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    cells: List[Dict[str, Any]],
    touched_cells: List[Dict[str, Any]],
    clean_msg: str,
    pinned_label: str,
) -> Generator[str, None, Tuple[int, int, int]]:
    """Run 1 fast self-audit pass on major builds/fixes and auto-fix up to 1 bounded repair group."""
    from backend.ai_metadata import resolve_model_display_name

    if not _should_run_in_loop_self_audit(groups, ctx.get("full_brief", ""), touched_cells, clean_msg):
        return 0, 0, 0

    t_audit = time.perf_counter()
    yield _step_event("self_audit", "Self-auditing notebook against rubric", "running", f"Model: {pinned_label}")
    rubric_checks: List[str] = []
    for g in groups:
        if isinstance(g.get("rubric_checks"), list):
            rubric_checks.extend(str(x).strip() for x in g["rubric_checks"] if str(x or "").strip())
    det_flags = _detect_deterministic_notebook_gaps(touched_cells)
    verdict = _audit_generated_notebook(
        course_name=ctx["course_name"],
        full_brief=ctx.get("full_brief", ""),
        rubric_checks=rubric_checks,
        cells=cells,
        det_flags=det_flags,
        model_name=ctx["pinned_model"],
        req_id=ctx["req_id"],
        used_models=ctx["used_models"],
    )
    audit_ms = max(1, int(round((time.perf_counter() - t_audit) * 1000)))
    audit_model_raw = ctx["used_models"][-1] if ctx["used_models"] else ctx["pinned_model"]
    audit_model_label = resolve_model_display_name(audit_model_raw) or audit_model_raw or pinned_label

    if verdict["passed"] or not verdict["fix_goal"]:
        logger.info("[NotebookAgent] state=self_audit_passed session_id=%s req_id=%s ms=%s", ctx["session_id"], ctx["req_id"], audit_ms)
        yield _step_event("self_audit", "Self-audit passed", "done", f"Model: {audit_model_label} · {verdict['summary']}", duration_ms=audit_ms)
        return 0, 0, 0

    gap_count = len(verdict["missing_items"]) or 1
    logger.info("[NotebookAgent] state=self_audit_autofix session_id=%s req_id=%s gaps=%s", ctx["session_id"], ctx["req_id"], gap_count)
    yield _step_event(
        "self_audit",
        f"Self-audit found {gap_count} gap(s) — auto-fixing",
        "running",
        f"Model: {audit_model_label} · {verdict['summary']}",
        duration_ms=audit_ms,
    )
    fix_group = {
        "id": "self_audit_fix",
        "title": "Self-Audit Auto-Fix",
        "parts": [],
        "goal": (
            f"{verdict['fix_goal']}\n"
            + (f"Specific gaps to resolve: {'; '.join(verdict['missing_items'])}\n" if verdict["missing_items"] else "")
            + "Use action='replace' with exact target_cell_id to fix existing cells in place; NEVER append duplicate copies of existing tasks or headings."
        ),
        "needs_written_explanation": any("markdown" in m.lower() or "summary" in m.lower() or "h0" in m.lower() for m in verdict["missing_items"]),
    }
    c_cnt, r_cnt, e_cnt = yield from _execute_planned_group(
        len(groups) + 1, len(groups) + 1, fix_group, ctx, cells, touched_out=touched_cells,
    )
    total_ms = max(1, int(round((time.perf_counter() - t_audit) * 1000)))
    yield _step_event(
        "self_audit",
        f"Self-audit auto-fixed {gap_count} gap(s)" if c_cnt > 0 else f"Self-audit found {gap_count} gap(s) — auto-fix skipped",
        "done" if c_cnt > 0 else "warning",
        f"Model: {audit_model_label} · Ran {c_cnt} fix cell(s) · {verdict['summary']}",
        duration_ms=total_ms,
    )
    return c_cnt, r_cnt, e_cnt


def _synthesize_agent_chat_reply(
    course_name: str,
    user_message: str,
    added_cells: List[Dict[str, Any]],
    model_name: str,
    req_id: str,
    used_models: List[str],
) -> str:
    """Synthesize a direct, grounded Markdown chat reply answering the user's query from live cell outputs."""
    if not added_cells:
        return ""
    digest = _format_notebook_digest(added_cells, max_cells=16, output_max_chars=2400)
    sys_prompt = (
        f"You are the LectureScribe Notebook Co-Pilot for '{course_name}'.\n"
        "The notebook cells below were just generated and executed in the live kernel.\n"
        "Write a clear, direct, concise Markdown reply in chat that actually ANSWERS the user's query, "
        "quoting ALL concrete numbers, metrics, p-values, and every row/feature present in the real cell outputs "
        "(never drop rows from a summary table, e.g., include all 6 features if 6 were computed). "
        "If any requested task was not executed or had errors, state that explicitly. "
        "Mention what was added to the notebook in 1 short sentence if helpful. Do not repeat full code blocks."
    )
    usr_prompt = (
        f"USER QUERY:\n{user_message[:2000]}\n\n"
        f"NEWLY EXECUTED CELLS & REAL OUTPUTS:\n{digest[:10000]}\n\n"
        "Write the direct Markdown chat reply answering the user."
    )
    try:
        raw = _call_studio_llm(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            task_type=TaskType.ASSIGNMENT,
            json_mode=False,
            max_tokens=1800,
            preferred_model=model_name,
            model_out=used_models,
            timeout=20,
            groq_timeout=15,
            thinking_budget=0,
            total_deadline_sec=25.0,
            request_id=req_id,
            course_name=course_name,
            role="writer",
        )
        return (raw or "").strip()
    except Exception as exc:
        logger.warning("[NotebookAgent] state=final_reply_fallback req_id=%s error=%s", req_id, exc)
        return ""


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
    chat_reply: str = "",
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
    fallback_summary = (
        f"Executed **{n_groups}** step group(s) (**{tot_code}** Python cell(s) run"
        + (f", **{tot_repairs}** auto-repaired" if tot_repairs else "")
        + (f", **{tot_errs}** needing review" if tot_errs else ", **0** errors")
        + ") with outputs grounded in the live kernel."
    )
    summary = (chat_reply or "").strip() or fallback_summary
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

    from backend.ai_metadata import resolve_model_display_name

    pinned_label = resolve_model_display_name(pinned_model) or pinned_model or "Auto Router"
    logger.info(
        "[NotebookAgent] Start session_id=%s model=%s max_steps=%s req_id=%s",
        session_id, pinned_model, max_steps, req_id,
    )
    t_plan = time.perf_counter()
    yield _step_event("plan", "Thinking & planning response with full context", "running", f"Model: {pinned_label}")
    plan_result = plan_notebook_agent_turn(
        course_name=course_name,
        full_brief=full_brief,
        latest_message=clean_msg or full_brief,
        chat_history=chat_history,
        ds_ctx=ds_ctx,
        existing_digest=_format_notebook_digest(cells),
        max_steps=max_steps,
        model_name=pinned_model,
        req_id=req_id,
        used_models=used_models,
        env_ctx=env_ctx,
    )
    plan_model_raw = used_models[-1] if used_models else pinned_model
    plan_model_label = resolve_model_display_name(plan_model_raw) or plan_model_raw or pinned_label
    plan_ms = max(1, int(round((time.perf_counter() - t_plan) * 1000)))

    allow_clear = bool(plan_result.get("clear_existing_cells")) and _user_explicitly_requested_clear(clean_msg)
    if plan_result.get("clear_existing_cells") and not allow_clear:
        logger.warning(
            "[NotebookAgent] state=blocked_clear_in_stream session_id=%s req_id=%s msg_preview=%s",
            session_id, req_id, clean_msg[:120],
        )

    if (allow_clear or plan_result.get("mode") == "execute") and cells:
        snap_label = "Auto: Before Clear & Redo" if allow_clear else "Auto: Before AI Edit"
        try:
            db_manager.append_notebook_revision(
                assignment_id=session_id,
                cells=cells,
                label=snap_label,
                source="agent_auto",
            )
        except Exception as snap_err:
            logger.warning("[NotebookRevisions] state=auto_snapshot_failed session_id=%s error=%s", session_id, snap_err)

    if allow_clear:
        cells.clear()
        if plan_result.get("restart_kernel") and not restart_kernel_first:
            colab_kernel_manager.restart_kernel(session_id)
        nb_cleared, md_cleared = _persist_live_notebook(session_id, cells)
        yield _sse_frame({"type": "notebook_update", "notebook_json": nb_cleared, "draft_markdown": md_cleared})

    if plan_result["mode"] == "discuss":
        discuss_reply = plan_result["reply"]
        planner_failed = bool(plan_result.get("planner_failed"))
        clear_note = " · cleared cells & restarted kernel" if allow_clear else " · 0 cells modified"
        step_label = (
            "Planner timed out — retry"
            if planner_failed
            else ("Cleared notebook & restarted kernel" if allow_clear else "Formulated collaborative discussion")
        )
        yield _step_event(
            "plan",
            step_label,
            "warning" if planner_failed else "done",
            f"Model: {plan_model_label} · {'timeout/fallback' if planner_failed else 'mode=discuss'}{clear_note}",
            duration_ms=plan_ms,
        )
        # Emit token deltas so UI renders progressive streaming text
        for i in range(0, len(discuss_reply), 48):
            yield _sse_frame({"type": "token", "delta": discuss_reply[i:i + 48]})
        if should_pin and pinned_model and plan_model_raw == pinned_model:
            _persist_session_pinned_model(session_id, plan_model_raw)
        elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        gen_at = utc_now_iso()
        assistant_message_id = _new_message_id()
        has_actionable = bool(plan_result.get("has_actionable_changes"))
        action_label = str(plan_result.get("action_label") or "").strip()[:48] if has_actionable else ""
        append_studio_chat_message(
            session_id,
            {
                "message_id": assistant_message_id,
                "role": "assistant",
                "content": discuss_reply,
                "response_time_ms": elapsed_ms,
                "timestamp": gen_at,
                "request_id": req_id,
                "model_used": plan_model_raw,
                "has_actionable_changes": has_actionable,
                **({"action_label": action_label} if action_label else {}),
            },
        )
        yield _sse_frame({
            "type": "done",
            "status": "success",
            "mode": "discuss",
            "reply": discuss_reply,
            "has_actionable_changes": has_actionable,
            **({"action_label": action_label} if action_label else {}),
            "model": plan_model_label,
            "model_used": plan_model_raw,
            "pinned_model": pinned_model,
            "response_time_ms": elapsed_ms,
            "generated_at": gen_at,
            "request_id": req_id,
            "user_message_id": user_message_id,
            "assistant_message_id": assistant_message_id,
        })
        return

    groups = plan_result["groups"]
    plan_titles = ", ".join(str(g.get("title", "")) for g in groups)
    clear_exec_note = " · cleared existing cells" if allow_clear else ""
    yield _step_event(
        "plan",
        f"Planned {len(groups)} execution group(s)",
        "done",
        f"Model: {plan_model_label} · mode=execute{clear_exec_note} · {plan_titles}",
        duration_ms=plan_ms,
    )

    course_ctx = _get_cached_notebook_course_context(course_name, clean_msg)
    ctx = {
        "session_id": session_id, "course_name": course_name, "full_brief": full_brief,
        "ds_ctx": ds_ctx, "env_ctx": env_ctx, "course_ctx": course_ctx,
        "pinned_model": pinned_model, "req_id": req_id, "used_models": used_models,
    }
    initial_cell_count = len(cells)
    touched_cells: List[Dict[str, Any]] = []
    tot_code = tot_repairs = tot_errs = 0
    waves = _partition_execution_waves(groups)
    step_counter = 0
    for wave in waves:
        prefetched: Dict[str, List[Dict[str, str]]] = {}
        if len(wave) > 1:
            wave_digest = _format_notebook_digest(cells)
            with ThreadPoolExecutor(max_workers=min(3, len(wave))) as pool:
                futs = {
                    str(g.get("id") or i): pool.submit(
                        generate_group_scaffolding,
                        ctx["course_name"], g, ctx["full_brief"], ctx["ds_ctx"], ctx["course_ctx"],
                        wave_digest, ctx["pinned_model"], ctx["req_id"], ctx["used_models"],
                        ctx.get("env_ctx", ""),
                    )
                    for i, g in enumerate(wave)
                }
                for key, fut in futs.items():
                    try:
                        prefetched[key] = fut.result()
                    except Exception as exc:
                        logger.warning("[NotebookAgent] state=parallel_scaffold_failed key=%s error=%s", key, exc)
        for grp in wave:
            step_counter += 1
            gid = str(grp.get("id") or "")
            c_cnt, r_cnt, e_cnt = yield from _execute_planned_group(
                step_counter, len(groups), grp, ctx, cells,
                prefetched_draft_cells=prefetched.get(gid),
                touched_out=touched_cells,
            )
            tot_code += c_cnt
            tot_repairs += r_cnt
            tot_errs += e_cnt

    # Bounded in-loop self-audit + 1 targeted auto-fix pass on major builds/fixes
    af_code, af_repairs, af_errs = yield from _run_in_loop_self_audit_and_fix(
        groups, ctx, cells, touched_cells, clean_msg, pinned_label,
    )
    tot_code += af_code
    tot_repairs += af_repairs
    tot_errs += af_errs

    summary_cells = touched_cells or cells[initial_cell_count:]
    t_sum = time.perf_counter()
    yield _step_event("answer", "Summarizing findings from live outputs", "running", f"Model: {pinned_label}")
    final_chat_reply = _synthesize_agent_chat_reply(
        course_name=course_name,
        user_message=clean_msg or full_brief,
        added_cells=summary_cells,
        model_name=pinned_model,
        req_id=req_id,
        used_models=used_models,
    )
    ans_model_raw = used_models[-1] if used_models else pinned_model
    ans_model_label = resolve_model_display_name(ans_model_raw) or ans_model_raw or pinned_label
    yield _step_event(
        "answer",
        "Answer ready",
        "done",
        f"Model: {ans_model_label} · {len(final_chat_reply):,} chars",
        duration_ms=max(1, int(round((time.perf_counter() - t_sum) * 1000))),
    )
    for i in range(0, len(final_chat_reply), 48):
        yield _sse_frame({"type": "token", "delta": final_chat_reply[i:i + 48]})

    yield _build_done_event(
        session_id, cells, len(groups), (tot_code, tot_repairs, tot_errs),
        pinned_model, should_pin, used_models, t0, req_id,
        user_message_id=user_message_id, chat_reply=final_chat_reply,
    )


def _has_omitted_plot_output(outputs: Any) -> bool:
    """Return True if any cell output contains a compacted revision image placeholder."""
    if not isinstance(outputs, list):
        return False
    for out in outputs:
        data = out.get("data") if isinstance(out, dict) else None
        if not isinstance(data, dict):
            continue
        for mime in ("image/png", "image/jpeg"):
            val = data.get(mime)
            if isinstance(val, str) and val.startswith("<omitted_"):
                return True
    return False


def _rehydrate_omitted_outputs(
    restored_cells: List[Dict[str, Any]],
    current_cells: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Carry over live plot outputs from current_cells when a restored cell has identical code."""
    if not current_cells:
        return restored_cells
    live_outputs_by_sig: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for c in current_cells:
        if not isinstance(c, dict) or c.get("cell_type") != "code":
            continue
        outs = c.get("outputs")
        if not isinstance(outs, list) or not outs or _has_omitted_plot_output(outs):
            continue
        sig = ("code", _source_to_str(c.get("source")).strip())
        if sig[1]:
            live_outputs_by_sig[sig] = outs
    if not live_outputs_by_sig:
        return restored_cells

    hydrated: List[Dict[str, Any]] = []
    for c in restored_cells:
        if isinstance(c, dict) and c.get("cell_type") == "code" and _has_omitted_plot_output(c.get("outputs")):
            sig = ("code", _source_to_str(c.get("source")).strip())
            if sig in live_outputs_by_sig:
                hydrated.append({**c, "outputs": live_outputs_by_sig[sig]})
                continue
        hydrated.append(c)
    return hydrated


def restore_notebook_revision(
    session_id: str,
    revision_id: str,
    current_cells: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Restore a saved notebook revision after taking a pre-restore safety checkpoint."""
    revisions = db_manager.get_notebook_revisions(session_id)
    target = next((r for r in revisions if str(r.get("revision_id") or "") == revision_id), None)
    if not target:
        raise KeyError(f"Revision '{revision_id}' not found.")

    if current_cells:
        db_manager.append_notebook_revision(
            assignment_id=session_id,
            cells=current_cells,
            label=f"Auto: Before Restore to v{target.get('version', '?')}",
            source="pre_restore",
        )
    raw_restored = target.get("cells") if isinstance(target.get("cells"), list) else []
    restored_cells = _rehydrate_omitted_outputs(raw_restored, current_cells)
    nb_obj, synced_md = _persist_live_notebook(session_id, restored_cells)
    updated_revisions = db_manager.get_notebook_revisions(session_id)
    logger.info(
        "[NotebookRevisions] state=revision_restored session_id=%s revision_id=%s version=%s cells=%s",
        session_id, revision_id, target.get("version"), len(restored_cells),
    )
    return {
        "restored_revision": target,
        "notebook_json": nb_obj,
        "draft_markdown": synced_md,
        "revisions": updated_revisions,
        "total_revisions": len(updated_revisions),
    }
