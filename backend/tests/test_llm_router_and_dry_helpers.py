"""Comprehensive unit tests for centralized LLMRouter invocation, transcript correction,
summary generation, quiz prediction, RAG helpers, caption auto-ingest, and DB cache helpers.
"""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.llm_router import LLMRouter, TaskType


def _mock_response(status_code: int, payload=None, text: str = ""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text or (json.dumps(payload) if payload is not None else "")
    resp.json.return_value = payload if payload is not None else {}
    return resp


def test_llm_router_invoke_chat_returns_none_without_keys(monkeypatch):
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    router = LLMRouter()

    res = router.invoke_chat(TaskType.QUIZ, "sys", "usr")
    assert res is None


def test_llm_router_invoke_chat_gemini_success_resets_errors(monkeypatch):
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("GROQ_API_KEY", "")
    router = LLMRouter()
    # Simulate a prior transient failure whose cooldown has now elapsed
    router.record_error("gemini-3.8-flash", 500, "old err")
    router._models["gemini-3.8-flash"].cooldown_until = 0.0

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["payload"] = json
        return _mock_response(200, {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]
        })

    res = router.invoke_chat(
        TaskType.ASSIGNMENT,
        "System guidance",
        "User task",
        json_mode=True,
        preferred_model="gemini-3.8-flash",
        post_fn=fake_post,
    )
    assert res == '{"ok": true}'
    assert "gemini-3.8-flash:generateContent" in captured["url"]
    assert captured["payload"]["generationConfig"]["responseMimeType"] == "application/json"
    assert captured["payload"]["systemInstruction"]["parts"][0]["text"] == "System guidance"
    assert router._models["gemini-3.8-flash"].consecutive_errors == 0


def test_llm_router_preferred_model_respects_active_cooldown(monkeypatch):
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("GROQ_API_KEY", "")
    router = LLMRouter()

    # Put preferred model on active 429 cooldown
    router.record_error("gemini-4-carbon", 429, "rate limited")
    candidates = router.get_candidate_models(TaskType.ASSIGNMENT, preferred_model="gemini-4-carbon")
    assert candidates
    assert "gemini-4-carbon" not in [c.name for c in candidates]

    called_urls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        called_urls.append(url)
        return _mock_response(200, {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]
        })

    res = router.invoke_chat(
        TaskType.ASSIGNMENT,
        "sys",
        "usr",
        preferred_model="gemini-4-carbon",
        post_fn=fake_post,
    )
    assert res == '{"ok": true}'
    assert len(called_urls) == 1
    assert "gemini-4-carbon:generateContent" not in called_urls[0]

    # Once cooldown expires, preferred_model is hoisted back to index 0
    router._models["gemini-4-carbon"].cooldown_until = 0.0
    recovered = router.get_candidate_models(TaskType.ASSIGNMENT, preferred_model="gemini-4-carbon")
    assert recovered[0].name == "gemini-4-carbon"


def test_llm_router_invoke_chat_failover_to_groq_and_empty_system_prompt(monkeypatch):
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    router = LLMRouter()

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, json))
        if "generativelanguage.googleapis.com" in url:
            return _mock_response(429, text="rate limited")
        return _mock_response(200, {
            "choices": [{"message": {"content": "Groq answer"}}]
        })

    res = router.invoke_chat(
        TaskType.SUBMISSION,
        "",  # Empty system prompt should be omitted
        "Write answer",
        temperature=0.1,
        post_fn=fake_post,
    )
    assert res == "Groq answer"
    assert any("api.groq.com" in u for u, _ in calls)
    groq_payload = [p for u, p in calls if "api.groq.com" in u][0]
    assert groq_payload["messages"] == [{"role": "user", "content": "Write answer"}]


