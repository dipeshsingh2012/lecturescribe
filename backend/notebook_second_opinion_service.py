"""
Independent Second-Opinion & Clean-Room Verification Service for LectureScribe Notebooks.

Replaces the manual "download .ipynb -> upload to Google Colab -> ask another model" workflow:
1. Optional clean-room kernel restart + top-to-bottom execution to surface hidden state bugs.
2. Independent cross-family reviewer model selection (zero authoring chat history).
3. Full rubric, math/stats, code, output-grounding, and visualization audit streamed via SSE.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Generator, List, Optional, Tuple

from backend.ai_metadata import resolve_model_display_name
from backend.assignment_studio_service import _call_studio_llm
from backend.database import db_manager
from backend.colab_kernel_service import (
    colab_kernel_manager,
    get_dataset_schema_context,
    get_kernel_environment_context,
    rehydrate_session_files_from_gcs,
)
from backend.llm_audit import new_request_id
from backend.llm_router import TaskType, llm_router
from backend.notebook_agent_service import (
    _extract_pinned_assignment_brief,
    _inspect_execution_failure,
    _parse_llm_json_dict,
    _persist_live_notebook,
    _source_to_str,
    _sse_frame,
    _step_event,
    _str_to_source_lines,
    _summarize_cell_outputs,
)

logger = logging.getLogger("lecturescribe.second_opinion")

CLEAN_ROOM_CELL_TIMEOUT_SEC = 45
MAX_DIGEST_CELLS = 40


def _detect_model_family(model_name: Optional[str]) -> str:
    """Map a raw model identifier to its high-level family for cross-model independence."""
    raw = str(model_name or "").strip().lower()
    if not raw:
        return ""
    if "gemini" in raw:
        return "gemini"
    if "gemma" in raw:
        return "gemma"
    if "gpt" in raw or "openai" in raw or raw.startswith("o1") or raw.startswith("o3"):
        return "openai"
    if "qwen" in raw:
        return "qwen"
    if "llama" in raw or "meta-" in raw:
        return "llama"
    if "claude" in raw or "anthropic" in raw:
        return "claude"
    if "deepseek" in raw:
        return "deepseek"
    return raw.split("/")[0].split("-")[0]


def select_independent_reviewer_model(
    author_model: Optional[str],
    requested_model: Optional[str] = None,
) -> Tuple[str, bool]:
    """Pick a strong reviewer model from a different family than author_model when available."""
    author_fam = _detect_model_family(author_model)
    clean_req = str(requested_model or "").strip()
    if clean_req and clean_req.lower() != "auto":
        req_fam = _detect_model_family(clean_req)
        return clean_req, bool(author_fam and req_fam and req_fam != author_fam)

    candidates = llm_router.get_candidate_models(task_type=TaskType.ASSIGNMENT, est_tokens=6000, role="planner")
    if author_fam:
        for spec in candidates:
            cand_fam = _detect_model_family(spec.name)
            if cand_fam and cand_fam != author_fam:
                return spec.name, True

    if candidates:
        first_name = candidates[0].name
        return first_name, bool(author_fam and _detect_model_family(first_name) != author_fam)
    return (llm_router.get_recommended_assignment_model() or "gemini-3-flash-preview"), False


def _prepare_cells_preserving_ids(raw_cells: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Normalize incoming notebook cells while preserving cell IDs for accurate jump-to-cell links."""
    prepared: List[Dict[str, Any]] = []
    for idx, c in enumerate(raw_cells or []):
        if not isinstance(c, dict):
            continue
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source"))
        cid = str(c.get("id") or (c.get("metadata") or {}).get("id") or f"cell_{idx + 1}").strip()
        cell_obj: Dict[str, Any] = {
            "id": cid,
            "cell_type": ctype,
            "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
            "source": _str_to_source_lines(src),
        }
        if ctype == "code":
            cell_obj["execution_count"] = c.get("execution_count")
            cell_obj["outputs"] = c.get("outputs") if isinstance(c.get("outputs"), list) else []
        prepared.append(cell_obj)
    return prepared


