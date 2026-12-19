import json
import logging
import pytest
from fastapi.testclient import TestClient

from backend.auth_dependencies import create_session_token
from backend.database import db_manager
from backend.main import app
import backend.quiz_solver_service as quiz_solver_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def _quiz_solver_test_env(monkeypatch):
    monkeypatch.setattr(type(db_manager), "postgres_url", property(lambda self: ""))
    db_manager._course_quiz_history_memory.clear()
    profiles = {
        "student1@iiitdwd.ac.in": {
            "email": "student1@iiitdwd.ac.in",
            "name": "Student One",
            "role": "student",
            "system_role": "student",
            "is_tutor": False,
        },
        "student2@iiitdwd.ac.in": {
            "email": "student2@iiitdwd.ac.in",
            "name": "Student Two",
            "role": "student",
            "system_role": "student",
            "is_tutor": False,
        },
        "tutor@iiitdwd.ac.in": {
            "email": "tutor@iiitdwd.ac.in",
            "name": "Tutor One",
            "role": "tutor",
            "system_role": "tutor",
            "is_tutor": True,
        },
    }
    monkeypatch.setattr(db_manager, "get_user_profile", lambda e: profiles.get((e or "").strip().lower()))
    monkeypatch.setattr(
        db_manager,
        "resolve_course_canonical_name",
        lambda name: "Machine Learning" if "machine" in name.lower() else name,
    )
    monkeypatch.setattr(db_manager, "get_course_resources", lambda course: [])
    yield
    db_manager._course_quiz_history_memory.clear()


def _auth_headers(email: str = "student1@iiitdwd.ac.in") -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session_token(email)}"}


def _seed_quiz(
    quiz_id: str = "lms_attempt_14677_cmid_3838",
    owner: str = "student1@iiitdwd.ac.in",
    course_name: str = "Machine Learning",
    correct_index_q1=None,
    correct_index_q2=None,
):
    quiz_data = {
        "quiz_id": quiz_id,
        "quiz_title": "Archived Quiz 1",
        "course_name": course_name,
        "source": "original_lms",
        "is_original_lms": True,
        "has_answer_key": correct_index_q1 is not None,
        "attempt_mode": "in_progress" if correct_index_q1 is None else "review",
        "questions": [
            {
                "id": 1,
                "question": "Which method reduces variance via bootstrap aggregating?",
                "options": ["Bagging", "Boosting", "Ridge"],
                "correct_index": correct_index_q1,
                "explanation": "Pending key",
            },
            {
                "id": 2,
                "question": "Which metric measures classification accuracy across thresholds?",
                "options": ["MSE", "ROC-AUC", "RMSE"],
                "correct_index": correct_index_q2,
                "explanation": "Pending key",
            },
        ],
    }
    db_manager.save_course_quiz_history(
        course_name=course_name,
        quiz_id=quiz_id,
        quiz_data=quiz_data,
        user_email=owner,
        answers={"1": 0},
        score=0,
        total_questions=2,
        completed=False,
        overwrite_quiz_json=True,
    )


def _parse_sse_events(body_text: str) -> list[dict]:
    events = []
    for chunk in body_text.split("\n\n"):
        line = next((ln for ln in chunk.splitlines() if ln.startswith("data:")), None)
        if line:
            events.append(json.loads(line[5:].strip()))
    return events