def test_llm_router_invoke_chat_validate_and_skip_and_extra_parts(monkeypatch):
    monkeypatch.setattr(LLMRouter, "_get_redis_client", lambda self: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    router = LLMRouter()

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, json))
        if "generativelanguage.googleapis.com" in url:
            if len(calls) == 1:
                return _mock_response(200, {
                    "candidates": [{"content": {"parts": [{"text": "not-valid-list"}]}}]
                })
            return _mock_response(200, {
                "candidates": [{"content": {"parts": [{"text": "[1, 2]"}]}}]
            })
        return _mock_response(200, {"choices": [{"message": {"content": "[3]"}}]})

    res = router.invoke_chat(
        TaskType.QUIZ,
        "sys",
        "usr",
        skip_model_fn=lambda spec: spec.provider == "groq",
        gemini_extra_parts_fn=lambda _spec: [{"inlineData": {"mimeType": "text/plain", "data": "abc"}}],
        validate_and_parse=lambda raw, _spec: json.loads(raw) if raw.startswith("[") else None,
        post_fn=fake_post,
    )
    assert res == [1, 2]
    assert all("generativelanguage.googleapis.com" in u for u, _ in calls)
    assert calls[0][1]["contents"][0]["parts"][0]["inlineData"]["data"] == "abc"


def test_transcript_correction_audio_skips_groq_and_explains_fallbacks(monkeypatch):
    from backend.transcript_correction import (
        _call_gemini_or_llm,
        convert_spoken_math_to_latex,
        explain_selected_transcript_text,
        review_transcript_cues,
    )

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")

    # Audio mode skips Groq; returns empty suggestions JSON when no Gemini key
    assert _call_gemini_or_llm("Check audio", audio_bytes=b"FAKE_MP3") == json.dumps({"suggestions": []})

    # Text mode calls Groq cleanly
    monkeypatch.setattr(
        "backend.transcript_correction.requests.post",
        lambda url, headers=None, json=None, timeout=None: _mock_response(
            200, {"choices": [{"message": {"content": '{"suggestions": []}'}}]}
        ),
    )
    assert _call_gemini_or_llm("Check text") == '{"suggestions": []}'

    # Math regex converter & offline explainer
    assert convert_spoken_math_to_latex("remember y equals mx plus c here") == "remember $y = mx + c$ here"
    assert convert_spoken_math_to_latex("because e equals mc squared") == "because $E = mc^2$"
    assert explain_selected_transcript_text("") == "No text was selected to explain."

    monkeypatch.setenv("GROQ_API_KEY", "")
    assert "Mathematical Breakdown" in explain_selected_transcript_text("y = mx + b", prompt_type="math_breakdown")
    assert "Intuitive Analogy" in explain_selected_transcript_text("gradient descent", prompt_type="analogy")

    cues = [{"id": 0, "time": "00:10", "text": "Notice a squared plus b squared equals c squared"}]
    suggestions = review_transcript_cues(cues, video_title="Geometry 1", review_mode="text_only")
    assert any(s["suggestion_type"] == "math_latex" for s in suggestions)


def test_summary_generator_helpers_and_slm_topics(monkeypatch):
    from backend.summary_generator import (
        clean_sentence_text,
        is_greeting_or_banter,
        reconstruct_sentences,
        score_sentence,
        _parse_slm_topics_payload,
        generate_llm_summary,
        generate_lecture_topic_tags_slm,
    )

    assert clean_sentence_text("so, gradient descent converges fast, okay?") == "Gradient descent converges fast."
    assert is_greeting_or_banter("Good evening everyone, am I audible?") is True
    assert is_greeting_or_banter("Stochastic gradient descent updates parameters iteratively.") is False

    cues = [
        {"time": "00:01", "text": "Hello everyone can you hear me?"},
        {"time": "00:15", "text": "Our methodology uses empirical risk minimization over training samples."},
        {"time": "00:20", "text": "This objective converges cleanly under Lipschitz gradients."},
    ]
    sents = reconstruct_sentences(cues)
    assert len(sents) == 2
    assert score_sentence(sents[0]["text"]) > score_sentence("Short note.")

    assert _parse_slm_topics_payload('{"topics": ["PCA", "pca", "K-Means", "SVD", "Ridge"]}', max_topics=3) == [
        "PCA", "K-Means", "SVD"
    ]
    assert _parse_slm_topics_payload("invalid", max_topics=4) == []

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    monkeypatch.setattr(
        "backend.llm_router.requests.post",
        lambda url, headers=None, json_body=None, timeout=None, **kw: _mock_response(
            200,
            {"choices": [{"message": {"content": json.dumps([
                {"title": "1. Methodology [00:00 - 05:00]", "points": ["[00:15] Empirical risk minimization."]},
                {"title": "2. Convergence [05:00 - 10:00]", "points": ["[00:20] Lipschitz gradient smoothness."]},
            ])}}]},
        ),
    )
    sections = generate_llm_summary(cues, "Optimization")
    assert sections and len(sections) == 2

    monkeypatch.setattr(
        "backend.llm_router.requests.post",
        lambda url, headers=None, json=None, timeout=None: _mock_response(
            200,
            {"choices": [{"message": {"content": '{"topics": ["Gradient Descent", "Lipschitz Smoothness"]}'}}]},
        ),
    )
    tags = generate_lecture_topic_tags_slm("Optimization", sections=sections, max_topics=4)
    assert tags == ["Gradient Descent", "Lipschitz Smoothness"]


