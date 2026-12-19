"""
Security, RBAC, IDOR, Path-Safety & HTML/PDF Sanitization for Academic Assignment Copilot
-----------------------------------------------------------------------------------------
Centralizes server-derived ownership/RBAC enforcement, safe workspace path handling,
bounded upload reads, strict HTML allowlist sanitization, and SSRF/LFI-safe WeasyPrint
URL fetching so FastAPI route handlers remain thin and consistent.
"""
from __future__ import annotations

import base64
import html
import logging
import os
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from backend.database import db_manager

logger = logging.getLogger("lecturescribe.assignment_auth")

MAX_PDF_UPLOAD_BYTES = 25 * 1024 * 1024      # 25 MB
MAX_DATASET_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_IPYNB_UPLOAD_BYTES = 15 * 1024 * 1024    # 15 MB
MAX_SUBMISSION_FILE_BYTES = 25 * 1024 * 1024 # 25 MB

_SAFE_B64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")
_ALLOWED_HTML_TAGS = frozenset({
    "div", "span", "p", "br", "hr", "b", "strong", "i", "em", "u", "s",
    "code", "pre", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "caption", "colgroup", "col", "ul", "ol", "li", "h1", "h2", "h3",
    "h4", "h5", "h6", "blockquote", "sup", "sub", "img", "a",
})
_DROP_CONTENT_TAGS = frozenset({
    "script", "style", "iframe", "object", "embed", "link",
    "form", "input", "textarea", "button", "select", "meta", "svg", "math",
})
_ALLOWED_ATTRS = frozenset({
    "colspan", "rowspan", "align", "valign", "border", "cellpadding",
    "cellspacing", "class", "title", "alt", "width", "height", "src", "href",
})


def _norm_email(email: Optional[str]) -> str:
    return (email or "").strip().lower()


def is_verified_teacher(current_user: Dict[str, Any]) -> bool:
    """Return True if the server-verified user has an authoritative teacher/tutor/admin role."""
    sys_role = str(current_user.get("system_role") or "").strip().lower()
    active_role = str(current_user.get("role") or "").strip().lower()
    return sys_role in ("teacher", "tutor", "admin") or active_role in ("teacher", "tutor", "admin")


def is_course_tutor(course_name: str, current_user: Dict[str, Any]) -> bool:
    """Return True if current_user is a verified system teacher/tutor or course-level tutor."""
    if is_verified_teacher(current_user):
        return True
    email = _norm_email(current_user.get("email"))
    if not email:
        return False
    try:
        role_info = db_manager.get_user_role_info(email, course_identifier=course_name)
        eff = str(role_info.get("effective_role") or "").strip().lower()
        return eff in ("teacher", "tutor", "admin")
    except Exception:
        return False


def require_course_tutor(course_name: str, current_user: Dict[str, Any], action_label: str = "perform this action") -> None:
    """Enforce verified tutor/teacher role for course-scoped mutations."""
    if not is_course_tutor(course_name, current_user):
        email = _norm_email(current_user.get("email"))
        logger.warning(f"[AssignmentAuth] Denied '{email}' attempt to {action_label} in '{course_name}'.")
        raise HTTPException(
            status_code=403,
            detail=f"Tutor or teacher role is required to {action_label}.",
        )


def _courses_match(record_course: Optional[str], requested_course: Optional[str]) -> bool:
    """Compare canonicalized course names safely when both are present."""
    if not record_course or not requested_course:
        return True
    rec = db_manager.resolve_course_canonical_name(str(record_course).strip()).lower()
    req = db_manager.resolve_course_canonical_name(str(requested_course).strip()).lower()
    return rec == req