def _compute_notebook_signature(cells: Optional[List[Dict[str, Any]]]) -> str:
    """Deterministic FNV-1a 32-bit fingerprint of notebook cells (matches frontend computeNotebookSignature)."""
    safe = [c for c in (cells or []) if isinstance(c, dict)]
    h = 0x811C9DC5
    for c in safe:
        cid = str(c.get("id") or "").strip()
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source")).strip()
        chunk = f"{cid}|{ctype}|{src}\n"
        for ch in chunk:
            h ^= ord(ch)
            h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{len(safe)}:{h:08x}"


def _format_audit_digest(cells: List[Dict[str, Any]]) -> str:
    """Format notebook cells with explicit 1-based index, cell_id, source, and executed outputs."""
    if not cells:
        return "Notebook has 0 cells."
    max_src_chars = 6000
    max_out_chars = 3000
    blocks: List[str] = []
    for idx, cell in enumerate(cells[:MAX_DIGEST_CELLS]):
        cid = cell.get("id") or f"cell_{idx + 1}"
        ctype = cell.get("cell_type", "code")
        src = _source_to_str(cell.get("source"))
        if not src.strip():
            src_preview = "<EMPTY CELL>"
        elif len(src) > max_src_chars:
            src_preview = f"{src[:max_src_chars]}\n...[source truncated by audit viewer: {len(src) - max_src_chars} chars omitted]"
        else:
            src_preview = src
        block = f"[Cell #{idx + 1} | id={cid} | type={ctype}]\n{src_preview}"
        if ctype == "code":
            out = _summarize_cell_outputs(cell.get("outputs"), max_chars=max_out_chars)
            block += f"\n[Executed Output]\n{out or '<NO OUTPUT — NOT EXECUTED OR EMPTY>'}"
        blocks.append(block)
    return "\n\n".join(blocks)