def test_quiz_predictor_parsing_and_normalization(monkeypatch):
    from backend.quiz_predictor import predict_quizzes_from_cues, _normalize_predictions

    assert predict_quizzes_from_cues([], "vid_1") == []

    norm = _normalize_predictions(
        [
            {"quiz_title": "Quiz 2", "predicted_date": "Next Friday", "predicted_date_iso": "2026-10-30", "cue_time": "[12:00]", "confidence": 1.9},
            {"quiz_title": "Missing date"},
            "bad-entry",
        ],
        "vid_1",
    )
    assert len(norm) == 1
    assert norm[0]["confidence"] == 1.0
    assert norm[0]["cue_time"] == "12:00"

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    monkeypatch.setattr(
        "backend.llm_router.requests.post",
        lambda url, headers=None, json=None, timeout=None: _mock_response(
            200,
            {"choices": [{"message": {"content": '```json\n[{"quiz_title": "Midterm", "predicted_date": "Oct 25", "predicted_date_iso": "2026-10-25", "confidence": 0.9, "cue_time": "08:15", "cue_text": "Midterm on Oct 25"}]\n```'}}]},
        ),
    )
    preds = predict_quizzes_from_cues([{"time": "08:15", "text": "Midterm on Oct 25."}], title="ML", video_id="vid_1")
    assert len(preds) == 1
    assert preds[0]["quiz_title"] == "Midterm"


def test_rag_engine_dry_helpers_and_caption_auto_ingest(monkeypatch):
    from backend.rag_engine import Llama3PineconeRAGStore
    from backend import main as main_mod

    cands = Llama3PineconeRAGStore._build_openai_compat_candidates("gem-k", "groq-k")
    assert len(cands) == 6
    assert Llama3PineconeRAGStore._build_openai_compat_candidates("", "") == []

    citations = []
    out_json = Llama3PineconeRAGStore._format_cross_lecture_matches(
        [
            {"video_id": "v1", "video_title": "L1", "timestamp": "01:02", "text": "Alpha text"},
            {"video_id": "v2", "video_title": "L2", "timestamp": "02:03", "text": "Beta text"},
        ],
        top_k=1,
        citations=citations,
    )
    parsed = json.loads(out_json)
    assert len(parsed) == 1 and len(citations) == 1
    assert citations[0]["cross_lecture"] is True

    # Test _auto_ingest_caption_track helper
    monkeypatch.setattr(main_mod, "fetch_vtt", lambda _u: "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nHello world\n")
    saved_calls = []
    monkeypatch.setattr(main_mod.db_manager, "save_video_transcript", lambda **kw: saved_calls.append(kw))
    invalidated = []
    monkeypatch.setattr(main_mod, "redis_cache", SimpleNamespace(invalidate_video=lambda v: invalidated.append(v)))
    monkeypatch.setattr(main_mod, "_async_post_import_indexing", lambda *a, **kw: None)

    cap = main_mod._auto_ingest_caption_track(
        "vid_99",
        {"request": {"text_tracks": [{"default": True, "url": "https://cdn.example/c.vtt", "label": "English"}]}},
        title_val="Lecture 99",
        dur_str="5m",
        ref_url="https://example.com",
        course_name="CS 101",
    )
    assert cap and len(cap["cues"]) == 1
    assert cap["caption_label"] == "English"
    assert saved_calls[0]["video_id"] == "vid_99"
    assert invalidated == ["vid_99"]


