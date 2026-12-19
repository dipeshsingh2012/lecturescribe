"""
Notebook-to-Academic-Report Generator Service for LectureScribe Colab.

Synthesizes a structured 3-4 page academic PDF & Markdown report directly from
an Assignment Studio notebook session:
- Extracts real execution outputs (metrics, tables, classification reports) and
  captured Matplotlib/Grad-CAM PNG figures from notebook_json
- Follows the exact sections requested in the pinned assignment brief
- Deterministically builds Appendix-A from actual session chat_history (models + prompts)
- Compiles styled academic HTML (with embedded base64 figures & LaTeX math) to PDF
"""
from __future__ import annotations

import base64
import io
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from backend.database import db_manager
from backend.llm_router import TaskType

logger = logging.getLogger("lecturescribe.notebook_report")

MAX_REPORT_FIGURES = 8
MAX_CELL_CODE_SNIPPET = 900
MAX_CELL_TEXT_OUTPUT = 1400


def _source_to_text(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src or "")


def _extract_cell_text_and_images(outputs: Any) -> Tuple[str, List[Tuple[str, Dict[str, Any]]]]:
    """Extract concatenated stdout/text output and (base64_png, artifact_meta) pairs from a code cell."""
    text_parts: List[str] = []
    images: List[Tuple[str, Dict[str, Any]]] = []
    if not isinstance(outputs, list):
        return "", []
    for out in outputs:
        if not isinstance(out, dict):
            continue
        otype = out.get("output_type")
        if otype == "stream":
            text_parts.append(_source_to_text(out.get("text")))
        elif otype in ("display_data", "execute_result"):
            data = out.get("data") or {}
            if isinstance(data, dict):
                png = data.get("image/png")
                if isinstance(png, str) and png.strip():
                    meta = (out.get("metadata") or {}).get("ls_artifact") if isinstance(out.get("metadata"), dict) else None
                    images.append((png.strip(), meta if isinstance(meta, dict) else {}))
                plain = data.get("text/plain")
                if plain and not png:
                    text_parts.append(_source_to_text(plain))
        elif otype == "error":
            ename = str(out.get("ename") or "Error")
            evalue = str(out.get("evalue") or "")
            text_parts.append(f"[Error] {ename}: {evalue}")
    combined = "\n".join(p.strip() for p in text_parts if p.strip())
    return combined[:MAX_CELL_TEXT_OUTPUT], images


def _infer_fallback_artifact_meta(png_b64: str, cell_idx: int, heading: str, code_src: str) -> Dict[str, Any]:
    """Infer plot_type, model_name, and caption_facts when ls_artifact metadata is absent (e.g. Colab upload)."""
    joined = f"{heading} {code_src[:400]}".lower()
    if "confusion" in joined:
        plot_type = "confusion_matrix"
    elif "grad-cam" in joined or "gradcam" in joined:
        plot_type = "gradcam_grid"
    elif "roc" in joined and "curve" in joined:
        plot_type = "roc_curve"
    elif "history" in joined and ("loss" in joined or "acc" in joined):
        plot_type = "learning_curve"
    elif "sample" in joined or "visualize" in joined:
        plot_type = "sample_grid"
    else:
        plot_type = "figure"
    model_name = ""
    for cand in ("ResNet18", "Custom CNN", "CustomCNN"):
        if cand.lower() in joined:
            model_name = "Custom CNN" if cand == "CustomCNN" else cand
            break
    return {
        "plot_type": plot_type,
        "model_name": model_name,
        "caption_facts": f"Section: {heading} (Cell {cell_idx})",
    }


