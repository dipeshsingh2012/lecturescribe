"""Service layer for structured LMS quiz imports from the browser extension."""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import logging
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.database import to_course_slug

logger = logging.getLogger("lecturescribe.lms_quiz")
logger.setLevel(logging.INFO)

MAX_SUMMARY_KEYS = 20
MAX_SUMMARY_KEY_LEN = 64
MAX_SUMMARY_VAL_LEN = 256


class ExtensionQuizQuestionInput(BaseModel):
    """Single multiple-choice or true/false question extracted from an LMS quiz page."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(..., ge=1, le=1000)
    question: str = Field(..., min_length=1, max_length=10000)
    options: list[str] = Field(..., min_length=2, max_length=12)
    correct_index: int | None = Field(default=None, ge=0, le=11)
    selected_index: int | None = Field(default=None, ge=0, le=11)
    lms_state: str = Field(default="", max_length=120)
    lms_grade: str = Field(default="", max_length=120)

    @field_validator("question")
    @classmethod
    def _validate_question_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question text cannot be blank")
        return cleaned

    @field_validator("options")
    @classmethod
    def _validate_options(cls, values: list[str]) -> list[str]:
        cleaned_options: list[str] = []
        for opt in values:
            cleaned = opt.strip()
            if not cleaned:
                raise ValueError("option text cannot be blank")
            cleaned_options.append(cleaned)
        return cleaned_options

    @model_validator(mode="after")
    def _validate_option_indices(self) -> ExtensionQuizQuestionInput:
        option_count = len(self.options)
        if self.correct_index is not None and self.correct_index >= option_count:
            raise ValueError(
                f"correct_index ({self.correct_index}) must be < len(options) ({option_count})"
            )
        if self.selected_index is not None and self.selected_index >= option_count:
            raise ValueError(
                f"selected_index ({self.selected_index}) must be < len(options) ({option_count})"
            )
        return self


class ExtensionImportQuizRequest(BaseModel):
    """Structured LMS quiz payload sent by the browser extension."""

    model_config = ConfigDict(extra="forbid")

    lms_platform: Literal["moodle"] = "moodle"
    attempt_mode: Literal["review", "in_progress"] = "review"
    quiz_title: str | None = Field(default=None, max_length=255)
    course_name: str | None = Field(default=None, max_length=255)
    page_url: str | None = Field(default=None, max_length=2048)
    attempt_id: str | None = Field(default=None, max_length=64)
    cmid: str | None = Field(default=None, max_length=64)
    summary_info: dict[str, str] = Field(default_factory=dict)
    questions: list[ExtensionQuizQuestionInput] = Field(..., min_length=1, max_length=200)
    import_answers: bool = True
    save: bool = True

    @field_validator("summary_info")
    @classmethod
    def _validate_summary_info(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > MAX_SUMMARY_KEYS:
            raise ValueError(f"summary_info cannot exceed {MAX_SUMMARY_KEYS} entries")
        cleaned: dict[str, str] = {}
        for raw_key, raw_val in value.items():
            key = str(raw_key).strip().lower()
            val = str(raw_val).strip()
            if not key:
                continue
            if len(key) > MAX_SUMMARY_KEY_LEN or len(val) > MAX_SUMMARY_VAL_LEN:
                raise ValueError("summary_info key or value exceeds length limit")
            cleaned[key] = val
        return cleaned


def _extract_attempt_and_cmid(req: ExtensionImportQuizRequest) -> tuple[str, str]:
    attempt_id = (req.attempt_id or "").strip()
    cmid = (req.cmid or "").strip()
    if (not attempt_id or not cmid) and req.page_url:
        qs = parse_qs(urlparse(req.page_url).query)
        attempt_id = attempt_id or (qs.get("attempt") or [""])[0].strip()
        cmid = cmid or (qs.get("cmid") or [""])[0].strip()
    return attempt_id, cmid


def _compute_quiz_id(
    attempt_id: str,
    cmid: str,
    quiz_title: str,
    questions: list[dict[str, Any]],
) -> str:
    """Compute a deterministic quiz_id matching `backend/lms_quiz_parser.py`."""
    if attempt_id and cmid:
        return f"lms_attempt_{attempt_id}_cmid_{cmid}"
    if attempt_id:
        return f"lms_attempt_{attempt_id}"
    basis = quiz_title + "|" + "|".join(str(q["question"]) for q in questions[:3])
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:12]
    return f"lms_import_{digest}"


def _resolve_course_identity(raw_course: str | None, db: Any) -> tuple[str, str]:
    cleaned = (raw_course or "").strip() or "Course"
    canonical = cleaned
    try:
        resolved = db.resolve_course_canonical_name(cleaned)
        if resolved and str(resolved).strip():
            canonical = str(resolved).strip()
    except Exception as exc:
        logger.warning("[ExtQuizImport] Canonical course lookup fallback for '%s': %s", cleaned, exc)
    slug = to_course_slug(canonical) or "course"
    return canonical, slug


def _normalize_questions_and_score(
    req: ExtensionImportQuizRequest,
    quiz_title: str,
) -> tuple[list[dict[str, Any]], dict[str, int], int, bool]:
    sorted_items = sorted(req.questions, key=lambda item: item.id)
    normalized: list[dict[str, Any]] = []
    imported_answers: dict[str, int] = {}
    used_ids: set[int] = set()
    score = 0
    has_answer_key = any(item.correct_index is not None for item in sorted_items)

    for idx, item in enumerate(sorted_items, start=1):
        q_id = item.id if item.id not in used_ids else idx
        while q_id in used_ids:
            q_id += 1
        used_ids.add(q_id)

        if req.import_answers and item.selected_index is not None:
            imported_answers[str(q_id)] = item.selected_index
            if item.correct_index is not None and item.selected_index == item.correct_index:
                score += 1

        if item.correct_index is not None:
            correct_text = item.options[item.correct_index]
            explanation = f"Moodle LMS key ({quiz_title}): {correct_text}."
        else:
            explanation = (
                "Answer key not yet available (imported from in-progress LMS attempt). "
                "Re-send from Moodle Attempt Review later to attach Moodle's review key."
            )

        normalized.append(
            {
                "id": q_id,
                "question": item.question,
                "options": list(item.options),
                "correct_index": item.correct_index,
                "explanation": explanation,
                "lecture_title": f"{quiz_title} (Original LMS)",
                "lms_state": item.lms_state.strip(),
                "lms_grade": item.lms_grade.strip(),
            }
        )
    return normalized, imported_answers, score, has_answer_key


def _build_quiz_payload(
    req: ExtensionImportQuizRequest,
    quiz_id: str,
    quiz_title: str,
    course_name: str,
    attempt_id: str,
    cmid: str,
    questions: list[dict[str, Any]],
    has_answer_key: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    lms_meta = {
        "attempt_id": attempt_id,
        "cmid": cmid,
        "attempt_mode": req.attempt_mode,
        "has_answer_key": has_answer_key,
        "url": (req.page_url or "").strip(),
        "status": req.summary_info.get("status", ""),
        "started_at": req.summary_info.get("started", ""),
        "completed_at": req.summary_info.get("completed", ""),
        "duration": req.summary_info.get("duration", ""),
        "grade": req.summary_info.get("grade", ""),
        "detected_course_name": (req.course_name or "").strip(),
        "imported_via": "extension_json",
        "imported_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    quiz_data = {
        "quiz_id": quiz_id,
        "quiz_title": quiz_title,
        "course_name": course_name,
        "source": "original_lms",
        "is_original_lms": True,
        "source_label": "Original LMS",
        "attempt_mode": req.attempt_mode,
        "has_answer_key": has_answer_key,
        "lms_meta": lms_meta,
        "questions": questions,
    }
    return lms_meta, quiz_data


def _log_import_stage(stage: str, summary: dict[str, Any]) -> None:
    """Emit structured [ExtQuizImport] log lines at INFO level."""
    if stage == "received":
        logger.info(
            "[ExtQuizImport] Received | user=%s | mode=%s | title='%s' | raw_course='%s' | questions=%d | url=%s",
            summary["user_email"],
            summary["attempt_mode"],
            summary["quiz_title"],
            summary["raw_course"],
            summary["question_count"],
            summary["page_url"],
        )
    elif stage == "normalized":
        logger.info(
            "[ExtQuizImport] Normalized | quiz_id=%s | course='%s' (slug=%s) | keyed=%s | answered=%d/%d | score=%d/%d",
            summary["quiz_id"],
            summary["course_name"],
            summary["course_slug"],
            summary["has_answer_key"],
            summary["answered_count"],
            summary["question_count"],
            summary["score"],
            summary["question_count"],
        )
    elif stage == "persisted":
        logger.info(
            "[ExtQuizImport] Persisted | saved=%s | updated_existing=%s | storage=%s | quiz_id=%s | deep_link=%s",
            summary["saved"],
            summary["already_existed"],
            summary["storage"],
            summary["quiz_id"],
            summary["deep_link_path"],
        )


def _merge_preserved_ai_solutions(
    existing_record: dict[str, Any] | None,
    questions: list[dict[str, Any]],
    quiz_data: dict[str, Any],
) -> None:
    """Carry forward existing ai_solution entries and metadata on quiz re-import."""
    if not existing_record:
        return
    prev_json = existing_record.get("quiz_json") or {}
    prev_qs = prev_json.get("questions") or []
    by_id: dict[Any, dict[str, Any]] = {}
    by_stem: dict[str, dict[str, Any]] = {}
    for prev_q in prev_qs:
        ai_sol = prev_q.get("ai_solution")
        if not isinstance(ai_sol, dict):
            continue
        if prev_q.get("id") is not None:
            by_id[prev_q["id"]] = ai_sol
        stem = str(prev_q.get("question") or "").strip().lower()
        if stem:
            by_stem[stem] = ai_sol

    solved_count = 0
    for q in questions:
        stem = str(q.get("question") or "").strip().lower()
        carried = by_id.get(q.get("id")) or by_stem.get(stem)
        if carried:
            q["ai_solution"] = dict(carried)
            if isinstance(carried.get("predicted_index"), int):
                solved_count += 1

    prev_meta = prev_json.get("ai_solve_meta")
    if isinstance(prev_meta, dict) or solved_count > 0:
        merged_meta = dict(prev_meta) if isinstance(prev_meta, dict) else {}
        merged_meta["solved_count"] = solved_count
        merged_meta["total_questions"] = len(questions)
        quiz_data["ai_solve_meta"] = merged_meta


def _resolve_persisted_answers(
    req: ExtensionImportQuizRequest,
    existing_record: dict[str, Any] | None,
    imported_answers: dict[str, int],
    questions: list[dict[str, Any]],
    fallback_score: int,
    fallback_completed: bool,
) -> tuple[dict[str, int], int, bool, bool]:
    """Preserve prior LectureScribe answers when syncing Moodle key with import_answers=False."""
    if req.import_answers or not existing_record:
        return imported_answers, fallback_score, fallback_completed, False

    prev_answers = dict(existing_record.get("answers") or {})
    recomputed_score = 0
    for q in questions:
        qid = q.get("id")
        correct_idx = q.get("correct_index")
        if qid is not None and isinstance(correct_idx, int) and prev_answers.get(str(qid)) == correct_idx:
            recomputed_score += 1
    prev_completed = bool(existing_record.get("completed", False))
    return prev_answers, recomputed_score, prev_completed, bool(prev_answers)


def import_extension_lms_quiz(
    req: ExtensionImportQuizRequest,
    user_email: str,
    db: Any,
) -> dict[str, Any]:
    """Normalize, score server-side, and persist an Original LMS quiz from the extension."""
    clean_email = user_email.strip().lower()
    quiz_title = (req.quiz_title or "").strip() or "Imported LMS Quiz"
    _log_import_stage(
        "received",
        {
            "user_email": clean_email,
            "attempt_mode": req.attempt_mode,
            "quiz_title": quiz_title,
            "raw_course": (req.course_name or "").strip() or "Course",
            "question_count": len(req.questions),
            "page_url": (req.page_url or "").strip(),
        },
    )
    course_name, course_slug = _resolve_course_identity(req.course_name, db)
    attempt_id, cmid = _extract_attempt_and_cmid(req)
    questions, imported_answers, score, has_answer_key = _normalize_questions_and_score(
        req, quiz_title
    )
    quiz_id = _compute_quiz_id(attempt_id, cmid, quiz_title, questions)
    is_completed = bool(
        req.attempt_mode == "review" and has_answer_key and req.import_answers and imported_answers
    )
    _log_import_stage(
        "normalized",
        {
            "quiz_id": quiz_id,
            "course_name": course_name,
            "course_slug": course_slug,
            "has_answer_key": has_answer_key,
            "answered_count": len(imported_answers),
            "question_count": len(questions),
            "score": score,
        },
    )
    existing_record = db.get_course_quiz_history_by_id(quiz_id)
    already_existed = existing_record is not None
    persisted_answers, persisted_score, persisted_completed, preserved_answers = _resolve_persisted_answers(
        req, existing_record, imported_answers, questions, score, is_completed
    )
    lms_meta, quiz_data = _build_quiz_payload(
        req, quiz_id, quiz_title, course_name, attempt_id, cmid, questions, has_answer_key
    )
    _merge_preserved_ai_solutions(existing_record, questions, quiz_data)
    mode_suffix = "&mode=solve" if (not has_answer_key or req.attempt_mode == "in_progress") else ""
    deep_link_path = f"/course/{course_slug}?tab=quiz&quiz={quiz_id}{mode_suffix}"
    saved = False
    if req.save:
        saved = db.save_course_quiz_history(
            course_name=course_name,
            quiz_id=quiz_id,
            quiz_data=quiz_data,
            user_email=clean_email,
            answers=persisted_answers,
            score=persisted_score,
            total_questions=len(questions),
            completed=persisted_completed,
            overwrite_quiz_json=True,
        )
    _log_import_stage(
        "persisted",
        {
            "saved": saved,
            "already_existed": already_existed,
            "storage": "postgres" if getattr(db, "postgres_url", None) else "memory",
            "quiz_id": quiz_id,
            "deep_link_path": deep_link_path,
        },
    )

    return {
        "status": "success",
        "saved": saved,
        "already_existed": already_existed,
        "quiz_id": quiz_id,
        "quiz_title": quiz_title,
        "course_name": course_name,
        "course_slug": course_slug,
        "source": "original_lms",
        "is_original_lms": True,
        "source_label": "Original LMS",
        "attempt_mode": req.attempt_mode,
        "has_answer_key": has_answer_key,
        "question_count": len(questions),
        "score": persisted_score,
        "completed": persisted_completed,
        "preserved_answers": preserved_answers,
        "deep_link_path": deep_link_path,
        "lms_meta": lms_meta,
    }
