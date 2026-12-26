import json
from backend import notebook_agent_service as agent_svc


def _parse_frames(gen):
    events = []
    for chunk in gen:
        for line in chunk.split("\n"):
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_agent_stream_discuss_mode_touches_zero_cells_and_streams_tokens(monkeypatch):
    kernel_called = []
    captured_planner_prompts = []

    monkeypatch.setattr(agent_svc, "rehydrate_session_files_from_gcs", lambda *a, **kw: 0)
    monkeypatch.setattr(agent_svc, "get_dataset_schema_context", lambda sid: "Dataset: theft.csv")
    monkeypatch.setattr(agent_svc, "get_kernel_environment_context", lambda: "Hardware: NVIDIA GPU detected")
    monkeypatch.setattr(agent_svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(agent_svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-4-hydrogen", False))
    monkeypatch.setattr(agent_svc.colab_kernel_manager, "execute_cell", lambda *a, **kw: kernel_called.append(True))

    import backend.assignment_studio_service as studio_svc
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)

    def fake_llm(system_prompt, user_prompt, **kwargs):
        captured_planner_prompts.append(user_prompt)
        if kwargs.get("model_out") is not None:
            kwargs["model_out"].append("gemini-4-hydrogen")
        return json.dumps({
            "mode": "discuss",
            "reply": "Before writing code, let's align on the train/val/test split and evaluation metric.",
            "groups": [],
        })

    monkeypatch.setattr(agent_svc, "_call_studio_llm", fake_llm)

    events = _parse_frames(
        agent_svc.stream_notebook_agent_run(
            session_id="nb_agent_discuss_1",
            course_name="ML Paradigms",
            message="Do not generate code yet, let's discuss the strategy first.",
            chat_history=[{"role": "user", "content": "We are working on theft detection."}],
            initial_cells=[],
        )
    )

    assert kernel_called == []
    assert "theft detection" in captured_planner_prompts[0]
    token_text = "".join(e["delta"] for e in events if e["type"] == "token")
    assert "train/val/test split" in token_text
    plan_done = [e["step"] for e in events if e["type"] == "step" and e["step"]["id"] == "plan" and e["step"]["status"] == "done"]
    assert plan_done and "mode=discuss" in plan_done[-1]["detail"]
    done_evts = [e for e in events if e["type"] == "done"]
    assert done_evts and done_evts[-1]["mode"] == "discuss"


def test_execute_and_verify_code_cell_runs_multimodal_plot_vision_repair(monkeypatch):
    exec_calls = []
    fake_png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk" + ("A" * 120)

    def fake_exec(sid, code, timeout_sec=120):
        exec_calls.append(code)
        return {
            "status": "ok",
            "execution_count": len(exec_calls),
            "outputs": [{"output_type": "display_data", "data": {"image/png": fake_png}}],
        }

    monkeypatch.setattr(agent_svc.colab_kernel_manager, "execute_cell", fake_exec)
    monkeypatch.setattr(
        agent_svc,
        "_inspect_plot_visual_quality",
        lambda pngs, code, cname, req_id, used: "Visual plot quality issue detected: x-axis tick labels overlap",
    )
    monkeypatch.setattr(
        agent_svc,
        "repair_failed_code_cell",
        lambda **kw: kw["failed_code"] + "\nplt.xticks(rotation=45)\nplt.tight_layout()",
    )

    cell_obj, repairs_used, diag = agent_svc.execute_and_verify_code_cell(
        session_id="nb_plot_1",
        course_name="DS101",
        code_src="import matplotlib.pyplot as plt\nplt.bar(['A','B'], [1,2])",
        full_brief="Plot class counts",
        ds_ctx="",
        cells_so_far=[],
        model_name="gemini-4-hydrogen",
        req_id="req_plot_1",
        used_models=[],
    )

    assert len(exec_calls) == 2
    assert repairs_used == 1
    assert diag is None
    assert "plt.tight_layout()" in "".join(cell_obj["source"])


def test_parse_llm_json_dict_preserves_python_escape_sequences_in_code():
    import ast

    raw_json = json.dumps({
        "cells": [
            {
                "cell_type": "code",
                "source": 'print("\\n=== Summary ===\\nMean:\\t", 1.5)\nmsg = "line1\\nline2"\n',
            }
        ]
    })
    parsed = agent_svc._parse_llm_json_dict(raw_json)
    code_src = parsed["cells"][0]["source"]
    # Must compile cleanly as valid Python with no unterminated string literal
    ast.parse(code_src)
    assert '\\n=== Summary ===\\n' in code_src


def test_planner_defaults_safely_to_discuss_when_json_fails_or_no_groups(monkeypatch):
    monkeypatch.setattr(agent_svc, "_call_studio_llm", lambda **kw: "Here is a plain conversational answer.")
    plan = agent_svc.plan_notebook_agent_turn(
        course_name="ML101",
        full_brief="What does p-value mean?",
        latest_message="What does p-value mean?",
        chat_history=[],
        ds_ctx="",
        existing_digest="",
        max_steps=4,
        model_name="gemini-helium",
        req_id="req_safe_discuss",
        used_models=[],
    )
    assert plan["mode"] == "discuss"
    assert plan["groups"] == []
    assert "plain conversational answer" in plan["reply"]


def test_agent_handles_clear_all_cells_and_redo_with_parallel_dag_waves(monkeypatch):
    restarted = []
    executed_order = []
    scaffolded_groups = []

    monkeypatch.setattr(agent_svc, "rehydrate_session_files_from_gcs", lambda *a, **kw: 0)
    monkeypatch.setattr(agent_svc, "get_dataset_schema_context", lambda sid: "Excel Workbook (3 sheet(s))")
    monkeypatch.setattr(agent_svc, "get_kernel_environment_context", lambda: "Hardware: GPU")
    monkeypatch.setattr(agent_svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(agent_svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-4-hydrogen", False))
    monkeypatch.setattr(agent_svc.colab_kernel_manager, "restart_kernel", lambda sid: restarted.append(sid))
    monkeypatch.setattr(agent_svc, "_persist_live_notebook", lambda sid, c: ({"cells": list(c)}, ""))
    import backend.assignment_studio_service as studio_svc
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)

    def fake_plan(**kwargs):
        return {
            "mode": "execute",
            "clear_existing_cells": True,
            "restart_kernel": True,
            "reply": "",
            "groups": [
                {"id": "step_1", "title": "Load 3 Excel Sheets", "depends_on": [], "goal": "Load sheets", "needs_written_explanation": False},
                {"id": "step_2", "title": "Normality Test", "depends_on": ["step_1"], "goal": "Shapiro", "needs_written_explanation": False},
                {"id": "step_3", "title": "One-way ANOVA", "depends_on": ["step_1"], "goal": "ANOVA", "needs_written_explanation": False},
            ],
        }

    def fake_scaffold(cname, group, *a, **kw):
        scaffolded_groups.append(group["id"])
        return [{"cell_type": "code", "source": f"print('{group['id']}')"}]

    def fake_exec(sid, code, timeout_sec=120):
        executed_order.append(code.strip())
        return {"status": "ok", "execution_count": len(executed_order), "outputs": [{"output_type": "stream", "text": code}]}

    monkeypatch.setattr(agent_svc, "plan_notebook_agent_turn", fake_plan)
    monkeypatch.setattr(agent_svc, "generate_group_scaffolding", fake_scaffold)
    monkeypatch.setattr(agent_svc.colab_kernel_manager, "execute_cell", fake_exec)
    monkeypatch.setattr(
        agent_svc,
        "_audit_generated_notebook",
        lambda **kw: {"passed": True, "summary": "All 3 tasks verified", "missing_items": [], "fix_goal": ""},
    )
    monkeypatch.setattr(agent_svc, "_synthesize_agent_chat_reply", lambda **kw: "Redid all 3 tasks cleanly from Cell #1.")

    events = _parse_frames(
        agent_svc.stream_notebook_agent_run(
            session_id="nb_redo_1",
            course_name="DS101",
            message="clear all cells and redo the assignment from scratch",
            initial_cells=[{"cell_type": "code", "source": "old_junk = 1"}],
        )
    )

    assert restarted == ["nb_redo_1"]
    assert executed_order[0] == "print('step_1')"
    assert set(executed_order[1:]) == {"print('step_2')", "print('step_3')"}
    assert set(scaffolded_groups) == {"step_1", "step_2", "step_3"}
    done_evt = [e for e in events if e["type"] == "done"][-1]
    assert len(done_evt["notebook_json"]["cells"]) == 3
    assert "Redid all 3 tasks" in done_evt["reply"]


def test_partition_execution_waves_handles_linear_parallel_and_cycles():
    waves = agent_svc._partition_execution_waves([
        {"id": "s1", "depends_on": []},
        {"id": "s2", "depends_on": ["s1"]},
        {"id": "s3", "depends_on": ["s1"]},
        {"id": "s4", "depends_on": ["s2", "s3"]},
    ])
    assert [[g["id"] for g in w] for w in waves] == [["s1"], ["s2", "s3"], ["s4"]]


def test_synthesize_grounded_explanations_discards_heading_only_stubs(monkeypatch):
    monkeypatch.setattr(
        agent_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "markdown_cells": [
                "### Task 2: Group Equality Testing",
                "## Only Header\n### Subheader",
                "### Task 2 Results\nKruskal-Wallis H = 24.1, p = 5.8e-6 across groups.",
            ]
        }),
    )
    cells = agent_svc.synthesize_grounded_explanations(
        course_name="1.9 Data Science Lab",
        group={"id": "g2", "title": "Task 2", "needs_written_explanation": True},
        full_brief="Compare groups.",
        step_executed_cells=[{"cell_type": "code", "source": ["print(24.1)"], "outputs": []}],
        model_name="gemini-3-flash-preview",
        req_id="req_stub_test",
        used_models=[],
    )
    assert len(cells) == 1
    assert "Kruskal-Wallis H = 24.1" in cells[0]