def extract_notebook_report_evidence(notebook_json: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Build structured cell evidence and a grounded artifact manifest (fig_1..fig_N) from notebook_json."""
    cells = notebook_json.get("cells") if isinstance(notebook_json, dict) else []
    if not isinstance(cells, list):
        cells = []
    sections: List[str] = []
    figures_b64: Dict[str, str] = {}
    figure_meta: Dict[str, Dict[str, Any]] = {}
    figure_notes: List[str] = []
    executed_cells = 0
    last_heading = "Notebook Overview"

    for idx, cell in enumerate(cells[:40]):
        if not isinstance(cell, dict):
            continue
        ctype = (cell.get("cell_type") or "code").lower()
        src = _source_to_text(cell.get("source")).strip()
        if ctype == "markdown":
            first_h = next((ln.lstrip("# ").strip() for ln in src.splitlines() if ln.strip().startswith("#")), "")
            if first_h:
                last_heading = first_h[:120]
            if src:
                sections.append(f"[Cell {idx} Markdown — {last_heading}]\n{src[:700]}")
            continue

        out_text, imgs = _extract_cell_text_and_images(cell.get("outputs"))
        if cell.get("execution_count") is not None or out_text or imgs:
            executed_cells += 1
        cell_fig_ids: List[str] = []
        for png_b64, raw_meta in imgs:
            if len(figures_b64) >= MAX_REPORT_FIGURES:
                break
            fid = f"fig_{len(figures_b64) + 1}"
            meta = raw_meta if raw_meta.get("plot_type") else _infer_fallback_artifact_meta(png_b64, idx, last_heading, src)
            figures_b64[fid] = png_b64
            figure_meta[fid] = {**meta, "id": fid, "cell_index": idx}
            cell_fig_ids.append(fid)
            m_tag = f" | model={meta.get('model_name')}" if meta.get("model_name") else ""
            figure_notes.append(
                f"- {fid}: plot_type={meta.get('plot_type', 'figure')}{m_tag} | {meta.get('caption_facts', last_heading)}"
            )
        block = f"[Cell {idx} Code — {last_heading}]\n{src[:MAX_CELL_CODE_SNIPPET]}"
        if out_text:
            block += f"\n[Execution Output]\n{out_text}"
        if cell_fig_ids:
            block += f"\n[Captured Figures: {', '.join(cell_fig_ids)}]"
        sections.append(block)

    return {
        "evidence_text": "\n\n".join(sections) if sections else "Notebook has no cells yet.",
        "figures": figures_b64,
        "figure_meta": figure_meta,
        "figure_catalog": "\n".join(figure_notes) if figure_notes else "No PNG figures captured yet.",
        "executed_cells_count": executed_cells,
        "has_execution_outputs": executed_cells > 0,
    }


def enforce_grounded_figure_captions(report_md: str, figure_meta: Dict[str, Dict[str, Any]]) -> str:
    """Reject unmanifested figure:// refs and prevent hallucinated captions (e.g. ROC on a confusion matrix)."""
    if not report_md:
        return report_md
    out_lines: List[str] = []
    for line in report_md.splitlines():
        m = re.search(r"!\[([^\]]*)\]\(figure://([A-Za-z0-9_\-]+)\)", line)
        if not m:
            out_lines.append(line)
            continue
        caption, fid = m.group(1).strip(), m.group(2).strip()
        meta = figure_meta.get(fid)
        if not meta:
            continue
        ptype = str(meta.get("plot_type") or "figure").lower()
        model_name = str(meta.get("model_name") or "").strip()
        cap_low = caption.lower()
        if ptype == "confusion_matrix" and ("roc" in cap_low or "per-class" in cap_low):
            caption = f"Confusion Matrix — {model_name}" if model_name else "Confusion Matrix"
        out_lines.append(f"![{caption}](figure://{fid})")
    return "\n".join(out_lines)


def build_appendix_a_markdown(
    chat_history: Optional[List[Dict[str, Any]]],
    report_model: Optional[str] = None,
    report_prompt: Optional[str] = None,
) -> str:
    """Deterministically build Appendix-A (Tools/Models, Code/Debug Prompts, and Report Generation Prompt)."""
    models_seen: List[str] = []
    code_prompts: List[str] = []
    for msg in chat_history or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "").lower()
        if role == "user":
            txt = str(msg.get("content") or "").strip()
            if txt and txt.lower() not in ("implement the above request", "proceed", "yes"):
                code_prompts.append(txt[:1500])
        elif role == "assistant":
            m_used = str(msg.get("model_used") or msg.get("model") or "").strip()
            if m_used and m_used not in models_seen:
                models_seen.append(m_used)
    if report_model and report_model not in models_seen:
        models_seen.append(report_model)

    tool_list = ", ".join(models_seen) if models_seen else "LectureScribe Assignment Studio"
    lines = [
        "## Appendix-A: GenAI Tools and Prompts Used",
        "",
        "### A.1 GenAI Platform and Model Versions",
        "- **Platform**: LectureScribe Assignment Studio (Interactive Notebook & Automated Academic Report Generator)",
        f"- **Models Used**: {tool_list}",
        "",
        "### A.2 Prompts Used for Code and Notebook Development",
    ]
    if not code_prompts:
        lines.append("1. *(No interactive coding prompts were recorded in this session.)*")
    else:
        for idx, prompt in enumerate(code_prompts[:8], start=1):
            clean_p = " ".join(prompt.splitlines())
            if len(clean_p) > 500:
                clean_p = clean_p[:500] + "..."
            lines.append(f"{idx}. \"{clean_p}\"")

    lines.extend([
        "",
        "### A.3 Prompt Used for Academic Report Generation",
        (
            f"> {report_prompt.strip()}"
            if report_prompt and report_prompt.strip()
            else "> Synthesize a concise, publication-grade 3-4 page academic report from the executed notebook's "
            "code, real evaluation metrics, and captured visual outputs (including confusion matrices and Grad-CAM "
            "overlays), covering Methodology, Experiments & Results, Explainability, and Discussion & Conclusion."
        ),
    ])
    return "\n".join(lines)


