"""
backend/llm_audit.py

Non-blocking LLM performance auditing and telemetry recorder.
Captures every LLM attempt (success, timeout, rate limit, HTTP error, parse failure,
empty output, network error) with full metadata (latency, tokens, throughput,
finish reason, rate-limit headers, fallback chain) and persists asynchronously
to PostgreSQL (`lecturescribe_llm_audit_logs`).
"""
from __future__ import annotations

import os
import re
import json
import queue
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Tuple

import requests

_SECRET_PATTERNS = (
    (re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(gsk_[A-Za-z0-9]{8,}|AIza[0-9A-Za-z\-_]{16,}|sk-[A-Za-z0-9]{12,})"), "[REDACTED]"),
)

_INTERESTING_HEADERS = (
    "retry-after",
    "x-request-id",
    "x-groq-id",
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-tokens",
)

_audit_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=2000)
_worker_lock = threading.Lock()
_worker_started = False


def is_llm_audit_enabled() -> bool:
    return os.getenv("LLM_AUDIT_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}


def new_request_id() -> str:
    return uuid.uuid4().hex


def sanitize_error_message(message: Optional[str], max_len: int = 1000) -> str:
    if not message:
        return ""
    cleaned = str(message).strip()
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned[:max_len]


def classify_http_status(status_code: Optional[int]) -> str:
    if status_code is None:
        return "http_error"
    if 200 <= status_code < 300:
        return "success"
    if status_code == 429:
        return "rate_limited"
    if status_code in (408, 504):
        return "timeout"
    return "http_error"


def classify_exception(exc: BaseException) -> Tuple[str, Optional[int], str]:
    exc_name = type(exc).__name__
    if isinstance(exc, requests.exceptions.Timeout):
        return ("timeout", 504, exc_name)
    if isinstance(exc, requests.exceptions.ConnectionError):
        return ("network_error", None, exc_name)
    if isinstance(exc, (json.JSONDecodeError, ValueError, KeyError)):
        return ("parse_error", None, exc_name)
    msg_low = str(exc).lower()
    if "timed out" in msg_low or "timeout" in msg_low:
        return ("timeout", 504, exc_name)
    return ("exception", 500, exc_name)


def extract_response_headers(headers: Any) -> Dict[str, str]:
    if not headers or not hasattr(headers, "items"):
        return {}
    out: Dict[str, str] = {}
    try:
        for k, v in headers.items():
            lk = str(k).lower()
            if lk in _INTERESTING_HEADERS or lk.startswith("x-ratelimit-"):
                out[lk] = str(v)[:200]
    except Exception:
        pass
    return out


def _safe_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def extract_gemini_metadata(
    resp_json: Any,
    headers: Any = None,
) -> Dict[str, Any]:
    """Extract token usage, finish reason, and provider metadata from a Gemini response."""
    meta: Dict[str, Any] = {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
        "reasoning_tokens": None,
        "cached_tokens": None,
        "finish_reason": None,
        "extra_metadata": {},
    }
    hdrs = extract_response_headers(headers)
    if hdrs:
        meta["extra_metadata"]["headers"] = hdrs

    if not isinstance(resp_json, Mapping):
        return meta

    usage = resp_json.get("usageMetadata")
    if isinstance(usage, Mapping):
        meta["prompt_tokens"] = _safe_int(usage.get("promptTokenCount"))
        meta["completion_tokens"] = _safe_int(usage.get("candidatesTokenCount"))
        meta["total_tokens"] = _safe_int(usage.get("totalTokenCount"))
        meta["reasoning_tokens"] = _safe_int(usage.get("thoughtsTokenCount"))
        meta["cached_tokens"] = _safe_int(usage.get("cachedContentTokenCount"))

    candidates = resp_json.get("candidates")
    if isinstance(candidates, list) and candidates and isinstance(candidates[0], Mapping):
        cand0 = candidates[0]
        if cand0.get("finishReason"):
            meta["finish_reason"] = str(cand0.get("finishReason"))
        if cand0.get("safetyRatings"):
            meta["extra_metadata"]["safety_ratings"] = cand0.get("safetyRatings")

    if resp_json.get("modelVersion"):
        meta["extra_metadata"]["model_version"] = str(resp_json.get("modelVersion"))
    prompt_fb = resp_json.get("promptFeedback")
    if isinstance(prompt_fb, Mapping) and prompt_fb.get("blockReason"):
        meta["extra_metadata"]["block_reason"] = str(prompt_fb.get("blockReason"))

    return meta


def extract_groq_metadata(
    resp_json: Any,
    headers: Any = None,
) -> Dict[str, Any]:
    """Extract token usage, finish reason, and rate-limit metadata from a Groq/OpenAI response."""
    meta: Dict[str, Any] = {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
        "reasoning_tokens": None,
        "cached_tokens": None,
        "finish_reason": None,
        "extra_metadata": {},
    }
    hdrs = extract_response_headers(headers)
    if hdrs:
        meta["extra_metadata"]["headers"] = hdrs

    if not isinstance(resp_json, Mapping):
        return meta

    usage = resp_json.get("usage")
    if isinstance(usage, Mapping):
        meta["prompt_tokens"] = _safe_int(usage.get("prompt_tokens"))
        meta["completion_tokens"] = _safe_int(usage.get("completion_tokens"))
        meta["total_tokens"] = _safe_int(usage.get("total_tokens"))
        comp_details = usage.get("completion_tokens_details")
        if isinstance(comp_details, Mapping):
            meta["reasoning_tokens"] = _safe_int(comp_details.get("reasoning_tokens"))
        prompt_details = usage.get("prompt_tokens_details")
        if isinstance(prompt_details, Mapping):
            meta["cached_tokens"] = _safe_int(prompt_details.get("cached_tokens"))
        for timing_key in ("queue_time", "prompt_time", "completion_time", "total_time"):
            if usage.get(timing_key) is not None:
                meta["extra_metadata"][timing_key] = usage.get(timing_key)

    choices = resp_json.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], Mapping):
        if choices[0].get("finish_reason"):
            meta["finish_reason"] = str(choices[0].get("finish_reason"))

    x_groq = resp_json.get("x_groq")
    if isinstance(x_groq, Mapping) and x_groq.get("id"):
        meta["extra_metadata"]["groq_id"] = str(x_groq.get("id"))
    if resp_json.get("system_fingerprint"):
        meta["extra_metadata"]["system_fingerprint"] = str(resp_json.get("system_fingerprint"))

    return meta


