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


def test_assignment_routing_demotes_flash_lite_below_reasoning_models():
    from backend.llm_router import LLMRouter, TaskType

    router = LLMRouter()
    ordered = [m.name for m in router.get_candidate_models(TaskType.ASSIGNMENT)]
    assert "gemini-flash-lite-latest" in ordered
    lite_idx = ordered.index("gemini-flash-lite-latest")
    for stronger in ("gemini-4-hydrogen", "gemini-4-carbon", "gemini-4-argon", "gemini-3.8-flash", "gemini-flash-latest", "openai/gpt-oss-120b"):
        if stronger in ordered:
            assert ordered.index(stronger) < lite_idx, f"Expected {stronger} before gemini-flash-lite-latest: {ordered}"


def test_kernel_environment_context_reports_cpu_and_gpu_hardware(monkeypatch):
    import os
    import backend.colab_kernel_service as kernel_svc

    monkeypatch.setattr(os.path, "exists", lambda p: False if p in ("/dev/nvidia0", "/dev/dxg") else True)
    cpu_ctx = kernel_svc.get_kernel_environment_context()
    assert "Hardware: CPU-only" in cpu_ctx
    assert "freeze early layers" in cpu_ctx

    monkeypatch.setattr(os.path, "exists", lambda p: True if p == "/dev/nvidia0" else os.path.lexists(p))
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    gpu_ctx = kernel_svc.get_kernel_environment_context()
    assert "Hardware: NVIDIA GPU detected" in gpu_ctx


