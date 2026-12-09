"""Unit tests for unified AI response metadata (model, timestamp, time taken, cache preservation)."""

import json
from unittest.mock import MagicMock

from backend.ai_metadata import (
    attach_ai_metadata,
    build_ai_metadata,
    resolve_model_display_name,
    utc_now_iso,
)
from backend.database import RelationalDBManager
from backend.llm_router import LLMRouter, TaskType
from backend.redis_service import RedisCacheService


def test_resolve_model_display_name_maps_registered_and_unregistered_ids():
    assert resolve_model_display_name("gemini-3.8-flash") == "Gemini 3.8 Flash"
    assert resolve_model_display_name("models/gemini-4-neon") == "Gemini 4 Neon"
    assert resolve_model_display_name("Gemini 3.8 Flash") == "Gemini 3.8 Flash"
    assert resolve_model_display_name("Cached") is None
    assert resolve_model_display_name("Cached", default="Heuristic") == "Heuristic"
    assert resolve_model_display_name("llama-3.3-70b-versatile") == "Llama 3.3 70B Versatile"


def test_attach_ai_metadata_preserves_original_cached_fields():
    cached_payload = {
        "answer": "42",
        "model": "gemini-3.8-flash",
        "generated_at": "2026-12-01T10:00:00Z",
        "response_time_ms": 2340,
        "request_id": "req_orig_123",
    }
    out = attach_ai_metadata(
        dict(cached_payload),
        model="gemini-4-neon",
        response_time_ms=3,  # Redis lookup latency must NOT overwrite 2340ms
        generated_at="2026-12-08T18:00:00Z",
        cached=True,
    )
    assert out["cached"] is True
    assert out["model"] == "Gemini 3.8 Flash"
    assert out["generated_at"] == "2026-12-01T10:00:00Z"
    assert out["response_time_ms"] == 2340
    assert out["request_id"] == "req_orig_123"


def test_llm_router_invoke_chat_records_contextvar_last_call_meta(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    router = LLMRouter()
    router.reset_last_call_meta()

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.headers = {}
    fake_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "Hello from Gemini"}]}}]
    }

    result = router.invoke_chat(
        TaskType.QUIZ,
        system_prompt="sys",
        user_prompt="user",
        preferred_model="gemini-3.8-flash",
        request_id="req_test_999",
        post_fn=lambda *a, **kw: fake_resp,
    )
    assert result == "Hello from Gemini"
    meta = router.get_last_call_meta()
    assert meta is not None
    assert meta["model"] == "gemini-3.8-flash"
    assert meta["model_display_name"] == "Gemini 3.8 Flash"
    assert meta["request_id"] == "req_test_999"
    assert meta["latency_ms"] >= 1
    assert meta["generated_at"].endswith("Z")


def test_redis_set_query_preserves_response_time_generated_at_and_request_id():
    svc = RedisCacheService()
    svc.enabled = True
    fake_client = MagicMock()
    svc.client = fake_client

    ok = svc.set_query(
        video_id="vid_1",
        query="What is PCA?",
        model_id="auto",
        data={
            "answer": "Principal Component Analysis",
            "model": "Gemini 3.8 Flash",
            "response_time_ms": 1720,
            "generated_at": "2026-12-08T12:00:00Z",
            "request_id": "req_abc123",
        },
        ttl_seconds=60,
    )
    assert ok is True
    assert fake_client.setex.called
    stored_json = json.loads(fake_client.setex.call_args[0][2])
    assert stored_json["model"] == "Gemini 3.8 Flash"
    assert stored_json["response_time_ms"] == 1720
    assert stored_json["generated_at"] == "2026-12-08T12:00:00Z"
    assert stored_json["request_id"] == "req_abc123"


def test_quiz_explanation_memory_cache_preserves_metadata(monkeypatch):
    monkeypatch.setattr(RelationalDBManager, "postgres_url", property(lambda self: ""))
    db = RelationalDBManager.__new__(RelationalDBManager)
    db._quiz_explanations_memory_cache = {}
    db._course_quiz_explanations_memory = {}

    ts = utc_now_iso()
    assert db.save_quiz_explanation(
        "vid_99",
        1,
        "Detailed proof here.",
        model="Gemini 3.8 Flash",
        response_time_ms=1450,
        generated_at=ts,
    )
    rec = db.get_quiz_explanation_with_meta("vid_99", 1)
    assert rec["detailed_explanation"] == "Detailed proof here."
    assert rec["model"] == "Gemini 3.8 Flash"
    assert rec["response_time_ms"] == 1450
    assert rec["generated_at"] == ts
    assert db.get_quiz_explanation("vid_99", 1) == "Detailed proof here."

    assert db.save_course_quiz_explanation(
        "1.1 Applied Mathematics",
        "q-2",
        "Course proof here.",
        model="Gemini 4 Neon",
        response_time_ms=2110,
        generated_at=ts,
    )
    crec = db.get_course_quiz_explanation_with_meta("1.1 Applied Mathematics", "q-2")
    assert crec["detailed_explanation"] == "Course proof here."
    assert crec["model"] == "Gemini 4 Neon"
    assert crec["response_time_ms"] == 2110
    assert crec["generated_at"] == ts


def test_build_ai_metadata_filters_invalid_response_time():
    meta = build_ai_metadata(model="gemini-4-neon", response_time_ms=-5)
    assert meta["model"] == "Gemini 4 Neon"
    assert "response_time_ms" not in meta
    assert meta["generated_at"].endswith("Z")