def _run_clean_room_verification(
    session_id: str,
    cells: List[Dict[str, Any]],
    req_id: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Restart session kernel and run all code cells top-to-bottom to verify reproducibility."""
    colab_kernel_manager.restart_kernel(session_id)
    updated: List[Dict[str, Any]] = []
    total_code = passed = failed = 0
    failures: List[Dict[str, Any]] = []

    for idx, cell in enumerate(cells):
        if cell.get("cell_type") != "code":
            updated.append(cell)
            continue
        code_src = _source_to_str(cell.get("source")).strip()
        if not code_src:
            updated.append(cell)
            continue
        total_code += 1
        exec_res = colab_kernel_manager.execute_cell(
            session_id, code_src, timeout_sec=CLEAN_ROOM_CELL_TIMEOUT_SEC
        )
        diag = _inspect_execution_failure(exec_res)
        new_cell = dict(cell)
        new_cell["execution_count"] = exec_res.get("execution_count")
        new_cell["outputs"] = exec_res.get("outputs", [])
        updated.append(new_cell)
        if diag:
            failed += 1
            err_line = str(diag).strip().splitlines()[-1][:220]
            failures.append({
                "cell_index": idx + 1,
                "cell_id": cell.get("id"),
                "error": err_line,
            })
            logger.warning(
                "[SecondOpinion] state=fresh_run_cell_failed req_id=%s session_id=%s cell_id=%s error=%s",
                req_id, session_id, cell.get("id"), err_line[:120],
            )
        else:
            passed += 1

    return updated, {
        "performed": True,
        "total_code_cells": total_code,
        "passed_cells": passed,
        "failed_cells": failed,
        "failures": failures,
    }


def _normalize_audit_report(
    parsed: Dict[str, Any],
    fresh_run: Dict[str, Any],
    reviewer_raw: str,
    author_model: Optional[str],
    independent_family: bool,
    elapsed_ms: int,
    req_id: str,
) -> Dict[str, Any]:
    """Normalize and guard LLM JSON into a strict, predictable Second Opinion report shape."""
    verdict = str(parsed.get("verdict") or "").strip().lower()
    if verdict not in ("ready", "minor_fixes", "major_issues"):
        verdict = "major_issues" if fresh_run.get("failed_cells") else "minor_fixes"
    try:
        score = max(0, min(100, int(round(float(parsed.get("overall_score", 70))))))
    except Exception:
        score = 50 if fresh_run.get("failed_cells") else 70

    raw_checklist = parsed.get("rubric_checklist") if isinstance(parsed.get("rubric_checklist"), list) else []
    checklist: List[Dict[str, Any]] = []
    for item in raw_checklist[:25]:
        if not isinstance(item, dict):
            continue
        st = str(item.get("status") or "partial").strip().lower()
        if st not in ("met", "partial", "missing"):
            st = "partial"
        checklist.append({
            "requirement": str(item.get("requirement") or "Requirement").strip()[:200],
            "status": st,
            "cell_id": str(item.get("cell_id") or "").strip() or None,
            "note": str(item.get("note") or "").strip()[:300],
        })

    raw_issues = parsed.get("issues") if isinstance(parsed.get("issues"), list) else []
    issues: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_issues[:30]):
        if not isinstance(item, dict):
            continue
        sev = str(item.get("severity") or "warning").strip().lower()
        if sev not in ("critical", "warning", "suggestion"):
            sev = "warning"
        cat = str(item.get("category") or "code_bug").strip().lower()
        if cat not in ("missing_task", "math_stats", "code_bug", "output_mismatch", "reproducibility", "visualization"):
            cat = "code_bug"
        issues.append({
            "id": str(item.get("id") or f"iss_{idx + 1}"),
            "severity": sev,
            "category": cat,
            "title": str(item.get("title") or "Issue found").strip()[:160],
            "cell_id": str(item.get("cell_id") or "").strip() or None,
            "cell_index": item.get("cell_index") if isinstance(item.get("cell_index"), int) else None,
            "evidence": str(item.get("evidence") or "").strip()[:500],
            "suggested_fix": str(item.get("suggested_fix") or "").strip()[:500],
        })

    strengths = [
        str(s).strip()[:240]
        for s in (parsed.get("strengths") if isinstance(parsed.get("strengths"), list) else [])
        if str(s or "").strip()
    ][:10]

    summary = str(parsed.get("summary") or "").strip() or (
        "Independent review completed. Inspect the checklist and flagged issues below."
    )
    return {
        "verdict": verdict,
        "overall_score": score,
        "summary": summary[:800],
        "reviewer_model": resolve_model_display_name(reviewer_raw) or reviewer_raw,
        "reviewer_model_raw": reviewer_raw,
        "author_model": resolve_model_display_name(author_model) or author_model or "Unknown",
        "independent_family": independent_family,
        "fresh_run": fresh_run,
        "rubric_checklist": checklist,
        "issues": issues,
        "strengths": strengths,
        "response_time_ms": elapsed_ms,
        "request_id": req_id,
    }


def _invoke_independent_audit_llm(
    course_name: str,
    full_brief: str,
    ds_ctx: str,
    env_ctx: str,
    notebook_digest: str,
    fresh_run: Dict[str, Any],
    focus_notes: Optional[str],
    reviewer_model: str,
    req_id: str,
    used_models: List[str],
    prior_checklist_reqs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run an independent, skeptical grading audit against the brief, dataset, and real outputs."""
    sys_prompt = (
        f"You are an independent, rigorous university TA & senior data scientist auditing a completed Jupyter notebook for '{course_name}'.\n"
        "You did NOT write this notebook. Be strictly objective, skeptical, and thorough (zero sycophancy).\n"
        "Audit the notebook across 5 rules:\n"
        "1. RUBRIC COMPLETENESS: Check every task, sub-question, significance threshold, and dataset tab/sheet in the brief.\n"
        "2. MATH, STATS & CODE CORRECTNESS: Check statistical assumptions, formulas, grouping logic, edge cases, and silent bugs.\n"
        "3. OUTPUT GROUNDING: Verify markdown conclusions quote actual executed numbers; flag empty cells, heading-only stubs, or unexecuted cells.\n"
        "4. REPRODUCIBILITY & VISUALS: Flag clean-room run failures (ONLY if a clean-room run was actually performed), warnings, or unclear plots.\n"
        "5. FAIRNESS & HARNESS GUARDRAILS:\n"
        "   - NEVER flag a syntax error or truncated output caused by an `[...truncated by audit viewer...]` marker.\n"
        "   - NEVER penalize or flag missing clean-room execution when CLEAN-ROOM FRESH KERNEL RUN RESULT says NOT REQUESTED.\n"
        "   - NEVER deduct points or flag a defect for using a method/test explicitly mandated by the ASSIGNMENT BRIEF (e.g., if the brief mandates One-way ANOVA on all features, do NOT penalize running ANOVA on non-normal features; mention assumption caveats only as an optional 'suggestion' if helpful).\n"
        "Return STRICT JSON ONLY with keys:\n"
        '{\n'
        '  "verdict": "ready" | "minor_fixes" | "major_issues",\n'
        '  "overall_score": 0-100,\n'
        '  "summary": "2-3 concise sentences summarizing readiness and top gaps.",\n'
        '  "rubric_checklist": [{"requirement": "...", "status": "met"|"partial"|"missing", "cell_id": "cell_xxx or null", "note": "..."}],\n'
        '  "issues": [{"severity": "critical"|"warning"|"suggestion", "category": "missing_task"|"math_stats"|"code_bug"|"output_mismatch"|"reproducibility"|"visualization", "title": "...", "cell_id": "cell_xxx or null", "cell_index": 1 or null, "evidence": "...", "suggested_fix": "..."}],\n'
        '  "strengths": ["..."]\n'
        '}'
    )
    focus_block = f"\nSTUDENT FOCUS NOTES:\n{focus_notes.strip()}\n" if (focus_notes or "").strip() else ""
    fresh_block = (
        json.dumps(fresh_run)
        if fresh_run.get("performed")
        else "NOT REQUESTED (Fresh Kernel Re-Run was left off; evaluate existing executed cell outputs directly and DO NOT penalize or flag missing clean-room execution)."
    )
    prior_block = (
        "\nANCHORED RUBRIC CHECKLIST (re-evaluate these exact requirements for consistent scoring across versions; only add items if a brief requirement was genuinely missed):\n"
        + json.dumps(prior_checklist_reqs)
        + "\n"
        if prior_checklist_reqs
        else ""
    )
    usr_prompt = (
        f"ASSIGNMENT BRIEF:\n{full_brief[:6000]}\n\n"
        f"WORKSPACE FILES & DATASET SCHEMA:\n{ds_ctx[:4000]}\n\n"
        f"RUNTIME ENVIRONMENT:\n{env_ctx[:600]}\n\n"
        f"CLEAN-ROOM FRESH KERNEL RUN RESULT:\n{fresh_block}\n"
        f"{prior_block}"
        f"{focus_block}\n"
        f"FULL NOTEBOOK CELLS & OUTPUTS:\n{notebook_digest[:32000]}\n\n"
        "Return strict JSON audit report."
    )
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=4096,
        preferred_model=reviewer_model,
        model_out=used_models,
        timeout=45,
        thinking_budget=512,
        total_deadline_sec=60.0,
        request_id=req_id,
        course_name=course_name,
        role="planner",
    )
    parsed = _parse_llm_json_dict(raw)
    if not parsed:
        logger.warning("[SecondOpinion] state=json_parse_fallback req_id=%s chars=%s", req_id, len(raw or ""))
    return parsed


