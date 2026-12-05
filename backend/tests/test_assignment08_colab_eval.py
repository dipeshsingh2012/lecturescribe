"""
End-to-end evaluation tests for Assignment 08 (Polynomial Regression + L1/L2 Regularization)
exercising both the real LectureScribe Colab Python Kernel and multi-turn Colab Notebook Chat.
"""
import json
import uuid

import pytest

import backend.assignment_studio_service as studio_svc
import backend.main as main_mod
from backend.colab_kernel_service import colab_kernel_manager

ASSIGNMENT_08_PROMPT = (
    "Assignment – 08 28-11-2026 "
    "Step-1: Define input array X with angles from 60 deg to 360 deg converted in radians. "
    "(Same dataset as Assignment 07.) "
    "Step-2: Compute y as y = [sin(x) + cos(x)]² + K, where K is a random number generated from "
    "normal distribution with 0.5 mean and 0.15 std dev. (Same dataset as Assignment07, referring "
    "to the previous experiment.) "
    "Step-3: Create Non-Linear Regression models of 9th, 13th and 15th degree polynomials on data "
    "created using step-1 and step-2, and find out which among these three gives the best result. "
    "Step-4: Take the 15th degree polynomial model and apply regularization tests using both L1 "
    "(Lasso Regression) and L2 (Ridge Regression) on the same polynomial features. "
    "Note: You can use Sckit_learn Library"
)

CELL_STEP_1_2 = """\
import numpy as np
import matplotlib.pyplot as plt
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import PolynomialFeatures, StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LinearRegression, Lasso, Ridge, LassoCV, RidgeCV
from sklearn.metrics import mean_squared_error, r2_score

rng = np.random.default_rng(42)
angles_deg = np.linspace(60, 360, 150)
X = np.deg2rad(angles_deg)
K = rng.normal(loc=0.5, scale=0.15, size=X.shape)
y = (np.sin(X) + np.cos(X)) ** 2 + K

X_2d = X.reshape(-1, 1)
X_train, X_test, y_train, y_test = train_test_split(X_2d, y, test_size=0.2, random_state=42)
print(f"X_range_rad=({X.min():.4f}, {X.max():.4f}) n={len(X)} y_mean={y.mean():.4f} y_std={y.std():.4f}")
"""

CELL_STEP_3 = """\
poly_results = {}
fig, ax = plt.subplots(figsize=(8, 4))
ax.scatter(X, y, s=14, alpha=0.55, label="Data")
x_grid = np.linspace(X.min(), X.max(), 300).reshape(-1, 1)

for deg in (9, 13, 15):
    model = make_pipeline(
        PolynomialFeatures(degree=deg, include_bias=False),
        StandardScaler(),
        LinearRegression(),
    )
    model.fit(X_train, y_train)
    y_train_pred = model.predict(X_train)
    y_test_pred = model.predict(X_test)
    train_mse = mean_squared_error(y_train, y_train_pred)
    test_mse = mean_squared_error(y_test, y_test_pred)
    test_r2 = r2_score(y_test, y_test_pred)
    coef_l2 = float(np.linalg.norm(model.named_steps["linearregression"].coef_))
    poly_results[deg] = {
        "train_mse": round(float(train_mse), 6),
        "test_mse": round(float(test_mse), 6),
        "test_r2": round(float(test_r2), 6),
        "coef_l2_norm": round(coef_l2, 4),
    }
    ax.plot(x_grid, model.predict(x_grid), label=f"Deg {deg} (R2={test_r2:.4f})")

best_deg = min(poly_results, key=lambda d: poly_results[d]["test_mse"])
ax.set_title("Assignment 08: Polynomial Regression (Degrees 9, 13, 15)")
ax.set_xlabel("Angle (radians)")
ax.set_ylabel("y")
ax.legend()
plt.tight_layout()
plt.show()
print("POLY_RESULTS_JSON=" + json.dumps({"best_deg": best_deg, "models": poly_results}))
"""