def test_solve_quiz_happy_path_sse_grounding_and_non_destructive_storage(monkeypatch, caplog):
    _seed_quiz()
    monkeypatch.setattr(
        quiz_solver_service,
        "gather_course_knowledge",
        lambda course, query, user_email=None, top_cues=8: {
            "formatted_context": "Lecture 3 @ 12:10: Bagging averages bootstrap models to reduce variance.",
            "cues": [{"lecture_title": "Lecture 3", "timestamp": "12:10", "text": "Bagging"}],
            "citations": [{"video_title": "Lecture 3", "timestamp": "12:10"}],
        },
    )
    monkeypatch.setattr(
        db_manager,
        "get_course_resources",
        lambda course: [{"title": "Week 3 Slides", "filename": "week3.pdf", "file_type": "pdf", "blob_name": "slides/w3.pdf"}],
    )
    monkeypatch.setattr(quiz_solver_service.gcs_storage_service, "get_blob_bytes", lambda blob: b"%PDF-mock")
    monkeypatch.setattr(quiz_solver_service, "parse_slide_document", lambda raw, filename="": [{"slide_number": 4, "title": "Ensemble Methods", "text": "ROC-AUC evaluates ranking across thresholds."}])
    monkeypatch.setattr(quiz_solver_service, "format_slides_for_llm", lambda parsed, max_chars=4000: "Slide 4: ROC-AUC evaluates ranking.")

    class _Spec:
        name = "gemini-4-neon"

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        assert "Bagging averages bootstrap models" in usr_p
        assert "Slide 4: ROC-AUC" in usr_p
        raw = json.dumps({
            "solutions": [
                {
                    "id": 1,
                    "predicted_index": 0,
                    "confidence": "high",
                    "reasoning": "Bagging averages predictions over bootstrap resamples to cut variance.",
                    "citations": [{"source_type": "lecture", "title": "Lecture 3", "ref": "12:10"}],
                },
                {
                    "id": 2,
                    "predicted_index": 1,
                    "confidence": "high",
                    "reasoning": "ROC-AUC evaluates classifier discrimination across all thresholds.",
                    "citations": [{"source_type": "slide", "title": "Week 3 Slides", "ref": "Slide 4"}],
                },
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    with caplog.at_level(logging.INFO, logger="lecturescribe.quiz_solver"):
        resp = client.post(
            "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
            json={"include_slides": True},
            headers=_auth_headers("student1@iiitdwd.ac.in"),
        )

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")
    events = _parse_sse_events(resp.text)
    assert any(e["type"] == "step" and e["step"]["id"] == "rag_context" for e in events)
    solved_events = [e for e in events if e["type"] == "question_solved"]
    assert [e["question_id"] for e in solved_events] == [1, 2]
    done_evt = next(e for e in events if e["type"] == "done")
    assert done_evt["solved_count"] == 2
    assert done_evt["total_questions"] == 2
    assert done_evt["answers"] == {"1": 0, "2": 1}

    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    qs = stored["quiz_json"]["questions"]
    assert qs[0]["correct_index"] is None
    assert qs[1]["correct_index"] is None
    assert qs[0]["ai_solution"]["predicted_index"] == 0
    assert qs[1]["ai_solution"]["predicted_index"] == 1
    assert stored["answers"] == {"1": 0, "2": 1}
    assert stored["quiz_json"]["ai_solve_meta"]["solved_count"] == 2

    hist = client.get("/api/course/Machine%20Learning/quiz/history?email=student1@iiitdwd.ac.in").json()["history"]
    assert hist[0]["ai_solved_count"] == 2

    log_msgs = [r.getMessage() for r in caplog.records if r.name == "lecturescribe.quiz_solver"]
    assert any("[QuizSolver] state=start" in m for m in log_msgs)
    assert any("[QuizSolver] state=persisted" in m for m in log_msgs)


def test_solve_single_question_skips_solved_unless_force_resolve(monkeypatch):
    _seed_quiz()
    calls = []

    class _Spec:
        name = "gemini-3.8-flash"

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        calls.append(usr_p)
        qid = 2 if "Question ID 2:" in usr_p else 1
        raw = json.dumps({
            "solutions": [
                {"id": qid, "predicted_index": 1 if qid == 2 else 0, "confidence": "medium", "reasoning": "Reason", "citations": []}
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", lambda *a, **kw: {})
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    r1 = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"question_ids": [2]},
        headers=_auth_headers(),
    )
    assert r1.status_code == 200
    assert len(calls) == 1

    # Calling batch solve with force_resolve=False only solves question 1 (skips already-solved Q2)
    r2 = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"force_resolve": False},
        headers=_auth_headers(),
    )
    assert r2.status_code == 200
    events2 = _parse_sse_events(r2.text)
    assert [e["question_id"] for e in events2 if e["type"] == "question_solved"] == [1]

    # Calling again with force_resolve=False skips all and returns done immediately without LLM calls
    # Clear stored answer first to verify auto_select_answers re-selects cached AI predictions
    stored_mid = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    stored_mid["answers"] = {}
    prev_calls = len(calls)
    r3 = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"force_resolve": False, "auto_select_answers": True},
        headers=_auth_headers(),
    )
    assert r3.status_code == 200
    assert len(calls) == prev_calls
    done3 = next(e for e in _parse_sse_events(r3.text) if e["type"] == "done")
    assert done3["answers"] == {"1": 0, "2": 1}
    assert db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")["answers"] == {"1": 0, "2": 1}


