"""Regression and security tests for LectureScribe Course Summary hardening."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import main as main_mod
from backend.rag_engine import Llama3PineconeRAGStore
from backend.redis_service import RedisCacheService


def test_redis_delete_and_single_flight_lock():
    svc = RedisCacheService.__new__(RedisCacheService)
    svc.enabled = True
    store = {}

    class FakeRedis:
        def delete(self, key):
            store.pop(key, None)
            return 1

        def set(self, key, value, nx=False, ex=None):
            if nx and key in store:
                return False
            store[key] = value
            return True

        def get(self, key):
            return store.get(key)

    svc.client = FakeRedis()
    store["ls:course_summary:linear-algebra"] = '{"executive_summary":"ok"}'
    assert svc.delete_course_summary("Linear-Algebra") is True
    assert "ls:course_summary:linear-algebra" not in store

    token = svc.acquire_course_summary_lock("linear-algebra", ttl_seconds=60)
    assert isinstance(token, str) and len(token) > 0
    assert svc.acquire_course_summary_lock("linear-algebra", ttl_seconds=60) is None
    assert svc.release_course_summary_lock("linear-algebra", "wrong-token") is False
    assert svc.release_course_summary_lock("linear-algebra", token) is True
    assert svc.acquire_course_summary_lock("linear-algebra", ttl_seconds=60) is not None


def test_generate_course_summary_routes_via_llm_router_and_normalizes_core_theories(monkeypatch):
    engine = Llama3PineconeRAGStore.__new__(Llama3PineconeRAGStore)
    engine._filter_substantive_cues = lambda cues: cues

    raw_llm_json = json.dumps({
        "executive_summary": "A rigorous overview of linear algebra and matrix methods.",
        "thematic_modules": [
            {
                "module_title": "Module 1: Vector Spaces",
                "lectures_covered": ["Lecture 1", "Lecture 2"],
                "core_theories": "Basis, dimension, and orthogonality form the core.",
                "key_takeaways": ["Rank-nullity theorem"]
            }
        ],
        "core_formulas_and_definitions": [
            {
                "term": "Orthogonality",
                "formula_or_def": "$v^T w = 0$",
                "significance": "Defines perpendicular vectors."
            }
        ],
        "lecture_summaries": [
            {
                "lecture_id": "v1",
                "lecture_title": "Lecture 1",
                "topics": ["Vector Spaces", "Gaussian Elimination"],
                "synopsis": "Intro to linear systems.",
                "key_points": ["Row picture", "Column picture"]
            },
            {
                "lecture_id": "v2",
                "lecture_title": "Lecture 2",
                "topics": ["Orthogonality"],
                "synopsis": "Inner products and projections.",
                "key_points": ["Gram-Schmidt"]
            }
        ],
        "master_exam_checklist": ["Derive Gram-Schmidt"]
    })

    captured = {}

    def fake_invoke_chat(**kwargs):
        captured.update(kwargs)
        spec = SimpleNamespace(provider="gemini", name="gemini-3.8-flash")
        return kwargs["validate_and_parse"](raw_llm_json, spec)

    from backend import llm_router as llm_router_mod
    monkeypatch.setattr(llm_router_mod.llm_router, "invoke_chat", fake_invoke_chat)

    result = engine.generate_course_summary(
        course_name="Linear Algebra",
        lectures_data=[
            {"video_id": "v1", "title": "Lecture 1", "summary": "Summary 1"},
            {"video_id": "v2", "title": "Lecture 2", "summary": "Summary 2"},
        ],
    )

    assert captured["caller"] == "generate_course_summary"
    assert captured["json_mode"] is True
    assert captured["max_tokens"] == 8192
    assert '"core_themes"' in captured["system_prompt"]
    assert '"core_theories"' not in captured["system_prompt"]
    assert result["thematic_modules"][0]["core_themes"] == "Basis, dimension, and orthogonality form the core."
    assert "core_theories" not in result["thematic_modules"][0]
    assert set(result["core_formulas_and_definitions"][0].keys()) == {"term", "formula_or_def", "significance"}
    assert result["lecture_summaries"][0]["topics"] == ["Vector Spaces", "Gaussian Elimination"]
    assert result["model"] == "Gemini gemini-3.8-flash"


def test_parse_and_validate_rejects_incomplete_course_summary():
    engine = Llama3PineconeRAGStore.__new__(Llama3PineconeRAGStore)
    fake_logger = MagicMock()

    # Empty thematic_modules rejected
    bad_modules = json.dumps({
        "executive_summary": "Overview text.",
        "thematic_modules": [],
        "lecture_summaries": [{"lecture_id": "v1", "lecture_title": "L1", "synopsis": "S1", "key_points": ["K1"]}],
    })
    assert engine._parse_and_validate_course_summary(bad_modules, "Math", "math", 1, fake_logger) is None

    # Low lecture coverage (<60%) rejected
    low_coverage = json.dumps({
        "executive_summary": "Overview text.",
        "thematic_modules": [{"module_title": "M1", "core_themes": "Core theme synthesis"}],
        "lecture_summaries": [{"lecture_id": "v1", "lecture_title": "L1", "synopsis": "S1", "key_points": ["K1"]}],
    })
    assert engine._parse_and_validate_course_summary(low_coverage, "Math", "math", 10, fake_logger) is None


def test_course_summary_request_forbids_extra_fields():
    with pytest.raises(ValidationError):
        main_mod.CourseSummaryRequest(regenerate=True, user_email="spoofed@example.com")


def test_regenerate_requires_authentication_and_uses_catalog_only(monkeypatch):
    client = TestClient(main_mod.app)

    # 1. Unauthenticated regenerate=true -> 401
    resp_unauth = client.post("/api/course/linear-algebra/summary", json={"regenerate": True})
    assert resp_unauth.status_code == 401

    # 2. Extra field user_email -> 422
    resp_extra = client.post("/api/course/linear-algebra/summary", json={"regenerate": False, "user_email": "x@y.com"})
    assert resp_extra.status_code == 422

    # 3. Authenticated regenerate=true -> passes user_email=None to get_course_details & writes single canonical slug
    main_mod.app.dependency_overrides[main_mod._ext_get_optional_current_user] = lambda: {
        "email": "student@example.com",
        "is_tutor": False,
    }
    try:
        details_calls = []
        saved_db = []
        saved_redis = []

        monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda name: "1.1 Linear Algebra")

        def fake_get_details(cname, user_email=None):
            details_calls.append((cname, user_email))
            return {
                "course_name": "1.1 Linear Algebra",
                "lectures": [{"video_id": "v1", "title": "Lecture 1"}],
            }

        monkeypatch.setattr(main_mod.db_manager, "get_course_details", fake_get_details)
        monkeypatch.setattr(main_mod.db_manager, "get_saved_video", lambda vid: {"title": "Lecture 1", "cues": []})
        monkeypatch.setattr(
            main_mod.db_manager,
            "get_lecture_summaries",
            lambda vid: {"comprehensive": {"markdownText": "Comprehensive notes", "updatedAt": "2026-01-01"}},
        )
        monkeypatch.setattr(
            main_mod.db_manager,
            "save_course_summary",
            lambda cname, data: saved_db.append((cname, data)) or True,
        )
        monkeypatch.setattr(
            main_mod.pinecone_rag_engine,
            "generate_course_summary",
            lambda **kwargs: {
                "course_name": "1.1 Linear Algebra",
                "course_slug": "1-1-linear-algebra",
                "executive_summary": "Full summary.",
                "thematic_modules": [{"module_title": "M1", "core_themes": "Themes"}],
                "core_formulas_and_definitions": [],
                "lecture_summaries": [{"lecture_id": "v1", "lecture_title": "Lecture 1", "topics": ["Vectors"]}],
                "master_exam_checklist": ["Review"],
                "model": "Gemini gemini-3.8-flash",
            },
        )

        fake_redis = MagicMock()
        fake_redis.acquire_course_summary_lock.return_value = "tok123"
        fake_redis.release_course_summary_lock.return_value = True
        fake_redis.set_course_summary.side_effect = lambda slug, data, ttl_seconds=86400: saved_redis.append(slug) or True
        monkeypatch.setattr(main_mod, "redis_cache", fake_redis)

        resp_ok = client.post("/api/course/linear-algebra/summary", json={"regenerate": True})
        assert resp_ok.status_code == 200
        body = resp_ok.json()
        assert body["course_slug"] == "1-1-linear-algebra"
        assert body["is_stale"] is False
        assert len(body["source_fingerprint"]) == 16
        # Catalog-only isolation verified
        assert details_calls == [("1.1 Linear Algebra", None)]
        # Single canonical slug write verified
        assert len(saved_db) == 1
        assert saved_redis == ["1-1-linear-algebra"]
        fake_redis.release_course_summary_lock.assert_called_once_with("1-1-linear-algebra", "tok123")
    finally:
        main_mod.app.dependency_overrides.clear()


def test_evenly_sampled_cues_and_stale_fingerprint_detection(monkeypatch):
    cues = [{"time": f"{i:02d}:00", "text": f"Cue number {i}"} for i in range(100)]
    sampled = main_mod._sample_lecture_cues_evenly(cues, max_cues=10)
    assert len(sampled) == 10
    assert sampled[0]["text"] == "Cue number 0"
    assert sampled[-1]["text"] == "Cue number 99"

    # Stale detection on Redis cache hit
    monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda name: "Linear Algebra")
    monkeypatch.setattr(main_mod, "_compute_live_catalog_fingerprint", lambda title: "newfingerprint99")

    fake_redis = MagicMock()
    fake_redis.get_course_summary.return_value = {
        "course_name": "Linear Algebra",
        "executive_summary": "Cached overview",
        "thematic_modules": [{"module_title": "M1", "core_theories": "Legacy field value"}],
        "source_fingerprint": "oldfingerprint00",
    }
    monkeypatch.setattr(main_mod, "redis_cache", fake_redis)

    res = main_mod._execute_course_summary_pipeline("linear-algebra", is_regenerate=False)
    assert res["is_stale"] is True
    assert res["thematic_modules"][0]["core_themes"] == "Legacy field value"
