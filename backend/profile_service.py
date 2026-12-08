"""
Student & Teacher Profile Service
---------------------------------
Isolates strict Pydantic v2 allowlist schemas (extra='forbid'), HTTPS URL validation,
IDOR/RBAC checks, and coordinated PostgreSQL + Redis cache invalidation from FastAPI routes.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.database import db_manager
from backend.password_auth import validate_username
from backend.redis_service import redis_cache

logger = logging.getLogger("lecturescribe.profile")

MAX_BIO_CHARS = 600
MAX_LIST_ITEMS = 12


def _validate_optional_https_url(value: Optional[str]) -> Optional[str]:
    """Allow empty string (to clear a link) or a valid http(s) URL parsed via urllib.parse."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("URL must start with http:// or https:// and include a valid domain.")
    return cleaned[:300]


def _normalize_tag_list(items: Optional[List[str]]) -> Optional[List[str]]:
    """Trim, deduplicate, and cap string tag lists (e.g., learning_goals, research_interests)."""
    if items is None:
        return None
    cleaned: List[str] = []
    seen: set = set()
    for raw in items:
        val = " ".join(str(raw or "").split()).strip()[:80]
        if val and val.lower() not in seen:
            seen.add(val.lower())
            cleaned.append(val)
        if len(cleaned) >= MAX_LIST_ITEMS:
            break
    return cleaned


