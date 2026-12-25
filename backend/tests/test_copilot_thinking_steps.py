import json
import pytest
from fastapi.testclient import TestClient

from backend import assignment_studio_service as svc
from backend import main as main_module


def _parse_sse_events(raw_text: str):
    events = []
    for block in raw_text.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_studio_chat_turn_emits_and_persists_thinking_steps(monkeypatch):
    saved_payloads = []
    emitted_steps = []

    monkeypatch.setattr(
        svc.db_manager,
        "get_assignment_by_id",
        lambda sid: {
            "assignment_id": sid,
            "course_name": "CS101",
            "title": "Homework 1",
            "problem_statement": "Prove the convergence bound.",
            "draft_markdown": "",
            "chat_history": [],
            "citations": [],
            "status": "discussing",
            "selected_model": None,
        },
    )
    monkeypatch.setattr(svc, "_get_session_knowledge_cache", lambda sid: {"formatted_context": "Lecture 1 notes", "citations": [{"title": "Lec 1"}]})
    monkeypatch.setattr(svc, "_call_studio_llm", lambda **kwargs: "Let's outline the proof in 3 steps.")
    monkeypatch.setattr(
        svc.db_manager,
        "update_studio_session",
        lambda **kwargs: (saved_payloads.append(kwargs), {"assignment_id": kwargs["assignment_id"]})[1],
    )

    result = svc.studio_chat_turn(
        session_id="studio_steps_1",
        course_name="CS101",
        user_message="How should I structure the proof?",
        user_email="student@example.com",
        progress_callback=emitted_steps.append,
    )

    step_ids = [s["id"] for s in result["thinking_steps"]]
    assert step_ids == ["session", "knowledge", "intent", "llm", "persist"]
    assert all(s["status"] == "done" for s in result["thinking_steps"])
    assert result["assistant_message"]["thinking_steps"] == result["thinking_steps"]
    assert any(s["status"] == "running" and s["id"] == "llm" for s in emitted_steps)
    assert saved_payloads[-1]["chat_history"][-1]["thinking_steps"] == result["thinking_steps"]


