import json
import requests

import backend.llm_audit as audit_mod
import backend.main as main_mod
from backend.llm_router import LLMRouter, TaskType


def test_sanitize_error_message_redacts_secrets():
    raw = (
        "HTTPSConnectionPool error for "
        "https://generativelanguage.googleapis.com/v1beta/models/gemini:generateContent?key=AIzaSySecretKey1234567890 "
        "Bearer gsk_SuperSecretGroqToken12345"
    )
    cleaned = audit_mod.sanitize_error_message(raw)
    assert "AIzaSySecretKey1234567890" not in cleaned
    assert "gsk_SuperSecretGroqToken12345" not in cleaned
    assert "[REDACTED]" in cleaned


def test_classify_exception_distinguishes_timeout_and_network():
    st_to, code_to, et_to = audit_mod.classify_exception(requests.exceptions.ReadTimeout("read timed out"))
    assert st_to == "timeout"
    assert code_to == 504
    assert et_to == "ReadTimeout"

    st_net, code_net, et_net = audit_mod.classify_exception(requests.exceptions.ConnectionError("dns failed"))
    assert st_net == "network_error"
    assert code_net is None
    assert et_net == "ConnectionError"


def test_extract_gemini_and_groq_metadata():
    gem_json = {
        "usageMetadata": {
            "promptTokenCount": 1200,
            "candidatesTokenCount": 400,
            "totalTokenCount": 1600,
            "thoughtsTokenCount": 100,
            "cachedContentTokenCount": 300,
        },
        "candidates": [{"finishReason": "STOP"}],
        "modelVersion": "gemini-3.8-flash-001",
    }
    gmeta = audit_mod.extract_gemini_metadata(gem_json, {"x-request-id": "req-g1"})
    assert gmeta["prompt_tokens"] == 1200
    assert gmeta["completion_tokens"] == 400
    assert gmeta["total_tokens"] == 1600
    assert gmeta["reasoning_tokens"] == 100
    assert gmeta["cached_tokens"] == 300
    assert gmeta["finish_reason"] == "STOP"
    assert gmeta["extra_metadata"]["headers"]["x-request-id"] == "req-g1"

    groq_json = {
        "usage": {
            "prompt_tokens": 500,
            "completion_tokens": 250,
            "total_tokens": 750,
            "queue_time": 0.01,
        },
        "choices": [{"finish_reason": "stop"}],
        "x_groq": {"id": "req_groq_99"},
    }
    qmeta = audit_mod.extract_groq_metadata(groq_json, {"x-ratelimit-remaining-tokens": "5000"})
    assert qmeta["prompt_tokens"] == 500
    assert qmeta["completion_tokens"] == 250
    assert qmeta["finish_reason"] == "stop"
    assert qmeta["extra_metadata"]["groq_id"] == "req_groq_99"
    assert qmeta["extra_metadata"]["headers"]["x-ratelimit-remaining-tokens"] == "5000"


def test_invoke_chat_records_timeout_fallback_and_success_with_shared_request_id(monkeypatch):
    captured = []
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeKey12345678901234567890")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setattr(audit_mod, "record_llm_event", lambda **kw: captured.append(kw))

    router = LLMRouter()
    monkeypatch.setattr(router, "_save_to_redis", lambda: None)
    monkeypatch.setattr(router, "_load_from_redis", lambda: None)

    call_count = {"n": 0}

    class FakeResp:
        status_code = 200
        headers = {"x-request-id": "ok-2"}
        text = ""

        def json(self):
            return {
                "candidates": [{"content": {"parts": [{"text": "Recovered answer"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 20, "totalTokenCount": 70},
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise requests.exceptions.ReadTimeout("Read timed out after 30s")
        return FakeResp()

    res = router.invoke_chat(
        TaskType.SUMMARY_SECTIONS,
        "sys",
        "usr",
        timeout=30,
        post_fn=fake_post,
        caller="test_suite",
        video_id="vid-42",
    )

    assert res == "Recovered answer"
    assert len(captured) == 2
    assert captured[0]["status"] == "timeout"
    assert captured[0]["error_type"] == "ReadTimeout"
    assert captured[0]["attempt_index"] == 0
    assert captured[0]["timeout_sec"] == 30
    assert captured[1]["status"] == "success"
    assert captured[1]["attempt_index"] == 1
    assert captured[1]["total_tokens"] == 70
    assert captured[0]["request_id"] == captured[1]["request_id"]
    assert captured[1]["video_id"] == "vid-42"


def test_llm_audit_dashboard_and_export_endpoints(monkeypatch):
    sample_rows = [
        {
            "id": 1,
            "request_id": "r1",
            "attempt_index": 0,
            "provider": "gemini",
            "model_name": "gemini-3.8-flash",
            "task_type": "comprehensive_summary",
            "caller": "rag_engine",
            "status": "timeout",
            "http_status_code": 504,
            "error_type": "ReadTimeout",
            "error_message": "timed out",
            "latency_ms": 120000,
            "timeout_sec": 120,
            "total_tokens": None,
            "tokens_per_sec": None,
            "extra_metadata": {},
            "created_at": "2026-12-04T10:00:00+00:00",
        },
        {
            "id": 2,
            "request_id": "r1",
            "attempt_index": 1,
            "provider": "groq",
            "model_name": "openai/gpt-oss-120b",
            "task_type": "comprehensive_summary",
            "caller": "rag_engine",
            "status": "success",
            "http_status_code": 200,
            "finish_reason": "stop",
            "latency_ms": 2000,
            "timeout_sec": 90,
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "total_tokens": 1500,
            "tokens_per_sec": 250.0,
            "extra_metadata": {},
            "created_at": "2026-12-04T10:02:00+00:00",
        },
    ]

    monkeypatch.setattr(main_mod.db_manager, "get_llm_audit_events", lambda **kw: list(sample_rows))

    dash = main_mod.get_llm_audit_dashboard_endpoint(window="24h", task_type=None, provider=None, model_name=None)
    assert dash["status"] == "success"
    assert dash["kpis"]["total_calls"] == 2
    assert dash["kpis"]["success_count"] == 1
    assert dash["kpis"]["timeout_count"] == 1
    assert dash["kpis"]["fallback_attempts"] == 1
    assert len(dash["models"]) == 2
    assert len(dash["series"]) == 1

    csv_resp = main_mod.export_llm_audit_events_endpoint(window="7d", format="csv", model_name=None, status=None, task_type=None, provider=None)
    assert "text/csv" in csv_resp.media_type
    assert "gemini-3.8-flash" in csv_resp.body.decode("utf-8")

    jsonl_resp = main_mod.export_llm_audit_events_endpoint(window="7d", format="jsonl", model_name=None, status=None, task_type=None, provider=None)
    lines = [json.loads(line) for line in jsonl_resp.body.decode("utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