def test_generate_group_scaffolding_retries_with_fast_model_on_truncated_json(monkeypatch):
    calls = []

    def _fake_llm(**kw):
        calls.append({"preferred_model": kw.get("preferred_model"), "thinking_budget": kw.get("thinking_budget")})
        if len(calls) == 1:
            return '{"cells": [{"cell_type": "code", "source": "import pandas as pd'  # truncated JSON
        return json.dumps({"cells": [{"cell_type": "code", "source": "import pandas as pd\nprint('ok')"}]})

    monkeypatch.setattr(agent_svc, "_call_studio_llm", _fake_llm)
    cells = agent_svc.generate_group_scaffolding(
        course_name="1.9 Data Science Lab",
        group={"id": "step_1", "title": "Task 1"},
        full_brief="Load Excel and test normality.",
        ds_ctx="",
        course_ctx="",
        notebook_digest="",
        model_name="gemini-4-hydrogen",
        req_id="req_retry_1",
        used_models=[],
    )
    assert len(calls) == 2
    assert calls[0]["thinking_budget"] == 128
    assert calls[1]["preferred_model"] is None
    assert calls[1]["thinking_budget"] == 0
    assert len(cells) == 1
    assert "print('ok')" in cells[0]["source"]


def test_plan_notebook_agent_turn_retries_fast_when_primary_times_out(monkeypatch):
    calls = []

    def _fake_llm(**kw):
        calls.append({"preferred_model": kw.get("preferred_model"), "thinking_budget": kw.get("thinking_budget")})
        if len(calls) == 1:
            return ""  # simulated timeout/empty response
        return json.dumps({
            "mode": "execute",
            "clear_existing_cells": False,
            "restart_kernel": False,
            "reply": "",
            "groups": [{"id": "step_1", "title": "Fix Task 2", "goal": "Print full table", "depends_on": []}],
        })

    monkeypatch.setattr(agent_svc, "_call_studio_llm", _fake_llm)
    res = agent_svc.plan_notebook_agent_turn(
        course_name="1.9 Data Science Lab",
        full_brief="Fix Task 2",
        latest_message="Fix Task 2",
        chat_history=[],
        ds_ctx="",
        existing_digest="[Cell #0 | id=cell_1 (code)]\nprint(1)",
        max_steps=4,
        model_name="gemini-3-flash-preview",
        req_id="req_plan_retry",
        used_models=[],
    )
    assert len(calls) == 2
    assert calls[0]["thinking_budget"] == 256
    assert calls[1]["preferred_model"] is None
    assert calls[1]["thinking_budget"] == 0
    assert res["mode"] == "execute"
    assert res["groups"][0]["title"] == "Fix Task 2"


