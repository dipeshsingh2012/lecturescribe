import base64
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.assignment_studio_service import render_academic_document_to_html
from backend.notebook_report_service import (
    build_appendix_a_markdown,
    extract_notebook_report_evidence,
    generate_studio_notebook_report,
)

# Valid 1x1 transparent PNG in base64
_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def test_extract_notebook_report_evidence_pulls_metrics_and_png_figures():
    nb = {
        "cells": [
            {"cell_type": "markdown", "source": ["## Evaluation & Grad-CAM\n"]},
            {
                "cell_type": "code",
                "execution_count": 3,
                "source": ["print('Accuracy: 0.7820')"],
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": ["Accuracy: 0.7820\nMacro AUC: 0.9140\n"]},
                    {"output_type": "display_data", "data": {"image/png": _TINY_PNG_B64}},
                ],
            },
        ]
    }
    ev = extract_notebook_report_evidence(nb)
    assert ev["executed_cells_count"] == 1
    assert ev["has_execution_outputs"] is True
    assert "Accuracy: 0.7820" in ev["evidence_text"]
    assert "fig_1" in ev["figures"]
    assert ev["figures"]["fig_1"] == _TINY_PNG_B64
    assert "Evaluation & Grad-CAM" in ev["figure_catalog"]


def test_build_appendix_a_markdown_is_deterministic_and_uses_real_prompts():
    history = [
        {"role": "user", "content": "Case Study Assignment 1: DermaMNIST classification with Grad-CAM"},
        {"role": "assistant", "content": "Done", "model_used": "gemini-4-carbon"},
    ]
    md = build_appendix_a_markdown(
        history,
        report_model="gemini-4-hydrogen",
        report_prompt="Prepare a 3-4 page academic report from executed notebook metrics.",
    )
    assert "## Appendix-A: GenAI Tools and Prompts Used" in md
    assert "### A.1 GenAI Platform and Model Versions" in md
    assert "### A.2 Prompts Used for Code and Notebook Development" in md
    assert "### A.3 Prompt Used for Academic Report Generation" in md
    assert "gemini-4-carbon" in md
    assert "gemini-4-hydrogen" in md
    assert "Prepare a 3-4 page academic report from executed notebook metrics." in md


def test_render_academic_document_to_html_embeds_allowlisted_figures_only():
    md = (
        "## Explainability\n\n"
        "![Grad-CAM Overlay <ResNet18>](figure://fig_1)\n\n"
        "![Untrusted External](figure://fig_999)\n"
    )
    html_out = render_academic_document_to_html(
        markdown_content=md,
        course_name="AI in Healthcare",
        title="DermaMNIST Report",
        figures={"fig_1": _TINY_PNG_B64},
    )
    assert f"data:image/png;base64,{_TINY_PNG_B64}" in html_out
    assert "Grad-CAM Overlay &lt;ResNet18&gt;" in html_out
    assert "Untrusted External" not in html_out


def test_generate_report_endpoint_returns_valid_pdf_and_enforces_rbac(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    import backend.main as main_mod

    sample_nb = {
        "cells": [
            {"cell_type": "markdown", "source": ["## Results"]},
            {
                "cell_type": "code",
                "execution_count": 1,
                "source": ["print('Acc=0.81')"],
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": ["Acc=0.81\n"]},
                    {"output_type": "display_data", "data": {"image/png": _TINY_PNG_B64}},
                ],
            },
        ]
    }
    monkeypatch.setattr(
        main_mod.db_manager,
        "get_assignment_by_id",
        lambda sid: {
            "assignment_id": sid,
            "title": "Assignment.ipynb",
            "user_email": "student@example.edu",
            "problem_statement": "Case Study Assignment 1: DermaMNIST with Grad-CAM and 3-4 page report.",
            "notebook_json": sample_nb,
            "chat_history": [
                {"role": "user", "content": "Implement DermaMNIST CNN and ResNet18"},
                {"role": "assistant", "content": "Created notebook", "model_used": "gemini-4-carbon"},
            ],
        },
    )
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: (
            "## Methodology\nUsed weighted CrossEntropyLoss.\n\n"
            "## Results\nAccuracy was 0.81.\n\n"
            "![Grad-CAM Heatmap](figure://fig_1)\n"
        ),
    )

    # Direct service check
    res = generate_studio_notebook_report(
        session_id="asgn_studio_nb_report1",
        course_name="AI in Healthcare",
        title="DermaMNIST Case Study",
        author="Student A",
    )
    assert res["status"] == "success"
    assert res["figures_embedded"] == 1
    assert res["has_execution_outputs"] is True
    assert "## Appendix-A: GenAI Tools and Prompts Used" in res["report_markdown"]
    pdf_raw = base64.b64decode(res["pdf_base64"])
    assert pdf_raw.startswith(b"%PDF-")

    # Edited Markdown PDF re-compile check (zero LLM call)
    from backend.notebook_report_service import compile_edited_notebook_report_pdf
    recompiled = compile_edited_notebook_report_pdf(
        session_id="asgn_studio_nb_report1",
        course_name="AI in Healthcare",
        report_markdown="## Edited Discussion\nUpdated manually.\n\n![Grad-CAM](figure://fig_1)\n",
        title="DermaMNIST Case Study",
        figures={"fig_1": _TINY_PNG_B64},
    )
    assert recompiled["status"] == "success"
    assert base64.b64decode(recompiled["pdf_base64"]).startswith(b"%PDF-")

    # Direct save service check
    saved_calls = []
    monkeypatch.setattr(
        main_mod.db_manager,
        "update_studio_session",
        lambda **kw: saved_calls.append(kw) or kw,
    )
    from backend.notebook_report_service import save_studio_notebook_report
    save_res = save_studio_notebook_report(
        session_id="asgn_studio_nb_report1",
        course_name="AI in Healthcare",
        report_markdown="## Saved Report\nPersisted text.",
    )
    assert save_res["status"] == "success"
    assert any(c.get("report_markdown") == "## Saved Report\nPersisted text." for c in saved_calls)

    # Negative RBAC test (403 on unauthorized session access)
    client = TestClient(main_mod.app)
    main_mod.app.dependency_overrides[main_mod._get_current_user] = lambda: {
        "email": "intruder@example.edu",
        "role": "student",
        "name": "Intruder",
    }

    def _deny_access(*args, **kwargs):
        raise HTTPException(status_code=403, detail="Forbidden")

    monkeypatch.setattr(main_mod, "_require_studio_session_access", _deny_access)
    try:
        resp_403 = client.post(
            "/api/course/AI%20in%20Healthcare/assignments/studio/asgn_studio_nb_report1/notebook/generate-report",
            json={"title": "DermaMNIST"},
        )
        assert resp_403.status_code == 403
        put_403 = client.put(
            "/api/course/AI%20in%20Healthcare/assignments/studio/asgn_studio_nb_report1/notebook/report",
            json={"report_markdown": "## Unauthorized"},
        )
        assert put_403.status_code == 403
    finally:
        main_mod.app.dependency_overrides.pop(main_mod._get_current_user, None)