def _compile_report_pdf_bytes(html_doc: str, report_md: str, doc_title: str, session_id: str) -> bytes:
    """Compile styled academic HTML to PDF via WeasyPrint (SSRF-safe) with ReportLab fallback."""
    try:
        import weasyprint
        from backend.assignment_auth import safe_weasyprint_url_fetcher

        t_wp = time.perf_counter()
        pdf_bytes = weasyprint.HTML(string=html_doc, url_fetcher=safe_weasyprint_url_fetcher).write_pdf()
        logger.info(
            "[NotebookReport] state=weasyprint_ok session_id=%s bytes=%s elapsed_ms=%s",
            session_id,
            len(pdf_bytes),
            max(1, int((time.perf_counter() - t_wp) * 1000)),
        )
        return pdf_bytes
    except Exception as wp_err:
        logger.warning(
            "[NotebookReport] state=weasyprint_fallback session_id=%s error=%s",
            session_id,
            wp_err,
        )

    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54)
    styles = getSampleStyleSheet()
    story = [Paragraph(doc_title, styles["Title"]), Spacer(1, 12)]
    for ln in report_md.splitlines():
        s = ln.strip()
        if not s or s.startswith("!["):
            continue
        style = styles["Heading2"] if s.startswith("##") else styles["Normal"]
        story.append(Paragraph(s.lstrip("# ").replace("&", "&amp;").replace("<", "&lt;"), style))
        story.append(Spacer(1, 4))
    doc.build(story)
    return buf.getvalue()


def _fit_pdf_to_page_budget(
    report_md: str,
    course_name: str,
    doc_title: str,
    author_name: str,
    citations: List[Dict[str, Any]],
    figures: Dict[str, str],
    session_id: str,
    max_pages: Optional[int] = None,
) -> Tuple[bytes, int, int]:
    """Render HTML to PDF with WeasyPrint and automatically compact layout tiers to fit max_pages."""
    from backend.assignment_studio_service import render_academic_document_to_html

    try:
        import weasyprint
        from backend.assignment_auth import safe_weasyprint_url_fetcher

        best_pdf = b""
        best_pages = 0
        chosen_tier = 0
        initial_pages = 0
        start_tier = 1 if (max_pages and max_pages <= 4 and len(figures) >= 2) else 0

        for tier in range(start_tier, 4):
            html_doc = render_academic_document_to_html(
                markdown_content=report_md,
                course_name=course_name,
                title=doc_title,
                author=author_name,
                citations=citations,
                figures=figures,
                show_header_meta=False,
                layout_tier=tier,
            )
            doc = weasyprint.HTML(string=html_doc, url_fetcher=safe_weasyprint_url_fetcher).render()
            pages = len(doc.pages)
            if initial_pages == 0:
                initial_pages = pages
            best_pdf = doc.write_pdf()
            best_pages = pages
            chosen_tier = tier
            if not max_pages or pages <= max_pages:
                break

        logger.info(
            "[NotebookReport] state=page_budget_fit session_id=%s target_max=%s initial_pages=%s final_pages=%s tier=%s bytes=%s",
            session_id,
            max_pages,
            initial_pages,
            best_pages,
            chosen_tier,
            len(best_pdf),
        )
        return best_pdf, best_pages, chosen_tier
    except Exception as wp_err:
        logger.warning("[NotebookReport] state=weasyprint_fallback session_id=%s error=%s", session_id, wp_err)
        html_doc = render_academic_document_to_html(
            markdown_content=report_md,
            course_name=course_name,
            title=doc_title,
            author=author_name,
            citations=citations,
            figures=figures,
            show_header_meta=False,
            layout_tier=1,
        )
        return _compile_report_pdf_bytes(html_doc, report_md, doc_title, session_id), 0, 1