def test_colab_notebook_chat_emits_and_persists_thinking_steps(monkeypatch):
    appended = []
    emitted_steps = []

    monkeypatch.setattr(svc, "append_studio_chat_message", lambda sid, msg, **kw: appended.append(msg))
    monkeypatch.setattr(svc, "_get_cached_notebook_course_context", lambda c, q: "Lecture context")
    monkeypatch.setattr(svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-2.5-flash", False))
    monkeypatch.setattr(
        svc,
        "_call_studio_llm",
        lambda **kwargs: json.dumps({
            "reply": "Added a plotting cell.",
            "actions": [
                {"type": "insert_code", "insert_after": 0, "title": "Plot histogram", "content": "import matplotlib.pyplot as plt\nplt.hist([1, 2, 3])"}
            ],
        }),
    )

    result = svc.colab_notebook_chat(
        session_id="nb_steps_1",
        course_name="DS101",
        message="Plot a histogram of the data",
        cells=[{"cell_type": "code", "source": "x = [1, 2, 3]"}],
        active_cell_index=0,
        progress_callback=emitted_steps.append,
    )

    step_ids = [s["id"] for s in result["thinking_steps"]]
    assert step_ids == ["workspace", "course", "notebook", "routing", "llm", "hygiene", "persist"]
    assert all(s["status"] == "done" for s in result["thinking_steps"])
    assert appended[-1]["role"] == "assistant"
    assert appended[-1]["thinking_steps"] == result["thinking_steps"]
    assert any(s["status"] == "running" and s["id"] == "hygiene" for s in emitted_steps)
    routing_step = next(s for s in result["thinking_steps"] if s["id"] == "routing")
    assert "budget=1024" in routing_step["detail"]
    llm_step = next(s for s in result["thinking_steps"] if s["id"] == "llm")
    assert "mode=edit_notebook" in llm_step["detail"]


def test_colab_notebook_chat_honors_discuss_mode_without_generating_cells(monkeypatch):
    monkeypatch.setattr(svc, "append_studio_chat_message", lambda *a, **kw: None)
    monkeypatch.setattr(svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(svc, "_resolve_session_pinned_model", lambda sid, m, prompt_hint="": ("gemini-4-hydrogen", False))
    monkeypatch.setattr(
        svc,
        "_call_studio_llm",
        lambda **kwargs: json.dumps({
            "mode": "discuss",
            "reply": "Let's discuss the dataset splits and model architecture first.",
            "actions": [
                {"type": "insert_code", "title": "Should be dropped", "content": "print('nope')"}
            ],
        }),
    )

    result = svc.colab_notebook_chat(
        session_id="nb_discuss_1",
        course_name="ML101",
        message="Do not generate code yet, let's discuss the TheftProject brief first.",
        cells=[],
    )

    assert result["actions"] == []
    assert "discuss" in result["reply"].lower()
    llm_step = next(s for s in result["thinking_steps"] if s["id"] == "llm")
    assert "mode=discuss" in llm_step["detail"]
    assert all(s["id"] != "hygiene" for s in result["thinking_steps"])


def test_gemini_helium_supports_thinking_budget():
    from types import SimpleNamespace
    from backend.llm_router import _supports_gemini_thinking_budget, llm_router, TaskType

    assert _supports_gemini_thinking_budget("gemini-helium") is True
    assert _supports_gemini_thinking_budget("gemini-3-flash-preview") is True
    assert _supports_gemini_thinking_budget("gemini-2.5-flash-lite") is False
    cands = [m.name.lower() for m in llm_router.get_candidate_models(TaskType.ASSIGNMENT)]
    assert all("allam" not in name for name in cands)

    # Role-based quality floor: planner & coder exclude 20B / flash-lite / allam
    mixed = [
        SimpleNamespace(name="openai/gpt-oss-20b", consecutive_errors=0),
        SimpleNamespace(name="gemini-2.5-flash-lite", consecutive_errors=0),
        SimpleNamespace(name="allam-2-7b", consecutive_errors=0),
        SimpleNamespace(name="qwen/qwen3.8-27b", consecutive_errors=0),
        SimpleNamespace(name="gemini-4-hydrogen", consecutive_errors=0),
        SimpleNamespace(name="openai/gpt-oss-120b", consecutive_errors=0),
    ]
    planner_names = [m.name for m in llm_router._apply_assignment_role_tier(list(mixed), "planner")]
    assert "allam-2-7b" not in planner_names
    assert len(planner_names) >= 2
    assert planner_names[0] in ("gemini-4-hydrogen", "openai/gpt-oss-120b")
    # Light models stay strictly at the end as last-resort fallback when strong models hit 429
    assert planner_names.index("gemini-2.5-flash-lite") > planner_names.index("qwen/qwen3.8-27b")

    coder_names = [m.name for m in llm_router._apply_assignment_role_tier(list(mixed), "coder")]
    assert "allam-2-7b" not in coder_names
    assert len(coder_names) >= 2
    assert coder_names.index("qwen/qwen3.8-27b") < coder_names.index("gemini-2.5-flash-lite")


def test_timeout_triggers_exponential_redis_cooldown_and_skips_preferred_model(monkeypatch):
    import time
    from backend.llm_router import ModelSpec, llm_router, TaskType

    monkeypatch.setattr(llm_router, "_save_to_redis", lambda: None)
    monkeypatch.setattr(llm_router, "_load_from_redis", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "fake")

    orig_models = dict(llm_router._models)
    try:
        llm_router._models = {
            "gemini-3-flash-preview": ModelSpec(name="gemini-3-flash-preview", provider="gemini", priority=1, tpm_limit=250000, context_window=1000000),
            "openai/gpt-oss-120b": ModelSpec(name="openai/gpt-oss-120b", provider="groq", priority=2, tpm_limit=100000, context_window=131072),
            "gemini-4-hydrogen": ModelSpec(name="gemini-4-hydrogen", provider="gemini", priority=3, tpm_limit=250000, context_window=1000000),
        }
        # Simulate a timeout error (http_code=0 or "Read timed out")
        cd = llm_router.record_error("gemini-3-flash-preview", 0, "HTTPSConnectionPool: Read timed out", _skip_audit=True)
        assert cd >= 60.0
        assert llm_router._models["gemini-3-flash-preview"].cooldown_until > time.time() + 50.0

        # Even if preferred_model is gemini-3-flash-preview, it must NOT be hoisted while on cooldown
        cands = llm_router.get_candidate_models(
            TaskType.ASSIGNMENT,
            est_tokens=2000,
            preferred_model="gemini-3-flash-preview",
            role="planner",
        )
        cand_names = [c.name for c in cands]
        assert "gemini-3-flash-preview" not in cand_names
        assert len(cand_names) >= 2
    finally:
        llm_router._models = orig_models


def test_studio_and_notebook_chat_stream_endpoints_and_security(monkeypatch):
    client = TestClient(main_module.app)

    monkeypatch.setattr(main_module.db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(main_module, "_require_studio_session_access", lambda *a, **kw: {"assignment_id": "s1"})

    def fake_studio_turn(**kwargs):
        cb = kwargs.get("progress_callback")
        if cb:
            cb({"id": "session", "label": "Loaded session", "status": "done", "duration_ms": 12})
            cb({"id": "llm", "label": "Response formulated", "status": "done", "duration_ms": 80})
        return {
            "status": "success",
            "reply": "Streamed studio reply",
            "record": {"created_at": __import__("datetime").datetime(2026, 12, 23, 6, 0, 0)},
            "thinking_steps": [
                {"id": "session", "label": "Loaded session", "status": "done", "duration_ms": 12},
                {"id": "llm", "label": "Response formulated", "status": "done", "duration_ms": 80},
            ],
        }

    def fake_notebook_chat(**kwargs):
        cb = kwargs.get("progress_callback")
        if cb:
            cb({"id": "workspace", "label": "Workspace ready", "status": "done", "duration_ms": 15})
        return {
            "status": "success",
            "reply": "Streamed notebook reply",
            "actions": [],
            "thinking_steps": [{"id": "workspace", "label": "Workspace ready", "status": "done", "duration_ms": 15}],
        }

    monkeypatch.setattr(svc, "studio_chat_turn", fake_studio_turn)
    monkeypatch.setattr(svc, "colab_notebook_chat", fake_notebook_chat)

    main_module.app.dependency_overrides[main_module._get_current_user] = lambda: {"email": "student@example.com", "role": "student"}
    try:
        # 1. Studio chat stream happy path
        res_studio = client.post(
            "/api/course/CS101/assignments/studio/s1/chat/stream",
            json={"message": "Outline the proof"},
        )
        assert res_studio.status_code == 200
        assert "text/event-stream" in res_studio.headers["content-type"]
        studio_events = _parse_sse_events(res_studio.text)
        assert [e["type"] for e in studio_events] == ["step", "step", "result"]
        assert studio_events[-1]["data"]["reply"] == "Streamed studio reply"

        # 2. Notebook chat stream happy path
        res_nb = client.post(
            "/api/course/CS101/assignments/studio/s1/notebook/chat/stream",
            json={"message": "Explain Cell 1"},
        )
        assert res_nb.status_code == 200
        assert "text/event-stream" in res_nb.headers["content-type"]
        nb_events = _parse_sse_events(res_nb.text)
        assert [e["type"] for e in nb_events] == ["step", "result"]
        assert nb_events[-1]["data"]["reply"] == "Streamed notebook reply"

        # 3. Extra forbidden field rejected (422)
        res_extra = client.post(
            "/api/course/CS101/assignments/studio/s1/chat/stream",
            json={"message": "Hi", "is_admin": True},
        )
        assert res_extra.status_code == 422

        # 4. Forbidden session access (403)
        from fastapi import HTTPException
        monkeypatch.setattr(
            main_module,
            "_require_studio_session_access",
            lambda *a, **kw: (_ for _ in ()).throw(HTTPException(status_code=403, detail="Forbidden")),
        )
        res_forbidden = client.post(
            "/api/course/CS101/assignments/studio/other_user_session/chat/stream",
            json={"message": "Hi"},
        )
        assert res_forbidden.status_code == 403
    finally:
        main_module.app.dependency_overrides.pop(main_module._get_current_user, None)