CELL_STEP_4 = """\
poly15 = PolynomialFeatures(degree=15, include_bias=False)
scaler15 = StandardScaler()
X_train_p15 = scaler15.fit_transform(poly15.fit_transform(X_train))
X_test_p15 = scaler15.transform(poly15.transform(X_test))

ols15 = LinearRegression().fit(X_train_p15, y_train)
lasso15 = LassoCV(alphas=np.logspace(-5, 0, 25), cv=5, max_iter=50000, random_state=42).fit(X_train_p15, y_train)
ridge15 = RidgeCV(alphas=np.logspace(-5, 2, 30)).fit(X_train_p15, y_train)

reg_summary = {}
for name, est in (("ols_15", ols15), ("lasso_l1_15", lasso15), ("ridge_l2_15", ridge15)):
    pred_tr = est.predict(X_train_p15)
    pred_te = est.predict(X_test_p15)
    coefs = np.asarray(est.coef_, dtype=float)
    reg_summary[name] = {
        "alpha": round(float(getattr(est, "alpha_", 0.0)), 6),
        "train_mse": round(float(mean_squared_error(y_train, pred_tr)), 6),
        "test_mse": round(float(mean_squared_error(y_test, pred_te)), 6),
        "test_r2": round(float(r2_score(y_test, pred_te)), 6),
        "coef_l2_norm": round(float(np.linalg.norm(coefs)), 4),
        "nonzero_coefs": int(np.sum(np.abs(coefs) > 1e-6)),
    }

fig, ax = plt.subplots(figsize=(8, 4))
x_grid_p15 = scaler15.transform(poly15.transform(x_grid))
ax.scatter(X_test, y_test, s=22, alpha=0.7, label="Test Data")
ax.plot(x_grid, ols15.predict(x_grid_p15), label="OLS Deg 15", linestyle="--")
ax.plot(x_grid, lasso15.predict(x_grid_p15), label="Lasso (L1) Deg 15")
ax.plot(x_grid, ridge15.predict(x_grid_p15), label="Ridge (L2) Deg 15")
ax.set_title("Assignment 08: Degree 15 OLS vs Lasso (L1) vs Ridge (L2)")
ax.set_xlabel("Angle (radians)")
ax.set_ylabel("y")
ax.legend()
plt.tight_layout()
plt.show()
print("REG_RESULTS_JSON=" + json.dumps(reg_summary))
"""


def _extract_stdout(outputs):
    chunks = []
    for o in outputs or []:
        if o.get("output_type") == "stream" and o.get("name") == "stdout":
            txt = o.get("text", "")
            chunks.append("".join(txt) if isinstance(txt, list) else str(txt))
    return "".join(chunks)


def _has_png(outputs):
    return any(
        o.get("output_type") in ("display_data", "execute_result")
        and isinstance(o.get("data"), dict)
        and bool(o["data"].get("image/png"))
        for o in (outputs or [])
    )


def _cleanup_kernel(session_id: str) -> None:
    kernel = colab_kernel_manager._sessions.pop(session_id, None)
    if kernel is not None:
        kernel.shutdown()


def _has_error(outputs):
    return any(o.get("output_type") == "error" for o in (outputs or []))