def test_execution_gate_blocks_partial_notebooks_and_maps_fig_ids_and_placeholders():
    import pytest
    from backend.notebook_report_service import (
        enforce_math_typography_hygiene,
        map_artifact_ids_to_figure_numbers,
        scan_report_placeholders,
        validate_notebook_execution_completeness,
    )

    # 1. Execution gate rejects unexecuted or errored cells
    partial_nb = {
        "cells": [
            {"cell_type": "code", "execution_count": 1, "source": ["x = 1"], "outputs": []},
            {"cell_type": "code", "execution_count": None, "source": ["print(x)"], "outputs": []},
            {
                "cell_type": "code",
                "execution_count": 2,
                "source": ["1/0"],
                "outputs": [{"output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero"}],
            },
        ]
    }
    gate = validate_notebook_execution_completeness(partial_nb)
    assert gate["ok"] is False
    assert gate["unexecuted_cells"] == [2]
    assert gate["error_cells"] == [3]

    with pytest.raises(ValueError, match="partially executed"):
        generate_studio_notebook_report(
            session_id="asgn_partial_block",
            course_name="AI in Healthcare",
            notebook_json=partial_nb,
        )

    # 2. Placeholder scanner catches pending tokens
    hits = scan_report_placeholders("Accuracy: [Pending execution] | F1: N/A (pending) | [TODO: fill]")
    assert len(hits) == 3

    # 3. Artifact ID -> sequential Figure N mapping in captions AND inline prose
    meta = {
        "fig_1": {"plot_type": "confusion_matrix", "model_name": "Custom CNN"},
        "fig_4": {"plot_type": "gradcam_grid", "model_name": "ResNet18"},
    }
    draft = (
        "As shown in fig_1 and `fig_4`, ResNet18 focuses on the lesion center.\n\n"
        "![Confusion Matrix — Custom CNN](figure://fig_1)\n"
        "![Grad-CAM Grid (fig_4)](figure://fig_4)\n"
    )
    mapped = map_artifact_ids_to_figure_numbers(draft, meta)
    assert "As shown in Figure 1 and Figure 2," in mapped
    assert "![Figure 1: Confusion Matrix — Custom CNN](figure://fig_1)" in mapped
    assert "![Figure 2: Grad-CAM Grid (Figure 2)](figure://fig_4)" in mapped
    assert "fig_1" not in mapped.split("(figure://")[0]

    # 4. Math typography hygiene preserves [-1, 1] and wraps w_c = 1 / Count_c
    math_out = enforce_math_typography_hygiene("Scaled to $[-1, 1]$ with weights w_c = 1 / Count_c.")
    assert "$[-1, 1]$" in math_out
    assert r"$w_c = \frac{1}{\text{Count}_c}$" in math_out

    # 5. Truncation detector catches mid-sentence cutoffs like `$28 \times 2`
    from backend.notebook_report_service import _is_report_truncated
    trunc, reason = _is_report_truncated("## 1. Methodology\nMinimizing parameter count for the $28 \\times 2")
    assert trunc is True
    assert "too_short" in reason or "mid_sentence" in reason
