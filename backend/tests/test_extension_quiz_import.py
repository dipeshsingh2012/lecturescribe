import pytest
from fastapi.testclient import TestClient

from backend.auth_dependencies import create_session_token
from backend.database import db_manager
from backend.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _quiz_import_test_env(monkeypatch):
    monkeypatch.setattr(type(db_manager), "postgres_url", property(lambda self: ""))
    db_manager._course_quiz_history_memory.clear()
    profiles = {
        "student@iiitdwd.ac.in": {
            "email": "student@iiitdwd.ac.in",
            "name": "Student One",
            "role": "student",
            "system_role": "student",
        }
    }
    monkeypatch.setattr(db_manager, "get_user_profile", lambda e: profiles.get((e or "").strip().lower()))
    monkeypatch.setattr(
        db_manager,
        "resolve_course_canonical_name",
        lambda name: "1.7 Introduction to AI in Healthcare" if "healthcare" in name.lower() else name,
    )
    yield
    db_manager._course_quiz_history_memory.clear()


def _auth_headers(email: str = "student@iiitdwd.ac.in") -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session_token(email)}"}


def _sample_payload(**overrides):
    base = {
        "lms_platform": "moodle",
        "quiz_title": "Quiz 1",
        "course_name": "1.7 Introduction to AI in Healthcare",
        "page_url": "https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&cmid=3296",
        "attempt_id": "12025",
        "cmid": "3296",
        "summary_info": {
            "status": "Finished",
            "duration": "10 mins 42 secs",
            "grade": "25.00 out of 25.00 (100%)",
        },
        "questions": [
            {
                "id": 13,
                "question": "What is the focus of Explainable AI (XAI)?",
                "options": ["Data compression", "Making AI decisions interpretable", "Reducing cost", "Making models faster"],
                "correct_index": 1,
                "selected_index": 0,
                "lms_state": "Incorrect",
                "lms_grade": "Mark 0.00 out of 1.00",
            },
            {
                "id": 1,
                "question": "Which chatbot developed in the 1960s laid the foundation for modern conversational AI?",
                "options": ["Watson", "Shakey", "ELIZA", "MYCIN"],
                "correct_index": 2,
                "selected_index": 2,
                "lms_state": "Correct",
                "lms_grade": "Mark 1.00 out of 1.00",
            },
        ],
        "import_answers": True,
        "save": True,
    }
    base.update(overrides)
    return base


def test_import_extension_quiz_valid_json_and_server_scoring():
    resp = client.post("/api/extension/import-quiz", json=_sample_payload(), headers=_auth_headers())
    assert resp.status_code == 200
    data = resp.json()
    assert data["saved"] is True
    assert data["already_existed"] is False
    assert data["quiz_id"] == "lms_attempt_12025_cmid_3296"
    assert data["source"] == "original_lms"
    assert data["is_original_lms"] is True
    assert data["question_count"] == 2
    assert data["score"] == 1
    assert data["completed"] is True
    assert data["deep_link_path"] == "/course/1-7-introduction-to-ai-in-healthcare?tab=quiz&quiz=lms_attempt_12025_cmid_3296"

    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_12025_cmid_3296")
    assert stored is not None
    assert stored["answers"] == {"1": 2, "13": 0}
    assert [q["id"] for q in stored["quiz_json"]["questions"]] == [1, 13]


def test_import_extension_quiz_id_fallbacks():
    # Fallback 1: extract attempt & cmid from page_url
    res_url = client.post(
        "/api/extension/import-quiz",
        json=_sample_payload(attempt_id=None, cmid=None, save=False),
        headers=_auth_headers(),
    )
    assert res_url.status_code == 200
    assert res_url.json()["quiz_id"] == "lms_attempt_12025_cmid_3296"

    # Fallback 2: deterministic hash when attempt & cmid unavailable
    res_hash = client.post(
        "/api/extension/import-quiz",
        json=_sample_payload(attempt_id="", cmid="", page_url="https://moodle.local/mod/quiz/review.php", save=False),
        headers=_auth_headers(),
    )
    assert res_hash.status_code == 200
    assert res_hash.json()["quiz_id"].startswith("lms_import_")


def test_import_extension_quiz_idempotent_reimport_overwrites_quiz_json():
    partial = _sample_payload(
        questions=[
            {
                "id": 1,
                "question": "Q1 stem",
                "options": ["A", "B"],
                "correct_index": 0,
                "selected_index": 0,
            }
        ]
    )
    r1 = client.post("/api/extension/import-quiz", json=partial, headers=_auth_headers())
    assert r1.status_code == 200
    assert r1.json()["already_existed"] is False
    assert r1.json()["question_count"] == 1

    full = _sample_payload(
        questions=[
            {"id": 1, "question": "Q1 stem", "options": ["A", "B"], "correct_index": 0, "selected_index": 0},
            {"id": 2, "question": "Q2 stem", "options": ["C", "D"], "correct_index": 1, "selected_index": 1},
            {"id": 3, "question": "Q3 stem", "options": ["E", "F"], "correct_index": 0, "selected_index": 1},
        ]
    )
    r2 = client.post("/api/extension/import-quiz", json=full, headers=_auth_headers())
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["already_existed"] is True
    assert d2["question_count"] == 3
    assert d2["score"] == 2

    stored = db_manager.get_course_quiz_history_by_id("lms_attempt_12025_cmid_3296")
    assert stored["total_questions"] == 3
    assert len(stored["quiz_json"]["questions"]) == 3


