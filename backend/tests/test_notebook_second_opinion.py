import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend import notebook_second_opinion_service as so_svc
from backend.main import (
    NotebookSecondOpinionRequest,
    notebook_second_opinion_history_endpoint,
    notebook_second_opinion_stream_endpoint,
)


def _parse_sse(gen):
    events = []
    for frame in gen:
        for line in str(frame).splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def test_select_independent_reviewer_picks_different_family(monkeypatch):
    fake_candidates = [
        SimpleNamespace(name="gemini-3-flash-preview"),
        SimpleNamespace(name="openai/gpt-oss-120b"),
        SimpleNamespace(name="qwen/qwen3.8-27b"),
    ]
    monkeypatch.setattr(so_svc.llm_router, "get_candidate_models", lambda **kw: fake_candidates)

    model, independent = so_svc.select_independent_reviewer_model("gemini-3-flash-preview")
    assert model == "openai/gpt-oss-120b"
    assert independent is True

    # Manual override respected
    model_manual, ind_manual = so_svc.select_independent_reviewer_model(
        "gemini-3-flash-preview", requested_model="qwen/qwen3.8-27b"
    )
    assert model_manual == "qwen/qwen3.8-27b"
    assert ind_manual is True

    # Single-family fallback discloses independent_family=False
    monkeypatch.setattr(
        so_svc.llm_router,
        "get_candidate_models",
        lambda **kw: [SimpleNamespace(name="gemini-4-hydrogen")],
    )
    model_fb, ind_fb = so_svc.select_independent_reviewer_model("gemini-3-flash-preview")
    assert model_fb == "gemini-4-hydrogen"
    assert ind_fb is False


def test_second_opinion_stream_happy_path(monkeypatch):
    monkeypatch.setattr(so_svc, "rehydrate_session_files_from_gcs", lambda sid, c: None)
    monkeypatch.setattr(so_svc, "get_dataset_schema_context", lambda sid: "3 Excel sheets: Healthy, Disease, Recovered")
    monkeypatch.setattr(so_svc, "get_kernel_environment_context", lambda: "CUDA RTX 4050")
    monkeypatch.setattr(so_svc, "_extract_pinned_assignment_brief", lambda sid, m, h: "Task 1, Task 2, Task 3 ANOVA")
    monkeypatch.setattr(
        so_svc,
        "select_independent_reviewer_model",
        lambda author, req: ("openai/gpt-oss-120b", True),
    )

    def _fake_llm(**kw):
        kw["model_out"].append("openai/gpt-oss-120b")
        return json.dumps({
            "verdict": "minor_fixes",
            "overall_score": 82,
            "summary": "Tasks 1 and 2 are solid, but Task 3 ANOVA is missing.",
            "rubric_checklist": [
                {"requirement": "Task 1: Shapiro-Wilk", "status": "met", "cell_id": "cell_a1", "note": "All 3 groups checked"},
                {"requirement": "Task 3: One-way ANOVA", "status": "missing", "cell_id": None, "note": "Not computed"},
            ],
            "issues": [
                {
                    "severity": "critical",
                    "category": "missing_task",
                    "title": "Task 3 One-Way ANOVA missing",
                    "cell_id": None,
                    "evidence": "Brief asks for ANOVA across all 6 features at 3 alpha thresholds.",
                    "suggested_fix": "Add a code cell running scipy.stats.f_oneway for Features 1-6.",
                }
            ],
            "strengths": ["Merged all 3 Excel sheets cleanly."],
        })

    monkeypatch.setattr(so_svc, "_call_studio_llm", _fake_llm)
    saved_history = []

    def _fake_append(sid, rep, max_versions=25):
        v = {**rep, "version": len(saved_history) + 1, "audit_id": f"audit_v{len(saved_history) + 1}", "created_at": "2026-12-23T16:00:00Z"}
        saved_history.append(v)
        return v, list(saved_history)

    monkeypatch.setattr(so_svc.db_manager, "append_second_opinion_audit", _fake_append)
    monkeypatch.setattr(so_svc.db_manager, "get_second_opinion_history", lambda sid: list(saved_history))

    events = _parse_sse(
        so_svc.stream_notebook_second_opinion(
            session_id="sess_1",
            course_name="1.9 Data Science Lab",
            cells=[{"id": "cell_a1", "cell_type": "code", "source": "print(1)", "outputs": []}],
            fresh_kernel_rerun=False,
            author_model="gemini-3-flash-preview",
        )
    )
    done = [e for e in events if e["type"] == "done"][-1]
    report = done["report"]
    assert report["verdict"] == "minor_fixes"
    assert report["overall_score"] == 82
    assert report["version"] == 1
    assert len(done["history"]) == 1
    assert report["independent_family"] is True
    assert len(report["rubric_checklist"]) == 2
    assert report["issues"][0]["severity"] == "critical"
    assert report["fresh_run"]["performed"] is False

    # Second run increments version to v2 and returns both in history
    events_v2 = _parse_sse(
        so_svc.stream_notebook_second_opinion(
            session_id="sess_1",
            course_name="1.9 Data Science Lab",
            cells=[{"id": "cell_a1", "cell_type": "code", "source": "print(1)", "outputs": []}],
            fresh_kernel_rerun=False,
            author_model="gemini-3-flash-preview",
        )
    )
    done_v2 = [e for e in events_v2 if e["type"] == "done"][-1]
    assert done_v2["report"]["version"] == 2
    assert len(done_v2["history"]) == 2
    hist_resp = so_svc.get_notebook_second_opinion_history("sess_1")
    assert hist_resp["total_versions"] == 2
    assert hist_resp["latest"]["version"] == 2


