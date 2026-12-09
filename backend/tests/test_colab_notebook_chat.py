import json
import backend.assignment_studio_service as studio_svc
import backend.main as main_mod


def test_colab_notebook_chat_includes_history_outputs_and_parses_structured_actions(monkeypatch):
    captured_prompts = {}

    def fake_llm(system_prompt, user_prompt, **kwargs):
        captured_prompts["system"] = system_prompt
        captured_prompts["user"] = user_prompt
        return json.dumps({
            "reply": "Cell 1 failed with KeyError because the column is named `price_usd`. I proposed a fix and a plot cell.",
            "actions": [
                {
                    "type": "replace_cell",
                    "cell_index": 1,
                    "title": "Fix KeyError in Cell 2",
                    "content": "```python\ndf['price_usd'].describe()\n```",
                },
                {
                    "type": "insert_code",
                    "cell_index": None,
                    "title": "Plot distribution",
                    "content": "df['price_usd'].hist()",
                },
                {
                    "type": "insert_markdown",
                    "cell_index": None,
                    "title": "Interpretation note",
                    "content": "### Distribution Summary\nPrices are right-skewed.",
                },
            ],
        })

    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    monkeypatch.setattr(studio_svc, "_call_studio_llm", fake_llm)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {"context_text": "Lecture 3 covers skewed distributions."})
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "housing.csv columns: price_usd, sqft")

    cells = [
        {"cell_type": "markdown", "source": "# Housing Lab"},
        {
            "cell_type": "code",
            "source": "df['price'].describe()",
            "outputs": [{"output_type": "error", "ename": "KeyError", "evalue": "'price'", "traceback": ["KeyError: 'price'"]}],
        },
    ]
    history = [
        {"role": "user", "content": "Load housing.csv"},
        {"role": "assistant", "content": "Loaded housing.csv into df."},
    ]

    res = main_mod.colab_notebook_chat_endpoint(
        course_name="1-9-data-science-lab",
        session_id="asgn_studio_1",
        payload=main_mod.ColabNotebookChatRequest(
            message="Why did cell 2 fail and how do I fix it?",
            chat_history=history,
            cells=cells,
        ),
    )

    assert res["status"] == "success"
    assert "price_usd" in res["reply"]
    assert len(res["actions"]) == 3
    assert res["actions"][0]["type"] == "replace_cell"
    assert res["actions"][0]["cell_index"] == 1
    assert res["actions"][0]["content"] == "df['price_usd'].describe()"
    assert res["actions"][1]["type"] == "insert_code"
    assert res["actions"][2]["type"] == "insert_markdown"

    # Verify full context was passed to the LLM
    assert "Load housing.csv" in captured_prompts["user"]
    assert "KeyError" in captured_prompts["user"]
    assert "housing.csv columns: price_usd, sqft" in captured_prompts["user"]
    assert "Lecture 3 covers skewed distributions" in captured_prompts["user"]


def test_colab_notebook_chat_allows_conversational_answer_without_code(monkeypatch):
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda *a, **kw: json.dumps({
            "reply": "A negative $R^2$ means the model performs worse than predicting the mean of $y$.",
            "actions": [],
        }),
    )
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "No datasets uploaded.")

    res = studio_svc.colab_notebook_chat(
        session_id="s2",
        course_name="ML",
        message="Why is my R2 score negative?",
        chat_history=[],
        cells=[],
    )
    assert res["actions"] == []
    assert "negative" in res["reply"].lower()


def test_colab_notebook_chat_uses_fast_default_model_and_recovers_truncated_json(monkeypatch):
    seen_models = []

    def fake_truncated_llm(*a, **kw):
        seen_models.append(kw.get("preferred_model"))
        return '{"reply": "Here is your step-by-step Assignment 08 plan.", "actions": [{"type": "insert_code", "content": "x = np.linspace('

    monkeypatch.setattr(studio_svc, "_call_studio_llm", fake_truncated_llm)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "No datasets.")

    res = studio_svc.colab_notebook_chat(
        session_id="s_trunc",
        course_name="ML",
        message="Build Assignment 08",
        chat_history=[],
        cells=[],
    )
    assert seen_models == ["gemini-3.8-flash"]
    assert res["reply"] == "Here is your step-by-step Assignment 08 plan."
    assert not res["reply"].lstrip().startswith("{")


