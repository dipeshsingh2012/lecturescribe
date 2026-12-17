"""Unit tests for LectureScribe's thin LLM-Pulse telemetry adapter."""
from __future__ import annotations

import backend.llm_audit as audit_mod


def test_metadata_extractors_and_classifiers():
    assert audit_mod.classify_http_status(200) == "success"
    assert audit_mod.classify_http_status(429) == "rate_limited"
    assert audit_mod.classify_http_status(504) == "timeout"
    assert "[REDACTED]" in audit_mod.sanitize_error_message("Failed Bearer secret_tok_123")

    gmeta = audit_mod.extract_gemini_metadata(
        {
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 40, "totalTokenCount": 140},
            "candidates": [{"finishReason": "STOP"}],
        }
    )
    assert gmeta["total_tokens"] == 140
    assert gmeta["finish_reason"] == "STOP"

    qmeta = audit_mod.extract_groq_metadata(
        {
            "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            "choices": [{"finish_reason": "stop"}],
        }
    )
    assert qmeta["total_tokens"] == 70
    assert qmeta["finish_reason"] == "stop"


def test_record_llm_event_ships_to_llm_pulse_and_hashes_email(monkeypatch):
    shipped = []
    monkeypatch.setattr(audit_mod, "_ship_event", lambda ev: shipped.append(ev))

    ev = audit_mod.record_llm_event(
        provider="gemini",
        model_name="gemini-2.5-flash",
        status="success",
        task_type="summary_sections",
        latency_ms=850,
        prompt_tokens=200,
        completion_tokens=60,
        video_id="vid_1",
        course_name="CS101",
        user_email="student@example.com",
        sync=True,
    )
    assert ev is not None
    assert len(shipped) == 1
    assert shipped[0]["domain"] == "summary_sections"
    assert shipped[0]["context_tags"] == {"video_id": "vid_1", "course_name": "CS101"}
    assert shipped[0]["actor_id"].startswith("user_")
    assert "student@example.com" not in str(shipped[0])


def test_extract_response_headers_filters_and_handles_invalid_inputs():
    headers = {
        "Retry-After": "12",
        "X-Request-Id": "req_abc",
        "X-RateLimit-Remaining-Tokens": "4200",
        "Authorization": "Bearer super_secret",
        "Content-Type": "application/json",
    }
    extracted = audit_mod.extract_response_headers(headers)
    assert extracted == {
        "retry-after": "12",
        "x-request-id": "req_abc",
        "x-ratelimit-remaining-tokens": "4200",
    }
    assert audit_mod.extract_response_headers(None) == {}
    assert audit_mod.extract_response_headers("not-a-mapping") == {}