def test_plan_and_stream_block_unexpected_clear_existing_cells(monkeypatch):
    """Planner hallucinating clear_existing_cells=True or 'false' on a single-task request must NOT wipe other cells."""
    monkeypatch.setattr(
        agent_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "mode": "execute",
            "clear_existing_cells": True,
            "restart_kernel": True,
            "reply": "",
            "groups": [{"id": "step_1", "title": "Task 1: Data Loading and Normality Testing", "goal": "Load and test", "depends_on": []}],
        }),
    )
    res = agent_svc.plan_notebook_agent_turn(
        course_name="DS101",
        full_brief="Redo Task 1: Data Loading and Normality Testing",
        latest_message="Redo Task 1: Data Loading and Normality Testing",
        chat_history=[],
        ds_ctx="",
        existing_digest="[Cell #0 | id=c1 (markdown)]\n## 2a: Regression\n[Cell #1 | id=c2 (code)]\nprint(2)",
        max_steps=4,
        model_name="gemini-3-flash-preview",
        req_id="req_guard_1",
        used_models=[],
    )
    assert res["mode"] == "execute"
    assert res["clear_existing_cells"] is False

    # String "false" must also evaluate to False
    assert agent_svc._parse_strict_bool("false") is False
    assert agent_svc._parse_strict_bool("True") is True
    assert agent_svc._user_explicitly_requested_clear("do not clear existing cells, redo Task 1") is False
    assert agent_svc._user_explicitly_requested_clear("clear all cells and start over") is True

    # Defense-in-depth inside stream_notebook_agent_run: even if planner returns clear_existing_cells=True,
    # non-clear user request preserves existing cells.
    monkeypatch.setattr(agent_svc, "rehydrate_session_files_from_gcs", lambda *a, **kw: 0)
    monkeypatch.setattr(agent_svc, "get_dataset_schema_context", lambda sid: "")
    monkeypatch.setattr(agent_svc, "get_kernel_environment_context", lambda: "Hardware: CPU")
    monkeypatch.setattr(agent_svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(agent_svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-3-flash-preview", False))
    monkeypatch.setattr(agent_svc, "_persist_live_notebook", lambda sid, c: ({"cells": list(c)}, ""))
    import backend.assignment_studio_service as studio_svc
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)
    monkeypatch.setattr(
        agent_svc,
        "plan_notebook_agent_turn",
        lambda **kw: {
            "mode": "execute",
            "clear_existing_cells": True,
            "restart_kernel": True,
            "reply": "",
            "groups": [{"id": "step_1", "title": "Task 1: Data Loading and Normality Testing", "goal": "Load", "depends_on": []}],
        },
    )
    monkeypatch.setattr(
        agent_svc,
        "generate_group_scaffolding",
        lambda *a, **kw: [
            {"cell_type": "markdown", "source": "## 1a: Load Dataset and Run Normality Test"},
            {"cell_type": "code", "source": "x = 1\nprint(x)"},
        ],
    )
    monkeypatch.setattr(
        agent_svc.colab_kernel_manager,
        "execute_cell",
        lambda sid, code, timeout_sec=120: {"status": "ok", "execution_count": 1, "outputs": []},
    )
    monkeypatch.setattr(agent_svc, "_synthesize_agent_chat_reply", lambda **kw: "Added Task 1.")

    events = _parse_frames(
        agent_svc.stream_notebook_agent_run(
            session_id="nb_preserve_1",
            course_name="DS101",
            message="Update Task 1: Data Loading and Normality Testing",
            initial_cells=[
                {"id": "c_keep_1", "cell_type": "markdown", "source": "## 2a: Existing Analysis"},
                {"id": "c_keep_2", "cell_type": "code", "source": "y = 2"},
            ],
        )
    )
    done_evt = [e for e in events if e["type"] == "done"][-1]
    final_cells = done_evt["notebook_json"]["cells"]
    assert len(final_cells) == 4
    assert "".join(final_cells[0]["source"]).strip() == "## 2a: Existing Analysis"
    assert "".join(final_cells[1]["source"]).strip() == "y = 2"
    assert "## 1a: Load Dataset and Run Normality Test" in "".join(final_cells[2]["source"])


def test_plan_discuss_emits_llm_driven_actionable_changes_and_label(monkeypatch):
    monkeypatch.setattr(
        agent_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "mode": "discuss",
            "clear_existing_cells": False,
            "restart_kernel": False,
            "has_actionable_changes": True,
            "action_label": "Apply 3 Audit Fixes",
            "reply": "### Audit Report\n1. Fix ANOVA table.",
            "groups": [],
        }),
    )
    audit_res = agent_svc.plan_notebook_agent_turn(
        course_name="DS101",
        full_brief="Audit my notebook",
        latest_message="Audit my notebook",
        chat_history=[],
        ds_ctx="",
        existing_digest="[Cell #0 (code)]\nprint(1)",
        max_steps=4,
        model_name="gemini-3-flash-preview",
        req_id="req_audit_cta",
        used_models=[],
    )
    assert audit_res["mode"] == "discuss"
    assert audit_res["has_actionable_changes"] is True
    assert audit_res["action_label"] == "Apply 3 Audit Fixes"

    monkeypatch.setattr(
        agent_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "mode": "discuss",
            "clear_existing_cells": False,
            "restart_kernel": False,
            "has_actionable_changes": False,
            "action_label": "Should be ignored",
            "reply": "A p-value is the probability of observing a test statistic at least as extreme as the sample result.",
            "groups": [],
        }),
    )
    qa_res = agent_svc.plan_notebook_agent_turn(
        course_name="DS101",
        full_brief="What is a p-value?",
        latest_message="What is a p-value?",
        chat_history=[],
        ds_ctx="",
        existing_digest="[Cell #0 (code)]\nprint(1)",
        max_steps=4,
        model_name="gemini-3-flash-preview",
        req_id="req_qa_no_cta",
        used_models=[],
    )
    assert qa_res["mode"] == "discuss"
    assert qa_res["has_actionable_changes"] is False
    assert qa_res["action_label"] == ""


