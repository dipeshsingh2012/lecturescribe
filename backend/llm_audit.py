"""Thin fail-open LLM-Pulse telemetry adapter for LectureScribe.

Replaces local PostgreSQL `lecturescribe_llm_audit_logs` storage by shipping all
LLM events non-blockingly to LLM-Pulse (via local sidecar or Control Plane API).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import queue
import threading
from typing import Any, Dict, Mapping, Optional, Tuple
import uuid

import requests

logger = logging.getLogger("lecturescribe.llm_audit")

try:
    from llm_apm import (
        classify_exception,
        classify_http_status,
        extract_gemini_metadata,
        extract_groq_metadata,
        sanitize_error_message,
    )
except ImportError:
    import re

    _SECRET_PATTERNS = (
        (re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
        (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
        (re.compile(r"(gsk_[A-Za-z0-9]{8,}|AIza[0-9A-Za-z\-_]{16,}|sk-[A-Za-z0-9]{12,})"), "[REDACTED]"),
    )

    def sanitize_error_message(message: Optional[str], max_len: int = 1000) -> str:
        if not message:
            return ""
        cleaned = str(message).strip()
        for pat, repl in _SECRET_PATTERNS:
            cleaned = pat.sub(repl, cleaned)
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
        msg_low = str(exc).lower()
        if isinstance(exc, requests.exceptions.Timeout) or "timed out" in msg_low or "timeout" in msg_low:
            return ("timeout", 504, exc_name)
        if isinstance(exc, requests.exceptions.ConnectionError):
            return ("network_error", None, exc_name)
        if isinstance(exc, (json.JSONDecodeError, ValueError, KeyError)):
            return ("parse_error", None, exc_name)
        return ("exception", 500, exc_name)

    def _safe_int(val: Any) -> Optional[int]:
        if val is None or isinstance(val, bool):
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    def extract_gemini_metadata(resp_json: Any, headers: Any = None) -> Dict[str, Any]:
        meta: Dict[str, Any] = {
            "prompt_tokens": None, "completion_tokens": None, "total_tokens": None,
            "reasoning_tokens": None, "cached_tokens": None, "finish_reason": None, "extra_metadata": {},
        }
        if isinstance(resp_json, Mapping):
            usage = resp_json.get("usageMetadata")
            if isinstance(usage, Mapping):
                meta["prompt_tokens"] = _safe_int(usage.get("promptTokenCount"))
                meta["completion_tokens"] = _safe_int(usage.get("candidatesTokenCount"))
                meta["total_tokens"] = _safe_int(usage.get("totalTokenCount"))
                meta["reasoning_tokens"] = _safe_int(usage.get("thoughtsTokenCount"))
                meta["cached_tokens"] = _safe_int(usage.get("cachedContentTokenCount"))
            cands = resp_json.get("candidates")
            if isinstance(cands, list) and cands and isinstance(cands[0], Mapping) and cands[0].get("finishReason"):
                meta["finish_reason"] = str(cands[0]["finishReason"])
        return meta

    def extract_groq_metadata(resp_json: Any, headers: Any = None) -> Dict[str, Any]:
        meta: Dict[str, Any] = {
            "prompt_tokens": None, "completion_tokens": None, "total_tokens": None,
            "reasoning_tokens": None, "cached_tokens": None, "finish_reason": None, "extra_metadata": {},
        }
        if isinstance(resp_json, Mapping):
            usage = resp_json.get("usage")
            if isinstance(usage, Mapping):
                meta["prompt_tokens"] = _safe_int(usage.get("prompt_tokens"))
                meta["completion_tokens"] = _safe_int(usage.get("completion_tokens"))
                meta["total_tokens"] = _safe_int(usage.get("total_tokens"))
            choices = resp_json.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], Mapping) and choices[0].get("finish_reason"):
                meta["finish_reason"] = str(choices[0]["finish_reason"])
        return meta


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


def extract_response_headers(headers: Any) -> Dict[str, str]:
    """Extract rate-limit and request-id response headers safely."""
    if not headers or not hasattr(headers, "items"):
        return {}
    out: Dict[str, str] = {}
    try:
        for k, v in headers.items():
            lk = str(k).lower()
            if lk in _INTERESTING_HEADERS or lk.startswith("x-ratelimit-"):
                out[lk] = str(v)[:200]
    except Exception:
        logger.warning("[LLMAudit] state=extract_headers_failed", exc_info=True)
    return out


_audit_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=2000)
_worker_lock = threading.Lock()
_worker_started = False
_policy_cache_lock = threading.Lock()
_policy_bundle_cache: Dict[str, Any] = {}
_policy_bundle_loaded_at: float = 0.0
_POLICY_CACHE_TTL_SEC = 30.0


def is_llm_audit_enabled() -> bool:
    return os.getenv("LLM_AUDIT_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}


def new_request_id() -> str:
    return uuid.uuid4().hex


def _hash_actor(email: Optional[str]) -> Optional[str]:
    if not email:
        return None
    return f"user_{hashlib.sha256(email.strip().lower().encode('utf-8')).hexdigest()[:16]}"


def _ship_event(event: Dict[str, Any]) -> None:
    sidecar_url = os.getenv("LLM_PULSE_SIDECAR_URL", "").strip().rstrip("/")
    cp_url = os.getenv("LLM_PULSE_CONTROL_PLANE_URL", "").strip().rstrip("/")
    api_key = os.getenv("LLM_PULSE_API_KEY", "").strip()
    if not sidecar_url and not (cp_url and api_key):
        return
    try:
        if sidecar_url:
            requests.post(f"{sidecar_url}/v1/ingest", json=event, timeout=2.0)
        else:
            requests.post(
                f"{cp_url}/v1/ingest/batch",
                headers={"X-API-Key": api_key},
                json={"events": [event]},
                timeout=3.0,
            )
    except Exception:
        # Fail-open: telemetry must never raise into caller threads
        pass


def _writer_loop() -> None:
    while True:
        ev = _audit_queue.get()
        try:
            _ship_event(ev)
        finally:
            _audit_queue.task_done()


def _ensure_worker_started() -> None:
    global _worker_started
    if _worker_started:
        return
    with _worker_lock:
        if _worker_started:
            return
        threading.Thread(target=_writer_loop, name="llm-pulse-shipper", daemon=True).start()
        _worker_started = True


def flush_llm_audit_queue(timeout: float = 2.0) -> None:
    if not _worker_started:
        return
    done = threading.Event()

    def _join() -> None:
        _audit_queue.join()
        done.set()

    threading.Thread(target=_join, daemon=True).start()
    done.wait(timeout=timeout)


def fetch_llm_pulse_dashboard(window: str = "7d", task_type: Optional[str] = None) -> Dict[str, Any]:
    """Fetch rolling model stats from LLM-Pulse Control Plane for router demotion (fail-open)."""
    cp_url = os.getenv("LLM_PULSE_CONTROL_PLANE_URL", "").strip().rstrip("/")
    api_key = os.getenv("LLM_PULSE_API_KEY", "").strip()
    if not cp_url or not api_key:
        return {}
    try:
        params: Dict[str, str] = {"window": window}
        if task_type:
            params["domain"] = task_type
        resp = requests.get(
            f"{cp_url}/v1/audit/dashboard",
            params=params,
            headers={"X-API-Key": api_key},
            timeout=2.5,
        )
        return resp.json() if resp.status_code == 200 else {}
    except Exception:
        return {}


def resolve_llm_pulse_route(domain: str) -> list[str]:
    """Return ordered [primary_model, *fallback_models] from LLM-Pulse policy (fail-open to [])."""
    import time as _time

    global _policy_bundle_cache, _policy_bundle_loaded_at
    sidecar_url = os.getenv("LLM_PULSE_SIDECAR_URL", "").strip().rstrip("/")
    if sidecar_url:
        try:
            resp = requests.get(
                f"{sidecar_url}/v1/route/resolve",
                params={"domain": domain, "default_model": ""},
                timeout=0.15,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("source") == "policy" and data.get("model_name"):
                    fbs = [f["model_name"] for f in (data.get("fallback_chain") or []) if isinstance(f, dict) and f.get("model_name")]
                    return [data["model_name"], *fbs]
        except Exception:
            return []
        return []

    cp_url = os.getenv("LLM_PULSE_CONTROL_PLANE_URL", "").strip().rstrip("/")
    api_key = os.getenv("LLM_PULSE_API_KEY", "").strip()
    if not cp_url or not api_key:
        return []

    now = _time.time()
    with _policy_cache_lock:
        fresh = (now - _policy_bundle_loaded_at) < _POLICY_CACHE_TTL_SEC
        bundle = dict(_policy_bundle_cache) if fresh else None

    if bundle is None:
        try:
            resp = requests.get(
                f"{cp_url}/v1/policies/bundle",
                params={"env": os.getenv("LLM_PULSE_ENV", "prod")},
                headers={"X-API-Key": api_key},
                timeout=2.0,
            )
            bundle = resp.json() if resp.status_code == 200 else {}
        except Exception:
            bundle = {}
        with _policy_cache_lock:
            _policy_bundle_cache = bundle
            _policy_bundle_loaded_at = now

    policy = (bundle.get("policies") or {}).get(domain)
    if not policy or not policy.get("primary_model"):
        return []
    cooldowns = bundle.get("cooldowns") or {}
    ordered = [policy["primary_model"]] + [
        f["model_name"] for f in (policy.get("fallback_chain") or []) if isinstance(f, dict) and f.get("model_name")
    ]
    # Push cooling-down models behind healthy ones
    healthy = [m for m in ordered if cooldowns.get(m, 0) <= 0]
    cooling = [m for m in ordered if cooldowns.get(m, 0) > 0]
    return healthy + cooling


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
    """Build and enqueue an LLM-Pulse trace event without blocking the caller."""
    if not is_llm_audit_enabled():
        return None

    context_tags: Dict[str, Any] = {}
    if video_id:
        context_tags["video_id"] = str(video_id)[:128]
    if course_name:
        context_tags["course_name"] = str(course_name)[:255]

    domain = (str(task_type.value if hasattr(task_type, "value") else task_type) or "unknown").strip()[:64]
    merged_extra: Dict[str, Any] = dict(extra_metadata) if isinstance(extra_metadata, dict) else {}
    merged_extra.setdefault(
        "router_tag",
        os.getenv("LLM_ROUTER_TAG", "latency_v1_deadline_thinking_cb").strip() or "latency_v1_deadline_thinking_cb",
    )
    event: Dict[str, Any] = {
        "env": os.getenv("LLM_PULSE_ENV", "prod"),
        "request_id": (request_id or new_request_id())[:64],
        "attempt_index": max(0, int(attempt_index or 0)),
        "provider": (provider or "unknown").strip().lower()[:32],
        "model_name": (model_name or "unknown").strip()[:128],
        "domain": domain,
        "caller": (caller or "").strip()[:128],
        "preferred_model": (preferred_model or "").strip()[:128] or None,
        "status": (status or "unknown").strip().lower()[:32],
        "http_status_code": int(http_status_code) if http_status_code is not None else None,
        "error_type": (error_type or "").strip()[:64] or None,
        "error_message": sanitize_error_message(error_message) or None,
        "finish_reason": (finish_reason or "").strip()[:64] or None,
        "latency_ms": int(latency_ms) if latency_ms is not None else None,
        "timeout_sec": round(float(timeout_sec), 2) if timeout_sec is not None else None,
        "prompt_tokens": int(prompt_tokens) if prompt_tokens is not None else None,
        "completion_tokens": int(completion_tokens) if completion_tokens is not None else None,
        "total_tokens": int(total_tokens) if total_tokens is not None else None,
        "reasoning_tokens": int(reasoning_tokens) if reasoning_tokens is not None else None,
        "cached_tokens": int(cached_tokens) if cached_tokens is not None else None,
        "estimated_input_tokens": int(estimated_input_tokens) if estimated_input_tokens is not None else None,
        "prompt_chars": int(prompt_chars) if prompt_chars is not None else None,
        "response_chars": int(response_chars) if response_chars is not None else None,
        "temperature": round(float(temperature), 3) if temperature is not None else None,
        "max_tokens": int(max_tokens) if max_tokens is not None else None,
        "json_mode": bool(json_mode) if json_mode is not None else None,
        "multimodal": bool(multimodal) if multimodal is not None else None,
        "actor_id": _hash_actor(user_email),
        "cooldown_triggered_sec": round(float(cooldown_triggered_sec), 1) if cooldown_triggered_sec else None,
        "context_tags": context_tags,
        "extra_metadata": merged_extra,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    if sync:
        _ship_event(event)
        return event

    try:
        _ensure_worker_started()
        _audit_queue.put_nowait(event)
    except queue.Full:
        pass
    return event