def test_colab_notebook_chat_rubric_self_audit_repairs_missing_requirements(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    import backend.colab_kernel_service as kernel_svc

    call_count = {"n": 0}

    def fake_llm(system_prompt, user_prompt, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return json.dumps({
                "reply": "Implemented Custom CNN + ResNet18 with class weights and Grad-CAM confidence scores.",
                "actions": [
                    {"type": "insert_code", "insert_after": None, "title": "Train", "content": "criterion = nn.CrossEntropyLoss()"},
                    {"type": "insert_code", "insert_after": None, "title": "GradCAM", "content": "plt.title(f'Pred: {pred_class}')"},
                ],
            })
        assert "Rubric Auditor" in system_prompt
        return json.dumps({
            "needs_repair": True,
            "gaps": ["Class weights not passed to CrossEntropyLoss", "Grad-CAM missing softmax confidence score"],
            "patches": [
                {
                    "op": "replace_action",
                    "action_index": 0,
                    "title": "Train with Class Weights",
                    "content": "criterion = nn.CrossEntropyLoss(weight=class_weights)",
                },
                {
                    "op": "append_code",
                    "action_index": None,
                    "title": "Model Comparison Plots",
                    "content": "print('Side-by-side comparison table')",
                },
            ],
        })

    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    monkeypatch.setattr(studio_svc, "_call_studio_llm", fake_llm)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "No datasets.")

    long_brief = (
        "Case Study Assignment 1: Deep Learning for Dermascope Image Classification using DermaMNIST. "
        "Tasks: Explore dataset, implement two CNNs (Custom CNN and Pretrained ResNet18), address class imbalance, "
        "compute Accuracy, Precision, Recall, F1, Confusion Matrix, multiclass AUC, compare both models, "
        "and visualize Grad-CAM heatmaps with predictions and confidence scores. "
    ) * 4

    res = studio_svc.colab_notebook_chat(
        session_id="s_audit_test",
        course_name="AI in Healthcare",
        message="implement the above request",
        chat_history=[{"role": "user", "content": long_brief}],
        cells=[],
    )

    assert call_count["n"] == 2
    assert res["actions"][0]["title"] == "Train with Class Weights"
    assert "weight=class_weights" in res["actions"][0]["content"]
    assert len(res["actions"]) == 3
    assert res["actions"][2]["title"] == "Model Comparison Plots"


def test_assignment_telemetry_demotes_429_exhausted_models_and_smart_cooldowns(monkeypatch):
    from backend.llm_router import LLMRouter, TaskType

    router = LLMRouter()
    monkeypatch.setattr(router, "_save_to_redis", lambda: None)
    monkeypatch.setattr(
        router,
        "_get_general_telemetry_snapshot",
        lambda: {
            "gemini-4-hydrogen": {"calls": 14, "success_rate": 0.78, "avg_latency_ms": 4200.0},
            "gemini-4-carbon": {"calls": 8, "success_rate": 0.0, "avg_latency_ms": None},
            "gemini-4-neon": {"calls": 8, "success_rate": 0.0, "avg_latency_ms": None},
            "openai/gpt-oss-120b": {"calls": 17, "success_rate": 0.94, "avg_latency_ms": 1800.0},
        },
    )

    ordered = [m.name for m in router.get_candidate_models(TaskType.ASSIGNMENT)]
    assert ordered[0] == "gemini-4-hydrogen"
    assert ordered.index("openai/gpt-oss-120b") < ordered.index("gemini-4-carbon")
    assert ordered.index("gemini-4-carbon") < ordered.index("gemini-flash-lite-latest")

    # Smart cooldown durations
    quota_cd = router.record_error(
        "gemini-4-carbon", 429, "You exceeded your current quota, please check your plan and billing details.", _skip_audit=True
    )
    burst_cd = router.record_error("gemini-4-hydrogen", 429, "Rate limit exceeded, retry shortly", _skip_audit=True)
    dep_cd = router.record_error("gemini-4-argon", 404, "This model is no longer available to new users", _skip_audit=True)
    assert quota_cd == 3600.0
    assert burst_cd == 60.0
    assert dep_cd == 86400.0


def test_resolve_session_pinned_model_repins_degraded_model(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    from backend.llm_router import ModelSpec

    monkeypatch.delenv("NOTEBOOK_AGENT_MODEL", raising=False)
    monkeypatch.delenv("NOTEBOOK_CHAT_MODEL", raising=False)
    monkeypatch.setattr(
        studio_svc.db_manager,
        "get_assignment_by_id",
        lambda sid: {"assignment_id": sid, "selected_model": "gemini-4-carbon"},
    )
    healthy_spec = ModelSpec(name="gemini-4-hydrogen", provider="gemini", context_window=1048576, tpm_limit=1000000)
    monkeypatch.setattr(studio_svc.llm_router, "get_candidate_models", lambda *a, **kw: [healthy_spec])
    monkeypatch.setattr(
        studio_svc.llm_router,
        "_get_general_telemetry_snapshot",
        lambda: {"gemini-4-carbon": {"calls": 8, "success_rate": 0.0, "avg_latency_ms": None}},
    )

    target, should_pin = studio_svc._resolve_session_pinned_model("s_degraded_pin", prompt_hint="build CNN")
    assert target == "gemini-4-hydrogen"
    assert should_pin is True


def test_colab_notebook_chat_persists_message_ids_and_rewinds_on_replace_history(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    import backend.colab_kernel_service as kernel_svc

    stored_history = [
        {"message_id": "msg_old1", "role": "user", "content": "first prompt"},
        {"message_id": "msg_old2", "role": "assistant", "content": "old bad reply"},
        {"message_id": "msg_old3", "role": "user", "content": "stale followup"},
    ]

    def fake_get_asgn(sid):
        return {"assignment_id": sid, "chat_history": list(stored_history)}

    def fake_update_session(assignment_id, **kw):
        if "chat_history" in kw and kw["chat_history"] is not None:
            stored_history[:] = list(kw["chat_history"])
        return {"assignment_id": assignment_id}

    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    monkeypatch.setattr(studio_svc.db_manager, "get_assignment_by_id", fake_get_asgn)
    monkeypatch.setattr(studio_svc.db_manager, "update_studio_session", fake_update_session)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    monkeypatch.setattr(kernel_svc, "rehydrate_session_files_from_gcs", lambda sid, c="": 0)
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: "")
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({"reply": "Fresh rewound answer.", "actions": []}),
    )

    res = studio_svc.colab_notebook_chat(
        session_id="s_rewind_test",
        course_name="Stats 101",
        message="first prompt",
        chat_history=[],
        cells=[],
        replace_history=True,
    )

    assert res["user_message_id"].startswith("msg_")
    assert res["assistant_message_id"].startswith("msg_")
    assert len(stored_history) == 2
    assert stored_history[0]["role"] == "user"
    assert stored_history[0]["message_id"] == res["user_message_id"]
    assert stored_history[1]["role"] == "assistant"
    assert stored_history[1]["message_id"] == res["assistant_message_id"]
    assert stored_history[1]["content"] == "Fresh rewound answer."


def test_workspace_pdf_simple_qa_stays_on_fast_model_without_rubric_escalation(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    import backend.colab_kernel_service as kernel_svc

    captured = []
    pdf_ctx = (
        "Workspace Files, Datasets & Documents Available:\n"
        "- `Assignment_10.pdf` (68887 bytes)\n\n"
        "#### Workspace Document Content: `Assignment_10.pdf`\n"
        "Assignment 10: Hypothesis Testing on hypothesis_testing_assignment.csv.\n"
        "Task 1a: Compute mean, median, and standard deviation.\n"
        "Task 2a: Plot histograms and Q-Q plots for A, D, E and C - B.\n"
        "Task 3a: One-sample Z-test on A with sigma=10.\n"
        "Task 4a: One-sample t-test on first 15 observations of A.\n"
        "Task 5a: Two-sample Z-test and independent t-test on D and E with Levene test.\n"
        "Task 6a: Paired t-test between B and C.\n"
        "Task 7a: Summarize all test statistics, p-values, and decisions in a table."
    )

    studio_svc._NOTEBOOK_COURSE_CTX_CACHE.clear()
    monkeypatch.delenv("NOTEBOOK_CHAT_MODEL", raising=False)
    monkeypatch.delenv("NOTEBOOK_AGENT_MODEL", raising=False)
    monkeypatch.setattr(studio_svc.db_manager, "get_assignment_by_id", lambda sid: None)
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)
    monkeypatch.setattr(studio_svc, "gather_course_knowledge", lambda c, q: {})
    monkeypatch.setattr(studio_svc.llm_router, "_get_general_telemetry_snapshot", lambda: {})
    monkeypatch.setattr(kernel_svc, "rehydrate_session_files_from_gcs", lambda sid, c="": 0)
    monkeypatch.setattr(kernel_svc, "get_dataset_schema_context", lambda sid: pdf_ctx)
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: captured.append(kw) or json.dumps({"reply": "Yes, I can read Assignment_10.pdf.", "actions": []}),
    )

    # 1. Raw user message + workspace PDF content are sent verbatim to thinking model without regex routing
    studio_svc.colab_notebook_chat(
        session_id="s_fast_qa",
        course_name="Stats 101",
        message="are you able to access the assignment",
        chat_history=[],
        cells=[],
    )
    assert captured[-1]["timeout"] == 75
    assert captured[-1]["thinking_budget"] == 1024
    assert "One-sample Z-test" in captured[-1]["user_prompt"]

    # 2. Discussion / solve requests use the same thinking-model path without regex escalation
    studio_svc.colab_notebook_chat(
        session_id="s_solve_pdf",
        course_name="Stats 101",
        message="do not generate code yet, let's discuss the uploaded pdf assignment",
        chat_history=[],
        cells=[],
    )
    assert captured[-1]["timeout"] == 75
    assert captured[-1]["thinking_budget"] == 1024
    assert "do not generate code yet" in captured[-1]["user_prompt"]