def test_assignment_08_real_kernel_execution_and_metrics():
    """Execute all 4 steps of Assignment 08 in the live persistent Colab kernel and verify outputs + plots."""
    session_id = f"asgn08_eval_{uuid.uuid4().hex[:8]}"
    try:
        # Step 1 & 2
        res1 = colab_kernel_manager.execute_cell(session_id, "import json\n" + CELL_STEP_1_2, timeout_sec=30)
        assert not _has_error(res1["outputs"]), f"Step 1-2 failed: {res1['outputs']}"
        stdout1 = _extract_stdout(res1["outputs"])
        assert "X_range_rad=(1.0472, 6.2832)" in stdout1
        assert "n=150" in stdout1

        # Step 3: Polynomial regression degrees 9, 13, 15 (reusing kernel variables X, y, X_train, X_test)
        res2 = colab_kernel_manager.execute_cell(session_id, CELL_STEP_3, timeout_sec=30)
        assert not _has_error(res2["outputs"]), f"Step 3 failed: {res2['outputs']}"
        assert _has_png(res2["outputs"]), "Expected Matplotlib PNG chart from Step 3"
        stdout2 = _extract_stdout(res2["outputs"])
        poly_line = next(line for line in stdout2.splitlines() if line.startswith("POLY_RESULTS_JSON="))
        poly_data = json.loads(poly_line.split("=", 1)[1])
        assert poly_data["best_deg"] in (9, 13, 15)
        for deg_key in ("9", "13", "15"):
            assert poly_data["models"][deg_key]["test_r2"] > 0.85

        # Step 4: L1 (Lasso) and L2 (Ridge) on 15th degree polynomial features
        res3 = colab_kernel_manager.execute_cell(session_id, CELL_STEP_4, timeout_sec=30)
        assert not _has_error(res3["outputs"]), f"Step 4 failed: {res3['outputs']}"
        assert _has_png(res3["outputs"]), "Expected Matplotlib PNG chart from Step 4"
        stdout3 = _extract_stdout(res3["outputs"])
        reg_line = next(line for line in stdout3.splitlines() if line.startswith("REG_RESULTS_JSON="))
        reg_data = json.loads(reg_line.split("=", 1)[1])

        # Verify L1/L2 regularization shrinks degree-15 coefficient L2 norm dramatically
        assert reg_data["ridge_l2_15"]["coef_l2_norm"] < reg_data["ols_15"]["coef_l2_norm"]
        assert reg_data["lasso_l1_15"]["coef_l2_norm"] < reg_data["ols_15"]["coef_l2_norm"]
        # Verify L1 Lasso induces sparsity (< 15 nonzero features)
        assert reg_data["lasso_l1_15"]["nonzero_coefs"] < 15
        assert reg_data["ridge_l2_15"]["test_r2"] > 0.85
        assert reg_data["lasso_l1_15"]["test_r2"] > 0.85

        print("\n=== ASSIGNMENT 08 KERNEL EVALUATION ===")
        print("Step 1-2:", stdout1.strip(), f"({res1['elapsed_ms']}ms)")
        print("Step 3 (Poly 9/13/15):", json.dumps(poly_data, indent=2), f"({res2['elapsed_ms']}ms)")
        print("Step 4 (OLS vs L1 vs L2):", json.dumps(reg_data, indent=2), f"({res3['elapsed_ms']}ms)")
    finally:
        _cleanup_kernel(session_id)


