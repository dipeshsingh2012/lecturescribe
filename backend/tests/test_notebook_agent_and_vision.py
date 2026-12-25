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