def test_in_loop_self_audit_gate_deterministic_checks_and_bounded_autofix(monkeypatch):
    # 1. Major-fix gate: quick single-cell tweak skips self-audit; major build triggers it
    assert agent_svc._should_run_in_loop_self_audit(
        groups=[{"id": "s1", "title": "Color tweak"}],
        full_brief="Change plot color to blue",
        added_cells=[{"cell_type": "code", "source": ["plt.plot([1,2], color='blue')"]}],
        clean_msg="Change plot color to blue",
    ) is False
    assert agent_svc._should_run_in_loop_self_audit(
        groups=[{"id": "s1", "title": "Task 1", "rubric_checks": ["Print all 6 features"]}],
        full_brief="Complete Task 1",
        added_cells=[{"cell_type": "code", "source": ["print(df)"]}],
        clean_msg="Complete Task 1",
    ) is True

    # 2. Deterministic pre-audit checks catch truncated pandas output & markdown placeholders
    flags = agent_svc._detect_deterministic_notebook_gaps([
        {"cell_type": "code", "outputs": [{"output_type": "stream", "text": "col1\n0 1\n...\n[20 rows x 6 columns]"}]},
        {"cell_type": "markdown", "source": "Summary: TBD"},
    ])
    assert len(flags) == 2
    assert any("truncated pandas" in f for f in flags)
    assert any("placeholder" in f for f in flags)

    # 3. End-to-end bounded auto-fix pass in stream_notebook_agent_run
    monkeypatch.setattr(agent_svc, "rehydrate_session_files_from_gcs", lambda *a, **kw: 0)
    monkeypatch.setattr(agent_svc, "get_dataset_schema_context", lambda sid: "")
    monkeypatch.setattr(agent_svc, "get_kernel_environment_context", lambda: "Hardware: CPU")
    monkeypatch.setattr(agent_svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(agent_svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-3-flash-preview", False))
    monkeypatch.setattr(agent_svc, "_persist_live_notebook", lambda sid, c: ({"cells": list(c)}, ""))
    import backend.assignment_studio_service as studio_svc
    monkeypatch.setattr(studio_svc, "append_studio_chat_message", lambda *a, **kw: None)

    monkeypatch.setattr(
        agent_svc,
        "plan_notebook_agent_turn",
        lambda **kw: {
            "mode": "execute",
            "clear_existing_cells": False,
            "restart_kernel": False,
            "reply": "",
            "groups": [
                {
                    "id": "step_1",
                    "title": "Task 3: ANOVA",
                    "depends_on": [],
                    "goal": "Run ANOVA on all 6 features",
                    "rubric_checks": ["Print full ANOVA table for all 6 features"],
                    "needs_written_explanation": False,
                }
            ],
        },
    )
    scaffold_calls = []

    def _fake_scaffold(cname, group, *a, **kw):
        scaffold_calls.append(group["id"])
        if group["id"] == "self_audit_fix":
            return [{"cell_type": "code", "source": "print(anova_df.to_string())"}]
        return [{"cell_type": "code", "source": "print(anova_df)"}]

    monkeypatch.setattr(agent_svc, "generate_group_scaffolding", _fake_scaffold)
    monkeypatch.setattr(
        agent_svc.colab_kernel_manager,
        "execute_cell",
        lambda sid, code, timeout_sec=120: {
            "status": "ok",
            "execution_count": 1,
            "outputs": [{"output_type": "stream", "text": "Feature 1\n...\n[6 rows x 3 columns]" if "to_string" not in code else "Feature 1..6 full"}],
        },
    )
    audit_calls = []

    def _fake_audit(**kw):
        audit_calls.append(kw)
        return {
            "passed": False,
            "summary": "ANOVA table truncated",
            "missing_items": ["Full ANOVA table for Features 2-6"],
            "fix_goal": "Print the full ANOVA DataFrame with to_string()",
        }

    monkeypatch.setattr(agent_svc, "_audit_generated_notebook", _fake_audit)
    monkeypatch.setattr(agent_svc, "_synthesize_agent_chat_reply", lambda **kw: "Completed Task 3 and auto-fixed truncated table.")

    events = _parse_frames(
        agent_svc.stream_notebook_agent_run(
            session_id="nb_autofix_1",
            course_name="DS101",
            message="Complete all tasks for ANOVA",
            initial_cells=[{"id": "c_orig", "cell_type": "markdown", "source": "## Existing"}],
        )
    )
    assert len(audit_calls) == 1
    assert any("truncated pandas" in f for f in audit_calls[0]["det_flags"])
    assert scaffold_calls == ["step_1", "self_audit_fix"]
    step_labels = [e["step"]["label"] for e in events if e["type"] == "step"]
    assert any("Self-audit auto-fixed 1 gap(s)" in lbl for lbl in step_labels)
    done_evt = [e for e in events if e["type"] == "done"][-1]
    assert len(done_evt["notebook_json"]["cells"]) == 3
    assert "to_string()" in "".join(done_evt["notebook_json"]["cells"][-1]["source"])


def test_in_place_cell_replacement_prevents_duplicate_cells(monkeypatch):
    parsed = agent_svc._parse_scaffolding_cells(json.dumps({
        "cells": [
            {"action": "replace", "target_cell_id": "cell_code_1", "cell_type": "code", "source": "print('fixed')"},
            {"action": "append", "cell_type": "markdown", "source": "## 1a: Load Dataset and Normality Test"},
        ]
    }))
    assert parsed[0]["action"] == "replace"
    assert parsed[0]["target_cell_id"] == "cell_code_1"

    monkeypatch.setattr(
        agent_svc.colab_kernel_manager,
        "execute_cell",
        lambda sid, code, timeout_sec=120: {"status": "ok", "execution_count": 2, "outputs": [{"output_type": "stream", "text": "fixed\n"}]},
    )
    cells = [
        {"id": "cell_md_1a", "cell_type": "markdown", "source": ["## 1a Normality Test"]},
        {"id": "cell_code_1", "cell_type": "code", "source": ["print('old')"], "outputs": []},
        {"id": "cell_code_2", "cell_type": "code", "source": ["print('keep_me')"], "outputs": []},
    ]
    ctx = {
        "session_id": "nb_inplace_1",
        "course_name": "DS101",
        "full_brief": "Fix 1a",
        "ds_ctx": "",
        "env_ctx": "",
        "pinned_model": "gemini-3-flash-preview",
        "req_id": "req_inplace_1",
        "used_models": [],
    }
    touched, code_ran, repairs, errs, replaced_count, _ = agent_svc._run_draft_cells(parsed, ctx, cells)
    assert len(cells) == 3  # NO duplicate cells appended!
    assert replaced_count == 2
    assert code_ran == 1
    assert cells[0]["id"] == "cell_md_1a"
    assert "".join(cells[0]["source"]).strip() == "## 1a: Load Dataset and Normality Test"
    assert cells[1]["id"] == "cell_code_1"
    assert "".join(cells[1]["source"]).strip() == "print('fixed')"
    assert cells[2]["id"] == "cell_code_2"
    assert len(touched) == 2


def test_summarize_cell_outputs_respects_caller_max_chars_above_280():
    from backend.assignment_studio_service import _summarize_cell_outputs

    long_table = "\n".join(f"Feature {i}  F={100 + i}.123  p=1.23e-10  Sig=True" for i in range(1, 15))
    assert len(long_table) > 600
    summarized = _summarize_cell_outputs([{"output_type": "stream", "name": "stdout", "text": long_table}], max_chars=2400)
    assert "Feature 14" in summarized
    assert len(summarized) > 600


def test_cold_kernel_nameerror_replays_prerequisite_cells_without_llm_repair(monkeypatch):
    executed = []
    kernel_state = {"warmed": False}

    def _fake_exec(sid, code, timeout_sec=120):
        executed.append(code.strip())
        if "data_clean = [1, 2, 3]" in code:
            kernel_state["warmed"] = True
            return {"status": "ok", "execution_count": 1, "outputs": []}
        if not kernel_state["warmed"]:
            return {
                "status": "error",
                "execution_count": 1,
                "outputs": [{"output_type": "error", "ename": "NameError", "evalue": "name 'data_clean' is not defined", "traceback": ["NameError: name 'data_clean' is not defined"]}],
            }
        return {"status": "ok", "execution_count": 2, "outputs": [{"output_type": "stream", "name": "stdout", "text": "len=3\n"}]}

    repair_called = []
    monkeypatch.setattr(agent_svc.colab_kernel_manager, "execute_cell", _fake_exec)
    monkeypatch.setattr(agent_svc, "repair_failed_code_cell", lambda **kw: repair_called.append(kw) or "")

    prereqs = [
        {"id": "c0", "cell_type": "markdown", "source": ["## 1a: Load"]},
        {"id": "c1", "cell_type": "code", "source": ["data_clean = [1, 2, 3]"]},
    ]
    warmed_tracker = {"warmed": False}
    cell_obj, repairs_used, diag = agent_svc.execute_and_verify_code_cell(
        session_id="nb_cold_1",
        course_name="DS101",
        code_src="print(f'len={len(data_clean)}')",
        full_brief="Print length",
        ds_ctx="",
        cells_so_far=prereqs,
        model_name="gemini-3-flash-preview",
        req_id="req_cold_1",
        used_models=[],
        prereq_cells=prereqs,
        warmed_state=warmed_tracker,
    )
    assert diag is None
    assert repairs_used == 0
    assert repair_called == []
    assert warmed_tracker["warmed"] is True
    assert executed == [
        "print(f'len={len(data_clean)}')",
        "data_clean = [1, 2, 3]",
        "print(f'len={len(data_clean)}')",
    ]
    assert cell_obj["outputs"][0]["text"] == "len=3\n"