def test_second_opinion_clean_room_rerun_captures_failures(monkeypatch):
    restarted = []
    monkeypatch.setattr(so_svc, "rehydrate_session_files_from_gcs", lambda sid, c: None)
    monkeypatch.setattr(so_svc, "get_dataset_schema_context", lambda sid: "")
    monkeypatch.setattr(so_svc, "get_kernel_environment_context", lambda: "")
    monkeypatch.setattr(so_svc, "_extract_pinned_assignment_brief", lambda sid, m, h: "Brief")
    monkeypatch.setattr(so_svc.colab_kernel_manager, "restart_kernel", lambda sid: restarted.append(sid))
    monkeypatch.setattr(
        so_svc.colab_kernel_manager,
        "execute_cell",
        lambda sid, code, timeout_sec=45: (
            {"status": "ok", "execution_count": 1, "outputs": [{"output_type": "stream", "text": ["ok\n"]}]}
            if "good" in code
            else {"status": "error", "execution_count": 2, "outputs": [{"output_type": "error", "ename": "NameError", "evalue": "x is not defined"}]}
        ),
    )
    monkeypatch.setattr(so_svc, "_persist_live_notebook", lambda sid, cells: ({"cells": cells}, "# md"))
    monkeypatch.setattr(so_svc, "select_independent_reviewer_model", lambda a, r: ("openai/gpt-oss-120b", True))
    monkeypatch.setattr(
        so_svc.db_manager,
        "append_second_opinion_audit",
        lambda sid, rep, max_versions=25: ({**rep, "version": 1, "audit_id": "audit_1", "created_at": "2026-12-23T16:00:00Z"}, [{**rep, "version": 1}]),
    )
    monkeypatch.setattr(
        so_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "verdict": "major_issues",
            "overall_score": 45,
            "summary": "Cell 2 failed on fresh kernel.",
            "rubric_checklist": [],
            "issues": [],
            "strengths": [],
        }),
    )

    events = _parse_sse(
        so_svc.stream_notebook_second_opinion(
            session_id="sess_clean",
            course_name="DS",
            cells=[
                {"id": "cell_1", "cell_type": "code", "source": "good = 1", "outputs": []},
                {"id": "cell_2", "cell_type": "code", "source": "print(x)", "outputs": []},
            ],
            fresh_kernel_rerun=True,
            author_model="gemini-3-flash-preview",
        )
    )
    assert restarted == ["sess_clean"]
    assert any(e["type"] == "notebook_update" for e in events)
    report = [e for e in events if e["type"] == "done"][-1]["report"]
    assert report["fresh_run"]["performed"] is True
    assert report["fresh_run"]["passed_cells"] == 1
    assert report["fresh_run"]["failed_cells"] == 1
    assert report["fresh_run"]["failures"][0]["cell_id"] == "cell_2"


