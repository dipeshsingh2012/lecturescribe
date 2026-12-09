"""
backend/ai_metadata.py

Shared helpers for stamping every AI response with standardized metadata:
- model (human-friendly display name)
- generated_at (UTC ISO-8601 timestamp with Z suffix)
- response_time_ms (positive integer duration in ms)
- cached (boolean, preserving original generation metadata on cache HITs)
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_NON_MODEL_SENTINELS = frozenset({"", "cached", "cache", "unknown", "none", "null"})


def utc_now_iso() -> str:
    """Return current UTC time as ISO-8601 string with Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_iso_timestamp(value: Any) -> Optional[str]:
    """Normalize datetime or ISO string to a UTC ISO-8601 string when possible."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = str(value).strip()
    if not text:
        return None
    return text


def resolve_model_display_name(
    raw_model: Optional[str],
    default: Optional[str] = None,
) -> Optional[str]:
    """Resolve raw provider model IDs to friendly display names via llm_router."""
    text = (raw_model or "").strip()
    if text.lower() in _NON_MODEL_SENTINELS:
        text = (default or "").strip()
    if not text or text.lower() in _NON_MODEL_SENTINELS:
        return None
    try:
        from backend.llm_router import llm_router
        return llm_router.get_model_display_name(text) or text
    except Exception:
        return text


def get_router_last_meta() -> Dict[str, Any]:
    """Return the last successful llm_router.invoke_chat metadata for this context."""
    try:
        from backend.llm_router import llm_router
        return llm_router.get_last_call_meta() or {}
    except Exception:
        return {}


def build_ai_metadata(
    *,
    model: Optional[str] = None,
    response_time_ms: Optional[int] = None,
    generated_at: Optional[Any] = None,
    cached: bool = False,
    request_id: Optional[str] = None,
    fallback_model: Optional[str] = None,
    use_router_meta: bool = False,
) -> Dict[str, Any]:
    """Build a normalized AI metadata dict with friendly model, ISO timestamp, and duration."""
    router_meta = get_router_last_meta() if use_router_meta else {}
    resolved_model = resolve_model_display_name(
        model or router_meta.get("model_display_name") or router_meta.get("model"),
        default=fallback_model,
    )
    resolved_ts = to_iso_timestamp(generated_at) or router_meta.get("generated_at") or utc_now_iso()
    resolved_ms = response_time_ms if response_time_ms is not None else router_meta.get("latency_ms")
    resolved_req_id = (request_id or router_meta.get("request_id") or "").strip() or None

    meta: Dict[str, Any] = {"generated_at": resolved_ts}
    if resolved_model:
        meta["model"] = resolved_model
    if resolved_ms is not None:
        try:
            ms_int = int(round(float(resolved_ms)))
            if ms_int > 0:
                meta["response_time_ms"] = ms_int
        except (TypeError, ValueError):
            pass
    if cached:
        meta["cached"] = True
    if resolved_req_id:
        meta["request_id"] = resolved_req_id
    return meta


def attach_ai_metadata(
    payload: Dict[str, Any],
    *,
    model: Optional[str] = None,
    response_time_ms: Optional[int] = None,
    generated_at: Optional[Any] = None,
    cached: Optional[bool] = None,
    request_id: Optional[str] = None,
    fallback_model: Optional[str] = None,
    use_router_meta: bool = False,
) -> Dict[str, Any]:
    """Merge standardized AI metadata into payload without clobbering original cached metadata."""
    if not isinstance(payload, dict):
        return payload

    is_cached = bool(cached) if cached is not None else bool(payload.get("cached"))
    existing_model = resolve_model_display_name(payload.get("model") or payload.get("model_used"))
    existing_ts = to_iso_timestamp(
        payload.get("generated_at")
        or payload.get("timestamp")
        or payload.get("cached_at")
        or payload.get("created_at")
    )
    existing_ms = payload.get("response_time_ms")
    existing_req_id = payload.get("request_id")

    meta = build_ai_metadata(
        model=existing_model if (is_cached and existing_model) else (model or existing_model),
        response_time_ms=existing_ms if (is_cached and existing_ms) else (
            response_time_ms if response_time_ms is not None else existing_ms
        ),
        generated_at=existing_ts if (is_cached and existing_ts) else (generated_at or existing_ts),
        cached=is_cached,
        request_id=existing_req_id if (is_cached and existing_req_id) else (request_id or existing_req_id),
        fallback_model=fallback_model,
        use_router_meta=use_router_meta and not is_cached,
    )
    payload.update(meta)
    logger.debug(
        "[AIMeta] Attached metadata model=%s ms=%s cached=%s",
        meta.get("model"),
        meta.get("response_time_ms"),
        meta.get("cached", False),
    )
    return payload