def test_kernel_env_strict_allowlist_blocks_all_secrets(monkeypatch, tmp_path):
    from backend.colab_kernel_service import _build_kernel_env

    monkeypatch.setenv("DATABASE_URL", "postgres://secret")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSecret123")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_Secret456")
    monkeypatch.setenv("CUSTOM_BRAND_NEW_SECRET", "top_secret_value")

    env = _build_kernel_env(str(tmp_path))
    assert "DATABASE_URL" not in env
    assert "GEMINI_API_KEY" not in env
    assert "GROQ_API_KEY" not in env
    assert "CUSTOM_BRAND_NEW_SECRET" not in env
    assert env["HOME"] == str(tmp_path)
    assert env["MPLBACKEND"] == "Agg"
    assert env["PYTHONUNBUFFERED"] == "1"


def test_colab_notebook_chat_caches_course_context_across_turns(monkeypatch):
    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    calls = []

    def fake_gather(course_name, query):
        calls.append((course_name, query))
        return {"context_text": "Cached Data Science Lab lecture context."}

    monkeypatch.setattr(studio_svc, "gather_course_knowledge", fake_gather)
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda *a, **kw: json.dumps({"reply": "Done.", "actions": []}),
    )
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "Dataset_CSV.csv: A, B, C")

    for msg in ("compute the mean for each variable", "now plot histograms", "summarize correlations"):
        res = studio_svc.colab_notebook_chat(
            session_id="s_cache_test",
            course_name="1.9 Data Science Lab Cache Test",
            message=msg,
            chat_history=[],
            cells=[],
        )
        assert res["status"] == "success"
        assert isinstance(res["response_time_ms"], int) and res["response_time_ms"] >= 1

    # gather_course_knowledge should be called only ONCE and served from cache on subsequent turns
    assert len(calls) == 1


def test_colab_notebook_chat_preserves_all_actions_for_multi_task_solutions(monkeypatch):
    # 7 tasks x 2 actions (markdown + code) + 2 extra = 16 actions (previously truncated at 12)
    many_actions = []
    for t in range(1, 9):
        many_actions.append({"type": "insert_markdown", "title": f"Task {t}", "content": f"### Task {t}"})
        many_actions.append({"type": "insert_code", "title": f"Task {t} Code", "content": f"print('Task {t}')"})

    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda *a, **kw: json.dumps({"reply": "All tasks ready.", "actions": many_actions}),
    )
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "No datasets.")

    res = studio_svc.colab_notebook_chat(
        session_id="s_multi_task",
        course_name="ML",
        message="Solve all 7 tasks",
        chat_history=[],
        cells=[],
    )
    assert res["status"] == "success"
    assert len(res["actions"]) == 16
    assert res["actions"][-1]["content"] == "print('Task 8')"


def test_colab_notebook_chat_marks_active_cell_and_preserves_insert_after(monkeypatch):
    seen_prompt = {}

    def fake_llm(system_prompt, user_prompt, **kwargs):
        seen_prompt["user"] = user_prompt
        return json.dumps({
            "reply": "Inserted imports at top, plot after cell 0, and clamped out-of-range anchor.",
            "actions": [
                {"type": "insert_code", "insert_after": -1, "title": "Top imports", "content": "import numpy as np"},
                {"type": "insert_markdown", "insert_after": 0, "title": "Plot heading", "content": "### Plot"},
                {"type": "insert_code", "insert_after": 99, "title": "Append fallback", "content": "print('end')"},
            ],
        })

    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    monkeypatch.setattr(studio_svc, "_call_studio_llm", fake_llm)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    import backend.colab_kernel_service as kernel_svc
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "No datasets.")

    cells = [
        {"cell_type": "code", "source": "x = 1"},
        {"cell_type": "code", "source": "y = 2"},
    ]
    res = main_mod.colab_notebook_chat_endpoint(
        course_name="1-2-ml",
        session_id="s_cell_aware",
        payload=main_mod.ColabNotebookChatRequest(
            message="Add imports at top and a plot after cell 0",
            chat_history=[],
            cells=cells,
            active_cell_index=1,
        ),
    )

    assert "--- Cell 1 (code) (CURRENTLY SELECTED) ---" in seen_prompt["user"]
    assert res["actions"][0]["insert_after"] == -1
    assert res["actions"][1]["insert_after"] == 0
    assert res["actions"][2]["insert_after"] is None



