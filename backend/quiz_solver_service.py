"""Service layer for Course-RAG AI quiz solving over SSE."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed, wait as futures_wait
from datetime import UTC, datetime
import json
import logging
import re
import time
from typing import Any, Iterator
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.ai_metadata import resolve_model_display_name
from backend.assignment_studio_service import gather_course_knowledge
from backend.database import to_course_slug
from backend.gcs_storage import gcs_storage_service
from backend.llm_router import TaskType, llm_router
from backend.slide_parser import format_slides_for_llm, parse_slide_document

logger = logging.getLogger("lecturescribe.quiz_solver")
if not logger.handlers:
    logger.setLevel(logging.INFO)

SOLVE_BATCH_SIZE = 5
DIRECT_SOLVE_BATCH_SIZE = 10
MAX_PARALLEL_BATCHES = 3
HEDGE_DELAY_SEC = 1.5
MAX_SLIDE_DECKS = 3
MAX_SLIDE_CHARS = 12000
VALID_CONFIDENCES = frozenset({"high", "medium", "low"})
VALID_SOURCE_TYPES = frozenset({"lecture", "summary", "slide"})


class SolveQuizRequest(BaseModel):
    """Request payload for AI quiz solving."""

    model_config = ConfigDict(extra="forbid")

    question_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)
    force_resolve: bool = False
    preferred_model: str | None = Field(default=None, max_length=128)
    include_slides: bool = True
    auto_select_answers: bool = True
    use_rag: bool = True
    rag_fallback: bool = True
    concise: bool = False

    @field_validator("question_ids")
    @classmethod
    def _validate_question_ids(cls, values: list[int] | None) -> list[int] | None:
        if values is None:
            return None
        deduped: list[int] = []
        seen: set[int] = set()
        for qid in values:
            if isinstance(qid, bool) or not isinstance(qid, int) or qid < 1 or qid > 1000:
                raise ValueError("Each question_id must be an integer between 1 and 1000.")
            if qid not in seen:
                seen.add(qid)
                deduped.append(qid)
        return deduped


def _sse(payload: dict[str, Any]) -> str:
    """Format a payload dictionary as an SSE data frame."""
    return f"data: {json.dumps(payload)}\n\n"


def _utc_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_and_authorize_quiz(
    course_name: str,
    quiz_id: str,
    current_user: dict[str, Any],
    db: Any,
    request_id: str,
) -> dict[str, Any]:
    """Load quiz record and enforce course match and ownership/RBAC checks."""
    course_slug = to_course_slug(course_name)
    record = db.get_course_quiz_history_by_id(quiz_id)
    if not record:
        logger.warning("[QuizSolver] state=not_found request_id=%s quiz_id=%s course=%s", request_id, quiz_id, course_name)
        raise HTTPException(status_code=404, detail=f"Quiz '{quiz_id}' not found.")

    rec_slug = to_course_slug(record.get("course_slug") or record.get("course_name") or "")
    if not course_slug or rec_slug != course_slug:
        logger.warning("[QuizSolver] state=course_mismatch request_id=%s quiz_id=%s expected=%s actual=%s", request_id, quiz_id, course_slug, rec_slug)
        raise HTTPException(status_code=404, detail=f"Quiz '{quiz_id}' not found in course.")

    owner = str(record.get("user_email") or "").strip().lower()
    actor = str(current_user.get("email") or "").strip().lower()
    is_tutor = bool(current_user.get("is_tutor"))
    if owner and owner != actor and not is_tutor:
        logger.warning("[QuizSolver] state=auth_denied request_id=%s quiz_id=%s user=%s reason=ownership_mismatch", request_id, quiz_id, actor)
        raise HTTPException(status_code=403, detail="Permission denied: you can only solve your own quizzes.")

    quiz_json = record.get("quiz_json") or {}
    if not isinstance(quiz_json.get("questions"), list) or not quiz_json["questions"]:
        raise HTTPException(status_code=400, detail="Quiz contains no questions to solve.")
    return record


def _gather_slide_context(
    course_name: str,
    db: Any,
    max_chars: int = MAX_SLIDE_CHARS,
) -> tuple[str, list[dict[str, str]], int]:
    """Load and format up to 3 course slide decks using slide_parser."""
    try:
        resources = db.get_course_resources(course_name) or []
    except Exception as exc:
        logger.warning("[QuizSolver] state=slides_list_failed course=%s error=%s", course_name, exc)
        return "", [], 0

    chunks: list[str] = []
    citations: list[dict[str, str]] = []
    deck_count = 0
    per_deck_budget = max(1500, max_chars // MAX_SLIDE_DECKS)
    for res in resources:
        if deck_count >= MAX_SLIDE_DECKS:
            break
        ftype = str(res.get("file_type") or "").strip().lower()
        blob_name = str(res.get("blob_name") or "").strip()
        fname = str(res.get("filename") or res.get("title") or "Slides").strip()
        if not blob_name or ftype not in {"pdf", "pptx", "ppt"}:
            continue
        try:
            raw_bytes = gcs_storage_service.get_blob_bytes(blob_name)
            if not raw_bytes:
                continue
            parsed = parse_slide_document(raw_bytes, filename=fname)
            formatted = format_slides_for_llm(parsed, max_chars=per_deck_budget)
            if formatted:
                title = str(res.get("title") or fname)
                chunks.append(f"### Slide Deck: {title}\n{formatted}")
                citations.append({"source_type": "slide", "title": title[:80], "ref": "Slides"})
                deck_count += 1
        except Exception as exc:
            logger.warning("[QuizSolver] state=slide_parse_failed file=%s error=%s", fname, exc)
    return "\n\n".join(chunks)[:max_chars], citations, deck_count


def _build_batch_context(
    course_name: str,
    batch_questions: list[dict[str, Any]],
    user_email: str,
    slide_text: str,
    slide_citations: list[dict[str, str]],
) -> tuple[str, list[dict[str, str]], int]:
    """Gather Course RAG cues/summaries and append slide context for a batch."""
    query_parts = [str(q.get("question") or "").strip() for q in batch_questions[:3]]
    query = " | ".join(p for p in query_parts if p)[:350] or course_name
    knowledge_ctx = ""
    fallback_citations: list[dict[str, str]] = []
    cue_count = 0

    try:
        knowledge = gather_course_knowledge(course_name, query, user_email=user_email, top_cues=8)
        if isinstance(knowledge, dict):
            knowledge_ctx = str(knowledge.get("formatted_context") or knowledge.get("context_text") or "").strip()
            cue_count = len(knowledge.get("cues") or [])
            for cit in (knowledge.get("citations") or [])[:3]:
                fallback_citations.append({
                    "source_type": "lecture",
                    "title": str(cit.get("video_title") or "Lecture")[:80],
                    "ref": str(cit.get("timestamp") or "00:00")[:32],
                })
    except Exception as exc:
        logger.warning("[QuizSolver] state=rag_context_fallback course=%s error=%s", course_name, exc)

    parts = [p for p in [knowledge_ctx, slide_text[:4000].strip()] if p]
    if not fallback_citations and slide_citations:
        fallback_citations.extend(slide_citations[:2])
    return "\n\n".join(parts), fallback_citations, cue_count


def _build_solver_prompts(
    course_name: str,
    quiz_title: str,
    batch_questions: list[dict[str, Any]],
    context_str: str,
    concise: bool = False,
) -> tuple[str, str]:
    """Construct system and user prompts for structured MCQ solving."""
    if concise:
        system_prompt = (
            "You are an expert academic tutor solving multiple-choice quiz questions accurately and quickly.\n"
            "Return ONLY valid JSON with key 'solutions': a list containing one object per question with keys:\n"
            "- id (integer matching question id)\n"
            "- predicted_index (0-based integer index into options)\n"
            "- confidence ('high' | 'medium' | 'low')\n"
            "- reasoning (1 short phrase, <= 15 words, plain text with NO raw LaTeX backslashes so JSON stays valid)\n"
            "- citations (empty list [])"
        )
    else:
        system_prompt = (
            "You are an expert academic study tutor in LectureScribe solving archived practice/test quiz questions.\n"
            "Use the provided course lecture transcripts, summaries, and slides first; if course materials do not cover a detail, "
            "apply rigorous subject-matter reasoning.\n"
            "Return ONLY valid JSON with key 'solutions': a list containing one object per question with keys:\n"
            "- id (integer matching the question id)\n"
            "- predicted_index (0-based integer index into that question's options)\n"
            "- confidence ('high' | 'medium' | 'low')\n"
            "- reasoning (concise, accurate explanation with standard LaTeX $...$ if math)\n"
            "- citations (list of up to 3 objects: {source_type: 'lecture'|'summary'|'slide', title: str, ref: str})"
        )
    q_blocks: list[str] = []
    for q in batch_questions:
        opts = "\n".join(f"  [{idx}] {opt}" for idx, opt in enumerate(q.get("options") or []))
        q_blocks.append(f"Question ID {q['id']}:\n{q.get('question', '')}\nOptions:\n{opts}")
    if context_str:
        user_prompt = (
            f"Course: {course_name}\nQuiz: {quiz_title}\n\n"
            f"### Course Context\n{context_str}\n\n"
            f"### Questions to Solve\n" + "\n\n".join(q_blocks)
        )
    else:
        user_prompt = (
            f"Course: {course_name}\nQuiz: {quiz_title}\n\n"
            f"### Questions to Solve\n" + "\n\n".join(q_blocks)
        )
    return system_prompt, user_prompt


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON from raw LLM output, stripping optional code fences."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        first_nl = cleaned.find("\n")
        if first_nl != -1:
            cleaned = cleaned[first_nl + 1 :]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            parsed = json.loads(cleaned[start : end + 1])
            return parsed if isinstance(parsed, dict) else {}
        raise


def _normalize_citations(raw_cits: Any) -> list[dict[str, str]]:
    """Normalize and bound LLM-emitted citations."""
    if not isinstance(raw_cits, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw_cits[:4]:
        if not isinstance(item, dict):
            continue
        stype = str(item.get("source_type") or "lecture").strip().lower()
        if stype not in VALID_SOURCE_TYPES:
            stype = "lecture"
        title = str(item.get("title") or "").strip()[:80]
        ref = str(item.get("ref") or "").strip()[:32]
        if title:
            out.append({"source_type": stype, "title": title, "ref": ref})
    return out


def _parse_and_validate_batch_response(
    raw_text: str,
    batch_questions: list[dict[str, Any]],
    model_name: str,
    elapsed_ms: int,
    fallback_citations: list[dict[str, str]],
) -> dict[int, dict[str, Any]]:
    """Validate predicted indices and normalize AI solution objects."""
    payload = _extract_json_object(raw_text)
    entries = payload.get("solutions")
    if not isinstance(entries, list):
        return {}

    q_by_id = {int(q["id"]): q for q in batch_questions if q.get("id") is not None}
    display_model = resolve_model_display_name(model_name) or model_name or "LectureScribe AI"
    solved_at = _utc_iso()
    validated: dict[int, dict[str, Any]] = {}

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_id = entry.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id not in q_by_id:
            continue
        pred = entry.get("predicted_index")
        opt_len = len(q_by_id[raw_id].get("options") or [])
        if isinstance(pred, bool) or not isinstance(pred, int) or pred < 0 or pred >= opt_len:
            logger.warning("[QuizSolver] state=invalid_prediction qid=%s pred=%s opts=%s", raw_id, pred, opt_len)
            continue
        conf = str(entry.get("confidence") or "medium").strip().lower()
        if conf not in VALID_CONFIDENCES:
            conf = "medium"
        citations = _normalize_citations(entry.get("citations")) or list(fallback_citations[:2])
        validated[raw_id] = {
            "predicted_index": pred,
            "confidence": conf,
            "reasoning": str(entry.get("reasoning") or "").strip() or f"Predicted option {pred + 1}.",
            "citations": citations,
            "model": display_model,
            "response_time_ms": max(1, int(elapsed_ms)),
            "solved_at": solved_at,
        }
    return validated


_MATH_QUESTION_RE = re.compile(
    r"(\$|\\begin|\\frac|\\mathbb|\\lambda|\\sum|\\int|\\sqrt|\\cdot|\\times|"
    r"\b(?:eigenvalue|eigenvector|null\s*space|rank|span|subspace|matrix|matrices|determinant|"
    r"linearly\s+(?:in)?dependent|integral|derivative|probability|variance|p-value|hypothesis|z-test|t-test)\b|"
    r"[∀∃∈∉⊂⊆∪∩∑∫√≤≥≠≈±×÷λσμπαβθ])",
    re.IGNORECASE,
)
QUICK_SOLVE_BATCH_SIZE = 5
QUICK_SOLVE_MAX_WORKERS = 4
THINKING_HEDGE_DELAY_SEC = 4.5


def _batch_has_math_content(batch_questions: list[dict[str, Any]]) -> bool:
    """Return True when any question or option in the batch contains math/LaTeX/quantitative notation."""
    for q in batch_questions:
        if _MATH_QUESTION_RE.search(str(q.get("question") or "")):
            return True
        for opt in (q.get("options") or []):
            if _MATH_QUESTION_RE.search(str(opt or "")):
                return True
    return False


def _resolve_quick_solve_budgets(batch_questions: list[dict[str, Any]], is_chunked: bool = False) -> tuple[int, int]:
    """Return (thinking_budget, max_tokens) tuned for 1-2q happy path vs multi-question batches."""
    is_math = _batch_has_math_content(batch_questions)
    count = len(batch_questions)
    if count <= 2 and not is_chunked:
        return (1024 if is_math else 512), 1536
    thinking = 1536 if is_math else 768
    max_tok = 3072 if is_chunked else 2560
    return thinking, max_tok


def _solve_question_batch(
    course_name: str,
    quiz_title: str,
    batch_questions: list[dict[str, Any]],
    context_str: str,
    fallback_citations: list[dict[str, str]],
    preferred_model: str | None,
    user_email: str,
    request_id: str,
    concise: bool = False,
    thinking_budget_override: int | None = None,
    max_tokens_override: int | None = None,
) -> tuple[dict[int, dict[str, Any]], str]:
    """Invoke llm_router.invoke_chat for a batch and validate predictions."""
    sys_prompt, usr_prompt = _build_solver_prompts(course_name, quiz_title, batch_questions, context_str, concise=concise)
    t0 = time.perf_counter()
    used_model: list[str] = []

    def _validate(raw: str, spec: Any) -> dict[int, dict[str, Any]]:
        m_name = str(getattr(spec, "name", "") or preferred_model or "LectureScribe AI")
        used_model.append(m_name)
        elapsed = max(1, int(round((time.perf_counter() - t0) * 1000)))
        parsed = _parse_and_validate_batch_response(raw, batch_questions, m_name, elapsed, fallback_citations)
        if not parsed:
            raise ValueError("LLM returned zero valid question solutions.")
        return parsed

    eff_max_tokens = (
        max_tokens_override
        if max_tokens_override is not None
        else (512 if (concise and len(batch_questions) == 1) else (2048 if concise else 4096))
    )
    eff_thinking = thinking_budget_override if thinking_budget_override is not None else (0 if concise else None)

    result = llm_router.invoke_chat(
        TaskType.QUIZ,
        sys_prompt,
        usr_prompt,
        json_mode=True,
        temperature=0.15,
        max_tokens=eff_max_tokens,
        thinking_budget=eff_thinking,
        preferred_model=preferred_model,
        validate_and_parse=_validate,
        log_prefix="[QuizSolver]",
        log_fn=logger.warning,
        caller="quiz_solver",
        course_name=course_name,
        user_email=user_email,
        request_id=request_id,
    )
    if not isinstance(result, dict):
        return {}, ""
    display_model = resolve_model_display_name(used_model[-1] if used_model else preferred_model) or "LectureScribe AI"
    return result, display_model


def _persist_ai_solutions(
    db: Any,
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    model_name: str,
    elapsed_ms: int,
) -> dict[str, Any]:
    """Persist updated ai_solution entries into quiz_json without altering correct_index."""
    questions = quiz_json.get("questions") or []
    solved_count = sum(
        1 for q in questions if isinstance((q.get("ai_solution") or {}).get("predicted_index"), int)
    )
    meta = {
        "model": model_name or "LectureScribe AI",
        "solved_count": solved_count,
        "total_questions": len(questions),
        "solved_at": _utc_iso(),
        "elapsed_ms": max(1, int(elapsed_ms)),
    }
    quiz_json["ai_solve_meta"] = meta
    db.save_course_quiz_history(
        course_name=record["course_name"],
        quiz_id=record["quiz_id"],
        quiz_data=quiz_json,
        user_email=record.get("user_email") or "",
        answers=record.get("answers") or {},
        score=int(record.get("score") or 0),
        total_questions=len(questions),
        completed=bool(record.get("completed", False)),
        overwrite_quiz_json=True,
    )
    return meta


def _select_target_questions(questions: list[dict[str, Any]], req: SolveQuizRequest) -> list[dict[str, Any]]:
    """Select target questions to solve based on question_ids and force_resolve."""
    if req.question_ids is not None:
        id_set = set(req.question_ids)
        return [q for q in questions if q.get("id") in id_set]
    if req.force_resolve:
        return list(questions)
    return [
        q for q in questions
        if not isinstance((q.get("ai_solution") or {}).get("predicted_index"), int)
    ]


def _sync_ai_selected_answers(
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    target_qids: set[int] | None = None,
) -> tuple[dict[str, int], int]:
    """Apply AI-predicted option indices into record answers and recompute score."""
    answers: dict[str, int] = dict(record.get("answers") or {})
    questions = quiz_json.get("questions") or []
    for q in questions:
        qid = q.get("id")
        if qid is None or (target_qids is not None and qid not in target_qids):
            continue
        pred = (q.get("ai_solution") or {}).get("predicted_index")
        if isinstance(pred, int) and not isinstance(pred, bool) and 0 <= pred < len(q.get("options") or []):
            answers[str(qid)] = pred

    score = 0
    for q in questions:
        qid = q.get("id")
        correct_idx = q.get("correct_index")
        if qid is not None and isinstance(correct_idx, int) and not isinstance(correct_idx, bool):
            if answers.get(str(qid)) == correct_idx:
                score += 1
    record["answers"] = answers
    record["score"] = score
    return answers, score


def _solve_batch_hedged(
    course_name: str,
    quiz_title: str,
    batch: list[dict[str, Any]],
    ctx_str: str,
    fallback_cits: list[dict[str, str]],
    req: SolveQuizRequest,
    actor_email: str,
    request_id: str,
    batch_idx: int = 0,
    concise: bool = False,
    hedge_delay_sec: float | None = None,
    thinking_budget_override: int | None = None,
    max_tokens_override: int | None = None,
) -> tuple[dict[int, dict[str, Any]], str]:
    """Shard across top healthy providers and race (0s) or hedge (1.5s / 4.5s when thinking) across providers."""
    est_tokens = max(250, (len(ctx_str) + sum(len(str(q.get("question") or "")) for q in batch)) // 4 + 300)
    is_math = _batch_has_math_content(batch)
    if req.preferred_model:
        race_pair = []
    else:
        try:
            race_pair = llm_router.get_quiz_race_pair(est_tokens=est_tokens, exclude_lite=is_math)
        except TypeError:
            race_pair = llm_router.get_quiz_race_pair(est_tokens=est_tokens)
    if len(race_pair) < 2:
        return _solve_question_batch(
            course_name, quiz_title, batch, ctx_str, fallback_cits, req.preferred_model, actor_email, request_id,
            concise=concise, thinking_budget_override=thinking_budget_override, max_tokens_override=max_tokens_override,
        )
    non_lite = [m for m in race_pair if "flash-lite" not in str(m).lower()]
    if is_math and non_lite and len(non_lite) < len(race_pair):
        # Never shard flash-lite as primary on math/LaTeX batches; keep it strictly as fallback.
        primary = non_lite[0]
        backup = next(m for m in race_pair if m != primary)
    else:
        primary, backup = race_pair[batch_idx % 2], race_pair[(batch_idx + 1) % 2]
    thinking_active = thinking_budget_override is not None and thinking_budget_override > 0
    default_delay = THINKING_HEDGE_DELAY_SEC if thinking_active else HEDGE_DELAY_SEC
    delay = default_delay if hedge_delay_sec is None else max(0.0, float(hedge_delay_sec))
    if is_math and "flash-lite" in str(backup).lower() and thinking_active:
        delay = max(delay, THINKING_HEDGE_DELAY_SEC)
    call = lambda m: _solve_question_batch(
        course_name, quiz_title, batch, ctx_str, fallback_cits, m, actor_email, request_id,
        concise=concise, thinking_budget_override=thinking_budget_override, max_tokens_override=max_tokens_override,
    )
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="quiz-hedge")
    try:
        f_primary = pool.submit(call, primary)
        if delay > 0.0:
            done, _ = futures_wait({f_primary}, timeout=delay)
            if f_primary in done:
                try:
                    solved, model_used = f_primary.result()
                    if solved:
                        return solved, model_used
                except Exception as exc:
                    logger.warning("[QuizSolver] state=primary_failed request_id=%s primary=%s backup=%s error=%s", request_id, primary, backup, exc)
                return call(backup)
        logger.info("[QuizSolver] state=hedge_fired request_id=%s primary=%s backup=%s delay_sec=%s", request_id, primary, backup, delay)
        f_backup = pool.submit(call, backup)
        last_exc: Exception | None = None
        for fut in as_completed([f_primary, f_backup]):
            try:
                solved, model_used = fut.result()
                if solved:
                    return solved, model_used
            except Exception as exc:
                last_exc = exc
        if last_exc:
            raise last_exc
        return {}, ""
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _compute_batch_solution(
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    batch: list[dict[str, Any]],
    req: SolveQuizRequest,
    slide_text: str,
    slide_cits: list[dict[str, str]],
    actor_email: str,
    request_id: str,
    use_rag: bool = True,
    batch_idx: int = 0,
) -> tuple[dict[int, dict[str, Any]], str]:
    """Gather optional RAG context and call the LLM for one batch (parallel-safe)."""
    course_name = record["course_name"]
    quiz_title = str(quiz_json.get("quiz_title") or record["quiz_id"])
    if use_rag:
        ctx_str, fallback_cits, _ = _build_batch_context(course_name, batch, actor_email, slide_text, slide_cits)
    else:
        ctx_str, fallback_cits = "", []
    return _solve_batch_hedged(
        course_name, quiz_title, batch, ctx_str, fallback_cits, req, actor_email, request_id,
        batch_idx=batch_idx, concise=(req.concise and not use_rag),
    )


def _merge_batch_solution(
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    solved_map: dict[int, dict[str, Any]],
    model_used: str,
    req: SolveQuizRequest,
    db: Any,
    t_start: float,
) -> tuple[list[tuple[int, dict[str, Any]]], str, dict[str, Any]]:
    """Merge a solved batch into quiz_json and persist (must run serially)."""
    newly_solved: list[tuple[int, dict[str, Any]]] = []
    for q in quiz_json.get("questions") or []:
        qid = q.get("id")
        if qid in solved_map:
            q["ai_solution"] = solved_map[qid]
            newly_solved.append((int(qid), solved_map[qid]))
    if req.auto_select_answers and newly_solved:
        _sync_ai_selected_answers(record, quiz_json, target_qids=set(solved_map.keys()))
    elapsed_total = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    meta = _persist_ai_solutions(db, record, quiz_json, model_used, elapsed_total)
    return newly_solved, model_used, meta


def _run_batch_and_merge(
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    batch: list[dict[str, Any]],
    req: SolveQuizRequest,
    slide_text: str,
    slide_cits: list[dict[str, str]],
    actor_email: str,
    request_id: str,
    db: Any,
    t_start: float,
) -> tuple[list[tuple[int, dict[str, Any]]], str, dict[str, Any]]:
    """Solve one batch, merge into quiz_json, and persist incrementally."""
    solved_map, model_used = _compute_batch_solution(
        record, quiz_json, batch, req, slide_text, slide_cits, actor_email, request_id
    )
    return _merge_batch_solution(record, quiz_json, solved_map, model_used, req, db, t_start)


def _batch_label(batch: list[dict[str, Any]]) -> str:
    if len(batch) > 1:
        return f"Solving questions {batch[0]['id']}-{batch[-1]['id']} with AI"
    return f"Solving question {batch[0]['id']} with AI"


def _run_parallel_pass(
    record: dict[str, Any],
    quiz_json: dict[str, Any],
    targets: list[dict[str, Any]],
    req: SolveQuizRequest,
    slide_text: str,
    slide_cits: list[dict[str, str]],
    actor_email: str,
    req_id: str,
    db: Any,
    t_start: float,
    use_rag: bool,
    step_prefix: str,
    state: dict[str, Any],
) -> Iterator[str]:
    """Execute one parallel solve pass and stream SSE events while mutating state."""
    quiz_id = str(record["quiz_id"])
    b_size = SOLVE_BATCH_SIZE if use_rag else DIRECT_SOLVE_BATCH_SIZE
    batches = [targets[i : i + b_size] for i in range(0, len(targets), b_size)]
    labels = {idx: _batch_label(batch) for idx, batch in enumerate(batches, start=1)}
    for idx in labels:
        yield _sse({"type": "step", "step": {"id": f"{step_prefix}_{idx}", "label": labels[idx], "status": "running", "detail": ""}})
    workers = max(1, min(MAX_PARALLEL_BATCHES, len(batches)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="quiz-solve") as pool:
        futures = {
            pool.submit(
                _compute_batch_solution, record, quiz_json, batch, req, slide_text, slide_cits, actor_email, req_id, use_rag, idx - 1
            ): idx
            for idx, batch in enumerate(batches, start=1)
        }
        for future in as_completed(futures):
            idx = futures[future]
            step_id, label = f"{step_prefix}_{idx}", labels[idx]
            try:
                solved_map, model_used = future.result()
                newly_solved, model_used, latest_meta = _merge_batch_solution(
                    record, quiz_json, solved_map, model_used, req, db, t_start
                )
                if not newly_solved:
                    state["last_error"] = "AI model could not produce a valid answer for this batch."
                    yield _sse({"type": "step", "step": {"id": step_id, "label": label, "status": "error", "detail": state["last_error"]}})
                    continue
                state["latest_meta"] = latest_meta
                state["solved_qids"].update(qid for qid, _ in newly_solved)
                logger.info("[QuizSolver] state=batch_done request_id=%s quiz_id=%s pass=%s batch=%s solved=%s model=%s", req_id, quiz_id, step_prefix, idx, len(newly_solved), model_used)
                for qid, sol in sorted(newly_solved):
                    yield _sse({"type": "question_solved", "question_id": qid, "ai_solution": sol})
                yield _sse({"type": "step", "step": {"id": step_id, "label": label, "status": "done", "detail": f"Solved {len(newly_solved)} question(s) via {model_used}"}})
            except Exception as exc:
                state["last_error"] = str(exc) or "Batch solve failed"
                logger.exception("[QuizSolver] state=failed request_id=%s quiz_id=%s pass=%s batch=%s error=%s", req_id, quiz_id, step_prefix, idx, exc)
                yield _sse({"type": "step", "step": {"id": step_id, "label": label, "status": "error", "detail": state["last_error"]}})


def stream_solve_quiz_record(
    record: dict[str, Any],
    req: SolveQuizRequest,
    current_user: dict[str, Any],
    db: Any,
    request_id: str | None = None,
) -> Iterator[str]:
    """Stream SSE steps and per-question AI solutions for an authorized quiz."""
    req_id = request_id or uuid.uuid4().hex[:12]
    actor_email = str(current_user.get("email") or "").strip().lower()
    quiz_id = str(record["quiz_id"])
    course_name = str(record["course_name"])
    quiz_json = dict(record.get("quiz_json") or {})
    questions = [dict(q) for q in (quiz_json.get("questions") or [])]
    quiz_json["questions"] = questions
    targets = _select_target_questions(questions, req)
    t_start = time.perf_counter()

    logger.info(
        "[QuizSolver] state=start request_id=%s quiz_id=%s course=%s user=%s target_count=%s force=%s use_rag=%s",
        req_id, quiz_id, course_name, actor_email, len(targets), req.force_resolve, req.use_rag,
    )
    yield _sse({"type": "step", "step": {"id": "load_quiz", "label": f"Loaded {len(questions)} quiz questions", "status": "done", "detail": ""}})

    if not targets:
        meta = quiz_json.get("ai_solve_meta") or {"solved_count": len(questions), "total_questions": len(questions), "model": "Cached", "solved_at": _utc_iso(), "elapsed_ms": 1}
        if req.auto_select_answers:
            _sync_ai_selected_answers(record, quiz_json, target_qids=set(req.question_ids) if req.question_ids is not None else None)
            meta = _persist_ai_solutions(db, record, quiz_json, str(meta.get("model") or "Cached"), 1)
        yield _sse({"type": "done", "quiz_id": quiz_id, "solved_count": meta.get("solved_count", len(questions)), "total_questions": len(questions), "ai_solve_meta": meta, "answers": dict(record.get("answers") or {})})
        return

    state: dict[str, Any] = {"solved_qids": set(), "latest_meta": quiz_json.get("ai_solve_meta") or {}, "last_error": None}
    if req.use_rag:
        yield _sse({"type": "step", "step": {"id": "rag_context", "label": "Gathering lecture transcripts, summaries & slides", "status": "running", "detail": ""}})
        slide_text, slide_cits, deck_count = _gather_slide_context(course_name, db) if req.include_slides else ("", [], 0)
        logger.info("[QuizSolver] state=context_ready request_id=%s quiz_id=%s slides=%s", req_id, quiz_id, deck_count)
        yield _sse({"type": "step", "step": {"id": "rag_context", "label": "Course RAG context ready", "status": "done", "detail": f"{deck_count} slide deck(s) loaded" if deck_count else "Using transcripts, summaries & domain reasoning"}})
        yield from _run_parallel_pass(record, quiz_json, targets, req, slide_text, slide_cits, actor_email, req_id, db, t_start, True, "batch", state)
    else:
        yield _sse({"type": "step", "step": {"id": "direct_mode", "label": "Fast direct AI solve (no RAG overhead)", "status": "done", "detail": ""}})
        yield from _run_parallel_pass(record, quiz_json, targets, req, "", [], actor_email, req_id, db, t_start, False, "batch", state)
        remaining = [q for q in targets if int(q["id"]) not in state["solved_qids"]]
        if remaining and req.rag_fallback:
            logger.info("[QuizSolver] state=rag_fallback request_id=%s quiz_id=%s remaining=%s", req_id, quiz_id, len(remaining))
            yield _sse({"type": "step", "step": {"id": "rag_fallback", "label": f"Retrying {len(remaining)} unsolved question(s) with Course RAG", "status": "running", "detail": ""}})
            slide_text, slide_cits, deck_count = _gather_slide_context(course_name, db)
            yield from _run_parallel_pass(record, quiz_json, remaining, req, slide_text, slide_cits, actor_email, req_id, db, t_start, True, "rag_batch", state)
            yield _sse({"type": "step", "step": {"id": "rag_fallback", "label": "Course RAG fallback complete", "status": "done", "detail": f"{deck_count} slide deck(s) loaded" if deck_count else ""}})

    if not state["solved_qids"] and state["last_error"]:
        yield _sse({"type": "error", "error": state["last_error"]})
        return

    latest_meta = state["latest_meta"]
    elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    logger.info("[QuizSolver] state=persisted request_id=%s quiz_id=%s total_ai_solved=%s elapsed_ms=%s", req_id, quiz_id, latest_meta.get("solved_count", 0), elapsed_ms)
    yield _sse({"type": "step", "step": {"id": "persist", "label": "Saved AI solutions to quiz history", "status": "done", "detail": ""}})
    yield _sse({"type": "done", "quiz_id": quiz_id, "solved_count": latest_meta.get("solved_count", len(state["solved_qids"])), "total_questions": len(questions), "ai_solve_meta": latest_meta, "answers": dict(record.get("answers") or {})})


class QuickSolveQuestionInput(BaseModel):
    """Single visible quiz question payload for stateless quick-solve."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(ge=1, le=1000)
    question: str = Field(min_length=1, max_length=8000)
    options: list[str] = Field(min_length=2, max_length=12)


