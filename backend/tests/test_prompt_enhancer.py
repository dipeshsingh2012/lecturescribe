import json
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import assignment_studio_service as svc
from backend import main as main_module


def test_enhance_copilot_prompt_preserves_constraints_and_returns_structured_text(monkeypatch):
    captured = {}

    def fake_llm(**kwargs):
        captured.update(kwargs)
        if kwargs.get("model_out") is not None:
            kwargs["model_out"].append("gemini-3.8-flash")
        return json.dumps({
            "enhanced_prompt": "**Goal:** Analyze TheftProject.\n**Constraints:** Do not generate code yet; discuss first.\n**Expected Output:** Proposed methodology."
        })

    monkeypatch.setattr(svc, "_call_studio_llm", fake_llm)
    res = svc.enhance_copilot_prompt(
        session_id="nb_enh_1",
        course_name="ML101",
        prompt="lets talk about theft project, dont write code yet",
        mode="notebook",
    )

    assert res["status"] == "success"
    assert "Do not generate code yet" in res["enhanced_prompt"]
    assert captured["thinking_budget"] == 0


def test_enhance_prompt_endpoint_validation_and_rbac(monkeypatch):
    client = TestClient(main_module.app)
    monkeypatch.setattr(main_module.db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(main_module, "_require_studio_session_access", lambda *a, **kw: {"assignment_id": "s1"})
    monkeypatch.setattr(
        svc,
        "enhance_copilot_prompt",
        lambda **kw: {"status": "success", "enhanced_prompt": "**Goal:** Refined prompt", "model": "Gemini", "response_time_ms": 120},
    )

    main_module.app.dependency_overrides[main_module._get_current_user] = lambda: {"email": "student@example.com", "role": "student"}
    try:
        res_ok = client.post(
            "/api/course/ML101/assignments/studio/s1/enhance-prompt",
            json={"prompt": "help me plan", "mode": "notebook"},
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["enhanced_prompt"] == "**Goal:** Refined prompt"

        # Extra forbidden field -> 422
        res_422 = client.post(
            "/api/course/ML101/assignments/studio/s1/enhance-prompt",
            json={"prompt": "hi", "mode": "notebook", "is_admin": True},
        )
        assert res_422.status_code == 422

        # Forbidden session -> 403
        monkeypatch.setattr(
            main_module,
            "_require_studio_session_access",
            lambda *a, **kw: (_ for _ in ()).throw(HTTPException(status_code=403, detail="Forbidden")),
        )
        res_403 = client.post(
            "/api/course/ML101/assignments/studio/other_s/enhance-prompt",
            json={"prompt": "hi", "mode": "studio"},
        )
        assert res_403.status_code == 403
    finally:
        main_module.app.dependency_overrides.pop(main_module._get_current_user, None)