def test_solve_with_auto_select_false_preserves_manual_answers(monkeypatch):
    _seed_quiz()

    class _Spec:
        name = "gemini-3.8-flash"

    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", lambda *a, **kw: {})
    monkeypatch.setattr(
        quiz_solver_service.llm_router,
        "invoke_chat",
        lambda task_type, s, u, validate_and_parse=None, **kw: validate_and_parse(
            json.dumps({
                "solutions": [
                    {"id": 1, "predicted_index": 2, "confidence": "high", "reasoning": "R1"},
                    {"id": 2, "predicted_index": 1, "confidence": "high", "reasoning": "R2"},
                ]
            }),
            _Spec(),
        ),
    )

    resp = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"auto_select_answers": False},
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    # Seeded manual answer {"1": 0} remains untouched when auto_select_answers=False
    assert stored["answers"] == {"1": 0}


def test_review_reimport_with_import_answers_false_preserves_lecturescribe_answers():
    _seed_quiz()
    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    stored["answers"] = {"1": 2, "2": 1}
    stored["quiz_json"]["questions"][0]["ai_solution"] = {
        "predicted_index": 0,
        "confidence": "high",
        "reasoning": "AI explanation",
        "citations": [],
        "model": "Gemini 4 Neon",
        "response_time_ms": 400,
        "solved_at": "2026-12-14T18:00:00Z",
    }
    stored["quiz_json"]["ai_solve_meta"] = {"model": "Gemini 4 Neon", "solved_count": 1, "total_questions": 2}

    review_payload = {
        "lms_platform": "moodle",
        "attempt_mode": "review",
        "quiz_title": "Archived Quiz 1",
        "course_name": "Machine Learning",
        "page_url": "https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=14677&cmid=3838",
        "attempt_id": "14677",
        "cmid": "3838",
        "questions": [
            {"id": 1, "question": "Which method reduces variance via bootstrap aggregating?", "options": ["Bagging", "Boosting", "Ridge"], "correct_index": 0, "selected_index": 1},
            {"id": 2, "question": "Which metric measures classification accuracy across thresholds?", "options": ["MSE", "ROC-AUC", "RMSE"], "correct_index": 1, "selected_index": 0},
        ],
        "import_answers": False,
        "save": True,
    }
    res = client.post("/api/extension/import-quiz", json=review_payload, headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["preserved_answers"] is True
    assert body["score"] == 1  # Q1 manual (2 != 0), Q2 manual (1 == 1)
    upgraded = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    assert upgraded["answers"] == {"1": 2, "2": 1}
    assert upgraded["quiz_json"]["questions"][0]["correct_index"] == 0
    assert upgraded["quiz_json"]["questions"][0]["ai_solution"]["predicted_index"] == 0


def test_solve_rejects_invalid_llm_index_without_corrupting_db(monkeypatch):
    _seed_quiz()

    class _Spec:
        name = "gemini-3.8-flash"

    def _bad_llm(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        raw = json.dumps({
            "solutions": [
                {"id": 1, "predicted_index": 99, "confidence": "high", "reasoning": "Out of bounds"},
                {"id": 2, "predicted_index": "bad", "confidence": "high", "reasoning": "Wrong type"},
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", lambda *a, **kw: {})
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _bad_llm)

    resp = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={},
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    assert any(e["type"] == "error" for e in events)
    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    assert "ai_solution" not in stored["quiz_json"]["questions"][0]


def test_review_reimport_preserves_prior_ai_solutions(monkeypatch):
    _seed_quiz()
    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    stored["quiz_json"]["questions"][0]["ai_solution"] = {
        "predicted_index": 0,
        "confidence": "high",
        "reasoning": "Prior AI explanation",
        "citations": [],
        "model": "Gemini 4 Neon",
        "response_time_ms": 500,
        "solved_at": "2026-12-14T18:00:00Z",
    }
    stored["quiz_json"]["ai_solve_meta"] = {"model": "Gemini 4 Neon", "solved_count": 1, "total_questions": 2}

    review_payload = {
        "lms_platform": "moodle",
        "attempt_mode": "review",
        "quiz_title": "Archived Quiz 1",
        "course_name": "Machine Learning",
        "page_url": "https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=14677&cmid=3838",
        "attempt_id": "14677",
        "cmid": "3838",
        "questions": [
            {"id": 1, "question": "Which method reduces variance via bootstrap aggregating?", "options": ["Bagging", "Boosting", "Ridge"], "correct_index": 0, "selected_index": 0},
            {"id": 2, "question": "Which metric measures classification accuracy across thresholds?", "options": ["MSE", "ROC-AUC", "RMSE"], "correct_index": 1, "selected_index": 1},
        ],
        "import_answers": True,
        "save": True,
    }
    res = client.post("/api/extension/import-quiz", json=review_payload, headers=_auth_headers())
    assert res.status_code == 200
    assert res.json()["deep_link_path"] == "/course/machine-learning?tab=quiz&quiz=lms_attempt_14677_cmid_3838"

    upgraded = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    assert upgraded["quiz_json"]["questions"][0]["correct_index"] == 0
    assert upgraded["quiz_json"]["questions"][0]["ai_solution"]["reasoning"] == "Prior AI explanation"
    assert upgraded["quiz_json"]["ai_solve_meta"]["solved_count"] == 1


def test_in_progress_import_sets_solve_mode_deep_link():
    payload = {
        "lms_platform": "moodle",
        "attempt_mode": "in_progress",
        "quiz_title": "Live Quiz",
        "course_name": "Machine Learning",
        "page_url": "https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=999&cmid=111",
        "attempt_id": "999",
        "cmid": "111",
        "questions": [
            {"id": 1, "question": "Q1", "options": ["A", "B"], "correct_index": None, "selected_index": None},
        ],
    }
    res = client.post("/api/extension/import-quiz", json=payload, headers=_auth_headers())
    assert res.status_code == 200
    assert res.json()["deep_link_path"] == "/course/machine-learning?tab=quiz&quiz=lms_attempt_999_cmid_111&mode=solve"


def test_solve_security_auth_idor_and_validation(monkeypatch):
    _seed_quiz()

    # 401 unauthenticated / invalid token
    unauth = client.post("/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve", json={})
    assert unauth.status_code == 401

    bad_auth = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={},
        headers={"Authorization": "Bearer v1.bad.token"},
    )
    assert bad_auth.status_code == 401

    # 403 IDOR: student2 cannot solve student1's quiz
    idor = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={},
        headers=_auth_headers("student2@iiitdwd.ac.in"),
    )
    assert idor.status_code == 403

    # 404 missing quiz or wrong course
    missing = client.post(
        "/api/course/Machine%20Learning/quiz/history/does_not_exist/solve",
        json={},
        headers=_auth_headers(),
    )
    assert missing.status_code == 404

    wrong_course = client.post(
        "/api/course/Physics%20101/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={},
        headers=_auth_headers(),
    )
    assert wrong_course.status_code == 404

    # 422 extra forbidden fields and invalid question_ids
    for bad_body in [{"user_email": "evil@x.com"}, {"role": "tutor"}, {"question_ids": []}, {"question_ids": [0]}]:
        bad_req = client.post(
            "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
            json=bad_body,
            headers=_auth_headers(),
        )
        assert bad_req.status_code == 422

    # Tutor is allowed to solve
    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", lambda *a, **kw: {})
    monkeypatch.setattr(
        quiz_solver_service.llm_router,
        "invoke_chat",
        lambda task_type, s, u, validate_and_parse=None, **kw: validate_and_parse(
            json.dumps({"solutions": [{"id": 1, "predicted_index": 0, "confidence": "high", "reasoning": "OK"}]}),
            type("Spec", (), {"name": "gemini-4-neon"})(),
        ),
    )
    tutor_res = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"question_ids": [1]},
        headers=_auth_headers("tutor@iiitdwd.ac.in"),
    )
    assert tutor_res.status_code == 200