class SocialLinksPayload(BaseModel):
    """Strict allowlist for user social/academic links."""

    model_config = ConfigDict(extra="forbid")

    linkedin: Optional[str] = None
    github: Optional[str] = None
    website: Optional[str] = None

    @field_validator("linkedin", "github", "website")
    @classmethod
    def _check_url(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_https_url(v)


class BaseProfileUpdateRequest(BaseModel):
    """Common user-editable profile fields; privileged columns (role, is_admin, email) are forbidden."""

    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, max_length=120)
    username: Optional[str] = Field(default=None, max_length=32)
    bio: Optional[str] = Field(default=None, max_length=MAX_BIO_CHARS)
    picture_url: Optional[str] = None
    institution: Optional[str] = Field(default=None, max_length=160)
    department: Optional[str] = Field(default=None, max_length=160)
    timezone: Optional[str] = Field(default=None, max_length=64)
    social_links: Optional[SocialLinksPayload] = None

    @field_validator("picture_url")
    @classmethod
    def _check_avatar_url(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_https_url(v)

    @field_validator("username")
    @classmethod
    def _check_username(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        clean, err = validate_username(v)
        if err:
            raise ValueError(err)
        return clean


class StudentProfileUpdateRequest(BaseProfileUpdateRequest):
    """Role-specific allowlist for Student profile updates."""

    model_config = ConfigDict(extra="forbid")

    student_id: Optional[str] = Field(default=None, max_length=64)
    program: Optional[str] = Field(default=None, max_length=160)
    semester: Optional[str] = Field(default=None, max_length=64)
    graduation_year: Optional[int] = Field(default=None, ge=1990, le=2100)
    learning_goals: Optional[List[str]] = None

    @field_validator("learning_goals")
    @classmethod
    def _check_goals(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        return _normalize_tag_list(v)


class TeacherProfileUpdateRequest(BaseProfileUpdateRequest):
    """Role-specific allowlist for Teacher/Tutor profile updates."""

    model_config = ConfigDict(extra="forbid")

    faculty_title: Optional[str] = Field(default=None, max_length=120)
    office_hours: Optional[str] = Field(default=None, max_length=200)
    office_location: Optional[str] = Field(default=None, max_length=160)
    research_interests: Optional[List[str]] = None
    specializations: Optional[List[str]] = None

    @field_validator("research_interests", "specializations")
    @classmethod
    def _check_tags(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        return _normalize_tag_list(v)


def _extract_common_fields(payload: BaseProfileUpdateRequest) -> Dict[str, Any]:
    """Extract only explicitly provided common fields from a validated profile request."""
    data = payload.model_dump(exclude_unset=True)
    fields: Dict[str, Any] = {}
    for key in ("name", "username", "bio", "picture_url", "institution", "department", "timezone"):
        if key in data:
            val = data[key]
            fields[key] = val.strip() if isinstance(val, str) else val
    if "social_links" in data and data["social_links"] is not None:
        fields["social_links"] = data["social_links"]
    return fields


def _invalidate_user_caches(email: str) -> None:
    """Invalidate both in-memory DB cache and Redis user cache in the same flow."""
    db_manager.invalidate_user_cache(email)
    if redis_cache:
        try:
            redis_cache.invalidate_user(email)
        except Exception as exc:
            logger.warning(f"[ProfileService] Redis cache invalidation warning for '{email}': {exc}")


def get_own_profile(current_user: Dict[str, Any]) -> Dict[str, Any]:
    """Return the authenticated user's sanitized profile (never exposes password_hash)."""
    return {"status": "success", "profile": current_user}


def update_student_profile(current_user: Dict[str, Any], payload: StudentProfileUpdateRequest) -> Dict[str, Any]:
    """Update common + student-specific profile fields for the authenticated user."""
    email = current_user["email"]
    updates = _extract_common_fields(payload)
    raw = payload.model_dump(exclude_unset=True)
    student_patch = {
        k: (raw[k].strip() if isinstance(raw[k], str) else raw[k])
        for k in ("student_id", "program", "semester", "graduation_year", "learning_goals")
        if k in raw
    }
    if student_patch:
        merged_student = dict(current_user.get("student_profile") or {})
        merged_student.update(student_patch)
        updates["student_profile"] = merged_student

    try:
        updated = db_manager.update_user_profile(email, updates)
    except ValueError as err:
        msg = str(err)
        raise HTTPException(status_code=409 if "taken" in msg.lower() else 400, detail=msg)

    _invalidate_user_caches(email)
    logger.info(f"[ProfileService] Updated student profile for '{email}' (keys={sorted(updates.keys())}).")
    return {"status": "success", "profile": updated}


def update_teacher_profile(current_user: Dict[str, Any], payload: TeacherProfileUpdateRequest) -> Dict[str, Any]:
    """Update common + teacher/tutor-specific profile fields for a verified teacher."""
    email = current_user["email"]
    updates = _extract_common_fields(payload)
    raw = payload.model_dump(exclude_unset=True)
    teacher_patch = {
        k: (raw[k].strip() if isinstance(raw[k], str) else raw[k])
        for k in ("faculty_title", "office_hours", "office_location", "research_interests", "specializations")
        if k in raw
    }
    if teacher_patch:
        merged_teacher = dict(current_user.get("teacher_profile") or {})
        merged_teacher.update(teacher_patch)
        updates["teacher_profile"] = merged_teacher

    try:
        updated = db_manager.update_user_profile(email, updates)
    except ValueError as err:
        msg = str(err)
        raise HTTPException(status_code=409 if "taken" in msg.lower() else 400, detail=msg)

    _invalidate_user_caches(email)
    logger.info(f"[ProfileService] Updated teacher profile for '{email}' (keys={sorted(updates.keys())}).")
    return {"status": "success", "profile": updated}


def get_target_user_profile(current_user: Dict[str, Any], target_email: str) -> Dict[str, Any]:
    """IDOR-protected profile lookup: allowed only for own profile or verified teacher/tutor."""
    clean_target = (target_email or "").strip().lower()
    viewer_email = str(current_user.get("email") or "").strip().lower()
    if clean_target != viewer_email and not current_user.get("is_tutor"):
        logger.warning(f"[ProfileService] Blocked IDOR profile read by '{viewer_email}' targeting '{clean_target}'.")
        raise HTTPException(status_code=403, detail="Permission denied: You can only view your own profile.")

    profile = db_manager.get_user_profile(clean_target)
    if not profile:
        raise HTTPException(status_code=404, detail="User profile not found.")
    return {"status": "success", "profile": profile}