def test_import_extension_quiz_requires_valid_bearer_token():
    no_auth = client.post("/api/extension/import-quiz", json=_sample_payload())
    assert no_auth.status_code == 401

    bad_auth = client.post(
        "/api/extension/import-quiz",
        json=_sample_payload(),
        headers={"Authorization": "Bearer v1.invalid.token"},
    )
    assert bad_auth.status_code == 401


@pytest.mark.parametrize(
    "bad_override",
    [
        {"user_email": "spoofed@evil.com"},
        {"role": "tutor"},
        {"questions": []},
        {
            "questions": [
                {"id": 1, "question": "   ", "options": ["A", "B"], "correct_index": 0}
            ]
        },
        {
            "questions": [
                {"id": 1, "question": "Valid", "options": ["Only one"], "correct_index": 0}
            ]
        },
        {
            "questions": [
                {"id": 1, "question": "Valid", "options": ["A", "  "], "correct_index": 0}
            ]
        },
        {
            "questions": [
                {"id": 1, "question": "Valid", "options": ["A", "B"], "correct_index": 2}
            ]
        },
        {
            "questions": [
                {"id": 1, "question": "Valid", "options": ["A", "B"], "correct_index": 0, "selected_index": 3}
            ]
        },
        {"summary_info": {f"k{i}": "v" for i in range(21)}},
    ],
)
def test_import_extension_quiz_rejects_invalid_and_extra_fields(bad_override):
    resp = client.post(
        "/api/extension/import-quiz",
        json=_sample_payload(**bad_override),
        headers=_auth_headers(),
    )
    assert resp.status_code == 422


def test_import_in_progress_quiz_nullable_key_and_review_upgrade():
    in_progress_payload = _sample_payload(
        attempt_mode="in_progress",
        page_url="https://learning.iiitdwd.ac.in/mod/quiz/attempt.php?attempt=14677&cmid=3838",
        attempt_id="14677",
        cmid="3838",
        summary_info={},
        questions=[
            {
                "id": 1,
                "question": "What is supervised learning?",
                "options": ["Labeled data training", "Unlabeled clustering"],
                "correct_index": None,
                "selected_index": 0,
            },
            {
                "id": 2,
                "question": "What is overfitting?",
                "options": ["High bias", "Memorizing noise"],
                "correct_index": None,
                "selected_index": None,
            },
        ],
    )
    r1 = client.post("/api/extension/import-quiz", json=in_progress_payload, headers=_auth_headers())
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["quiz_id"] == "lms_attempt_14677_cmid_3838"
    assert d1["attempt_mode"] == "in_progress"
    assert d1["has_answer_key"] is False
    assert d1["completed"] is False
    assert d1["score"] == 0

    stored1 = db_manager.get_course_quiz_history_by_id("lms_attempt_14677_cmid_3838")
    assert stored1["answers"] == {"1": 0}
    assert stored1["quiz_json"]["questions"][0]["correct_index"] is None

    history1 = db_manager.get_course_quiz_history("1.7 Introduction to AI in Healthcare", user_email="student@iiitdwd.ac.in")
    assert len(history1) == 1
    assert history1[0]["has_answer_key"] is False
    assert history1[0]["attempt_mode"] == "in_progress"

    review_upgrade_payload = _sample_payload(
        attempt_mode="review",
        page_url="https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=14677&cmid=3838",
        attempt_id="14677",
        cmid="3838",
        questions=[
            {
                "id": 1,
                "question": "What is supervised learning?",
                "options": ["Labeled data training", "Unlabeled clustering"],
                "correct_index": 0,
                "selected_index": 0,
            },
            {
                "id": 2,
                "question": "What is overfitting?",
                "options": ["High bias", "Memorizing noise"],
                "correct_index": 1,
                "selected_index": 0,
            },
        ],
    )
    r2 = client.post("/api/extension/import-quiz", json=review_upgrade_payload, headers=_auth_headers())
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["already_existed"] is True
    assert d2["attempt_mode"] == "review"
    assert d2["has_answer_key"] is True
    assert d2["completed"] is True
    assert d2["score"] == 1

    history2 = db_manager.get_course_quiz_history("1.7 Introduction to AI in Healthcare", user_email="student@iiitdwd.ac.in")
    assert len(history2) == 1
    assert history2[0]["has_answer_key"] is True
    assert history2[0]["attempt_mode"] == "review"


def test_import_emits_structured_info_logs(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="lecturescribe.lms_quiz"):
        resp = client.post("/api/extension/import-quiz", json=_sample_payload(), headers=_auth_headers())

    assert resp.status_code == 200
    messages = [rec.getMessage() for rec in caplog.records if rec.name == "lecturescribe.lms_quiz"]
    assert any("[ExtQuizImport] Received" in m for m in messages)
    assert any("[ExtQuizImport] Normalized" in m and "quiz_id=lms_attempt_12025_cmid_3296" in m for m in messages)
    assert any("[ExtQuizImport] Persisted" in m and "deep_link=/course/" in m for m in messages)