def test_solve_runs_batches_in_parallel_and_persists_all(monkeypatch):
    import threading
    import time

    _seed_quiz()
    state = {"active": 0, "max_active": 0}
    lock = threading.Lock()

    class _Spec:
        name = "gemini-3.8-flash"

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        qid = 2 if "Question ID 2:" in usr_p else 1
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        time.sleep(0.2)
        with lock:
            state["active"] -= 1
        raw = json.dumps({"solutions": [{"id": qid, "predicted_index": 0, "confidence": "high", "reasoning": "r", "citations": []}]})
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service, "SOLVE_BATCH_SIZE", 1)
    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", lambda *a, **kw: {})
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    resp = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"force_resolve": True},
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    assert sorted(e["question_id"] for e in events if e["type"] == "question_solved") == [1, 2]
    assert state["max_active"] == 2
    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    assert all(q.get("ai_solution") for q in stored["quiz_json"]["questions"])


def test_data_backed_quiz_routing_demotes_degraded_models(monkeypatch):
    from backend.llm_router import LLMRouter, TaskType

    router = LLMRouter()
    monkeypatch.setenv("GEMINI_API_KEY", "test-gem")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    monkeypatch.setattr(
        router,
        "_get_quiz_telemetry_snapshot",
        lambda: {
            "gemini-3.8-flash": {"calls": 77, "success_rate": 0.23, "avg_latency_ms": 19500.0},
            "gemini-4-carbon": {"calls": 30, "success_rate": 0.0, "avg_latency_ms": 700.0},
            "gemini-flash-lite-latest": {"calls": 54, "success_rate": 0.98, "avg_latency_ms": 3380.0},
            "openai/gpt-oss-120b": {"calls": 57, "success_rate": 0.87, "avg_latency_ms": 2470.0},
        },
    )

    ordered = [m.name for m in router.get_candidate_models(TaskType.QUIZ, est_tokens=800)]
    assert ordered[0] in ("gemini-flash-lite-latest", "openai/gpt-oss-120b")
    assert ordered.index("gemini-flash-lite-latest") < ordered.index("gemini-3.8-flash")
    assert ordered.index("openai/gpt-oss-120b") < ordered.index("gemini-4-carbon")

    race_pair = router.get_quiz_race_pair(est_tokens=800)
    assert len(race_pair) == 2
    assert set(race_pair) == {"gemini-flash-lite-latest", "openai/gpt-oss-120b"}


