"""
Unit tests for Interactive Assignment Studio (Co-Pilot, Multi-Source RAG & PDF Studio)
"""
import os
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from backend.main import app
from backend.database import db_manager
from backend.assignment_studio_service import (
    gather_course_knowledge,
    start_studio_session,
    studio_chat_turn,
    update_studio_draft,
    compile_studio_pdf,
    render_academic_document_to_html
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def _studio_test_auth(monkeypatch):
    from backend.auth_dependencies import create_session_token
    token = create_session_token("student@iiitdwd.ac.in")
    monkeypatch.setattr(
        db_manager,
        "get_user_profile",
        lambda e: {
            "email": (e or "").strip().lower(),
            "name": "Test Tutor",
            "role": "tutor",
            "system_role": "tutor",
            "effective_role": "tutor",
            "is_tutor": True,
        },
    )
    client.headers.update({"Authorization": f"Bearer {token}"})
    yield
    client.headers.pop("Authorization", None)


@pytest.fixture
def mock_llm_responses(monkeypatch):
    """Mock LLM completions so tests execute fast and deterministically."""
    def fake_generate_completion(*args, **kwargs):
        user_prompt = kwargs.get("user_prompt", "")
        system_prompt = kwargs.get("system_prompt", "")

        # If refining with JSON expectation
        if "updated_draft" in system_prompt or "updated_draft" in user_prompt:
            return (
                '{\n'
                '  "explanation": "Added step-by-step mathematical proof for cross-entropy convexity.",\n'
                '  "updated_draft": "# Convexity Analysis\\n\\n## Step 1: Hessian Derivation\\n$$\\\\nabla^2 L(w) \\\\succeq 0$$\\nThe Hessian is positive semi-definite."\n'
                '}'
            )
        # If drafting a Jupyter Notebook
        if "Jupyter Notebook (.ipynb)" in system_prompt:
            return (
                "# Assignment 7: Bias-Variance Tradeoff\n\n"
                "We perform an 80/20 train-test split and evaluate model complexity.\n\n"
                "```python\n"
                "from sklearn.model_selection import train_test_split\n"
                "X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)\n"
                "```\n"
            )
        # If drafting academic paper
        if "Lead Academic Writer" in system_prompt:
            return (
                "# Comparative Analysis of Attention Mechanisms\n\n"
                "## 1. Problem Formulation\n"
                "In sequence-to-sequence architectures, the bottleneck problem emerges from encoding entire sequences into a fixed-length vector [Lecture 5, 12:40].\n\n"
                "## 2. Mathematical Formulation\n"
                "Additive alignment (Bahdanau):\n"
                "$$e_{ij} = v_a^\\top \\tanh(W_a s_{i-1} + U_a h_j)$$\n\n"
                "Dot-product alignment (Luong):\n"
                "$$e_{ij} = s_i^\\top h_j$$\n\n"
                "## 3. Complexity Analysis\n"
                "| Alignment Model | Score Formula | Time Complexity |\n"
                "|---|---|---|\n"
                "| Bahdanau | Additive | $\\mathcal{O}(d^2)$ |\n"
                "| Luong | Multiplicative | $\\mathcal{O}(d)$ |\n\n"
                "## 4. Conclusion\n"
                "As demonstrated in class, dot-product attention offers computational advantages."
            )
        # Default co-pilot conversation
        return (
            "I've analyzed your problem statement on Attention Mechanisms. "
            "Based on Lecture 5 (Slides 10-18) and Lecture 6 (Sequence Models), here is a recommended outline:\n"
            "1. Formulation & Bottleneck Overview\n"
            "2. Mathematical Formulations (Bahdanau vs Luong)\n"
            "3. Computational Complexity Comparison\n"
            "4. Conclusion & Takeaways\n\n"
            "Would you like to emphasize matrix calculus or empirical latency? Say 'Generate First Draft' when ready!"
        )

    monkeypatch.setattr("backend.assignment_studio_service._call_studio_llm", fake_generate_completion)


def test_gather_course_knowledge():
    course = "Deep Learning Systems"
    knowledge = gather_course_knowledge(course, "Attention mechanism Luong Bahdanau")
    assert isinstance(knowledge, dict)
    assert "cues" in knowledge
    assert "summaries" in knowledge
    assert "slides" in knowledge
    assert "formatted_context" in knowledge
    assert course in knowledge["formatted_context"]


def test_gather_course_knowledge_summaries_query(monkeypatch):
    executed_queries = []
    fake_cursor = MagicMock()
    fake_cursor.fetchall.return_value = [
        {"video_id": "vid1", "video_title": "Lecture 1: Intro", "markdown_text": "Overview of research methods and hypothesis testing."}
    ]

    def record_execute(query, params=None):
        executed_queries.append(query)
    fake_cursor.execute.side_effect = record_execute

    fake_conn = MagicMock()
    fake_conn.__enter__.return_value = fake_conn
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor

    monkeypatch.setattr(db_manager, "_get_connection", lambda: fake_conn)
    knowledge = gather_course_knowledge("Research Methodology", "Hypothesis testing")

    summaries_queries = [q for q in executed_queries if "lecturescribe_lecture_summaries" in q]
    assert len(summaries_queries) == 1
    assert "s.markdown_text" in summaries_queries[0]
    assert "s.summary_text" not in summaries_queries[0]

    assert len(knowledge["summaries"]) == 1
    assert knowledge["summaries"][0]["lecture_title"] == "Lecture 1: Intro"
    assert "Overview of research methods" in knowledge["summaries"][0]["summary"]


def test_start_studio_session(mock_llm_responses):
    course = "Deep Learning Systems"
    prompt = "Problem 2: Compare Bahdanau and Luong attention mechanisms mathematically."
    res = start_studio_session(
        course_name=course,
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt=prompt,
        title="Attention Mechanisms Comparison"
    )

    assert res["status"] == "success"
    assert res["session_id"].startswith("asgn_studio_")
    assert len(res["chat_history"]) == 2
    assert res["chat_history"][0]["role"] == "user"
    assert res["chat_history"][1]["role"] == "assistant"
    assert "outline" in res["chat_history"][1]["content"].lower()

    # Verify DB record
    record = db_manager.get_assignment_by_id(res["session_id"])
    assert record is not None
    assert record["assignment_type"] == "studio"
    assert record["status"] == "discussing"


def test_studio_chat_turn_discussion_and_draft_and_refine(mock_llm_responses):
    course = "Deep Learning Systems"
    init_res = start_studio_session(
        course_name=course,
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Explain and compare Bahdanau vs Luong attention."
    )
    sid = init_res["session_id"]

    # 1. Discussion turn
    turn1 = studio_chat_turn(sid, course, "Let's focus on matrix equations and time complexity.")
    assert turn1["status"] == "success"
    assert len(turn1["chat_history"]) == 4
    assert turn1["studio_status"] == "discussing"

    # 2. Trigger first draft
    draft_turn = studio_chat_turn(sid, course, "Looks good, please generate first draft!")
    assert draft_turn["status"] == "success"
    assert draft_turn["studio_status"] == "drafting"
    assert len(draft_turn["draft_markdown"]) > 50
    assert "Bahdanau" in draft_turn["draft_markdown"]

    # 3. Iteration / refinement turn
    refine_turn = studio_chat_turn(sid, course, "Add a formal proof for Hessian convexity.")
    assert refine_turn["status"] == "success"
    assert refine_turn["studio_status"] == "refining"
    assert "Convexity Analysis" in refine_turn["draft_markdown"]


def test_update_studio_draft():
    course = "Deep Learning Systems"
    init_res = start_studio_session(
        course_name=course,
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Draft test."
    )
    sid = init_res["session_id"]

    manual_text = "# Custom Edited Title\n\nDirect user edits in raw mode."
    updated = update_studio_draft(sid, manual_text)
    assert updated["status"] == "success"
    assert updated["draft_markdown"] == manual_text

    rec = db_manager.get_assignment_by_id(sid)
    assert rec["draft_markdown"] == manual_text


def test_compile_studio_pdf():
    course = "Deep Learning Systems"
    init_res = start_studio_session(
        course_name=course,
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Research on Transformers"
    )
    sid = init_res["session_id"]
    markdown = "# Transformers in Deep Learning\n\n## 1. Introduction\nSelf-attention replaces recurrence.\n\n$$A = \\text{softmax}(QK^T / \\sqrt{d_k})V$$"

    compiled = compile_studio_pdf(
        session_id=sid,
        course_name=course,
        title="Transformer Self-Attention",
        author="Alice Student",
        draft_markdown=markdown
    )

    assert compiled["status"] == "completed"
    assert compiled["pdf_blob_name"] is not None
    assert compiled["pdf_filename"].endswith(".pdf")
    rec = db_manager.get_assignment_by_id(sid)
    assert rec["status"] == "completed"
    assert rec["pdf_blob_name"] == compiled["pdf_blob_name"]


def test_academic_html_rendering():
    md = (
        "# Math Research\n\n"
        "## Abstract\n"
        "This is an abstract.\n\n"
        "---\n\n"
        "## Evaluation Strategy\n"
        "Early Prediction Lead Time (Δ_{\\text{lead}}): Measuring lead time.\n"
        "Alternative notation: (\\Delta_{\\text{lead}}) and lead rate $\\Delta_{lead}$.\n\n"
        "$$\n"
        "\\text{Ideation} \\xrightarrow{\\text{Phase I}} \\text{Discovery}\n"
        "$$\n\n"
        "Vector query $\\vec{q}$ and document $\\vec{d}_i$ with $f^*(x) = a * b$ and "
        "$$\\text{Similarity}(\\vec{q}, \\vec{d}_i) = \\frac{\\vec{q} \\cdot \\vec{d}_i}{\\|\\vec{q}\\| \\|\\vec{d}_i\\|}$$\n\n"
        "1. First numbered step\n\n"
        "2. Second numbered step\n\n"
        "---\n\n"
        "| Model | Score |\n"
        "|---|---|\n"
        "| A | 95% |\n\n"
        "$$x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}$$\n"
    )
    html_out = render_academic_document_to_html(md, "CS 101", "Math Research", "Dr. Jane")
    assert "Math Research" in html_out
    # 1. Top-right course running header, course banner, author, and date must NOT appear
    assert "@top-right" not in html_out
    assert "CS 101" not in html_out
    assert "Dr. Jane" not in html_out
    assert "Author:" not in html_out
    assert "Date:" not in html_out
    # Leading H1 duplicating assignment title must be suppressed
    assert "<h1 class='doc-title'>Math Research</h1>" not in html_out
    # 2. Section dividers '---' must not be rendered as paragraph text
    assert "<p class='academic-para'>---</p>" not in html_out
    # 3. Subscripts for Delta lead must be properly formatted
    assert "(&Delta;<sub>lead</sub>):" in html_out
    assert "(&Delta;<sub>lead</sub>)" in html_out
    assert "&Delta;<sub>lead</sub>" in html_out
    # 4. LaTeX fractions, xrightarrow, vectors, norms, and '*' inside math render cleanly
    assert "math-xarrow" in html_out
    assert "Phase I" in html_out
    assert "\\xrightarrow" not in html_out
    assert "math-frac" in html_out
    assert "\\frac" not in html_out
    assert "math-accent-vec" in html_out
    assert "\\vec" not in html_out
    assert "&#8214;" in html_out
    assert "<em>" not in html_out
    # 5. Ordered list preserved across blank line and table has thead/tbody
    assert "<ol class='academic-list'>" in html_out
    assert "<table class='academic-table'><thead>" in html_out
    assert "math-display" in html_out
    # 6. Internal course lecture video titles or timestamps must NEVER be injected into the academic PDF
    assert "Course References & Citations" not in html_out
    assert "Timestamp:" not in html_out


def test_studio_api_endpoints(mock_llm_responses):
    course = "AI-101"

    # 1. Start Studio endpoint
    resp1 = client.post(
        f"/api/course/{course}/assignments/studio/start",
        json={
            "prompt": "Explain Backpropagation through time (BPTT).",
            "title": "BPTT Study",
        }
    )
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["status"] == "success"
    sid = data1["session_id"]

    # 2. Chat endpoint
    resp2 = client.post(
        f"/api/course/{course}/assignments/studio/{sid}/chat",
        json={
            "message": "Let's generate the first draft now.",
        }
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["status"] == "success"
    assert "draft_markdown" in data2

    # 3. Draft update endpoint
    resp3 = client.put(
        f"/api/course/{course}/assignments/studio/{sid}/draft",
        json={
            "draft_markdown": "# Updated BPTT Notes\n\nExplicit vanishing gradient analysis."
        }
    )
    assert resp3.status_code == 200
    assert resp3.json()["draft_markdown"] == "# Updated BPTT Notes\n\nExplicit vanishing gradient analysis."

    # 4. Compile PDF endpoint
    resp4 = client.post(
        f"/api/course/{course}/assignments/studio/{sid}/compile-pdf",
        json={
            "title": "BPTT Report",
            "author": "Student Author"
        }
    )
    assert resp4.status_code == 200
    assert resp4.json()["status"] == "completed"

    # 5. Get Session endpoint
    resp5 = client.get(f"/api/course/{course}/assignments/studio/{sid}")
    assert resp5.status_code == 200
    data5 = resp5.json()
    assert data5["session_id"] == sid
    assert data5["studio_status"] == "completed"
    assert data5["download_pdf_url"] is not None


def test_available_models_endpoint_and_studio_model_selection(mock_llm_responses):
    # 1. Available models from Redis/memory
    resp = client.get("/api/llm/available-models")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert isinstance(data["models"], list)
    assert len(data["models"]) > 0
    assert any("gemini" in m["id"] for m in data["models"])
    assert data["recommended_model"] == "gemini-4-hydrogen"
    rec_entry = next(m for m in data["models"] if m["id"] == data["recommended_model"])
    assert rec_entry["isRecommended"] is True
    assert "(Recommended)" in rec_entry["displayName"]

    # 2. Start studio with explicit model
    chosen_model = "gemini-3.8-flash"
    resp2 = client.post(
        "/api/course/AI-101/assignments/studio/start",
        json={
            "prompt": "Investigate attention models with Gemini 3.8 Flash.",
            "title": "Attention Study",
            "model_name": chosen_model
        }
    )
    assert resp2.status_code == 200
    res_data = resp2.json()
    assert res_data["selected_model"] == chosen_model
    sid = res_data["session_id"]

    # 3. Chat turn retains or updates selected model
    resp3 = client.post(
        f"/api/course/AI-101/assignments/studio/{sid}/chat",
        json={
            "message": "Let's use Groq for faster drafting.",
            "model_name": "openai/gpt-oss-120b"
        }
    )
    assert resp3.status_code == 200
    assert resp3.json()["selected_model"] == "openai/gpt-oss-120b"

    # 4. Verify persisted in DB
    rec = db_manager.get_assignment_by_id(sid)
    assert rec["selected_model"] == "openai/gpt-oss-120b"


def test_draft_generation_intent_matching_and_action(mock_llm_responses):
    from backend.assignment_studio_service import is_draft_generation_intent

    # Ensure all common button and conversational phrasing triggers draft generation
    assert is_draft_generation_intent("Looks good, please generate the first draft!") is True
    assert is_draft_generation_intent("Generate First Draft") is True
    assert is_draft_generation_intent("Generate the first draft") is True
    assert is_draft_generation_intent("Please write the draft") is True
    assert is_draft_generation_intent("Let's draft") is True
    assert is_draft_generation_intent("What is attention?") is False

    # Start session
    init_res = start_studio_session(
        course_name="Deep Learning Systems",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Explain attention mechanisms."
    )
    sid = init_res["session_id"]

    # Trigger draft via conversational intent -> must invoke generate_first_draft (NOT adopt scoping outline)
    turn = studio_chat_turn(sid, "Deep Learning Systems", "Looks good, please generate the first draft!")
    assert turn["status"] == "success"
    assert turn["draft_markdown"] != ""
    assert "Comparative Analysis" in turn["draft_markdown"]
    assert "Say 'Generate First Draft' when ready!" not in turn["draft_markdown"]
    assert turn["studio_status"] == "drafting"

    # Repeated draft trigger does not re-trigger LLM calls and keeps the synthesized draft
    turn_repeat = studio_chat_turn(sid, "Deep Learning Systems", "Generate First Draft")
    assert turn_repeat["status"] == "success"
    assert turn_repeat["draft_markdown"] == turn["draft_markdown"]

    # Explicit regeneration command triggers fresh LLM generation
    turn_regen = studio_chat_turn(sid, "Deep Learning Systems", "Please regenerate from scratch")
    assert turn_regen["status"] == "success"
    assert "Comparative Analysis" in turn_regen["draft_markdown"]


def test_scoping_placeholder_draft_self_heals_on_generate_first_draft(mock_llm_responses):
    from backend.database import db_manager

    init_res = start_studio_session(
        course_name="Data Science Lab",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Assignment_7_26mda017: 80/20 train-test split in Jupyter Notebook"
    )
    sid = init_res["session_id"]

    # Simulate legacy broken session where scoping confirmation was saved into draft_markdown
    broken_scoping_msg = (
        "Fantastic! We have locked in your preferences: an 80/20 train-test split, a Jupyter Notebook layout.\n\n"
        "Whenever you are ready, simply say 'Generate First Draft', and I will produce the complete, "
        "formatted Jupyter Notebook solution for your assignment!"
    )
    db_manager.update_studio_session(
        assignment_id=sid,
        chat_history=init_res["chat_history"] + [{"role": "assistant", "content": broken_scoping_msg}],
        draft_markdown=broken_scoping_msg,
        status="drafting",
    )

    turn = studio_chat_turn(sid, "Data Science Lab", "Generate First Draft")
    assert turn["status"] == "success"
    assert "```python" in turn["draft_markdown"]
    assert "Whenever you are ready, simply say 'Generate First Draft'" not in turn["draft_markdown"]


def test_algolia_search_truncates_query_under_512_bytes():
    from unittest.mock import MagicMock
    from backend.algolia_service import AlgoliaSearchService

    svc = object.__new__(AlgoliaSearchService)
    svc.index_name = "test_index"
    svc.client = MagicMock()
    svc.client.search_single_index.return_value = MagicMock(hits=[])

    long_query = ("bias-variance tradeoff 80/20 train-test split Jupyter Notebook — " * 25).strip()
    assert len(long_query.encode("utf-8")) > 512

    svc.search(long_query, limit=5)

    called_params = svc.client.search_single_index.call_args.kwargs["search_params"]
    sent_query = called_params["query"]
    assert len(sent_query.encode("utf-8")) < 512
    assert len(sent_query.encode("utf-8")) <= 480
    assert sent_query.startswith("bias-variance tradeoff")


def test_generate_first_draft_uses_jupyter_notebook_prompt_when_requested(monkeypatch):
    from backend.assignment_studio_service import generate_first_draft, _is_jupyter_notebook_request

    captured = {}

    def fake_llm(system_prompt, user_prompt, **kwargs):
        captured["system_prompt"] = system_prompt
        captured["user_prompt"] = user_prompt
        return "# Assignment 7\n\n```python\nimport numpy as np\nprint('ok')\n```"

    monkeypatch.setattr("backend.assignment_studio_service._call_studio_llm", fake_llm)

    chat_history = [
        {"role": "assistant", "content": "We locked in an 80/20 train-test split and a Jupyter Notebook layout with executable code cells."}
    ]
    assert _is_jupyter_notebook_request("Build a model", chat_history, "Assignment_7_26mda017") is True

    draft = generate_first_draft(
        course_name="Data Science Lab",
        title="Assignment_7_26mda017",
        problem_statement="Submit a Jupyter Notebook implementing 80/20 split and bias-variance analysis.",
        chat_history=chat_history,
        course_context="Error metrics and model complexity."
    )
    assert "```python" in draft
    assert "Jupyter Notebook (.ipynb)" in captured["system_prompt"]
    assert "NO ACADEMIC PAPER BOILERPLATE" in captured["system_prompt"]
    assert "alternating Markdown cells and ```python code cells" in captured["user_prompt"]


def test_compile_studio_ipynb_executes_cells_and_persists_blob(mock_llm_responses):
    from backend.assignment_studio_service import compile_studio_ipynb

    init_res = start_studio_session(
        course_name="Data Science Lab",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Assignment_7_26mda017: Jupyter Notebook"
    )
    sid = init_res["session_id"]

    nb_markdown = (
        "# Assignment 7\n\n"
        "Simple calculation cell:\n\n"
        "```python\n"
        "x = 80 / 20\n"
        "print(f'ratio={x}')\n"
        "```\n"
    )
    res = compile_studio_ipynb(
        session_id=sid,
        course_name="Data Science Lab",
        title="Assignment_7_26mda017",
        draft_markdown=nb_markdown,
        execute=True,
    )
    assert res["status"] == "completed"
    assert res["ipynb_filename"] == "Assignment_7_26mda017.ipynb"
    assert res["download_ipynb_url"] == f"/api/course/assignment/{sid}/download/ipynb"
    assert res["notebook_json"]["nbformat"] == 4
    assert res["code_cell_count"] == 1
    code_cells = [c for c in res["notebook_json"]["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) == 1
    outputs_text = "".join("".join(o.get("text", [])) for o in code_cells[0].get("outputs", []))
    assert "ratio=4.0" in outputs_text

    # Verify API endpoint works as well
    api_resp = client.post(
        f"/api/course/Data%20Science%20Lab/assignments/studio/{sid}/compile-ipynb",
        json={"title": "Assignment_7_26mda017", "draft_markdown": nb_markdown, "execute": True},
    )
    assert api_resp.status_code == 200
    assert api_resp.json()["ipynb_filename"] == "Assignment_7_26mda017.ipynb"


def test_studio_chat_refinement_preserves_dialogue_context(monkeypatch):
    from backend.assignment_studio_service import refine_existing_draft

    captured_prompts = []

    def mock_llm_capture(*args, **kwargs):
        captured_prompts.append({
            "system_prompt": kwargs.get("system_prompt", ""),
            "user_prompt": kwargs.get("user_prompt", "")
        })
        return (
            "<explanation>\n"
            "I have updated the research plan for Dr. Manjunath by adding a bi-weekly communication cadence "
            "and removing all Python code and mathematical formulas.\n"
            "</explanation>\n\n"
            "<updated_draft>\n"
            "# M.Tech Research Plan (Advisor: Dr. Manjunath)\n\n"
            "## 1. Scope & Timeline\n"
            "This 4-semester project begins with exploratory formulation.\n\n"
            "## 2. Mentor Cadence\n"
            "Bi-weekly progress reviews with Dr. Manjunath.\n"
            "</updated_draft>"
        )

    monkeypatch.setattr("backend.assignment_studio_service._call_studio_llm", mock_llm_capture)

    chat_history = [
        {"role": "user", "content": "mentor: Dr. Manjunath, dataset: MIMIC-IV"},
        {"role": "assistant", "content": "Acknowledged mentor Dr. Manjunath and MIMIC-IV dataset."},
        {"role": "user", "content": "this is a 4-semester project, no code or math formulas required."}
    ]

    current_draft = "# Initial Draft\nSome preliminary text."
    user_feedback = "you have not added the communication cadence with mentor"

    updated_draft, explanation = refine_existing_draft(
        course_name="Introduction to Research",
        current_draft=current_draft,
        user_feedback=user_feedback,
        course_context="Course Live Session 3: Mentor meetings",
        chat_history=chat_history
    )

    # Assert dialogue context was passed into user_prompt
    assert len(captured_prompts) == 1
    passed_prompt = captured_prompts[0]["user_prompt"]
    assert "Dr. Manjunath" in passed_prompt
    assert "4-semester project" in passed_prompt
    assert "communication cadence" in passed_prompt

    # Assert tags were correctly extracted
    assert "Dr. Manjunath" in updated_draft
    assert "Bi-weekly progress reviews" in updated_draft
    assert "I have updated the research plan for Dr. Manjunath" in explanation


def test_refresh_available_models_filters_and_syncs(monkeypatch):
    from backend.llm_router import LLMRouter

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    def fake_get(url, headers=None, timeout=10):
        if "generativelanguage.googleapis.com" in url:
            return FakeResp(200, {
                "models": [
                    {
                        "name": "models/gemini-3.8-flash",
                        "displayName": "Gemini 3.8 Flash",
                        "supportedGenerationMethods": ["generateContent"],
                        "inputTokenLimit": 1048576,
                    },
                    {
                        "name": "models/gemini-4-hydrogen",
                        "displayName": "Gemini 4 Hydrogen",
                        "supportedGenerationMethods": ["generateContent"],
                        "inputTokenLimit": 1048576,
                    },
                    {
                        "name": "models/lyria-3.5",
                        "displayName": "Lyria 3.5",
                        "supportedGenerationMethods": ["generateContent"],
                        "inputTokenLimit": 1048576,
                    },
                    {
                        "name": "models/gemini-3-pro-image",
                        "displayName": "Nano Banana Pro",
                        "supportedGenerationMethods": ["generateContent"],
                        "inputTokenLimit": 131072,
                    },
                ]
            })
        if "api.groq.com" in url:
            return FakeResp(200, {
                "data": [
                    {"id": "openai/gpt-oss-120b", "active": True, "context_window": 131072},
                    {"id": "canopylabs/orpheus-v1-english", "active": True, "context_window": 4000},
                    {"id": "meta-llama/llama-prompt-guard-2-22m", "active": True, "context_window": 512},
                ]
            })
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("backend.llm_router.requests.get", fake_get)
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)

    router = LLMRouter()
    models = router.sync_available_models_to_redis()
    ids = [m["id"] for m in models]

    assert "gemini-3.8-flash" in ids
    assert "gemini-4-hydrogen" in ids
    assert "openai/gpt-oss-120b" in ids
    assert "lyria-3.5" not in ids
    assert "gemini-3-pro-image" not in ids
    assert "canopylabs/orpheus-v1-english" not in ids
    assert "meta-llama/llama-prompt-guard-2-22m" not in ids
    # Stale default Groq models not in live response should be pruned
    assert "openai/gpt-oss-20b" not in ids

    h_model = next(m for m in models if m["id"] == "gemini-4-hydrogen")
    assert h_model["displayName"] == "Gemini 4 Hydrogen (Recommended)"
    assert h_model["isRecommended"] is True


def test_available_models_refresh_endpoints(monkeypatch):
    refreshed_list = [
        {
            "id": "gemini-3.8-flash",
            "displayName": "Gemini 3.8 Flash (Recommended)",
            "provider": "Google Gemini",
            "contextWindow": 1048576,
            "isRecommended": True,
            "supportsJson": True,
            "priority": 0,
        },
        {
            "id": "gemini-4-hydrogen",
            "displayName": "Gemini 4 Hydrogen",
            "provider": "Google Gemini",
            "contextWindow": 1048576,
            "isRecommended": False,
            "supportsJson": True,
            "priority": 1,
        },
    ]

    with patch("backend.llm_router.llm_router.sync_available_models_to_redis", return_value=refreshed_list) as mock_sync:
        resp_get = client.get("/api/llm/available-models?refresh=true")
        assert resp_get.status_code == 200
        assert resp_get.json()["refreshed"] is True
        assert [m["id"] for m in resp_get.json()["models"]] == ["gemini-3.8-flash", "gemini-4-hydrogen"]

        resp_post = client.post("/api/llm/available-models/refresh")
        assert resp_post.status_code == 200
        assert resp_post.json()["refreshed"] is True
        assert resp_post.json()["recommended_model"] == "gemini-3.8-flash"
        assert mock_sync.call_count == 2


def test_studio_content_verification_and_citation_audit(monkeypatch):
    from backend.studio_verification_service import (
        parse_inline_citations,
        parse_references_section,
        reconcile_citations,
        verify_draft_content,
    )

    sample_md = (
        "# How to Use Different GenAI Tools for Research\n\n"
        "Drawing on systematic frameworks (Booth et al., 2016; Kitchenham, 2004), "
        "recent attention architectures (Vaswani et al., 2017) enable literature synthesis. "
        "See also [Live session -3, 12:40].\n\n"
        "## References\n"
        "1. Vaswani, A., Shazeer, N., Parmar, N., Uszkoreit, J., Jones, L., Gomez, A. N., & Polosukhin, I. (2017). "
        "Attention is all you need. Advances in Neural Information Processing Systems, 10.48550/arXiv.1706.03762.\n"
        "2. FakeAuthor, Z. (2099). Completely Fabricated Study on Quantum Broccoli. Fake Journal.\n"
    )

    inline = parse_inline_citations(sample_md)
    inline_pairs = {(c["author_hint"], c["year"]) for c in inline if c["type"] == "author_year"}
    assert ("Booth", "2016") in inline_pairs
    assert ("Kitchenham", "2004") in inline_pairs
    assert ("Vaswani", "2017") in inline_pairs

    refs = parse_references_section(sample_md)
    assert len(refs) == 2
    assert refs[0]["doi"].lower() == "10.48550/arxiv.1706.03762"

    orphans, unused = reconcile_citations(inline, refs)
    orphan_authors = {o["author_hint"] for o in orphans}
    assert "Booth" in orphan_authors
    assert "Kitchenham" in orphan_authors
    assert len(unused) == 1 and unused[0]["author_hint"] == "FakeAuthor"

    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    def fake_get(url, params=None, headers=None, timeout=5.0):
        if "10.48550/arxiv.1706.03762" in url:
            return FakeResp(200, {
                "message": {
                    "title": ["Attention Is All You Need"],
                    "author": [{"given": "Ashish", "family": "Vaswani"}],
                    "issued": {"date-parts": [[2017]]},
                    "abstract": "We propose a new simple network architecture, the Transformer.",
                }
            })
        return FakeResp(200, {"message": {"items": []}, "results": []})

    monkeypatch.setattr("backend.studio_verification_service.requests.get", fake_get)
    monkeypatch.setattr(
        "backend.assignment_studio_service._call_studio_llm",
        lambda **kwargs: (
            '{"claims": ['
            '{"claim": "Attention architectures (Vaswani et al., 2017) enable synthesis.", "verdict": "verified_literature", "evidence": "Confirmed via Crossref DOI.", "suggested_fix": ""},'
            '{"claim": "Booth et al. (2016) and Kitchenham (2004) cited without bibliography entry.", "verdict": "needs_review", "evidence": "Missing from ## References.", "suggested_fix": "Add verified entries to ## References."}'
            ']}'
        ),
    )

    report = verify_draft_content(
        course_name="1.8 Introduction to Research",
        title="How to Use Different GenAI Tools for Research",
        draft_markdown=sample_md,
        course_context="Research exploration frameworks and systematic literature reviews.",
        include_llm_critic=True,
    )

    assert report["overall_status"] == "issues_found"
    assert report["summary"]["verified_references_count"] == 1
    assert report["summary"]["unverified_references_count"] == 1
    assert report["summary"]["orphan_citations_count"] == 2
    assert report["summary"]["flagged_claims_count"] == 1
    assert any(i["category"] == "internal_timestamp" for i in report["structural_issues"])

    # Also test endpoint /verify (seed studio session for ownership check)
    db_manager.create_assignment(
        assignment_id="asgn_studio_verify",
        course_name="1.8 Introduction to Research",
        user_email="student@iiitdwd.ac.in",
        title="Verify Test",
        source_filename="verify.md",
        source_blob_name="courses/research/verify.md",
        status="drafting",
    )
    resp = client.post(
        "/api/course/1.8%20Introduction%20to%20Research/assignments/studio/asgn_studio_verify/verify",
        json={"draft_markdown": sample_md, "include_llm_critic": True},
    )
    assert resp.status_code == 200
    assert resp.json()["overall_status"] == "issues_found"
    assert resp.json()["summary"]["verified_references_count"] == 1


def test_academic_html_does_not_inject_hardcoded_sepsis_references():
    from backend.assignment_studio_service import render_academic_document_to_html

    md = "# Attention in GenAI Research\n\n## Overview\nModern attention tools help literature search.\n"
    html_out = render_academic_document_to_html(md, "Research", "Attention in GenAI Research")
    assert "MIMIC-IV" not in html_out
    assert "Sepsis-3" not in html_out


def test_assignment_generation_flow_emits_structured_logs(caplog, mock_llm_responses):
    import logging
    from backend.assignment_studio_service import verify_studio_session_draft

    with caplog.at_level(logging.INFO, logger="lecturescribe"):
        init_res = start_studio_session(
            course_name="Deep Learning Systems",
            user_email="student@iiitdwd.ac.in",
            role="student",
            prompt="Compare Bahdanau and Luong attention.",
            title="Attention Study",
        )
        sid = init_res["session_id"]
        studio_chat_turn(sid, "Deep Learning Systems", "Generate First Draft", action="generate_draft")
        studio_chat_turn(sid, "Deep Learning Systems", "Refine the derivation.")
        verify_studio_session_draft(sid, "Deep Learning Systems", include_llm_critic=False)
        compile_studio_pdf(sid, "Deep Learning Systems", title="Attention Study")

    log_text = caplog.text
    for tag in ("[Studio Start]", "[Studio Knowledge]", "[Studio Chat]", "[Studio Draft]", "[Studio Refine]", "[Studio Verify]", "[Studio PDF]"):
        assert tag in log_text


def test_assignment_recommended_model_override_and_cooldown_failover(monkeypatch):
    from backend.llm_router import LLMRouter, TaskType

    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    router = LLMRouter()

    # Default picks Gemini 4 Hydrogen first for assignments
    assert router.get_recommended_assignment_model() == "gemini-4-hydrogen"
    cands = router.get_candidate_models(TaskType.ASSIGNMENT, est_tokens=1000)
    if cands:
        assert cands[0].name == "gemini-4-hydrogen"

    # Env override takes precedence when available
    monkeypatch.setenv("ASSIGNMENT_RECOMMENDED_MODEL", "gemini-3.8-flash")
    assert router.get_recommended_assignment_model() == "gemini-3.8-flash"

    # Cooldown on override falls back to next healthy model in preference chain
    router.record_error("gemini-3.8-flash", status_code=429, error_msg="quota")
    assert router.get_recommended_assignment_model() == "gemini-4-hydrogen"


def test_prompts_forbid_course_name_and_verify_apa_references(monkeypatch):
    from backend.assignment_studio_service import generate_first_draft
    from backend.studio_verification_service import parse_references_section, _detect_structural_issues

    captured = {}

    def fake_llm(**kwargs):
        captured["system_prompt"] = kwargs.get("system_prompt", "")
        return "# Draft\n\nClean content."

    monkeypatch.setattr("backend.assignment_studio_service._call_studio_llm", fake_llm)
    monkeypatch.setattr(
        "backend.studio_verification_service.gather_verified_literature_context",
        lambda *a, **kw: {"papers": [], "formatted_context": ""},
    )

    generate_first_draft(
        course_name="1.8 Introduction to Research",
        title="How to Use GenAI Tools",
        problem_statement="Write an academic guide.",
        chat_history=[],
        course_context="",
    )
    assert "NEVER mention the course name" in captured["system_prompt"]

    # Unnumbered APA references separated by newlines/blank lines
    apa_md = (
        "# Paper\n\n"
        "Grounded in 1.8 Introduction to Research.\n\n"
        "## References\n\n"
        "Chiu, T. K. F. (2023). The impact of Generative AI. https://doi.org/10.1080/10494820.2023.2253861\n"
        "Heil, J., Ifenthaler, D. (2025). Individual AI competence. https://doi.org/10.1186/s40561-025-00395-0\n"
    )
    refs = parse_references_section(apa_md)
    assert len(refs) == 2
    assert refs[0]["author_hint"] == "Chiu"
    assert refs[1]["author_hint"] == "Heil"

    issues = _detect_structural_issues(apa_md, course_name="1.8 Introduction to Research")
    assert any(i["category"] == "course_self_reference" for i in issues)


def test_session_knowledge_cached_across_turns_and_messages_have_ids(monkeypatch):
    """start_studio_session caches course knowledge once and attaches message_id to both user and AI turns."""
    import backend.assignment_studio_service as studio_svc

    studio_svc._STUDIO_SESSION_CTX_CACHE.clear()
    gather_calls = []

    def fake_gather(course, query, user_email=None, top_cues=6):
        gather_calls.append((course, top_cues))
        return {
            "cues": [],
            "summaries": [],
            "slides": [],
            "citations": [{"video_title": "Lecture 1", "timestamp": "04:10"}],
            "formatted_context": "### Course: Speech & NLP\nHMMs and Viterbi decoding.",
        }

    monkeypatch.setattr(studio_svc, "gather_course_knowledge", fake_gather)
    monkeypatch.setattr(studio_svc, "_call_studio_llm", lambda **kw: "Great scope! Here is a proposed outline.")

    started = studio_svc.start_studio_session(
        course_name="Speech and NLP",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Compare HMMs and Transformers for ASR.",
        title="ASR Comparison",
    )
    sid = started["session_id"]
    assert len(gather_calls) == 1
    assert gather_calls[0][1] == 12
    assert len(started["chat_history"]) == 2
    assert started["chat_history"][0]["message_id"].startswith("msg_")
    assert started["chat_history"][1]["message_id"].startswith("msg_")

    # Subsequent chat turn must reuse session cache (no second gather_course_knowledge call)
    turn = studio_svc.studio_chat_turn(
        session_id=sid,
        course_name="Speech and NLP",
        user_message="Let's focus on acoustic modeling first.",
        user_email="student@iiitdwd.ac.in",
    )
    assert len(gather_calls) == 1
    assert turn["chat_history"][-2]["message_id"].startswith("msg_")
    assert turn["chat_history"][-1]["message_id"].startswith("msg_")


def test_negation_safe_draft_intent_and_conceptual_qa_preserves_draft(monkeypatch):
    """Negated phrases don't trigger drafting, and conceptual Q&A after a draft exists leaves draft untouched."""
    import backend.assignment_studio_service as studio_svc

    assert studio_svc.is_draft_generation_intent("Don't proceed with drafting yet, let's adjust section 2") is False
    assert studio_svc.is_draft_generation_intent("Not ready to draft, wait to write until we add metrics") is False
    assert studio_svc.is_draft_generation_intent("Looks good, generate the first draft") is True

    original_draft = "# Existing Draft\n\n## Methodology\nWe minimize KL divergence."
    sid = "asgn_qa_preserve_1"
    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda _id: {
            "assignment_id": sid,
            "course_name": "NLP-101",
            "title": "KL Analysis",
            "problem_statement": "Analyze KL divergence",
            "draft_markdown": original_draft,
            "chat_history": [],
            "citations": [],
            "status": "drafting",
        },
    )
    monkeypatch.setattr(db_manager, "update_studio_session", lambda **kw: kw)
    studio_svc._set_session_knowledge_cache(sid, {"formatted_context": "Lecture 2: KL divergence", "citations": []})
    monkeypatch.setattr(studio_svc, "_call_studio_llm", lambda **kw: "KL divergence measures distributional shift.")

    res = studio_svc.studio_chat_turn(
        session_id=sid,
        course_name="NLP-101",
        user_message="Why did you use KL divergence here?",
    )
    assert res["draft_markdown"] == original_draft
    assert "distributional shift" in res["reply"]


def test_offline_fallback_sentinel_never_leaks_and_ai_cliche_linter(monkeypatch):
    """Offline fallback sentinel is sanitized in start/discussion, cache invalidates cleanly, and AI-cliché linter flags overuse."""
    import backend.assignment_studio_service as studio_svc
    from backend.studio_verification_service import run_constraint_verifier

    # 1. Offline fallback sentinel never leaks in start_studio_session
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda *a, **kw: {"cues": [], "summaries": [], "slides": [], "citations": [], "formatted_context": "ctx"})
    monkeypatch.setattr(studio_svc, "_call_studio_llm", lambda **kw: "__STUDIO_OFFLINE_FALLBACK__: raw sentinel")
    started = studio_svc.start_studio_session(
        course_name="AI-101",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Explain attention.",
        title="Attention",
    )
    assert "__STUDIO_OFFLINE_FALLBACK__" not in started["chat_history"][1]["content"]

    # 2. invalidate_course_static_knowledge clears cached entry
    studio_svc._STUDIO_COURSE_STATIC_CACHE["ai-101"] = (9999999999.0, {"summaries": []})
    studio_svc.invalidate_course_static_knowledge("AI 101")
    assert "ai-101" not in studio_svc._STUDIO_COURSE_STATIC_CACHE

    # 3. AI-cliché linter flags overuse
    cliche_draft = (
        "# Overview\n\nIn today's rapidly evolving world, we delve into a multifaceted, "
        "comprehensive framework that plays a pivotal role in this tapestry."
    )
    issues = run_constraint_verifier(cliche_draft, chat_history=[])
    assert any(i.get("type") == "ai_style_warning" for i in issues)


def test_working_memory_preserves_turn_1_constraints_after_25_turns():
    """Working memory keeps turn-1 constraints pinned even after 25+ turns while bounding recent window."""
    from backend.assignment_studio_service import _format_working_memory_dialogue

    long_history = [
        {"role": "user", "content": "Strictly no python code and format in IEEE style for advisor Dr. Rao."},
        {"role": "assistant", "content": "Understood, IEEE style with no Python code."},
    ]
    for i in range(24):
        long_history.append({"role": "user", "content": f"Follow-up question {i}"})
        long_history.append({"role": "assistant", "content": f"Answer {i} " + ("detail " * 80)})

    wm = _format_working_memory_dialogue(long_history, recent_window=6)
    assert "PINNED USER CONSTRAINTS" in wm
    assert "no python code" in wm.lower()
    assert "EARLIER CONVERSATION DIGEST" in wm
    assert "RECENT VERBATIM DIALOGUE" in wm
    assert "Follow-up question 23" in wm
    assert len(wm) < 4000


def test_studio_start_with_files_optional_prompt_and_samples(mock_llm_responses, monkeypatch):
    """Studio starts with empty prompt when Question + Sample PDFs are uploaded and persists them in workspace."""
    from backend import slide_parser, colab_kernel_service

    def fake_parse_slide(raw_bytes, filename="doc.pdf"):
        text = raw_bytes.decode("utf-8", errors="ignore")
        return [{"slide_number": 1, "title": filename, "text": text}]

    monkeypatch.setattr(slide_parser, "parse_slide_document", fake_parse_slide)
    monkeypatch.setattr(colab_kernel_service, "upload_session_file", lambda sid, c, fn, b: {"filename": fn, "size_bytes": len(b)})
    uploaded_names = []

    def tracking_upload(sid, c, fn, b):
        uploaded_names.append(fn)
        return {"filename": fn, "size_bytes": len(b)}

    monkeypatch.setattr(colab_kernel_service, "upload_session_file", tracking_upload)
    monkeypatch.setattr(
        colab_kernel_service,
        "list_session_files",
        lambda sid, c="": [{"filename": fn, "size_bytes": 64} for fn in uploaded_names],
    )

    resp = client.post(
        "/api/course/NLP-101/assignments/studio/start-with-files",
        files=[
            ("question_files", ("hw1_questions.pdf", b"%PDF-1.4 Question 1: Derive Viterbi algorithm.", "application/pdf")),
            ("question_files", ("hw1_rubric.pdf", b"%PDF-1.4 Rubric: 50% derivation, 50% analysis.", "application/pdf")),
            ("sample_files", ("sample_solution.pdf", b"%PDF-1.4 Sample Answer Format: Abstract, Derivation, Results.", "application/pdf")),
        ],
        data={"prompt": ""},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert body["title"] == "hw1 questions"
    assert len(body["workspace_files"]) == 3
    assert set(uploaded_names) == {"hw1_questions.pdf", "hw1_rubric.pdf", "sample_solution.pdf"}

    user_msg = body["chat_history"][0]["content"]
    assert "hw1_questions.pdf" in user_msg
    assert "sample_solution.pdf" in user_msg
    assert "Derive Viterbi algorithm" not in user_msg  # concise chat bubble

    rec = db_manager.get_assignment_by_id(body["session_id"])
    assert "### Question / Assignment Document(s)" in rec["problem_statement"]
    assert "### Sample / Reference Document(s)" in rec["problem_statement"]
    assert "Derive Viterbi algorithm" in rec["problem_statement"]
    assert "Sample Answer Format" in rec["problem_statement"]


def test_studio_start_with_files_validation_errors(mock_llm_responses):
    """Rejects empty prompt + no files, non-PDF files, and >10 PDFs with 400."""
    # 1. Empty prompt and no files
    r_empty = client.post(
        "/api/course/NLP-101/assignments/studio/start-with-files",
        data={"prompt": "   "},
    )
    assert r_empty.status_code == 400

    # 2. Non-PDF file rejected
    r_bad_ext = client.post(
        "/api/course/NLP-101/assignments/studio/start-with-files",
        files=[("question_files", ("notes.txt", b"Plain text not a PDF", "text/plain"))],
    )
    assert r_bad_ext.status_code == 400

    # 3. More than 10 PDFs rejected
    too_many = [
        ("question_files", (f"q{i}.pdf", b"%PDF-1.4 sample content bytes", "application/pdf"))
        for i in range(11)
    ]
    r_too_many = client.post(
        "/api/course/NLP-101/assignments/studio/start-with-files",
        files=too_many,
    )
    assert r_too_many.status_code == 400


def test_working_memory_preserves_multi_option_copilot_suggestions():
    """Latest Co-Pilot turn keeps multi-option suggestions intact beyond 400 chars (regression for 1848440d)."""
    from backend.assignment_studio_service import _format_working_memory_dialogue

    suggestions_reply = (
        "Here are 3 SNLP project ideas:\n\n"
        + "### 1. Voice-Enabled Lecture Summarizer\n" + ("Details about option one. " * 25) + "\n\n"
        + "### 2. Multilingual Intent Classifier\n" + ("Details about option two. " * 25) + "\n\n"
        + "### 3. Clinical Speech-to-SOAP Note Extractor\n" + ("Details about option three. " * 15)
    )
    history = [
        {"role": "user", "content": "Suggest some real-world SNLP problems."},
        {"role": "assistant", "content": suggestions_reply},
        {"role": "user", "content": "i like the 3rd suggestion"},
    ]
    wm = _format_working_memory_dialogue(history, recent_window=6)
    assert "### 1. Voice-Enabled Lecture Summarizer" in wm
    assert "### 3. Clinical Speech-to-SOAP Note Extractor" in wm
    assert "i like the 3rd suggestion" in wm


def test_studio_chat_rewind_to_index_truncates_db_history_and_validates(mock_llm_responses):
    """Retrying an earlier turn via rewind_to_index rewinds DB chat_history cleanly and rejects negative index."""
    init_res = start_studio_session(
        course_name="NLP-101",
        user_email="student@iiitdwd.ac.in",
        role="student",
        prompt="Initial prompt.",
    )
    sid = init_res["session_id"]

    # Add Turn 2 (user + assistant) -> 4 messages total
    r1 = client.post(f"/api/course/NLP-101/assignments/studio/{sid}/chat", json={"message": "Second question"})
    assert r1.status_code == 200
    assert len(r1.json()["chat_history"]) == 4

    # Add Turn 3 (user + assistant) -> 6 messages total
    r2 = client.post(f"/api/course/NLP-101/assignments/studio/{sid}/chat", json={"message": "Third question"})
    assert r2.status_code == 200
    assert len(r2.json()["chat_history"]) == 6

    # Rewind to index 2 (Second question) and retry -> should have 4 messages total (0,1 + retried 2,3)
    r_retry = client.post(
        f"/api/course/NLP-101/assignments/studio/{sid}/chat",
        json={"message": "Second question", "rewind_to_index": 2},
    )
    assert r_retry.status_code == 200
    body = r_retry.json()
    assert len(body["chat_history"]) == 4
    assert body["chat_history"][2]["content"] == "Second question"

    # Negative rewind_to_index rejected by Pydantic validation (422)
    r_neg = client.post(
        f"/api/course/NLP-101/assignments/studio/{sid}/chat",
        json={"message": "Invalid", "rewind_to_index": -1},
    )
    assert r_neg.status_code == 422