class ExtensionQuickSolveRequest(BaseModel):
    """Stateless quick-solve request from the browser extension (zero DB persistence)."""

    model_config = ConfigDict(extra="forbid")

    course_name: str = Field(default="Course", max_length=256)
    quiz_title: str = Field(default="LMS Quiz", max_length=256)
    questions: list[QuickSolveQuestionInput] = Field(min_length=1, max_length=20)
    rag_fallback: bool = True
    preferred_model: str | None = Field(default=None, max_length=128)


def quick_solve_ephemeral_questions(
    req: ExtensionQuickSolveRequest,
    current_user: dict[str, Any],
    request_id: str | None = None,
) -> dict[str, Any]:
    """Solve visible quiz question(s) statelessly without writing to the database."""
    req_id = request_id or uuid.uuid4().hex[:12]
    actor_email = str(current_user.get("email") or "").strip().lower()
    course_name = str(req.course_name or "Course").strip() or "Course"
    quiz_title = str(req.quiz_title or "LMS Quiz").strip() or "LMS Quiz"
    batch = [{"id": q.id, "question": q.question.strip(), "options": [o.strip() for o in q.options]} for q in req.questions]
    solve_opts = SolveQuizRequest(preferred_model=req.preferred_model, use_rag=False, rag_fallback=req.rag_fallback, concise=True)
    t_start = time.perf_counter()

    logger.info("[QuizSolver] state=quick_solve_start request_id=%s course=%s user=%s q_count=%s", req_id, course_name, actor_email, len(batch))
    solved_map: dict[int, dict[str, Any]] = {}
    model_used = ""
    if len(batch) <= 6:
        tb, mt = _resolve_quick_solve_budgets(batch, is_chunked=False)
        is_math_batch = _batch_has_math_content(batch)
        try:
            solved_map, model_used = _solve_batch_hedged(
                course_name, quiz_title, batch, "", [], solve_opts, actor_email, req_id,
                batch_idx=0, concise=True,
                hedge_delay_sec=(0.0 if (len(batch) <= 2 and not is_math_batch) else None),
                thinking_budget_override=tb, max_tokens_override=mt,
            )
        except Exception as exc:
            logger.warning("[QuizSolver] state=quick_solve_pass1_failed request_id=%s error=%s", req_id, exc)
    else:
        chunks = [batch[i : i + QUICK_SOLVE_BATCH_SIZE] for i in range(0, len(batch), QUICK_SOLVE_BATCH_SIZE)]
        logger.info("[QuizSolver] state=quick_solve_chunked request_id=%s chunks=%s total_q=%s", req_id, len(chunks), len(batch))

        def _run_chunk(c_idx: int, chunk: list[dict[str, Any]]) -> tuple[dict[int, dict[str, Any]], str]:
            tb, mt = _resolve_quick_solve_budgets(chunk, is_chunked=True)
            return _solve_batch_hedged(
                course_name, quiz_title, chunk, "", [], solve_opts, actor_email, req_id,
                batch_idx=c_idx, concise=True, thinking_budget_override=tb, max_tokens_override=mt,
            )

        with ThreadPoolExecutor(max_workers=min(QUICK_SOLVE_MAX_WORKERS, len(chunks)), thread_name_prefix="quiz-qs") as pool:
            futs = [pool.submit(_run_chunk, idx, ch) for idx, ch in enumerate(chunks)]
            for fut in as_completed(futs):
                try:
                    c_solved, c_model = fut.result()
                    solved_map.update(c_solved)
                    if c_model:
                        model_used = c_model
                except Exception as exc:
                    logger.warning("[QuizSolver] state=quick_solve_chunk_failed request_id=%s error=%s", req_id, exc)

    used_rag = False
    remaining = [q for q in batch if q["id"] not in solved_map]
    if remaining and req.rag_fallback:
        used_rag = True
        ctx_str, fallback_cits, _ = _build_batch_context(course_name, remaining, actor_email, "", [])
        rag_solved, rag_model = _solve_batch_hedged(
            course_name, quiz_title, remaining, ctx_str, fallback_cits, solve_opts, actor_email, req_id, batch_idx=1, concise=False
        )
        solved_map.update(rag_solved)
        model_used = rag_model or model_used

    if not solved_map:
        logger.error("[QuizSolver] state=quick_solve_failed request_id=%s course=%s", req_id, course_name)
        raise HTTPException(status_code=502, detail="AI could not solve the visible question right now. Retry in a moment.")

    elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    solutions = [
        {"id": qid, **solved_map[qid]}
        for qid in sorted(solved_map.keys())
    ]
    logger.info("[QuizSolver] state=quick_solve_done request_id=%s solved=%s rag_fallback=%s model=%s elapsed_ms=%s", req_id, len(solutions), used_rag, model_used, elapsed_ms)
    return {
        "status": "success",
        "success": True,
        "request_id": req_id,
        "model": model_used or "LectureScribe AI",
        "used_rag_fallback": used_rag,
        "elapsed_ms": elapsed_ms,
        "solutions": solutions,
    }