def test_assignment_08_multiturn_chat_generate_explain_and_debug_patch(monkeypatch):
    """Evaluate 3-turn Colab chat workflow on Assignment 08: generate cells -> explain outputs -> patch bug & run."""
    session_id = f"asgn08_chat_{uuid.uuid4().hex[:8]}"
    captured_calls = []

    def fake_studio_llm(system_prompt, user_prompt, **kwargs):
        captured_calls.append({"system": system_prompt, "user": user_prompt})
        turn = len(captured_calls)
        if turn == 1:
            return json.dumps({
                "reply": "I created the dataset generation cell (Steps 1–2) and polynomial regression comparison cell (Step 3) for Assignment 08.",
                "actions": [
                    {
                        "type": "insert_markdown",
                        "cell_index": None,
                        "title": "Assignment 08 Overview",
                        "content": "## Assignment 08: Polynomial Regression & Regularization",
                    },
                    {
                        "type": "insert_code",
                        "cell_index": None,
                        "title": "Steps 1 & 2: Generate X (radians) and noisy y",
                        "content": "import json\n" + CELL_STEP_1_2,
                    },
                    {
                        "type": "insert_code",
                        "cell_index": None,
                        "title": "Step 3: Fit degrees 9, 13, 15",
                        "content": CELL_STEP_3,
                    },
                ],
            })
        if turn == 2:
            return json.dumps({
                "reply": (
                    "Higher-degree polynomials (like degree 15) create strongly collinear powers of $x$, "
                    "causing unregularized OLS weights to blow up in magnitude. L1 (Lasso) zeroes out redundant "
                    "higher-order terms while L2 (Ridge) shrinks all weights smoothly."
                ),
                "actions": [],
            })
        return json.dumps({
            "reply": "Cell 2 passed 1D `X` to `PolynomialFeatures.fit_transform`. Reshaping to 2D (`X.reshape(-1, 1)`) fixes the `ValueError`.",
            "actions": [
                {
                    "type": "replace_cell",
                    "cell_index": 2,
                    "title": "Fix 1D reshape ValueError in Cell 3",
                    "content": "X_poly15 = PolynomialFeatures(degree=15).fit_transform(X.reshape(-1, 1))\nprint('fixed_shape=', X_poly15.shape)",
                }
            ],
        })

    monkeypatch.setattr(studio_svc, "_call_studio_llm", fake_studio_llm)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {"context_text": "Lecture 7: Bias-Variance Tradeoff, Ridge L2, and Lasso L1."})

    try:
        # Turn 1: User pastes Assignment 08 prompt
        t1 = main_mod.colab_notebook_chat_endpoint(
            course_name="1-9-data-science-lab",
            session_id=session_id,
            payload=main_mod.ColabNotebookChatRequest(
                message=ASSIGNMENT_08_PROMPT,
                chat_history=[],
                cells=[],
            ),
        )
        assert len(t1["actions"]) == 3
        assert t1["actions"][0]["type"] == "insert_markdown"
        assert t1["actions"][1]["type"] == "insert_code"
        assert t1["actions"][2]["type"] == "insert_code"

        # Execute the chat-generated cells in the real kernel
        notebook_cells = [{"cell_type": "markdown", "source": t1["actions"][0]["content"], "outputs": []}]
        for act in t1["actions"][1:]:
            exec_res = colab_kernel_manager.execute_cell(session_id, act["content"], timeout_sec=30)
            assert not _has_error(exec_res["outputs"])
            notebook_cells.append({
                "cell_type": "code",
                "source": act["content"],
                "outputs": exec_res["outputs"],
            })

        history = [
            {"role": "user", "content": ASSIGNMENT_08_PROMPT},
            {"role": "assistant", "content": t1["reply"], "actions": t1["actions"]},
        ]

        # Turn 2: Conceptual follow-up referencing outputs from Turn 1
        t2 = main_mod.colab_notebook_chat_endpoint(
            course_name="1-9-data-science-lab",
            session_id=session_id,
            payload=main_mod.ColabNotebookChatRequest(
                message="Why did degree 15 have huge coefficient norms compared to degree 9?",
                chat_history=history,
                cells=notebook_cells,
            ),
        )
        assert t2["actions"] == []
        assert "collinear" in t2["reply"].lower()
        assert "POLY_RESULTS_JSON=" in captured_calls[1]["user"]
        assert "Assignment – 08" in captured_calls[1]["user"]

        # Turn 3: Inject a real 1D ValueError into Cell 2 and ask chat to debug & patch it
        buggy_code = "X_poly15 = PolynomialFeatures(degree=15).fit_transform(X)"
        bug_res = colab_kernel_manager.execute_cell(session_id, buggy_code, timeout_sec=15)
        assert _has_error(bug_res["outputs"])
        notebook_cells[2] = {"cell_type": "code", "source": buggy_code, "outputs": bug_res["outputs"]}

        t3 = main_mod.colab_notebook_chat_endpoint(
            course_name="1-9-data-science-lab",
            session_id=session_id,
            payload=main_mod.ColabNotebookChatRequest(
                message="Cell 3 threw a ValueError, please fix it.",
                chat_history=history + [
                    {"role": "user", "content": "Why did degree 15 have huge coefficient norms compared to degree 9?"},
                    {"role": "assistant", "content": t2["reply"]},
                ],
                cells=notebook_cells,
            ),
        )
        assert "ValueError" in captured_calls[2]["user"]
        assert len(t3["actions"]) == 1
        assert t3["actions"][0]["type"] == "replace_cell"
        assert t3["actions"][0]["cell_index"] == 2

        # Execute the patched cell in the real kernel and verify it succeeds
        patched_res = colab_kernel_manager.execute_cell(session_id, t3["actions"][0]["content"], timeout_sec=15)
        assert not _has_error(patched_res["outputs"])
        assert "fixed_shape= (150, 16)" in _extract_stdout(patched_res["outputs"])
    finally:
        _cleanup_kernel(session_id)