def test_second_opinion_empty_notebook_skips_llm(monkeypatch):
    called = []
    monkeypatch.setattr(so_svc, "_call_studio_llm", lambda **kw: called.append(True))
    events = _parse_sse(
        so_svc.stream_notebook_second_opinion(
            session_id="sess_empty",
            course_name="DS",
            cells=[],
        )
    )
    assert called == []
    report = [e for e in events if e["type"] == "done"][-1]["report"]
    assert report["verdict"] == "major_issues"
    assert report["overall_score"] == 0


def test_second_opinion_request_forbids_extra_fields_and_enforces_rbac(monkeypatch):
    with pytest.raises(ValidationError):
        NotebookSecondOpinionRequest(cells=[], unexpected_field="nope")

    import backend.main as main_mod
    monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda c: c)

    def _deny(course, sid, user):
        raise HTTPException(status_code=403, detail="Forbidden")

    monkeypatch.setattr(main_mod, "_require_studio_session_access", _deny)
    with pytest.raises(HTTPException) as exc_info:
        notebook_second_opinion_stream_endpoint(
            course_name="DS",
            session_id="sess_other",
            payload=NotebookSecondOpinionRequest(cells=[]),
            current_user={"user_id": "u_2", "role": "student"},
        )
    assert exc_info.value.status_code == 403

    with pytest.raises(HTTPException) as hist_exc:
        notebook_second_opinion_history_endpoint(
            course_name="DS",
            session_id="sess_other",
            current_user={"user_id": "u_2", "role": "student"},
        )
    assert hist_exc.value.status_code == 403


def test_audit_digest_and_prompt_guardrails_prevent_truncation_and_clean_room_false_positives(monkeypatch):
    long_code = "x = 1\n" * 400 + "for feature in features:\n    print(feature)\n"
    assert len(long_code) > 2000
    long_out = "\n".join(f"Feature {i}  p=0.0001  Sig=True" for i in range(1, 50))
    assert len(long_out) > 1200

    digest = so_svc._format_audit_digest([
        {
            "id": "cell_long",
            "cell_type": "code",
            "source": [long_code],
            "outputs": [{"output_type": "stream", "name": "stdout", "text": long_out}],
        }
    ])
    assert "for feature in features:" in digest
    assert "Feature 49" in digest

    # Explicit truncation marker when cell source exceeds 6000 chars
    huge_digest = so_svc._format_audit_digest([
        {"id": "cell_huge", "cell_type": "code", "source": ["a = 1\n" * 1500], "outputs": []}
    ])
    assert "source truncated by audit viewer" in huge_digest

    captured = {}

    def _fake_llm(**kw):
        captured["system_prompt"] = kw.get("system_prompt", "")
        captured["user_prompt"] = kw.get("user_prompt", "")
        return json.dumps({"verdict": "ready", "overall_score": 96, "summary": "Clean.", "rubric_checklist": [], "issues": [], "strengths": []})

    monkeypatch.setattr(so_svc, "_call_studio_llm", _fake_llm)
    so_svc._invoke_independent_audit_llm(
        course_name="DS101",
        full_brief="Task 3: Run One-way ANOVA on all features.",
        ds_ctx="",
        env_ctx="",
        notebook_digest=digest,
        fresh_run={"performed": False, "total_code_cells": 4, "passed_cells": 0, "failed_cells": 0, "failures": []},
        focus_notes=None,
        reviewer_model="openai/gpt-oss-120b",
        req_id="req_guard",
        used_models=[],
        prior_checklist_reqs=["Task 1: Shapiro-Wilk", "Task 2: Group equality", "Task 3: ANOVA"],
    )
    assert "NOT REQUESTED" in captured["user_prompt"]
    assert '"passed_cells": 0' not in captured["user_prompt"]
    assert "ANCHORED RUBRIC CHECKLIST" in captured["user_prompt"]
    assert "Task 3: ANOVA" in captured["user_prompt"]
    assert "explicitly mandated by the ASSIGNMENT BRIEF" in captured["system_prompt"]