def test_direct_first_skips_rag_and_falls_back_only_for_unsolved(monkeypatch):
    _seed_quiz()
    rag_calls = []
    slide_calls = []

    class _Spec:
        name = "gemini-flash-lite-latest"

    def _fake_rag(course, query, user_email=None, top_cues=8):
        rag_calls.append(query)
        return {"formatted_context": "Lecture 2: ROC-AUC measures classification ranking.", "cues": [], "citations": []}

    def _fake_resources(course):
        slide_calls.append(course)
        return []

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        # Pass 1 (direct, no Course Context): solve only Q1; Pass 2 (with Course Context): solve Q2
        if "### Course Context" not in usr_p:
            assert "1 short phrase" in sys_p
            raw = json.dumps({"solutions": [{"id": 1, "predicted_index": 0, "confidence": "high", "reasoning": "Bagging cuts variance", "citations": []}]})
        else:
            assert "Question ID 2:" in usr_p
            assert "Question ID 1:" not in usr_p
            raw = json.dumps({"solutions": [{"id": 2, "predicted_index": 1, "confidence": "high", "reasoning": "ROC-AUC", "citations": []}]})
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", _fake_rag)
    monkeypatch.setattr(db_manager, "get_course_resources", _fake_resources)
    monkeypatch.setattr(quiz_solver_service.llm_router, "get_quiz_race_pair", lambda est_tokens=0: [])
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    resp = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"use_rag": False, "rag_fallback": True, "concise": True},
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    assert any(e.get("type") == "step" and e["step"]["id"] == "direct_mode" for e in events)
    assert any(e.get("type") == "step" and e["step"]["id"] == "rag_fallback" for e in events)
    assert len(rag_calls) == 1
    assert len(slide_calls) == 1
    assert sorted(e["question_id"] for e in events if e["type"] == "question_solved") == [1, 2]


def test_staggered_hedge_rescues_slow_primary_provider(monkeypatch):
    import time

    _seed_quiz()
    called_models = []

    class _Spec:
        def __init__(self, name):
            self.name = name

    def _fake_invoke_chat(task_type, sys_p, usr_p, preferred_model=None, validate_and_parse=None, **kwargs):
        called_models.append(preferred_model)
        if preferred_model == "openai/gpt-oss-120b":
            time.sleep(0.35)
        raw = json.dumps({
            "solutions": [
                {"id": 1, "predicted_index": 0, "confidence": "high", "reasoning": "Bagging", "citations": []},
                {"id": 2, "predicted_index": 1, "confidence": "high", "reasoning": "ROC-AUC", "citations": []},
            ]
        })
        return validate_and_parse(raw, _Spec(preferred_model))

    monkeypatch.setattr(quiz_solver_service, "HEDGE_DELAY_SEC", 0.05)
    monkeypatch.setattr(
        quiz_solver_service.llm_router,
        "get_quiz_race_pair",
        lambda est_tokens=0: ["openai/gpt-oss-120b", "gemini-flash-lite-latest"],
    )
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    t0 = time.perf_counter()
    resp = client.post(
        "/api/course/Machine%20Learning/quiz/history/lms_attempt_14677_cmid_3838/solve",
        json={"use_rag": False, "concise": True},
        headers=_auth_headers(),
    )
    elapsed = time.perf_counter() - t0
    assert resp.status_code == 200
    assert "openai/gpt-oss-120b" in called_models
    assert "gemini-flash-lite-latest" in called_models
    assert elapsed < 0.30
    done = next(e for e in _parse_sse_events(resp.text) if e["type"] == "done")
    assert done["solved_count"] == 2


