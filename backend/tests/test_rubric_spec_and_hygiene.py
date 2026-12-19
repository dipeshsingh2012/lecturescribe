import json
import os

from backend.assignment_studio_service import render_academic_document_to_html
from backend.colab_kernel_service import colab_kernel_manager, get_session_work_dir
from backend.notebook_hygiene import audit_notebook_code_hygiene, clean_generated_notebook_actions
from backend.notebook_report_service import _fit_pdf_to_page_budget, enforce_grounded_figure_captions
from backend.rubric_spec_service import format_rubric_spec_for_prompt, parse_assignment_rubric_spec

_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def test_rubric_spec_parser_extracts_pages_metrics_weights_and_constraints():
    brief = """
    Title: Deep Learning for Dermascope Image Classification using DermaMNIST
    Tasks:
    - Explore dataset and address class imbalance.
    - Compute Accuracy, Precision, Recall, F1-Score, Confusion matrix, and multiclass AUC.
    - Visualize Grad-CAM explanations.
    Submissions:
    - A report of 3-4 pages including Methodology, Experiments and Results, Explainability, Discussion, and Appendix-A prompts.
    - Accessible Google Colab link for evaluation (50 Marks)
    Dataset Handling\t4
    Model Development\t10
    Training & Evaluation\t10
    Grad-CAM & Explainability\t8
    """
    spec = parse_assignment_rubric_spec("s_spec_01", brief, has_gpu=False)
    assert spec.deliverables.min_pages == 3
    assert spec.deliverables.max_pages == 4
    assert spec.deliverables.requires_colab_link is True
    assert spec.constraints.hardware == "cpu"
    assert spec.constraints.class_imbalance is True
    assert "Accuracy" in spec.required_metrics
    assert "Confusion Matrix" in spec.required_metrics
    assert "confusion_matrix" in spec.required_plots
    assert "gradcam_grid" in spec.required_plots
    assert any(c.name == "Grad-CAM & Explainability" and c.marks == 8.0 for c in spec.rubric_weights)
    formatted = format_rubric_spec_for_prompt(spec)
    assert "3-4 pages" in formatted
    assert "hardware=cpu" in formatted


def test_ast_hygiene_gate_removes_unused_imports_and_redundant_aliases():
    actions = [
        {
            "type": "insert_code",
            "title": "Imports",
            "content": "import numpy as np\nimport torchsummary\nfrom math import sqrt\n",
        },
        {
            "type": "insert_code",
            "title": "Load",
            "content": "train_dataset = Dermaminst_train = np.zeros((4, 4))\nprint(train_dataset.shape)\n",
        },
    ]
    hygiene = audit_notebook_code_hygiene([a["content"] for a in actions])
    assert "torchsummary" in hygiene["unused_imports"]
    assert "sqrt" in hygiene["unused_imports"]
    assert "np" not in hygiene["unused_imports"]
    assert "Dermaminst_train" in hygiene["redundant_aliases"]

    cleaned, _ = clean_generated_notebook_actions(actions)
    assert "torchsummary" not in cleaned[0]["content"]
    assert "sqrt" not in cleaned[0]["content"]
    assert "import numpy as np" in cleaned[0]["content"]
    assert "Dermaminst_train" not in cleaned[1]["content"]
    assert "train_dataset =  np.zeros" in cleaned[1]["content"] or "train_dataset = np.zeros" in cleaned[1]["content"]

    # Multi-import partial stripping (keep used, strip unused)
    multi_actions = [
        {
            "type": "insert_code",
            "title": "Imports",
            "content": "from torch.utils.data import DataLoader, WeightedRandomSampler\nfrom medmnist import DermaMNIST, Evaluator\n",
        },
        {
            "type": "insert_code",
            "title": "Use",
            "content": "ds = DermaMNIST()\nloader = DataLoader(ds)\n",
        },
    ]
    cleaned_multi, multi_rep = clean_generated_notebook_actions(multi_actions)
    assert "WeightedRandomSampler" in multi_rep["unused_imports"]
    assert "Evaluator" in multi_rep["unused_imports"]
    assert "from torch.utils.data import DataLoader" in cleaned_multi[0]["content"]
    assert "WeightedRandomSampler" not in cleaned_multi[0]["content"]
    assert "from medmnist import DermaMNIST" in cleaned_multi[0]["content"]
    assert "Evaluator" not in cleaned_multi[0]["content"]


def test_kernel_artifact_registry_writes_artifacts_json_with_plot_type():
    sid = "colab_test_artifacts_reg_01"
    try:
        res = colab_kernel_manager.execute_cell(
            sid,
            "import matplotlib.pyplot as plt\n"
            "fig, ax = plt.subplots(figsize=(4, 4))\n"
            "ax.imshow([[10, 2], [1, 15]])\n"
            "ax.set_title('Confusion Matrix - ResNet18')\n"
            "ax.set_xlabel('Predicted Label')\n"
            "ax.set_ylabel('True Label')\n",
        )
        assert res["status"] == "ok"
        disp = [o for o in res["outputs"] if o.get("output_type") == "display_data"]
        assert disp, f"Expected display_data figure output: {res}"
        ls_art = (disp[0].get("metadata") or {}).get("ls_artifact") or {}
        assert ls_art.get("plot_type") == "confusion_matrix"
        assert ls_art.get("model_name") == "ResNet18"
        assert ls_art.get("dimensions", {}).get("width", 0) > 0

        manifest_path = os.path.join(get_session_work_dir(sid), "artifacts.json")
        assert os.path.exists(manifest_path)
        manifest = json.loads(open(manifest_path, "r", encoding="utf-8").read())
        assert any(e.get("plot_type") == "confusion_matrix" and e.get("model_name") == "ResNet18" for e in manifest)
    finally:
        ks = colab_kernel_manager._sessions.pop(sid, None)
        if ks:
            ks.shutdown()


def test_grounded_figure_captions_and_2col_page_budget_pdf_engine():
    meta = {
        "fig_1": {"plot_type": "confusion_matrix", "model_name": "Custom CNN"},
        "fig_2": {"plot_type": "confusion_matrix", "model_name": "ResNet18"},
    }
    raw_md = (
        "## Results\n\n"
        "![ROC Curves and Confusion Matrix for Custom CNN](figure://fig_1)\n"
        "![Confusion Matrix — ResNet18](figure://fig_2)\n"
        "![Hallucinated Plot](figure://fig_99)\n"
    )
    grounded = enforce_grounded_figure_captions(raw_md, meta)
    assert "![Confusion Matrix — Custom CNN](figure://fig_1)" in grounded
    assert "![Confusion Matrix — ResNet18](figure://fig_2)" in grounded
    assert "fig_99" not in grounded

    html = render_academic_document_to_html(
        markdown_content=grounded,
        course_name="AI in Healthcare",
        title="DermaMNIST Report",
        figures={"fig_1": _TINY_PNG_B64, "fig_2": _TINY_PNG_B64},
        show_header_meta=False,
        layout_tier=1,
    )
    assert "figure-grid-2col" in html

    pdf_bytes, page_count, tier = _fit_pdf_to_page_budget(
        report_md=grounded,
        course_name="AI in Healthcare",
        doc_title="DermaMNIST Report",
        author_name="Student",
        citations=[],
        figures={"fig_1": _TINY_PNG_B64, "fig_2": _TINY_PNG_B64},
        session_id="s_fit_01",
        max_pages=4,
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert 1 <= page_count <= 4
    assert tier >= 1