def stream_notebook_second_opinion(
    session_id: str,
    course_name: str,
    cells: Optional[List[Dict[str, Any]]],
    fresh_kernel_rerun: bool = False,
    reviewer_model: Optional[str] = None,
    author_model: Optional[str] = None,
    focus_notes: Optional[str] = None,
) -> Generator[str, None, None]:
    """Stream SSE progress steps and final independent Second Opinion audit report."""
    t0 = time.perf_counter()
    req_id = new_request_id()
    logger.info(
        "[SecondOpinion] state=started request_id=%s session_id=%s course_name=%s fresh_run=%s author=%s",
        req_id, session_id, course_name, fresh_kernel_rerun, author_model,
    )
    try:
        prepared_cells = _prepare_cells_preserving_ids(cells)
        if not prepared_cells:
            empty_report = _normalize_audit_report(
                {
                    "verdict": "major_issues",
                    "overall_score": 0,
                    "summary": "The notebook is currently empty — there are no cells to audit yet.",
                    "rubric_checklist": [],
                    "issues": [{
                        "severity": "critical",
                        "category": "missing_task",
                        "title": "Notebook has no cells",
                        "evidence": "0 code or markdown cells were found in the notebook.",
                        "suggested_fix": "Generate or write your solution cells before running a Second Opinion audit.",
                    }],
                    "strengths": [],
                },
                fresh_run={"performed": False, "total_code_cells": 0, "passed_cells": 0, "failed_cells": 0, "failures": []},
                reviewer_raw=reviewer_model or "none",
                author_model=author_model,
                independent_family=False,
                elapsed_ms=max(1, int(round((time.perf_counter() - t0) * 1000))),
                req_id=req_id,
            )
            yield _sse_frame({"type": "done", "report": empty_report})
            return

        t_ctx = time.perf_counter()
        yield _step_event("context", "Loading assignment brief & dataset schema", "running", f"{len(prepared_cells)} cell(s) queued for audit")
        try:
            rehydrate_session_files_from_gcs(session_id, course_name)
        except Exception as rehyd_err:
            logger.warning("[SecondOpinion] state=rehydrate_failed request_id=%s session_id=%s error=%s", req_id, session_id, rehyd_err)
        ds_ctx = get_dataset_schema_context(session_id)
        env_ctx = get_kernel_environment_context()
        full_brief = _extract_pinned_assignment_brief(session_id, "", []) or ""
        doc_marker = "#### Workspace Document Content:"
        if ds_ctx and doc_marker in ds_ctx and len(full_brief) < 400:
            full_brief = ds_ctx[ds_ctx.find(doc_marker):]
        ctx_ms = max(1, int(round((time.perf_counter() - t_ctx) * 1000)))
        yield _step_event("context", "Loaded brief & workspace context", "done", f"{len(prepared_cells)} cell(s) · brief={len(full_brief)} chars", duration_ms=ctx_ms)

        fresh_run: Dict[str, Any] = {
            "performed": False,
            "total_code_cells": sum(1 for c in prepared_cells if c.get("cell_type") == "code"),
            "passed_cells": 0,
            "failed_cells": 0,
            "failures": [],
        }
        if fresh_kernel_rerun:
            t_run = time.perf_counter()
            yield _step_event("fresh_run", "Clean-room kernel restart & Run All", "running", "Executing all code cells from scratch like fresh Google Colab…")
            prepared_cells, fresh_run = _run_clean_room_verification(session_id, prepared_cells, req_id)
            nb_obj, synced_md = _persist_live_notebook(session_id, prepared_cells)
            yield _sse_frame({"type": "notebook_update", "notebook_json": nb_obj, "draft_markdown": synced_md})
            run_ms = max(1, int(round((time.perf_counter() - t_run) * 1000)))
            run_status = "warning" if fresh_run["failed_cells"] else "done"
            run_detail = f"{fresh_run['passed_cells']}/{fresh_run['total_code_cells']} code cell(s) passed" + (
                f" · {fresh_run['failed_cells']} failed" if fresh_run["failed_cells"] else ""
            )
            logger.info("[SecondOpinion] state=fresh_run_complete request_id=%s session_id=%s passed=%s failed=%s ms=%s", req_id, session_id, fresh_run["passed_cells"], fresh_run["failed_cells"], run_ms)
            yield _step_event("fresh_run", "Clean-room execution complete", run_status, run_detail, duration_ms=run_ms)

        chosen_model, independent_family = select_independent_reviewer_model(author_model, reviewer_model)
        chosen_label = resolve_model_display_name(chosen_model) or chosen_model
        logger.info("[SecondOpinion] state=reviewer_selected request_id=%s reviewer=%s independent=%s", req_id, chosen_model, independent_family)
        t_audit = time.perf_counter()
        ind_tag = "independent family" if independent_family else "alternate pass"
        yield _step_event("audit", f"Running independent audit ({chosen_label})", "running", f"Model: {chosen_label} ({ind_tag}) · Checking rubric, math, code & outputs…")

        prior_checklist_reqs: List[str] = []
        try:
            prior_hist = db_manager.get_second_opinion_history(session_id) or []
            for prev in reversed(prior_hist):
                chk = prev.get("rubric_checklist") if isinstance(prev, dict) else None
                if isinstance(chk, list) and len(chk) >= 3:
                    prior_checklist_reqs = [
                        str(item.get("requirement") or "").strip()
                        for item in chk
                        if isinstance(item, dict) and str(item.get("requirement") or "").strip()
                    ][:15]
                    if prior_checklist_reqs:
                        break
        except Exception:
            prior_checklist_reqs = []

        used_models: List[str] = []
        parsed = _invoke_independent_audit_llm(
            course_name=course_name,
            full_brief=full_brief or "No attached assignment brief text found; audit internal correctness and statistical rigor.",
            ds_ctx=ds_ctx,
            env_ctx=env_ctx,
            notebook_digest=_format_audit_digest(prepared_cells),
            fresh_run=fresh_run,
            focus_notes=focus_notes,
            reviewer_model=chosen_model,
            req_id=req_id,
            used_models=used_models,
            prior_checklist_reqs=prior_checklist_reqs or None,
        )
        actual_raw = used_models[-1] if used_models else chosen_model
        actual_ind = bool(_detect_model_family(author_model) and _detect_model_family(actual_raw) != _detect_model_family(author_model))
        audit_ms = max(1, int(round((time.perf_counter() - t_audit) * 1000)))
        elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        report = _normalize_audit_report(parsed, fresh_run, actual_raw, author_model, actual_ind, elapsed_ms, req_id)
        report["cell_count"] = len(prepared_cells)
        report["notebook_signature"] = _compute_notebook_signature(prepared_cells)
        report["audited_cell_ids"] = [str(c.get("id")) for c in prepared_cells if c.get("id")]
        versioned_report, history = db_manager.append_second_opinion_audit(session_id, report)

        yield _step_event(
            "audit",
            f"Audit v{versioned_report.get('version', 1)} complete — {versioned_report['overall_score']}/100",
            "warning" if versioned_report["verdict"] != "ready" else "done",
            f"Model: {versioned_report['reviewer_model']} · {len(versioned_report['issues'])} finding(s)",
            duration_ms=audit_ms,
        )
        logger.info(
            "[SecondOpinion] state=completed request_id=%s session_id=%s version=%s reviewer=%s verdict=%s score=%s issues=%s ms=%s",
            req_id, session_id, versioned_report.get("version"), actual_raw, versioned_report["verdict"], versioned_report["overall_score"], len(versioned_report["issues"]), elapsed_ms,
        )
        yield _sse_frame({"type": "done", "report": versioned_report, "history": history})
    except Exception as exc:
        logger.exception("[SecondOpinion] state=failed request_id=%s session_id=%s error=%s", req_id, session_id, exc)
        yield _sse_frame({"type": "error", "error": f"Second Opinion audit failed: {exc}"})


def get_notebook_second_opinion_history(session_id: str) -> Dict[str, Any]:
    """Retrieve persisted versioned Second Opinion audit history for a studio session."""
    history = db_manager.get_second_opinion_history(session_id)
    return {
        "history": history,
        "latest": history[-1] if history else None,
        "total_versions": len(history),
    }