def _persist_event(event: Dict[str, Any]) -> None:
    try:
        from backend.database import db_manager

        db_manager.insert_llm_audit_event(event)
    except Exception:
        # Telemetry must never raise into caller threads.
        pass


def _audit_writer_loop() -> None:
    while True:
        event = _audit_queue.get()
        try:
            _persist_event(event)
        finally:
            _audit_queue.task_done()


def _ensure_worker_started() -> None:
    global _worker_started
    if _worker_started:
        return
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_audit_writer_loop, name="llm-audit-writer", daemon=True)
        t.start()
        _worker_started = True


def flush_llm_audit_queue(timeout: float = 2.0) -> None:
    """Block briefly until queued audit events are written (useful for tests/shutdown)."""
    if not _worker_started:
        return
    deadline = threading.Event()

    def _join():
        _audit_queue.join()
        deadline.set()

    waiter = threading.Thread(target=_join, daemon=True)
    waiter.start()
    deadline.wait(timeout=timeout)


def record_llm_event(
    *,
    provider: str,
    model_name: str,
    status: str,
    task_type: str = "unknown",
    caller: str = "",
    request_id: Optional[str] = None,
    attempt_index: int = 0,
    preferred_model: Optional[str] = None,
    http_status_code: Optional[int] = None,
    error_type: Optional[str] = None,
    error_message: Optional[str] = None,
    finish_reason: Optional[str] = None,
    latency_ms: Optional[int] = None,
    timeout_sec: Optional[float] = None,
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    reasoning_tokens: Optional[int] = None,
    cached_tokens: Optional[int] = None,
    estimated_input_tokens: Optional[int] = None,
    prompt_chars: Optional[int] = None,
    response_chars: Optional[int] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    json_mode: Optional[bool] = None,
    multimodal: Optional[bool] = None,
    video_id: Optional[str] = None,
    course_name: Optional[str] = None,
    user_email: Optional[str] = None,
    cooldown_triggered_sec: Optional[float] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    sync: bool = False,
) -> Optional[Dict[str, Any]]:
    """Build and enqueue an LLM audit event without blocking the caller."""
    if not is_llm_audit_enabled():
        return None

    clean_latency = _safe_int(latency_ms)
    clean_prompt = _safe_int(prompt_tokens)
    clean_comp = _safe_int(completion_tokens)
    clean_total = _safe_int(total_tokens)
    if clean_total is None and clean_prompt is not None and clean_comp is not None:
        clean_total = clean_prompt + clean_comp

    tokens_per_sec: Optional[float] = None
    if clean_comp is not None and clean_comp > 0 and clean_latency is not None and clean_latency > 0:
        tokens_per_sec = round(clean_comp / (clean_latency / 1000.0), 2)

    event: Dict[str, Any] = {
        "request_id": (request_id or new_request_id())[:64],
        "attempt_index": max(0, int(attempt_index or 0)),
        "provider": (provider or "unknown").strip().lower()[:32],
        "model_name": (model_name or "unknown").strip()[:128],
        "task_type": (str(task_type.value if hasattr(task_type, "value") else task_type) or "unknown").strip()[:64],
        "caller": (caller or "").strip()[:128],
        "preferred_model": (preferred_model or "").strip()[:128] or None,
        "status": (status or "unknown").strip().lower()[:32],
        "http_status_code": _safe_int(http_status_code),
        "error_type": (error_type or "").strip()[:64] or None,
        "error_message": sanitize_error_message(error_message) or None,
        "finish_reason": (finish_reason or "").strip()[:64] or None,
        "latency_ms": clean_latency,
        "timeout_sec": round(float(timeout_sec), 2) if timeout_sec is not None else None,
        "prompt_tokens": clean_prompt,
        "completion_tokens": clean_comp,
        "total_tokens": clean_total,
        "reasoning_tokens": _safe_int(reasoning_tokens),
        "cached_tokens": _safe_int(cached_tokens),
        "estimated_input_tokens": _safe_int(estimated_input_tokens),
        "prompt_chars": _safe_int(prompt_chars),
        "response_chars": _safe_int(response_chars),
        "tokens_per_sec": tokens_per_sec,
        "temperature": round(float(temperature), 3) if temperature is not None else None,
        "max_tokens": _safe_int(max_tokens),
        "json_mode": bool(json_mode) if json_mode is not None else None,
        "multimodal": bool(multimodal) if multimodal is not None else None,
        "video_id": (str(video_id).strip()[:128] if video_id else None),
        "course_name": (str(course_name).strip()[:255] if course_name else None),
        "user_email": (str(user_email).strip().lower()[:255] if user_email else None),
        "cooldown_triggered_sec": round(float(cooldown_triggered_sec), 1) if cooldown_triggered_sec else None,
        "extra_metadata": extra_metadata if isinstance(extra_metadata, dict) else {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    if sync:
        _persist_event(event)
        return event

    try:
        _ensure_worker_started()
        _audit_queue.put_nowait(event)
    except queue.Full:
        # Drop silently if queue is saturated to protect request latency.
        pass
    except Exception:
        pass
    return event
