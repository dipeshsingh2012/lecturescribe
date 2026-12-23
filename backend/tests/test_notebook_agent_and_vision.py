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