def require_assignment_access(
    course_name: Optional[str],
    assignment_id: str,
    current_user: Dict[str, Any],
    require_write: bool = False,
) -> Dict[str, Any]:
    """Load assignment and verify course match + owner/tutor/published access."""
    clean_id = (assignment_id or "").strip()
    record = db_manager.get_assignment_by_id(clean_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Assignment '{clean_id}' not found.")

    if course_name and not _courses_match(record.get("course_name"), course_name):
        raise HTTPException(status_code=404, detail=f"Assignment '{clean_id}' not found in this course.")

    email = _norm_email(current_user.get("email"))
    owner = _norm_email(record.get("user_email"))
    tutor = is_course_tutor(record.get("course_name") or course_name or "", current_user)

    if require_write:
        if not tutor and (not owner or owner != email):
            logger.warning(f"[AssignmentAuth] Write denied for '{email}' on assignment '{clean_id}'.")
            raise HTTPException(status_code=403, detail="You do not have permission to modify this assignment.")
        return record

    is_published = record.get("is_published")
    if tutor or (owner and owner == email) or is_published is not False:
        return record
    raise HTTPException(status_code=403, detail="This assignment is not published yet.")


def require_studio_session_access(
    course_name: str,
    session_id: str,
    current_user: Dict[str, Any],
    allow_missing: bool = False,
) -> Optional[Dict[str, Any]]:
    """Verify studio/notebook session belongs to current_user or a verified course tutor."""
    clean_id = (session_id or "").strip()
    record = db_manager.get_assignment_by_id(clean_id)
    if not record:
        if allow_missing:
            return None
        raise HTTPException(status_code=404, detail=f"Studio session '{clean_id}' not found.")

    if course_name and not _courses_match(record.get("course_name"), course_name):
        raise HTTPException(status_code=404, detail=f"Studio session '{clean_id}' not found in this course.")

    email = _norm_email(current_user.get("email"))
    owner = _norm_email(record.get("user_email"))
    if owner and owner == email:
        return record
    if is_course_tutor(record.get("course_name") or course_name, current_user):
        return record

    # Legacy studio records without user_email are readable only by tutors
    logger.warning(f"[AssignmentAuth] IDOR blocked: '{email}' attempted access to session '{clean_id}' owned by '{owner}'.")
    raise HTTPException(status_code=403, detail="You do not have access to this studio session.")


def sanitize_safe_filename(filename: Optional[str], default: str = "file.bin") -> str:
    """Strip path traversal components and reject illegal characters in uploaded filenames."""
    raw = (filename or "").replace("\x00", "").replace("\\", "/").strip()
    if not raw or ".." in raw.split("/"):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    base = os.path.basename(raw)
    if not base or base in (".", ".."):
        return default
    cleaned = re.sub(r"[^a-zA-Z0-9._\-]", "_", base)
    if not cleaned or cleaned in (".", "..") or cleaned.startswith("."):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return cleaned[:180]


def safe_join_within(base_dir: str, filename: str) -> str:
    """Resolve filename inside base_dir, rejecting symlinks and path escapes."""
    safe_name = sanitize_safe_filename(filename)
    base_real = os.path.realpath(base_dir)
    candidate = os.path.join(base_real, safe_name)
    if os.path.islink(candidate):
        logger.warning(f"[AssignmentAuth] Rejected symlink access at '{candidate}'.")
        raise HTTPException(status_code=403, detail="Symlink file access is forbidden.")
    target_real = os.path.realpath(candidate)
    if os.path.commonpath([base_real, target_real]) != base_real:
        logger.warning(f"[AssignmentAuth] Path traversal blocked: '{filename}' -> '{target_real}'.")
        raise HTTPException(status_code=400, detail="Invalid file path.")
    return candidate


def read_upload_sync_bounded(file_obj: Any, max_bytes: int, label: str = "file") -> bytes:
    """Read an UploadFile synchronously without buffering unbounded data into RAM."""
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = file_obj.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded {label} exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload_async_bounded(upload_file: Any, max_bytes: int, label: str = "file") -> bytes:
    """Read an UploadFile asynchronously with a strict byte limit."""
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await upload_file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded {label} exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def validate_base64_image(raw_b64: str) -> Optional[str]:
    """Validate and normalize a base64-encoded image string to prevent HTML attribute breakout."""
    if not raw_b64 or not isinstance(raw_b64, str):
        return None
    stripped = raw_b64.strip()
    if not stripped or not _SAFE_B64_RE.match(stripped):
        return None
    compact = re.sub(r"\s+", "", stripped)
    try:
        base64.b64decode(compact, validate=True)
    except Exception:
        return None
    return compact


class _StrictNotebookHTMLSanitizer(HTMLParser):
    """Stdlib HTML allowlist sanitizer for Jupyter text/html outputs and WeasyPrint input."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._out: List[str] = []
        self._drop_depth = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or t not in _ALLOWED_HTML_TAGS:
            return
        safe_attrs: List[str] = []
        for k, v in attrs:
            kl = (k or "").lower()
            if kl.startswith("on") or kl not in _ALLOWED_ATTRS or v is None:
                continue
            val = v.strip()
            if kl == "src" and not val.lower().startswith("data:image/"):
                continue
            if kl == "href" and not val.lower().startswith(("http://", "https://", "#")):
                continue
            safe_attrs.append(f'{kl}="{html.escape(val, quote=True)}"')
        attr_str = (" " + " ".join(safe_attrs)) if safe_attrs else ""
        self._out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth == 0 and t in _ALLOWED_HTML_TAGS:
            self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._drop_depth == 0:
            self._out.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if self._drop_depth == 0:
            self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._drop_depth == 0:
            self._out.append(f"&#{name};")

    def get_html(self) -> str:
        return "".join(self._out)


def sanitize_notebook_html(raw_html: str) -> str:
    """Sanitize notebook text/html output with a strict tag/attribute allowlist."""
    if not raw_html:
        return ""
    parser = _StrictNotebookHTMLSanitizer()
    parser.feed(str(raw_html))
    parser.close()
    return parser.get_html()


def safe_weasyprint_url_fetcher(url: str, timeout: int = 10, ssl_context: Any = None) -> Any:
    """Restrictive WeasyPrint url_fetcher allowing only inline data:image/* URIs (blocks SSRF & LFI)."""
    clean_url = (url or "").strip()
    if clean_url.lower().startswith("data:image/"):
        import weasyprint
        if hasattr(weasyprint, "default_url_fetcher"):
            return weasyprint.default_url_fetcher(clean_url, timeout=timeout, ssl_context=ssl_context)
        from weasyprint.urls import URLFetcher
        return URLFetcher(
            timeout=timeout,
            ssl_context=ssl_context,
            allowed_protocols=("data",),
            fail_on_errors=False,
        ).fetch(clean_url)
    logger.warning("[AssignmentAuth] Blocked disallowed WeasyPrint URL fetch: '%s'", clean_url[:120])
    raise ValueError(f"Disallowed URL scheme in PDF compilation: {clean_url[:60]}")


# WeasyPrint 63+ inspects `_fail_on_errors` on callable url_fetchers
safe_weasyprint_url_fetcher._fail_on_errors = False