def _safe_report_pdf_filename(title: str) -> str:
    clean = re.sub(r"\.ipynb$", "", (title or "Assignment_Report").strip(), flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Za-z0-9._\-]+", "_", clean).strip("_") or "Assignment_Report"
    if not slug.lower().endswith("_report"):
        slug = f"{slug}_Report"
    return f"{slug}.pdf"


_PLACEHOLDER_PATTERNS = (
    re.compile(r"\[\s*pending\s+execution[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*todo[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*tbd[^\]]*\]", re.IGNORECASE),
    re.compile(r"\bn/a\s*\(\s*pending\s*\)", re.IGNORECASE),
    re.compile(r"\[\s*insert\s+[^\]]{1,40}\]", re.IGNORECASE),
)


def validate_notebook_execution_completeness(notebook_json: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Verify every non-empty code cell was executed without error before generating a final report."""
    cells = notebook_json.get("cells") if isinstance(notebook_json, dict) else []
    if not isinstance(cells, list):
        cells = []
    unexecuted: List[int] = []
    errored: List[int] = []
    code_count = 0

    for idx, cell in enumerate(cells):
        if not isinstance(cell, dict) or (cell.get("cell_type") or "").lower() != "code":
            continue
        src = _source_to_text(cell.get("source")).strip()
        if not src:
            continue
        code_count += 1
        outputs = cell.get("outputs") if isinstance(cell.get("outputs"), list) else []
        has_err = any(isinstance(o, dict) and o.get("output_type") == "error" for o in outputs)
        if has_err:
            errored.append(idx + 1)
        elif cell.get("execution_count") is None:
            unexecuted.append(idx + 1)

    ok = code_count > 0 and not unexecuted and not errored
    parts: List[str] = []
    if code_count == 0:
        parts.append("Notebook contains no code cells.")
    if unexecuted:
        parts.append(f"Unexecuted code cell(s): {unexecuted}.")
    if errored:
        parts.append(f"Code cell(s) with runtime/timeout errors: {errored}.")
    summary = " ".join(parts) if parts else "All code cells executed cleanly."
    return {
        "ok": ok,
        "code_cells": code_count,
        "unexecuted_cells": unexecuted,
        "error_cells": errored,
        "summary": summary,
    }


def scan_report_placeholders(report_md: str) -> List[str]:
    """Return any unresolved placeholder phrases found in drafted report Markdown."""
    hits: List[str] = []
    text = str(report_md or "")
    for pat in _PLACEHOLDER_PATTERNS:
        for m in pat.finditer(text):
            val = m.group(0).strip()
            if val not in hits:
                hits.append(val)
    return hits


def map_artifact_ids_to_figure_numbers(report_md: str, figure_meta: Dict[str, Dict[str, Any]]) -> str:
    """Resolve internal artifact IDs (fig_1, fig_4) to sequential Figure 1, Figure 2 in captions and prose."""
    if not report_md:
        return report_md
    id_to_num: Dict[str, int] = {}
    lines = report_md.splitlines()
    for line in lines:
        m = re.search(r"!\[([^\]]*)\]\(figure://([A-Za-z0-9_\-]+)\)", line)
        if m:
            fid = m.group(2).strip()
            if fid in figure_meta and fid not in id_to_num:
                id_to_num[fid] = len(id_to_num) + 1
    for fid in figure_meta:
        if fid not in id_to_num:
            id_to_num[fid] = len(id_to_num) + 1

    mapped_lines: List[str] = []
    for line in lines:
        m = re.search(r"!\[([^\]]*)\]\(figure://([A-Za-z0-9_\-]+)\)", line)
        if m:
            caption = m.group(1).strip()
            fid = m.group(2).strip()
            fig_num = id_to_num.get(fid)
            if fig_num is not None:
                caption = re.sub(rf"\b{re.escape(fid)}\b", f"Figure {fig_num}", caption, flags=re.IGNORECASE)
                if not re.match(r"^Figure\s+\d+\s*[:.\-–—]", caption, re.IGNORECASE):
                    caption = f"Figure {fig_num}: {caption}" if caption else f"Figure {fig_num}"
                mapped_lines.append(f"![{caption}](figure://{fid})")
                continue
        updated = line
        for fid, fig_num in id_to_num.items():
            updated = re.sub(
                rf"`?\b(?:Figure\s+)?{re.escape(fid)}\b`?",
                f"Figure {fig_num}",
                updated,
                flags=re.IGNORECASE,
            )
        mapped_lines.append(updated)
    return "\n".join(mapped_lines)


def enforce_math_typography_hygiene(report_md: str) -> str:
    """Preserve minus signs in intervals and ensure subscripted formulas use clean LaTeX math."""
    if not report_md:
        return report_md
    out_lines: List[str] = []
    in_code = False
    for line in report_md.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            out_lines.append(line)
            continue
        if in_code:
            out_lines.append(line)
            continue
        fixed = re.sub(
            r"(?<!\$)\bw_c\s*=\s*1\s*/\s*Count_c\b(?!\$)",
            r"$w_c = \\frac{1}{\\text{Count}_c}$",
            line,
        )
        fixed = re.sub(r"\$\[\s*-\s*1\s*,\s*1\s*\]\$", "$[-1, 1]$", fixed)
        out_lines.append(fixed)
    return "\n".join(out_lines)


def _is_report_truncated(report_md: str, required_sections: Optional[List[str]] = None) -> Tuple[bool, str]:
    """Detect mid-sentence LLM truncation or missing core sections before appending Appendix-A."""
    clean = (report_md or "").strip()
    if len(clean) < 1000:
        return True, f"too_short({len(clean)}_chars)"
    last_line = next((ln.strip() for ln in reversed(clean.splitlines()) if ln.strip()), "")
    if last_line and last_line[-1] not in ".!?:)`*|\"'—":
        return True, f"mid_sentence_cutoff({last_line[-30:]!r})"
    low = clean.lower()
    if "discussion" not in low and "conclusion" not in low:
        return True, "missing_discussion_or_conclusion"
    if "result" not in low and "experiment" not in low:
        return True, "missing_results_section"
    return False, ""


def _repair_report_placeholders(
    report_md: str,
    placeholders: List[str],
    evidence_text: str,
    course_name: str,
    preferred_model: Optional[str],
    req_id: str,
    session_id: str,
) -> str:
    """Run a single targeted LLM pass to replace any leaked placeholders with actual executed metrics."""
    from backend.assignment_studio_service import _call_studio_llm

    logger.warning(
        "[NotebookReport] state=placeholder_repair_start session_id=%s request_id=%s placeholders=%s",
        session_id,
        req_id,
        placeholders[:6],
    )
    try:
        repaired = _call_studio_llm(
            system_prompt=(
                "You are an academic report editor. Replace EVERY placeholder token "
                "([Pending execution], [TODO], [TBD], N/A (pending)) in the report using ONLY "
                "the exact numbers and facts from NOTEBOOK EXECUTION EVIDENCE. Preserve all "
                "Markdown headings, tables, LaTeX math, and `![...](figure://fig_N)` lines intact. "
                "Return clean Markdown only."
            ),
            user_prompt=(
                f"PLACEHOLDERS FOUND: {placeholders}\n\n"
                f"NOTEBOOK EXECUTION EVIDENCE:\n{evidence_text[:14000]}\n\n"
                f"DRAFT REPORT TO REPAIR:\n{report_md}"
            ),
            task_type=TaskType.ASSIGNMENT,
            json_mode=False,
            max_tokens=16384,
            preferred_model=preferred_model,
            timeout=120,
            groq_timeout=60,
            request_id=req_id,
            course_name=course_name,
        )
        cleaned = re.sub(r"^```(?:markdown|md)?\s*\n?", "", (repaired or "").strip(), flags=re.IGNORECASE)
        cleaned = re.sub(r"\n?```$", "", cleaned).strip()
        is_trunc, trunc_reason = _is_report_truncated(cleaned)
        if not cleaned or len(cleaned) < int(len(report_md) * 0.75) or is_trunc:
            logger.warning(
                "[NotebookReport] state=placeholder_repair_discarded session_id=%s request_id=%s orig_chars=%s repaired_chars=%s reason=%s",
                session_id,
                req_id,
                len(report_md),
                len(cleaned),
                trunc_reason or "shorter_than_75pct",
            )
            return report_md
        return cleaned
    except Exception as exc:
        logger.warning(
            "[NotebookReport] state=placeholder_repair_failed session_id=%s request_id=%s error=%s",
            session_id,
            req_id,
            exc,
        )
        return report_md


def generate_studio_notebook_report(
    session_id: str,
    course_name: str,
    title: Optional[str] = None,
    author: Optional[str] = None,
    target_pages: str = "3-4",
    include_appendix_a: bool = True,
    notebook_json: Optional[Dict[str, Any]] = None,
    require_complete_execution: bool = True,
) -> Dict[str, Any]:
    """Synthesize a rubric-aligned academic report (Markdown + PDF) from a studio notebook session."""
    from backend.assignment_studio_service import (
        _call_studio_llm,
        _extract_pinned_assignment_brief,
        _resolve_session_pinned_model,
    )
    from backend.colab_kernel_service import _detect_kernel_hardware
    from backend.llm_audit import new_request_id
    from backend.rubric_spec_service import format_rubric_spec_for_prompt, parse_assignment_rubric_spec, parse_page_range

    t0 = time.perf_counter()
    req_id = new_request_id()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    record = db_manager.get_assignment_by_id(session_id) or {}
    active_nb = notebook_json if isinstance(notebook_json, dict) and notebook_json.get("cells") else record.get("notebook_json")
    chat_history = record.get("chat_history") if isinstance(record.get("chat_history"), list) else []
    pinned_brief = _extract_pinned_assignment_brief(session_id, "", chat_history)
    doc_title = (title or record.get("title") or "Academic Case Study Report").strip()
    doc_title = re.sub(r"\.ipynb$", "", doc_title, flags=re.IGNORECASE).strip() or "Academic Case Study Report"
    author_name = (author or record.get("user_email") or "Student / Researcher").strip()

    exec_gate = validate_notebook_execution_completeness(active_nb)
    if require_complete_execution and not exec_gate["ok"]:
        logger.warning(
            "[NotebookReport] state=execution_gate_blocked session_id=%s course_name=%s unexecuted=%s errored=%s",
            session_id,
            clean_course,
            exec_gate["unexecuted_cells"],
            exec_gate["error_cells"],
        )
        raise ValueError(
            f"Cannot generate final report from a partially executed notebook. {exec_gate['summary']} "
            "Run All cells cleanly so every metric and figure is populated first."
        )

    evidence = extract_notebook_report_evidence(active_nb)
    logger.info(
        "[NotebookReport] state=start session_id=%s course_name=%s request_id=%s executed_cells=%s figures=%s",
        session_id,
        clean_course,
        req_id,
        evidence["executed_cells_count"],
        len(evidence["figures"]),
    )

    has_gpu, _ = _detect_kernel_hardware()
    rubric_spec = parse_assignment_rubric_spec(session_id, pinned_brief or doc_title, has_gpu=has_gpu, default_target_pages=target_pages)
    max_pages = rubric_spec.deliverables.max_pages or parse_page_range(f"{target_pages} pages")[1] or 4
    rubric_block = format_rubric_spec_for_prompt(rubric_spec)

    pinned_model, _ = _resolve_session_pinned_model(session_id, prompt_hint=pinned_brief or doc_title)
    used_models: List[str] = []
    system_prompt = (
        f"You are an expert academic technical writer preparing a concise, publication-grade {target_pages}-page "
        f"assignment report for the course '{clean_course}'.\n"
        "Requirements:\n"
        "1. Follow every report section requested in the STRUCTURED RUBRIC CONTRACT and ASSIGNMENT BRIEF (Abstract, "
        "Methodology [Dataset & Preprocessing, Model Architectures—explicitly noting any replaced pretrained input layer "
        "like `conv1` re-initializes weights—Training Strategy & Class Imbalance Handling, Evaluation Metrics], "
        "Experiments & Results with Markdown comparison tables + per-class breakdown from `classification_report`, "
        "Explainability / Grad-CAM Analysis, and Discussion & Conclusion).\n"
        "2. Ground ALL numbers strictly in NOTEBOOK EXECUTION EVIDENCE. Never fabricate metrics and NEVER write "
        "'[Pending execution]', '[TODO]', or '[TBD]' anywhere—every code cell has already been executed; if a "
        "specific sub-metric was not printed, omit that column or note it concisely in prose without placeholders.\n"
        "3. STRICT ARTIFACT BINDING: Embed captured plots using EXACTLY `![Grounded Caption](figure://fig_N)` on its own "
        "line, referencing ONLY figure IDs listed in AVAILABLE ARTIFACT MANIFEST. NEVER caption a confusion matrix as "
        "containing ROC curves or per-class plots unless that exact `plot_type` is in the manifest. Place related "
        "model plots (e.g. both confusion matrices) on consecutive lines so the PDF engine pairs them side-by-side.\n"
        "4. Write equations in clean LaTeX math (e.g. `$w_c = \\frac{1}{\\text{Count}_c}$`) so subscripts never break.\n"
        "5. Do NOT write Appendix-A (it will be appended deterministically from session records).\n"
        "6. Output clean Markdown only (no outer ```markdown fences)."
    )
    user_prompt = (
        f"REPORT TITLE: {doc_title}\n"
        f"{rubric_block}\n\n"
        f"ASSIGNMENT BRIEF:\n{pinned_brief[:6000] if pinned_brief else 'Summarize the notebook methodology, experiments, visualizations, and findings.'}\n\n"
        f"AVAILABLE ARTIFACT MANIFEST (STRICT):\n{evidence['figure_catalog']}\n\n"
        f"NOTEBOOK EXECUTION EVIDENCE:\n{evidence['evidence_text'][:18000]}\n\n"
        f"Write the complete {target_pages}-page academic report in Markdown."
    )

    raw_md = _call_studio_llm(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=False,
        max_tokens=16384,
        preferred_model=pinned_model,
        model_out=used_models,
        timeout=120,
        groq_timeout=60,
        request_id=req_id,
        course_name=clean_course,
    )
    actual_model = used_models[-1] if used_models else pinned_model
    report_md = re.sub(r"^```(?:markdown|md)?\s*\n?", "", (raw_md or "").strip(), flags=re.IGNORECASE)
    report_md = re.sub(r"\n?```$", "", report_md).strip()

    is_trunc, trunc_reason = _is_report_truncated(report_md, rubric_spec.deliverables.required_sections)
    if is_trunc:
        logger.warning(
            "[NotebookReport] state=truncated_retry session_id=%s request_id=%s model=%s reason=%s chars=%s",
            session_id,
            req_id,
            actual_model,
            trunc_reason,
            len(report_md),
        )
        retry_md = _call_studio_llm(
            system_prompt=system_prompt + "\nCRITICAL: Output the ENTIRE report through Discussion & Conclusion completely; do NOT stop early.",
            user_prompt=user_prompt,
            task_type=TaskType.ASSIGNMENT,
            json_mode=False,
            max_tokens=32768,
            preferred_model=actual_model or pinned_model,
            model_out=used_models,
            timeout=150,
            groq_timeout=60,
            request_id=req_id,
            course_name=clean_course,
        )
        retry_clean = re.sub(r"^```(?:markdown|md)?\s*\n?", "", (retry_md or "").strip(), flags=re.IGNORECASE)
        retry_clean = re.sub(r"\n?```$", "", retry_clean).strip()
        if len(retry_clean) > len(report_md):
            report_md = retry_clean
            actual_model = used_models[-1] if used_models else actual_model
    report_md = enforce_grounded_figure_captions(report_md, evidence["figure_meta"])
    placeholders = scan_report_placeholders(report_md)
    if placeholders and evidence["has_execution_outputs"]:
        report_md = _repair_report_placeholders(
            report_md=report_md,
            placeholders=placeholders,
            evidence_text=evidence["evidence_text"],
            course_name=clean_course,
            preferred_model=actual_model or pinned_model,
            req_id=req_id,
            session_id=session_id,
        )
        report_md = enforce_grounded_figure_captions(report_md, evidence["figure_meta"])
    report_md = map_artifact_ids_to_figure_numbers(report_md, evidence["figure_meta"])
    report_md = enforce_math_typography_hygiene(report_md)
    if include_appendix_a:
        report_prompt_summary = (
            f"Prepare a concise, publication-grade {target_pages}-page academic report for '{clean_course}' "
            f"titled '{doc_title}' following every section requested in the assignment brief (Methodology, "
            "Experiments & Results with Markdown comparison tables grounded strictly in executed notebook metrics, "
            "Explainability / Grad-CAM visualizations referencing captured figures, and Discussion & Conclusion)."
        )
        report_md = f"{report_md}\n\n{build_appendix_a_markdown(chat_history, report_model=actual_model, report_prompt=report_prompt_summary)}"

    embedded_ids = set(re.findall(r"figure://(fig_\d+)", report_md)) & set(evidence["figures"].keys())
    pdf_bytes, page_count, layout_tier = _fit_pdf_to_page_budget(
        report_md=report_md,
        course_name=clean_course,
        doc_title=doc_title,
        author_name=author_name,
        citations=record.get("citations") or [],
        figures=evidence["figures"],
        session_id=session_id,
        max_pages=max_pages,
    )
    try:
        db_manager.update_studio_session(assignment_id=session_id, report_markdown=report_md)
    except Exception as exc:
        logger.exception("[NotebookReport] state=persist_failed session_id=%s error=%s", session_id, exc)
    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    logger.info(
        "[NotebookReport] state=done session_id=%s course_name=%s request_id=%s model=%s figures_embedded=%s pages=%s tier=%s pdf_bytes=%s elapsed_ms=%s",
        session_id,
        clean_course,
        req_id,
        actual_model,
        len(embedded_ids),
        page_count,
        layout_tier,
        len(pdf_bytes),
        elapsed_ms,
    )
    return {
        "status": "success",
        "session_id": session_id,
        "title": doc_title,
        "report_markdown": report_md,
        "figures": {fid: evidence["figures"][fid] for fid in embedded_ids if fid in evidence["figures"]},
        "figures_embedded": len(embedded_ids),
        "executed_cells_count": evidence["executed_cells_count"],
        "has_execution_outputs": evidence["has_execution_outputs"],
        "page_count": page_count,
        "layout_tier": layout_tier,
        "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        "pdf_filename": _safe_report_pdf_filename(doc_title),
        "model_used": actual_model,
        "response_time_ms": elapsed_ms,
    }


def compile_edited_notebook_report_pdf(
    session_id: str,
    course_name: str,
    report_markdown: str,
    title: Optional[str] = None,
    author: Optional[str] = None,
    figures: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Re-compile user-edited report Markdown and embedded base64 figures directly into a PDF (no LLM call)."""
    from backend.assignment_studio_service import render_academic_document_to_html

    t0 = time.perf_counter()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    record = db_manager.get_assignment_by_id(session_id) or {}
    doc_title = (title or record.get("title") or "Academic Case Study Report").strip()
    doc_title = re.sub(r"\.ipynb$", "", doc_title, flags=re.IGNORECASE).strip() or "Academic Case Study Report"
    author_name = (author or record.get("user_email") or "Student / Researcher").strip()

    fig_map = figures if isinstance(figures, dict) and figures else extract_notebook_report_evidence(record.get("notebook_json"))["figures"]
    clean_md = (report_markdown or "").strip()
    if not clean_md:
        raise ValueError("Report markdown cannot be empty.")

    pdf_bytes, page_count, layout_tier = _fit_pdf_to_page_budget(
        report_md=clean_md,
        course_name=clean_course,
        doc_title=doc_title,
        author_name=author_name,
        citations=record.get("citations") or [],
        figures=fig_map,
        session_id=session_id,
        max_pages=4,
    )
    try:
        db_manager.update_studio_session(assignment_id=session_id, report_markdown=clean_md)
    except Exception as exc:
        logger.exception("[NotebookReport] state=persist_edited_failed session_id=%s error=%s", session_id, exc)
    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    logger.info(
        "[NotebookReport] state=recompiled_edited_pdf session_id=%s course_name=%s pages=%s tier=%s pdf_bytes=%s elapsed_ms=%s",
        session_id,
        clean_course,
        page_count,
        layout_tier,
        len(pdf_bytes),
        elapsed_ms,
    )
    return {
        "status": "success",
        "session_id": session_id,
        "page_count": page_count,
        "layout_tier": layout_tier,
        "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        "pdf_filename": _safe_report_pdf_filename(doc_title),
        "response_time_ms": elapsed_ms,
    }


def save_studio_notebook_report(
    session_id: str,
    course_name: str,
    report_markdown: str,
) -> Dict[str, Any]:
    """Persist user-edited academic report Markdown directly to PostgreSQL."""
    clean_md = (report_markdown or "").strip()
    if not clean_md:
        raise ValueError("Report markdown cannot be empty.")
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    db_manager.update_studio_session(assignment_id=session_id, report_markdown=clean_md)
    logger.info(
        "[NotebookReport] state=saved session_id=%s course_name=%s chars=%s",
        session_id,
        clean_course,
        len(clean_md),
    )
    return {
        "status": "success",
        "session_id": session_id,
        "report_markdown": clean_md,
        "saved_chars": len(clean_md),
    }