def test_extension_quick_solve_is_stateless_and_skips_db_persistence(monkeypatch):
    save_calls = []

    class _Spec:
        name = "openai/gpt-oss-120b"

    def _forbid_save(*args, **kwargs):
        save_calls.append((args, kwargs))
        raise AssertionError("quick-solve must never persist to DB")

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        assert kwargs.get("thinking_budget") == 1024
        assert kwargs.get("max_tokens") == 1536
        raw = json.dumps({
            "solutions": [
                {"id": 1, "predicted_index": 0, "confidence": "high", "reasoning": "Bagging cuts variance", "citations": []}
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(db_manager, "save_course_quiz_history", _forbid_save)
    monkeypatch.setattr(quiz_solver_service.llm_router, "get_quiz_race_pair", lambda est_tokens=0: [])
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    payload = {
        "course_name": "1.7 Introduction to AI in Healthcare",
        "quiz_title": "Mock Quiz",
        "questions": [
            {"id": 1, "question": "Which ensemble reduces variance?", "options": ["Bagging", "Boosting"]}
        ],
    }

    # Unauthenticated -> 401
    r_unauth = client.post("/api/extension/quick-solve", json=payload)
    assert r_unauth.status_code == 401

    # Forbidden extra field -> 422
    r_extra = client.post("/api/extension/quick-solve", json={**payload, "user_email": "spoof@x.com"}, headers=_auth_headers())
    assert r_extra.status_code == 422

    # Authenticated happy path -> 200 with zero DB writes
    resp = client.post("/api/extension/quick-solve", json=payload, headers=_auth_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["used_rag_fallback"] is False
    assert body["solutions"][0]["id"] == 1
    assert body["solutions"][0]["predicted_index"] == 0
    assert save_calls == []


def test_extension_quick_solve_falls_back_to_rag_on_pass1_failure(monkeypatch):
    rag_calls = []

    class _Spec:
        name = "gemini-flash-lite-latest"

    def _fake_rag(course, query, user_email=None, top_cues=8):
        rag_calls.append(query)
        return {"formatted_context": "Lecture 1: Sensitivity measures true positive rate.", "cues": [], "citations": []}

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        if "### Course Context" not in usr_p:
            raise RuntimeError("pass1 transient failure")
        raw = json.dumps({
            "solutions": [
                {"id": 2, "predicted_index": 1, "confidence": "high", "reasoning": "Sensitivity", "citations": []}
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service, "gather_course_knowledge", _fake_rag)
    monkeypatch.setattr(quiz_solver_service.llm_router, "get_quiz_race_pair", lambda est_tokens=0: [])
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    resp = client.post(
        "/api/extension/quick-solve",
        json={
            "course_name": "AI in Healthcare",
            "questions": [{"id": 2, "question": "What measures true positive rate?", "options": ["Specificity", "Sensitivity"]}],
            "rag_fallback": True,
        },
        headers=_auth_headers(),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["used_rag_fallback"] is True
    assert len(rag_calls) == 1
    assert body["solutions"][0]["predicted_index"] == 1


def test_quick_solve_adaptive_thinking_budget_and_parallel_chunking(monkeypatch):
    import re as _re

    class _Spec:
        name = "gemini-3.8-flash"

    calls = []

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        calls.append({"thinking_budget": kwargs.get("thinking_budget"), "max_tokens": kwargs.get("max_tokens"), "usr_p": usr_p})
        qids = [int(m) for m in _re.findall(r"Question ID (\d+):", usr_p)]
        raw = json.dumps({
            "solutions": [
                {"id": qid, "predicted_index": 0, "confidence": "high", "reasoning": f"Solved {qid}", "citations": []}
                for qid in qids
            ]
        })
        return validate_and_parse(raw, _Spec())

    monkeypatch.setattr(quiz_solver_service.llm_router, "get_quiz_race_pair", lambda est_tokens=0: [])
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    # 1. Single math question gets thinking_budget=1024 and returns request_id
    r_math = client.post(
        "/api/extension/quick-solve",
        json={
            "course_name": "Linear Algebra",
            "questions": [{"id": 1, "question": "What are the eigenvalues of $A$?", "options": ["0, -5", "1, 2"]}],
        },
        headers=_auth_headers(),
    )
    assert r_math.status_code == 200
    assert r_math.json()["request_id"]
    assert calls[-1]["thinking_budget"] == 1024

    # 2. Single conceptual question gets thinking_budget=512
    r_concept = client.post(
        "/api/extension/quick-solve",
        json={
            "course_name": "ML",
            "questions": [{"id": 1, "question": "Which protocol encrypts HTTP?", "options": ["TLS", "FTP"]}],
        },
        headers=_auth_headers(),
    )
    assert r_concept.status_code == 200
    assert calls[-1]["thinking_budget"] == 512

    # 3. 12-question page splits into 3 parallel chunks of (5, 5, 2)
    calls.clear()
    bulk_qs = [
        {"id": i, "question": f"Compute rank of matrix {i} with $\\lambda$", "options": ["1", "2"]}
        for i in range(1, 13)
    ]
    r_bulk = client.post(
        "/api/extension/quick-solve",
        json={"course_name": "Linear Algebra", "questions": bulk_qs},
        headers=_auth_headers(),
    )
    assert r_bulk.status_code == 200
    assert len(r_bulk.json()["solutions"]) == 12
    assert len(calls) == 3
    assert all(c["thinking_budget"] == 1536 for c in calls)


def test_math_batch_prefers_reasoning_model_over_flash_lite_and_uses_thinking_hedge_delay(monkeypatch):
    seen_models = []
    seen_timeouts = []

    def _fake_solve_batch(course_name, quiz_title, batch, ctx_str, fallback_cits, preferred_model, actor_email, req_id, **kw):
        seen_models.append(preferred_model)
        return ({int(q["id"]): {"predicted_index": 0, "confidence": "high", "reasoning": "ok", "citations": []} for q in batch}, preferred_model or "mock")

    orig_wait = quiz_solver_service.futures_wait

    def _spy_wait(fs, timeout=None):
        seen_timeouts.append(timeout)
        return orig_wait(fs, timeout=timeout)

    monkeypatch.setattr(quiz_solver_service, "_solve_question_batch", _fake_solve_batch)
    monkeypatch.setattr(quiz_solver_service, "futures_wait", _spy_wait)
    monkeypatch.setattr(
        quiz_solver_service.llm_router,
        "get_quiz_race_pair",
        lambda est_tokens=0: ["gemini-flash-lite-latest", "openai/gpt-oss-120b"],
    )

    math_batch = [{"id": 6, "question": "Find the eigenvalues of matrix $A$.", "options": ["0, -5", "1, 2"]}]
    solved, model_used = quiz_solver_service._solve_batch_hedged(
        "Linear Algebra",
        "Quiz 1",
        math_batch,
        "",
        [],
        quiz_solver_service.SolveQuizRequest(),
        "student1@iiitdwd.ac.in",
        "req_math_hedge",
        batch_idx=0,
        concise=True,
        hedge_delay_sec=None,
        thinking_budget_override=1024,
        max_tokens_override=1536,
    )
    assert solved[6]["predicted_index"] == 0
    assert model_used == "openai/gpt-oss-120b"
    assert seen_models == ["openai/gpt-oss-120b"]
    assert seen_timeouts == [quiz_solver_service.THINKING_HEDGE_DELAY_SEC]


def test_quick_solve_single_page_and_20q_bulk_sharding_with_non_lite_pair(monkeypatch):
    import re as _re
    from backend.llm_router import LLMRouter, ModelSpec

    # 1. Verify LLMRouter.get_quiz_race_pair(exclude_lite=True) skips flash-lite and pairs distinct providers
    router = LLMRouter()
    monkeypatch.setattr(router, "_get_quiz_telemetry_snapshot", lambda: {})
    monkeypatch.setattr(
        router,
        "get_candidate_models",
        lambda task_type, est_tokens=0: [
            ModelSpec(name="gemini-flash-lite-latest", provider="gemini", context_window=1048576, tpm_limit=1000000),
            ModelSpec(name="openai/gpt-oss-120b", provider="groq", context_window=131072, tpm_limit=8000),
            ModelSpec(name="gemini-3-flash-preview", provider="gemini", context_window=1048576, tpm_limit=1000000),
        ],
    )
    pair_normal = router.get_quiz_race_pair(est_tokens=600, exclude_lite=False)
    pair_math = router.get_quiz_race_pair(est_tokens=600, exclude_lite=True)
    assert pair_normal == ["gemini-flash-lite-latest", "openai/gpt-oss-120b"]
    assert pair_math == ["openai/gpt-oss-120b", "gemini-3-flash-preview"]

    # 2. 1-page math happy path (1 question) + 20-question bulk sharding (4 chunks of 5 across 2 non-lite providers)
    invoked = []

    class _Spec:
        def __init__(self, name):
            self.name = name

    def _fake_invoke_chat(task_type, sys_p, usr_p, validate_and_parse=None, **kwargs):
        m_name = kwargs.get("preferred_model") or "openai/gpt-oss-120b"
        qids = [int(m) for m in _re.findall(r"Question ID (\d+):", usr_p)]
        invoked.append({
            "model": m_name,
            "qids": qids,
            "thinking_budget": kwargs.get("thinking_budget"),
            "max_tokens": kwargs.get("max_tokens"),
        })
        raw = json.dumps({
            "solutions": [
                {"id": qid, "predicted_index": 1, "confidence": "high", "reasoning": f"Derived Q{qid}", "citations": []}
                for qid in qids
            ]
        })
        return validate_and_parse(raw, _Spec(m_name))

    monkeypatch.setattr(
        quiz_solver_service.llm_router,
        "get_quiz_race_pair",
        lambda est_tokens=0, exclude_lite=False: (
            ["openai/gpt-oss-120b", "gemini-3-flash-preview"]
            if exclude_lite
            else ["gemini-flash-lite-latest", "openai/gpt-oss-120b"]
        ),
    )
    monkeypatch.setattr(quiz_solver_service.llm_router, "invoke_chat", _fake_invoke_chat)

    # Scenario A: 1-page happy path (single math question) -> 1 LLM call, thinking_budget=1024, no flash-lite
    r_one = client.post(
        "/api/extension/quick-solve",
        json={
            "course_name": "Applied Mathematics for Data Science",
            "quiz_title": "Quiz 1",
            "questions": [{
                "id": 7,
                "question": "What are the eigenvalues of $A = \\begin{bmatrix}-1 & 2\\\\2 & -4\\end{bmatrix}$?",
                "options": ["$\\lambda = 1, -6$", "$\\lambda = 0, -5$", "$\\lambda = 5, 0$"],
            }],
        },
        headers=_auth_headers(),
    )
    assert r_one.status_code == 200
    assert r_one.json()["request_id"]
    assert len(invoked) == 1
    assert invoked[0]["model"] == "openai/gpt-oss-120b"
    assert invoked[0]["thinking_budget"] == 1024
    assert invoked[0]["max_tokens"] == 1536

    # Scenario B: Bulk 20-question math page -> 4 parallel chunks of 5, sharded 2 Groq + 2 Gemini Flash, 0 flash-lite
    invoked.clear()
    bulk_20 = [
        {
            "id": i,
            "question": f"Linear algebra Q{i}: find $\\dim N(A^T)$ for rank(A) = {i % 5}.",
            "options": ["$n=8$", "$n=4$", "$n=0$"],
        }
        for i in range(1, 21)
    ]
    r_bulk = client.post(
        "/api/extension/quick-solve",
        json={"course_name": "Applied Mathematics for Data Science", "quiz_title": "Quiz 1", "questions": bulk_20},
        headers=_auth_headers(),
    )
    assert r_bulk.status_code == 200
    body = r_bulk.json()
    assert len(body["solutions"]) == 20
    assert len(invoked) == 4
    assert sorted(len(c["qids"]) for c in invoked) == [5, 5, 5, 5]
    assert all(c["thinking_budget"] == 1536 and c["max_tokens"] == 3072 for c in invoked)
    assert all("flash-lite" not in c["model"] for c in invoked)
    assert sorted(c["model"] for c in invoked) == [
        "gemini-3-flash-preview",
        "gemini-3-flash-preview",
        "openai/gpt-oss-120b",
        "openai/gpt-oss-120b",
    ]