def test_database_db_cursor_and_cached_json_record(monkeypatch):
    from backend.database import db_manager

    local_cache = {}
    fake_cursor = MagicMock()
    fake_cursor.fetchone.return_value = {"quiz_json": json.dumps({"questions": [{"id": "q1"}]})}

    fake_conn = MagicMock()
    fake_conn.__enter__.return_value = fake_conn
    fake_conn.__exit__.return_value = False
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor
    fake_conn.cursor.return_value.__exit__.return_value = False

    monkeypatch.setattr(db_manager, "_explicit_url", "postgresql://fake/db")
    monkeypatch.setattr(db_manager, "_get_connection", lambda: fake_conn)

    # Cache miss hits DB and populates cache
    first = db_manager._get_cached_json_record(
        local_cache,
        "course_a",
        "SELECT quiz_json FROM t WHERE k=%s",
        ("course_a",),
        "quiz_json",
        "test_load",
    )
    assert first == {"questions": [{"id": "q1"}], "persisted": True}
    assert fake_cursor.execute.call_count == 1
    fake_conn.close.assert_called_once()

    # Cache hit skips DB completely
    second = db_manager._get_cached_json_record(
        local_cache,
        "course_a",
        "SELECT quiz_json FROM t WHERE k=%s",
        ("course_a",),
        "quiz_json",
        "test_load",
    )
    assert second is first
    assert fake_cursor.execute.call_count == 1

    # Restore _explicit_url
    monkeypatch.setattr(db_manager, "_explicit_url", None)


def test_llm_router_timeout_circuit_breaker_and_repeated_400_cooldown():
    from backend.llm_router import LLMRouter

    router = LLMRouter()
    # Exponential timeout cooldowns: 60s -> 180s -> 540s
    cd1 = router.record_error("gemini-3.8-flash", 0, "Read timed out.", _skip_audit=True)
    cd2 = router.record_error("gemini-3.8-flash", 0, "Read timed out.", _skip_audit=True)
    cd3 = router.record_error("gemini-3.8-flash", 0, "Read timed out.", _skip_audit=True)
    assert cd1 == 60.0
    assert cd2 == 180.0
    assert cd3 == 540.0
    assert not router._models["gemini-3.8-flash"].is_available()

    # Repeated 400 errors trigger cooldown on 2nd failure
    assert router.record_error("gemini-4-argon", 400, "Bad request", _skip_audit=True) == 0.0
    cd_400 = router.record_error("gemini-4-argon", 400, "Bad request", _skip_audit=True)
    assert cd_400 == 240.0
    assert not router._models["gemini-4-argon"].is_available()


def test_llm_router_gemini_thinking_budget_and_global_deadline(monkeypatch):
    from backend.llm_router import LLMRouter, TaskType, _resolve_attempt_timeout

    # Split (connect, read) tuple timeout bounded by remaining deadline
    assert _resolve_attempt_timeout(60, 12.0, use_tuple=True) == (5.0, 12.0)
    assert _resolve_attempt_timeout(60, 3.0, use_tuple=True) == (3.0, 3.0)
    assert _resolve_attempt_timeout(60, 12.0, use_tuple=False) == 12.0

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("GROQ_API_KEY", "")

    router = LLMRouter()
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _mock_response(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    res = router.invoke_chat(
        TaskType.ASSIGNMENT,
        "sys",
        "usr",
        preferred_model="gemini-4-hydrogen",
        thinking_budget=256,
        timeout=60,
        total_deadline_sec=15.0,
        post_fn=fake_post,
    )
    assert res == "ok"
    assert captured["json"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 256}
    assert captured["timeout"] <= 15.0

    # When deadline is already exhausted (<2s), invoke_chat stops without calling post_fn
    calls = []
    res_expired = router.invoke_chat(
        TaskType.ASSIGNMENT,
        "sys",
        "usr",
        preferred_model="gemini-4-hydrogen",
        total_deadline_sec=0.5,
        post_fn=lambda *a, **kw: calls.append(a),
    )
    assert res_expired is None
    assert calls == []

    # Audit events carry the versioned router_tag + thinking_budget + total_deadline_sec for before/after comparison
    from backend import llm_audit
    recorded = []
    monkeypatch.setattr(llm_audit, "record_llm_event", lambda **kw: recorded.append(kw))
    router.invoke_chat(
        TaskType.ASSIGNMENT,
        "sys",
        "usr",
        preferred_model="gemini-4-hydrogen",
        thinking_budget=256,
        total_deadline_sec=45.0,
        post_fn=fake_post,
    )
    assert len(recorded) == 1
    assert recorded[0]["extra_metadata"] == {
        "router_tag": "latency_v1_deadline_thinking_cb",
        "thinking_budget": 256,
        "total_deadline_sec": 45.0,
    }