def test_assignment_08_studio_compile_ipynb_pipeline(monkeypatch):
    """Verify parse_markdown_to_notebook_cells -> compile_studio_ipynb executes all cells and embeds PNGs in nbformat v4."""
    import backend.assignment_service as asgn_svc

    uploaded_blobs = {}
    db_updates = []

    monkeypatch.setattr(studio_svc.db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(studio_svc.db_manager, "get_assignment_by_id", lambda sid: {"assignment_id": sid, "title": "Assignment 08"})
    monkeypatch.setattr(studio_svc.db_manager, "update_studio_session", lambda **kw: db_updates.append(kw))
    monkeypatch.setattr(
        studio_svc.gcs_storage_service,
        "upload_blob_bytes",
        lambda blob_name, data, content_type=None: uploaded_blobs.__setitem__(blob_name, data) or True,
    )

    draft_md = (
        "# Assignment 08: Non-Linear Polynomial Regression & Regularization\n\n"
        "## Steps 1 & 2: Dataset Generation\n\n"
        "```python\nimport json\n" + CELL_STEP_1_2 + "```\n\n"
        "## Step 3: Polynomial Regression (Degrees 9, 13, 15)\n\n"
        "```python\n" + CELL_STEP_3 + "```\n\n"
        "## Step 4: L1 (Lasso) & L2 (Ridge) on Degree 15\n\n"
        "```python\n" + CELL_STEP_4 + "```\n"
    )

    parsed_cells = studio_svc.parse_markdown_to_notebook_cells(draft_md)
    code_cells = [c for c in parsed_cells if c["cell_type"] == "code"]
    md_cells = [c for c in parsed_cells if c["cell_type"] == "markdown"]
    assert len(code_cells) == 3
    assert len(md_cells) >= 3

    res = studio_svc.compile_studio_ipynb(
        session_id="asgn08_compile_test",
        course_name="1-9-data-science-lab",
        title="Assignment_08_Polynomial_Regularization",
        draft_markdown=draft_md,
        execute=True,
    )

    assert res["status"] == "completed"
    nb = res["notebook_json"]
    assert nb["nbformat"] == 4
    executed_code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(executed_code_cells) == 3
    for cell in executed_code_cells:
        assert not _has_error(cell.get("outputs")), f"Cell error in compiled ipynb: {cell.get('outputs')}"
    assert any(_has_png(c.get("outputs")) for c in executed_code_cells), "Compiled .ipynb should embed Matplotlib PNGs"
    assert uploaded_blobs, "Compiled .ipynb bytes should be uploaded to GCS"
    raw_ipynb = json.loads(next(iter(uploaded_blobs.values())).decode("utf-8"))
    assert raw_ipynb["nbformat"] == 4

    html = asgn_svc.render_notebook_to_html(nb, "1-9-data-science-lab", "Assignment 08")
    assert "data:image/png;base64," in html
    assert "POLY_RESULTS_JSON=" in html
    assert "REG_RESULTS_JSON=" in html


def test_assignment_08_classic_solver_notebook_generation_and_execution(monkeypatch, tmp_path):
    """Verify generate_notebook_solution -> execute_code_cells -> build_ipynb_structure -> render_notebook_to_html."""
    import backend.assignment_service as asgn_svc

    captured = {}

    def fake_llm_json(system_prompt, user_prompt, **kwargs):
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return {
            "cells": [
                {"cell_type": "code", "source": "# Step 1 & 2\nimport json\n" + CELL_STEP_1_2},
                {"cell_type": "code", "source": "# Step 3\n" + CELL_STEP_3},
                {"cell_type": "code", "source": "# Step 4\n" + CELL_STEP_4},
            ]
        }

    monkeypatch.setattr(asgn_svc, "_call_llm_json", fake_llm_json)

    enriched_questions = [
        {"number": "Step-1", "text": "Define input array X with angles from 60 deg to 360 deg converted in radians."},
        {"number": "Step-2", "text": "Compute y = [sin(x) + cos(x)]^2 + K, K ~ N(0.5, 0.15)."},
        {"number": "Step-3", "text": "Fit 9th, 13th, and 15th degree polynomial regression models and identify the best."},
        {"number": "Step-4", "text": "Apply L1 (Lasso) and L2 (Ridge) regularization on the 15th degree polynomial features."},
    ]

    gen = asgn_svc.generate_notebook_solution(
        course_name="1-9-data-science-lab",
        title="Assignment 08",
        overview="Non-linear polynomial regression and L1/L2 regularization",
        enriched_questions=enriched_questions,
        assignment_text=ASSIGNMENT_08_PROMPT,
        work_dir=str(tmp_path),
    )

    assert "60 deg to 360 deg" in captured["user"]
    assert "Lasso" in captured["user"] and "Ridge" in captured["user"]
    assert len(gen["cells"]) == 3

    executed = asgn_svc.execute_code_cells(gen["cells"], work_dir=str(tmp_path))
    nb = asgn_svc.build_ipynb_structure(executed)
    assert nb["nbformat"] == 4
    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) == 3
    for c in code_cells:
        assert not _has_error(c.get("outputs")), f"Solver cell failed: {c.get('outputs')}"
    assert sum(1 for c in code_cells if _has_png(c.get("outputs"))) >= 2

    html = asgn_svc.render_notebook_to_html(nb, "1-9-data-science-lab", "Assignment 08")
    assert "data:image/png;base64," in html


