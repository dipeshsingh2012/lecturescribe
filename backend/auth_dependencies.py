"""
Server-Derived Session Token & RBAC Dependencies (Zero-Dependency Stdlib)
-------------------------------------------------------------------------
Issues and verifies HMAC-SHA256 signed session tokens and provides FastAPI
dependencies so protected routes never trust client-supplied email or role.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException

from backend.database import db_manager

logger = logging.getLogger("lecturescribe.auth_token")

SESSION_TTL_SECONDS = 60 * 60 * 24 * 14  # 14 days
_TOKEN_VERSION = "v1"
_EPHEMERAL_DEV_SECRET = secrets.token_hex(32)
_WARNED_EPHEMERAL_SECRET = False
_GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"


_DEV_SECRET_FILE = "/tmp/.lecturescribe_dev_session_secret"


def _load_or_create_dev_secret() -> str:
    """Persist a stable local dev signing secret across Uvicorn hot-reloads (mode 0600)."""
    try:
        if os.path.isfile(_DEV_SECRET_FILE):
            with open(_DEV_SECRET_FILE, "r", encoding="utf-8") as fh:
                existing = fh.read().strip()
                if len(existing) >= 32:
                    return existing
        fd = os.open(_DEV_SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_EPHEMERAL_DEV_SECRET)
        return _EPHEMERAL_DEV_SECRET
    except OSError:
        return _EPHEMERAL_DEV_SECRET


def _get_signing_secret() -> bytes:
    """Return HMAC signing key from env (falls back to stable local dev key, never DATABASE_URL)."""
    global _WARNED_EPHEMERAL_SECRET
    secret = (
        os.getenv("LECTURESCRIBE_SESSION_SECRET")
        or os.getenv("SESSION_SECRET")
    )
    if not secret:
        if not _WARNED_EPHEMERAL_SECRET:
            _WARNED_EPHEMERAL_SECRET = True
            logger.warning(
                "[AuthToken] LECTURESCRIBE_SESSION_SECRET is not set; using local dev signing key."
            )
        secret = _load_or_create_dev_secret()
    return secret.encode("utf-8")


def verify_google_access_token(access_token: str, timeout_seconds: float = 5.0) -> Optional[Dict[str, Any]]:
    """Verify a Google OAuth access token via Google userinfo and return verified identity claims."""
    clean_token = (access_token or "").strip()
    if not clean_token:
        return None
    req = urllib.request.Request(
        _GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {clean_token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as err:
        logger.warning(f"[AuthToken] Google access token verification failed: {err}")
        return None

    email = str(payload.get("email") or "").strip().lower()
    if not email or payload.get("email_verified") is False:
        return None
    return {
        "email": email,
        "name": payload.get("name") or None,
        "picture_url": payload.get("picture") or None,
    }


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_session_token(email: str, ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    """Create an HMAC-SHA256 signed session token bound to a normalized user email."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        raise ValueError("email is required to mint a session token.")
    now = int(time.time())
    payload = {"sub": clean_email, "iat": now, "exp": now + int(ttl_seconds)}
    body_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{_TOKEN_VERSION}.{body_b64}".encode("ascii")
    sig_b64 = _b64url_encode(hmac.new(_get_signing_secret(), signing_input, hashlib.sha256).digest())
    return f"{_TOKEN_VERSION}.{body_b64}.{sig_b64}"


def verify_session_token(token: str) -> Optional[str]:
    """Verify token signature & expiration; returns normalized email or None."""
    if not token or not isinstance(token, str):
        return None
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != _TOKEN_VERSION:
        return None
    version, body_b64, sig_b64 = parts
    signing_input = f"{version}.{body_b64}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(_get_signing_secret(), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        return None
    try:
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
        exp = int(payload.get("exp", 0))
        sub = str(payload.get("sub") or "").strip().lower()
        if not sub or exp <= int(time.time()):
            return None
        return sub
    except Exception:
        return None


def _extract_bearer_token(authorization: Optional[str]) -> str:
    if not authorization or not isinstance(authorization, str):
        return ""
    scheme, _, credentials = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return ""
    return credentials.strip()


def get_current_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """FastAPI dependency: verify Bearer token and load authoritative user profile from DB."""
    token = _extract_bearer_token(authorization)
    email = verify_session_token(token)
    if not email:
        logger.warning("[AuthToken] Rejected request with missing, invalid, or expired Bearer token.")
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in again.")

    profile = db_manager.get_user_profile(email)
    if not profile:
        logger.warning(f"[AuthToken] Verified token for unknown user '{email}'.")
        raise HTTPException(status_code=401, detail="User session is no longer valid.")
    return profile


def get_optional_current_user(authorization: Optional[str] = Header(default=None)) -> Optional[Dict[str, Any]]:
    """FastAPI dependency: return verified user profile if a valid Bearer token is present, else None."""
    token = _extract_bearer_token(authorization)
    if not token:
        return None
    email = verify_session_token(token)
    if not email:
        return None
    return db_manager.get_user_profile(email)


def require_teacher_user(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """FastAPI dependency: require verified teacher/tutor role on server-derived identity."""
    if not current_user.get("is_tutor"):
        logger.warning(
            f"[AuthToken] Blocked student '{current_user.get('email')}' from teacher-only profile action."
        )
        raise HTTPException(
            status_code=403,
            detail="Permission denied: Teacher/Tutor role is required for this action.",
        )
    return current_user