def test_assignment_08_live_llm_notebook_generation():
    """Opt-in live-LLM eval: run with RUN_LIVE_LLM_EVAL=1 to benchmark real LLM notebook generation + execution."""
    import os

    if os.getenv("RUN_LIVE_LLM_EVAL", "").strip().lower() not in {"1", "true", "yes"}:
        pytest.skip("Set RUN_LIVE_LLM_EVAL=1 to execute the live-LLM Assignment 08 notebook generation benchmark.")

    session_id = f"asgn08_live_{uuid.uuid4().hex[:8]}"
    try:
        res = studio_svc.colab_notebook_chat(
            session_id=session_id,
            course_name="1-9-data-science-lab",
            message=ASSIGNMENT_08_PROMPT,
            chat_history=[],
            cells=[],
        )
        code_actions = [a for a in (res.get("actions") or []) if a.get("type") == "insert_code"]
        assert code_actions, f"Expected live LLM to generate code cells, got reply: {res.get('reply')}"
        combined_code = "\n".join(a["content"] for a in code_actions)
        assert "sin" in combined_code and "cos" in combined_code
        assert "Lasso" in combined_code and "Ridge" in combined_code

        for idx, act in enumerate(code_actions):
            exec_res = colab_kernel_manager.execute_cell(session_id, act["content"], timeout_sec=45)
            assert not _has_error(exec_res["outputs"]), f"Live LLM cell {idx} errored: {exec_res['outputs']}"
    finally:
        _cleanup_kernel(session_id)
