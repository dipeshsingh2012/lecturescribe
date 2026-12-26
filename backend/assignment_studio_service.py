"""
Interactive Assignment Studio Service for LectureScribe
-------------------------------------------------------
End-to-end co-creation pipeline for free-text problem statements & research prompts:
1. Ingests free-text question/prompt (for instructors or students).
2. Facilitates interactive scoping & discussion (left pane co-pilot).
3. Gathers triangulated course knowledge (lecture cues, summaries, slides).
4. Generates comprehensive, grounded first draft (right pane live preview).
5. Supports conversational iteration & direct manual edits.
6. Compiles publication-ready academic PDF with formulas, tables, and citations.
"""
from __future__ import annotations

import os
import io
import re
import sys
import json
import uuid
import time
import html
import logging
import datetime
import threading
import traceback
from typing import List, Dict, Any, Optional, Tuple, Callable

try:
    import requests
except ImportError:
    requests = None

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from backend.database import db_manager, to_course_slug
from backend.gcs_storage import gcs_storage_service
from backend.llm_router import llm_router, TaskType

logger = logging.getLogger("lecturescribe.assignment_studio")


class _StepTracker:
    """Collects and streams structured Co-Pilot thinking steps with per-step durations."""

    def __init__(self, progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._callback = progress_callback
        self._steps: List[Dict[str, Any]] = []
        self._index: Dict[str, int] = {}
        self._started_at: Dict[str, float] = {}

    def _emit(self, step: Dict[str, Any]) -> None:
        idx = self._index.get(step["id"])
        if idx is None:
            self._index[step["id"]] = len(self._steps)
            self._steps.append(dict(step))
        else:
            self._steps[idx] = dict(step)
        if self._callback is not None:
            try:
                self._callback(dict(step))
            except Exception as cb_err:
                logger.warning("[StepTracker] state=callback_error step_id=%s error=%s", step.get("id"), cb_err)

    def start(self, step_id: str, label: str, detail: str = "") -> None:
        self._started_at[step_id] = time.perf_counter()
        self._emit({
            "id": step_id,
            "label": label,
            "status": "running",
            "detail": (detail or "")[:260],
        })

    def finish(self, step_id: str, label: str, status: str = "done", detail: str = "") -> None:
        t0 = self._started_at.get(step_id)
        duration_ms = max(1, int(round((time.perf_counter() - t0) * 1000))) if t0 is not None else None
        payload: Dict[str, Any] = {
            "id": step_id,
            "label": label,
            "status": status,
            "detail": (detail or "")[:260],
        }
        if duration_ms is not None:
            payload["duration_ms"] = duration_ms
        self._emit(payload)

    def snapshot(self) -> List[Dict[str, Any]]:
        return [dict(s) for s in self._steps]


# =====================================================================
# LLM CALL HELPER WITH ROUTER FAILOVER
# =====================================================================

def _call_studio_llm(
    system_prompt: str,
    user_prompt: str,
    task_type: TaskType = TaskType.ASSIGNMENT,
    json_mode: bool = False,
    max_tokens: int = 8192,
    preferred_model: Optional[str] = None,
    model_out: Optional[List[str]] = None,
    timeout: int = 75,
    groq_timeout: int = 60,
    thinking_budget: Optional[int] = None,
    total_deadline_sec: Optional[float] = None,
    request_id: Optional[str] = None,
    course_name: Optional[str] = None,
    role: Optional[str] = None,
) -> str:
    """Call candidate LLMs from router with automatic provider failover, prioritizing user-selected model if provided."""
    est_tokens = (len(system_prompt) + len(user_prompt)) // 4
    candidates = llm_router.get_candidate_models(
        task_type, est_tokens=est_tokens, preferred_model=preferred_model, role=role
    )
    logger.info(
        f"[Studio LLM] Routing task={task_type.value} role={role or 'default'} est_tokens={est_tokens} "
        f"preferred_model={preferred_model or 'auto'} json_mode={json_mode} "
        f"timeout={timeout}s req_id={request_id or 'auto'} candidates={[c.name for c in candidates[:5]]}"
    )

    def _capture_model(raw_text: str, spec: Any) -> str:
        if model_out is not None and getattr(spec, "name", None):
            model_out.append(str(spec.name))
        return raw_text

    t_call = time.perf_counter()
    raw = llm_router.invoke_chat(
        task_type,
        system_prompt,
        user_prompt,
        est_tokens=est_tokens,
        json_mode=json_mode,
        temperature=0.25,
        max_tokens=max_tokens,
        groq_max_tokens=min(max_tokens, 4096),
        thinking_budget=thinking_budget,
        timeout=timeout,
        groq_timeout=groq_timeout,
        total_deadline_sec=total_deadline_sec,
        preferred_model=preferred_model,
        role=role,
        validate_and_parse=_capture_model if model_out is not None else None,
        log_prefix="[Studio LLM]",
        log_fn=logger.warning,
        course_name=course_name,
        request_id=request_id,
    )
    if raw:
        elapsed_ms = int(round((time.perf_counter() - t_call) * 1000))
        logger.info(f"[Studio LLM] Completed in {elapsed_ms}ms (output_chars={len(raw)})")
        return raw

    # Fallback response if no active LLM keys in test or offline
    logger.warning("[Studio LLM] All candidates exhausted or provider keys unavailable; returning offline fallback.")
    if json_mode:
        return json.dumps({
            "explanation": "LLM providers are temporarily unavailable. Your existing draft was preserved.",
            "updated_draft": "",
            "offline_fallback": True,
        })
    return f"__STUDIO_OFFLINE_FALLBACK__: I have reviewed your request. Based on the course materials, here is the synthesis for:\n\n{user_prompt[:300]}"



# =====================================================================
# 1. COURSE KNOWLEDGE TRIANGULATION (CUES + SUMMARIES + SLIDES)
# =====================================================================

def gather_course_knowledge(
    course_name: str,
    query: str,
    user_email: Optional[str] = None,
    top_cues: int = 6
) -> Dict[str, Any]:
    """
    Search and aggregate three course knowledge sources:
    1. Transcript Cues with timestamps and lecture titles.
    2. Lecture Summaries & Course Summary.
    3. Slide notes & Course Resources.
    """
    t_know = time.perf_counter()
    cname = (course_name or "").strip()
    clean_query = (query or "").strip()
    logger.info(f"[Studio Knowledge] Triangulating course context for course='{cname}' query='{clean_query[:80]}'")
    citations = []
    cues_list = []
    summaries_list = []
    slides_list = []

    # 1. Transcript Cues via Pinecone / Algolia / PostgreSQL
    try:
        from backend.rag_engine import pinecone_rag_engine
        if pinecone_rag_engine and hasattr(pinecone_rag_engine, "execute_course_tool"):
            raw_cues_json, raw_citations = pinecone_rag_engine.execute_course_tool(
                "search_course_transcripts",
                {"query": clean_query, "top_k": top_cues},
                cname,
                user_email=user_email
            )
            parsed_cues = json.loads(raw_cues_json) if isinstance(raw_cues_json, str) else raw_cues_json
            if isinstance(parsed_cues, list):
                for item in parsed_cues:
                    ltitle = item.get("lecture_title") or "Course Lecture"
                    ts = item.get("timestamp") or "00:00"
                    txt = item.get("text") or ""
                    cues_list.append({
                        "lecture_title": ltitle,
                        "timestamp": ts,
                        "text": txt
                    })
            if raw_citations:
                citations.extend(raw_citations[:top_cues])
    except Exception as e:
        logger.warning(f"[Studio Knowledge Notice] Could not fetch cues via RAG engine: {e}")

    # Fallback to direct DB cues query if RAG engine returned few results
    if len(cues_list) < 2:
        conn = None
        try:
            conn = db_manager._get_connection()
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute("""
                        SELECT c.video_id, v.title as video_title, c.timestamp, c.text
                        FROM lecturescribe_transcript_cues c
                        JOIN lecturescribe_videos v ON c.video_id = v.video_id
                        WHERE (LOWER(v.course_name) ILIKE %s OR v.title ILIKE %s)
                          AND c.text ILIKE %s
                        LIMIT %s;
                    """, (f"%{cname.lower()}%", f"%{cname}%", f"%{clean_query[:50]}%", top_cues))
                    rows = cursor.fetchall() or []
                    for r in rows:
                        cues_list.append({
                            "lecture_title": r.get("video_title") or "Lecture",
                            "timestamp": r.get("timestamp") or "00:00",
                            "text": r.get("text") or ""
                        })
                        citations.append({
                            "video_id": r.get("video_id"),
                            "video_title": r.get("video_title") or "Lecture",
                            "timestamp": r.get("timestamp") or "00:00",
                            "text": r.get("text", "")[:120]
                        })
        except Exception as db_err:
            logger.warning(f"[Studio Knowledge Notice] DB cues query error: {db_err}")
        finally:
            if conn is not None:
                if hasattr(db_manager, "_return_connection"):
                    db_manager._return_connection(conn)
                else:
                    try:
                        conn.close()
                    except Exception:
                        pass

    # 2. Lecture Summaries & Course Summary
    conn_sum = None
    try:
        conn_sum = db_manager._get_connection()
        with conn_sum:
            with conn_sum.cursor() as cursor:
                cursor.execute("""
                    SELECT s.video_id, v.title as video_title, s.markdown_text
                    FROM lecturescribe_lecture_summaries s
                    JOIN lecturescribe_videos v ON s.video_id = v.video_id
                    WHERE (LOWER(v.course_name) ILIKE %s OR v.title ILIKE %s)
                      AND LENGTH(TRIM(COALESCE(s.markdown_text, ''))) > 0
                    ORDER BY s.updated_at DESC
                    LIMIT 3;
                """, (f"%{cname.lower()}%", f"%{cname}%"))
                s_rows = cursor.fetchall() or []
                for sr in s_rows:
                    summaries_list.append({
                        "lecture_title": sr.get("video_title") or "Lecture",
                        "summary": (sr.get("markdown_text") or sr.get("summary_text") or "")[:500]
                    })
    except Exception as sum_err:
        logger.warning(f"[Studio Knowledge Notice] Summaries query error: {sum_err}")
    finally:
        if conn_sum is not None:
            if hasattr(db_manager, "_return_connection"):
                db_manager._return_connection(conn_sum)
            else:
                try:
                    conn_sum.close()
                except Exception:
                    pass

    # 3. Slide Notes & Course Resources
    try:
        resources = db_manager.get_course_resources(cname) or []
        for res in resources[:5]:
            fname = res.get("filename") or res.get("title") or "Material"
            ftype = res.get("file_type") or "document"
            slides_list.append({
                "title": fname,
                "file_type": ftype
            })
    except Exception as res_err:
        logger.warning(f"[Studio Knowledge Notice] Resources query error: {res_err}")

    # Formatted Context String for the LLM
    context_lines = [f"### Course: {cname}"]
    if cues_list:
        context_lines.append("\n#### Transcript Cues from Course Lectures:")
        for idx, c in enumerate(cues_list[:6], 1):
            context_lines.append(f"{idx}. [{c['lecture_title']} @ {c['timestamp']}]: \"{c['text']}\"")
    if summaries_list:
        context_lines.append("\n#### Lecture Summaries:")
        for s in summaries_list[:2]:
            context_lines.append(f"- **{s['lecture_title']}**: {s['summary']}")
    if slides_list:
        context_lines.append("\n#### Course Slides & Resources on Record:")
        for sl in slides_list[:4]:
            context_lines.append(f"- {sl['title']} ({sl['file_type']})")

    know_ms = int(round((time.perf_counter() - t_know) * 1000))
    logger.info(
        f"[Studio Knowledge] Retrieved cues={len(cues_list)} summaries={len(summaries_list)} "
        f"slides={len(slides_list)} citations={len(citations)} for course='{cname}' in {know_ms}ms"
    )

    return {
        "cues": cues_list,
        "summaries": summaries_list,
        "slides": slides_list,
        "citations": citations,
        "formatted_context": "\n".join(context_lines)
    }


_STUDIO_SESSION_CTX_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_STUDIO_SESSION_CTX_LOCK = threading.Lock()
_STUDIO_SESSION_CTX_TTL_SECONDS = 7200  # 2 hours

_STUDIO_COURSE_STATIC_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_STUDIO_COURSE_STATIC_LOCK = threading.Lock()
_STUDIO_COURSE_STATIC_TTL_SECONDS = 3600  # 1 hour

_ANTI_AI_STYLE_RULE = (
    "NATURAL HUMAN ACADEMIC PROSE (CRITICAL): Write like a real domain researcher—NOT an AI assistant. "
    "NEVER use cliché AI filler phrases ('delve into', 'in conclusion', 'it is worth noting', 'multifaceted', "
    "'comprehensive framework', 'plays a pivotal role', 'tapestry', 'ever-evolving landscape', 'in today\\'s rapidly'). "
    "Prefer continuous, well-argued scholarly paragraphs over repetitive bold-lead bullet-point dumps; vary sentence length "
    "naturally; avoid overusing em-dashes (—); and use direct, precise domain terminology."
)


def _new_message_id() -> str:
    """Generate a compact unique message identifier for user and assistant studio turns."""
    return f"msg_{uuid.uuid4().hex[:8]}"


def _is_offline_fallback(text: Optional[str]) -> bool:
    return bool(text and str(text).strip().startswith("__STUDIO_OFFLINE_FALLBACK__:"))


def invalidate_course_static_knowledge(course_name: str) -> None:
    """Invalidate cached course-static summaries & slides (call on resource/summary writes)."""
    slug = to_course_slug((course_name or "").strip())
    if not slug:
        return
    with _STUDIO_COURSE_STATIC_LOCK:
        _STUDIO_COURSE_STATIC_CACHE.pop(slug, None)
    try:
        from backend.redis_service import redis_cache
        if redis_cache and getattr(redis_cache, "client", None):
            redis_cache.client.delete(f"ls:studio_course_static:{slug}")
    except Exception:
        pass


def _get_session_knowledge_cache(session_id: str) -> Optional[Dict[str, Any]]:
    """Return cached session knowledge (in-memory -> Redis) to avoid redundant per-turn RAG."""
    sid = (session_id or "").strip()
    if not sid:
        return None
    now = time.monotonic()
    with _STUDIO_SESSION_CTX_LOCK:
        cached = _STUDIO_SESSION_CTX_CACHE.get(sid)
        if cached and cached[0] > now:
            return cached[1]
    try:
        from backend.redis_service import redis_cache
        if redis_cache and getattr(redis_cache, "client", None):
            raw = redis_cache.client.get(f"ls:studio_session_ctx:{sid}")
            if raw:
                parsed = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
                if isinstance(parsed, dict) and parsed.get("formatted_context"):
                    with _STUDIO_SESSION_CTX_LOCK:
                        _STUDIO_SESSION_CTX_CACHE[sid] = (time.monotonic() + _STUDIO_SESSION_CTX_TTL_SECONDS, parsed)
                    return parsed
    except Exception:
        pass
    return None


def _set_session_knowledge_cache(session_id: str, knowledge: Dict[str, Any]) -> None:
    """Store fetched course knowledge for reuse across all turns in a studio session."""
    sid = (session_id or "").strip()
    if not sid or not isinstance(knowledge, dict):
        return
    payload = {
        "formatted_context": str(knowledge.get("formatted_context") or ""),
        "citations": list(knowledge.get("citations") or []),
    }
    if not payload["formatted_context"] and not payload["citations"]:
        return
    with _STUDIO_SESSION_CTX_LOCK:
        _STUDIO_SESSION_CTX_CACHE[sid] = (time.monotonic() + _STUDIO_SESSION_CTX_TTL_SECONDS, payload)
    try:
        from backend.redis_service import redis_cache
        if redis_cache and getattr(redis_cache, "client", None):
            redis_cache.client.set(
                f"ls:studio_session_ctx:{sid}",
                json.dumps(payload),
                ex=_STUDIO_SESSION_CTX_TTL_SECONDS,
            )
    except Exception:
        pass


# =====================================================================
# 2. START STUDIO SESSION (STEP 1 & STEP 2: PROMPT + SCOPING)
# =====================================================================

MAX_STUDIO_UPLOAD_PDFS = 10
MAX_STUDIO_PDF_CHARS_PER_FILE = 12000
MAX_STUDIO_PDF_TOTAL_CHARS = 48000
STUDIO_DISCUSSION_MAX_TOKENS = 4096


def _extract_pdf_text_for_studio(
    filename: str,
    raw_bytes: bytes,
    max_chars: int = MAX_STUDIO_PDF_CHARS_PER_FILE,
) -> str:
    """Extract bounded text from an uploaded PDF using the canonical slide_parser."""
    try:
        from backend.slide_parser import parse_slide_document, format_slides_for_llm
        parsed = parse_slide_document(raw_bytes, filename=filename)
        text = (format_slides_for_llm(parsed, max_chars=max_chars) or "").strip()
        if text:
            return text
        logger.warning("[Studio Start] state=pdf_empty_text filename=%s bytes=%s", filename, len(raw_bytes))
        return f"[No extractable text layer found in {filename}; PDF may be scanned or image-only.]"
    except Exception as exc:
        logger.exception("[Studio Start] state=pdf_extract_failed filename=%s error=%s", filename, exc)
        return f"[Text extraction failed for {filename}.]"


def _ingest_studio_uploaded_files(
    session_id: str,
    course_name: str,
    question_files_data: Optional[List[Tuple[str, bytes]]],
    sample_files_data: Optional[List[Tuple[str, bytes]]],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, Any]]]:
    """Persist uploaded PDFs to the session workspace + GCS and extract bounded text."""
    from backend.colab_kernel_service import upload_session_file, list_session_files

    used_names: set = set()
    remaining_chars = MAX_STUDIO_PDF_TOTAL_CHARS
    question_docs: List[Dict[str, str]] = []
    sample_docs: List[Dict[str, str]] = []

    def _store_and_extract(items: Optional[List[Tuple[str, bytes]]], prefix: str, target: List[Dict[str, str]]) -> None:
        nonlocal remaining_chars
        for raw_name, raw_bytes in (items or []):
            stored_name = raw_name
            if stored_name.lower() in used_names:
                stored_name = f"{prefix}_{raw_name}"
            used_names.add(stored_name.lower())
            try:
                upload_session_file(session_id, course_name, stored_name, raw_bytes)
            except Exception as exc:
                logger.warning(
                    "[Studio Start] state=workspace_upload_failed session_id=%s filename=%s error=%s",
                    session_id, stored_name, exc,
                )
            budget = min(MAX_STUDIO_PDF_CHARS_PER_FILE, max(0, remaining_chars))
            extracted = _extract_pdf_text_for_studio(stored_name, raw_bytes, max_chars=budget) if budget > 0 else "[Omitted: total document context budget reached.]"
            remaining_chars = max(0, remaining_chars - len(extracted))
            target.append({"filename": stored_name, "text": extracted})

    _store_and_extract(question_files_data, "question", question_docs)
    _store_and_extract(sample_files_data, "sample", sample_docs)
    ws_files = list_session_files(session_id, course_name)
    return question_docs, sample_docs, ws_files


def _build_studio_prompt_from_documents(
    clean_prompt: str,
    question_docs: List[Dict[str, str]],
    sample_docs: List[Dict[str, str]],
) -> Tuple[str, str, Optional[str]]:
    """Compose structured problem_statement, concise chat bubble, and derived title."""
    sections: List[str] = []
    if clean_prompt:
        sections.append(f"### Additional Instructions / Problem Statement\n{clean_prompt}")
    if question_docs:
        q_blocks = [f"#### Question PDF: {d['filename']}\n{d['text']}" for d in question_docs]
        sections.append("### Question / Assignment Document(s)\n" + "\n\n".join(q_blocks))
    if sample_docs:
        s_blocks = [f"#### Sample / Reference PDF: {d['filename']}\n{d['text']}" for d in sample_docs]
        sections.append("### Sample / Reference Document(s)\n" + "\n\n".join(s_blocks))

    composite_prompt = "\n\n".join(sections).strip() or clean_prompt
    summary_parts: List[str] = []
    if clean_prompt:
        summary_parts.append(clean_prompt)
    if question_docs:
        summary_parts.append("Attached Question PDF(s): " + ", ".join(d["filename"] for d in question_docs))
    if sample_docs:
        summary_parts.append("Attached Sample / Reference PDF(s): " + ", ".join(d["filename"] for d in sample_docs))
    chat_summary = "\n\n".join(summary_parts).strip()

    first_name = (question_docs[0]["filename"] if question_docs else (sample_docs[0]["filename"] if sample_docs else ""))
    derived_title = re.sub(r"[_\-]+", " ", os.path.splitext(first_name)[0]).strip()[:60] if first_name else None
    return composite_prompt, chat_summary, derived_title


def start_studio_session(
    course_name: str,
    user_email: Optional[str],
    role: str,
    prompt: str = "",
    title: Optional[str] = None,
    model_name: Optional[str] = None,
    question_files_data: Optional[List[Tuple[str, bytes]]] = None,
    sample_files_data: Optional[List[Tuple[str, bytes]]] = None,
) -> Dict[str, Any]:
    """
    Initialize a new Assignment Studio session from free-text prompt and/or uploaded PDFs.
    1. Persists any uploaded Question/Sample PDFs into the session workspace + GCS.
    2. Gathers initial course knowledge once (top_cues=12) and caches it for the session.
    3. Co-Pilot analyzes the prompt/PDFs, proposes an outline, and asks scoping questions.
    4. Persists session in database with status='discussing' and per-message IDs.
    """
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    t_start = time.perf_counter()
    clean_prompt = (prompt or "").strip()
    clean_role = (role or "student").strip().lower()
    clean_email = (user_email or "").strip().lower() if user_email else None
    session_id = f"asgn_studio_{uuid.uuid4().hex[:12]}"

    question_docs: List[Dict[str, str]] = []
    sample_docs: List[Dict[str, str]] = []
    workspace_files: List[Dict[str, Any]] = []
    if question_files_data or sample_files_data:
        question_docs, sample_docs, workspace_files = _ingest_studio_uploaded_files(
            session_id, clean_course, question_files_data, sample_files_data
        )
        effective_prompt, user_chat_content, derived_title = _build_studio_prompt_from_documents(
            clean_prompt, question_docs, sample_docs
        )
    else:
        effective_prompt = clean_prompt
        user_chat_content = clean_prompt
        derived_title = None

    auto_title = (
        (title or "").strip()
        or (clean_prompt.split("\n")[0][:60].strip() if clean_prompt else "")
        or derived_title
        or f"{clean_course} Assignment"
    )
    logger.info(
        "[Studio Start] state=initializing session_id=%s course=%s role=%s title=%s model=%s question_pdfs=%s sample_pdfs=%s",
        session_id, clean_course, clean_role, auto_title, model_name or "auto", len(question_docs), len(sample_docs),
    )

    # Fetch course knowledge once with broader top_cues and cache for the whole session
    knowledge = gather_course_knowledge(clean_course, effective_prompt[:1500], user_email=clean_email, top_cues=12)
    _set_session_knowledge_cache(session_id, knowledge)
    context_str = knowledge["formatted_context"]
    citations = knowledge["citations"]

    sample_guidance = (
        "6. Sample/Reference document(s) were provided: treat them as style, formatting, structure, and depth exemplars while solving the actual tasks in the Question document(s) / prompt.\n"
        if sample_docs else ""
    )
    system_prompt = (
        f"You are the LectureScribe Assignment Studio Co-Pilot, an expert academic advisor, researcher, and teaching assistant for {clean_course}. "
        f"A user ({clean_role}) has submitted an assignment problem statement, uploaded assignment/sample document(s), or research prompt.\n\n"
        "YOUR OBJECTIVE IN THIS INITIAL DISCUSSION STEP:\n"
        "1. Warmly acknowledge and concisely synthesize what the problem statement/uploaded question document(s) require.\n"
        "2. Connect the problem to relevant technical concepts and themes found in the course knowledge (do NOT promise internal video timestamps in the final document—the final draft will cite peer-reviewed literature).\n"
        "3. Propose a clear, structured document outline tailored to the prompt and any uploaded documents.\n"
        "4. Ask 2-3 focused scoping questions to calibrate the draft (e.g. theoretical vs empirical depth, preferred notation, target length or style).\n"
        "5. Conclude by letting the user know they can tweak this outline, answer the scoping questions, or say 'Generate First Draft' whenever they are ready to produce the full draft.\n"
        f"{sample_guidance}\n"
        "Tone: Scholarly, direct, and collaborative. Use clean markdown formatting."
    )

    user_prompt = (
        f"User Role: {clean_role.capitalize()}\n"
        f"Problem Statement / Uploaded Documents:\n{effective_prompt}\n\n"
        f"Grounded Course Context:\n{context_str}\n\n"
        "Please provide your initial co-pilot analysis, relevant concepts, proposed outline, and scoping questions."
    )

    from backend.llm_audit import new_request_id
    req_id = new_request_id()
    fallback_welcome = (
        f"Welcome to the Assignment Studio for **{clean_course}**! I've ingested your materials:\n\n"
        f"> *\"{user_chat_content[:200]}...\"*\n\n"
        "Based on our course materials, I will help you structure and synthesize a rigorous document. "
        "Shall we proceed with a standard 4-part academic structure (Problem Formulation, Theoretical Analysis, Methodology, and Discussion), "
        "or do you have specific sections in mind? You can reply with adjustments or say **'Generate First Draft'** to begin drafting."
    )
    try:
        co_pilot_reply = _call_studio_llm(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            task_type=TaskType.ASSIGNMENT,
            max_tokens=STUDIO_DISCUSSION_MAX_TOKENS,
            timeout=30,
            groq_timeout=25,
            thinking_budget=256,
            total_deadline_sec=45.0,
            preferred_model=model_name,
            request_id=req_id,
            course_name=clean_course,
        )
        if _is_offline_fallback(co_pilot_reply):
            co_pilot_reply = fallback_welcome
    except Exception as llm_err:
        logger.exception("[Studio Start] state=llm_failed session_id=%s request_id=%s error=%s", session_id, req_id, llm_err)
        co_pilot_reply = fallback_welcome

    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
    response_time_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    gen_at = utc_now_iso()
    friendly_model = resolve_model_display_name(model_name) or model_name
    initial_chat = [
        {
            "message_id": _new_message_id(),
            "role": "user",
            "content": user_chat_content,
            "timestamp": gen_at
        },
        {
            "message_id": _new_message_id(),
            "role": "assistant",
            "content": co_pilot_reply,
            "model": friendly_model,
            "model_used": friendly_model,
            "response_time_ms": response_time_ms,
            "request_id": req_id,
            "generated_at": gen_at,
            "timestamp": gen_at
        }
    ]

    record = db_manager.create_studio_assignment(
        assignment_id=session_id,
        course_name=clean_course,
        user_email=clean_email,
        title=auto_title,
        problem_statement=effective_prompt,
        chat_history=initial_chat,
        citations=citations,
        draft_markdown="",
        status="discussing",
        selected_model=model_name
    )
    logger.info(
        "[Studio Start] state=created session_id=%s request_id=%s elapsed_ms=%s citations=%s reply_chars=%s workspace_files=%s",
        session_id, req_id, response_time_ms, len(citations), len(co_pilot_reply), len(workspace_files),
    )

    return {
        "status": "success",
        "session_id": session_id,
        "course_name": clean_course,
        "title": auto_title,
        "chat_history": initial_chat,
        "draft_markdown": "",
        "citations": citations,
        "workspace_files": workspace_files,
        "selected_model": model_name,
        "model": friendly_model,
        "generated_at": gen_at,
        "response_time_ms": response_time_ms,
        "request_id": req_id,
        "record": record
    }


def create_blank_notebook_session(
    course_name: str,
    user_email: Optional[str] = None,
    title: Optional[str] = None,
    force_new: bool = False,
) -> Dict[str, Any]:
    """
    Instantly create a clean, blank LectureScribe Notebook (Colab) session with one
    ready-to-run Python code cell and zero LLM latency.
    Reuses an existing untouched empty 'Untitled_Notebook.ipynb' for the same course/user
    unless force_new=True to prevent duplicate rows on reloads or React StrictMode mounts.
    """
    from backend.assignment_service import build_ipynb_structure

    t_start = time.perf_counter()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    t_resolve = int(round((time.perf_counter() - t_start) * 1000))
    clean_email = (user_email or "").strip().lower() if user_email else None
    clean_title = (title or "").strip() or "Untitled_Notebook.ipynb"

    initial_nb = build_ipynb_structure([
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [""],
        }
    ])
    initial_md = "```python\n\n```"

    t_reuse_ms = 0
    if not force_new and clean_title == "Untitled_Notebook.ipynb":
        t_reuse = time.perf_counter()
        try:
            existing_row = db_manager.find_empty_blank_notebook(clean_course, clean_email, clean_title)
            t_reuse_ms = int(round((time.perf_counter() - t_reuse) * 1000))
            if existing_row:
                aid = str(existing_row.get("assignment_id") or "")
                total_ms = int(round((time.perf_counter() - t_start) * 1000))
                print(
                    f"⏱️ [Notebook Load] create_blank_notebook REUSED session={aid} "
                    f"resolve={t_resolve}ms lookup={t_reuse_ms}ms total={total_ms}ms"
                )
                return {
                    "status": "success",
                    "session_id": aid,
                    "course_name": clean_course,
                    "title": str(existing_row.get("title") or clean_title).strip(),
                    "draft_markdown": (existing_row.get("draft_markdown") or "").strip() or initial_md,
                    "notebook_json": existing_row.get("notebook_json") or initial_nb,
                    "chat_history": existing_row.get("chat_history") or [],
                    "reused": True,
                    "record": existing_row,
                }
        except Exception as reuse_err:
            t_reuse_ms = int(round((time.perf_counter() - t_reuse) * 1000))
            logger.warning(f"[Blank Notebook Reuse Notice]: {reuse_err}")

    session_id = f"asgn_studio_nb_{uuid.uuid4().hex[:12]}"

    t_insert = time.perf_counter()
    updated = db_manager.create_studio_assignment(
        assignment_id=session_id,
        course_name=clean_course,
        user_email=clean_email,
        title=clean_title,
        problem_statement=f"Standalone LectureScribe Notebook for {clean_course}",
        chat_history=[],
        citations=[],
        draft_markdown=initial_md,
        status="drafting",
        selected_model=None,
        notebook_json=initial_nb,
    )
    t_insert_ms = int(round((time.perf_counter() - t_insert) * 1000))
    total_ms = int(round((time.perf_counter() - t_start) * 1000))
    print(
        f"⏱️ [Notebook Load] create_blank_notebook CREATED session={session_id} "
        f"resolve={t_resolve}ms lookup={t_reuse_ms}ms insert={t_insert_ms}ms total={total_ms}ms"
    )

    return {
        "status": "success",
        "session_id": session_id,
        "course_name": clean_course,
        "title": clean_title,
        "draft_markdown": initial_md,
        "notebook_json": initial_nb,
        "chat_history": [],
        "record": updated,
    }


# =====================================================================
# 3. CHAT TURN & ITERATIVE DRAFT REFINEMENT (STEP 3 & STEP 4)
# =====================================================================

def is_draft_generation_intent(message: str) -> bool:
    """Detect if the user message signals readiness to produce the first draft (negation-safe)."""
    if not message:
        return False
    lowered = message.lower().strip()

    # Guard against negations or deferrals ("don't proceed yet", "not ready to draft", "before drafting")
    negation_patterns = (
        r"\b(don'?t|do\s+not|not\s+yet|not\s+ready|hold\s+off|wait\s+to|before\s+(we\s+)?(draft|drafting|generating|writing))\b",
        r"\b(no\s+draft\s+yet|pause\s+drafting)\b",
    )
    if any(re.search(pat, lowered) for pat in negation_patterns):
        return False

    # 1. Flexible regex patterns (handles "generate [the/a] [first] draft", "please draft [the] solution", etc.)
    regex_patterns = [
        r"(re-?generate|generate|produce|write|create|start|begin|make|synthesize)\s+(the\s+|a\s+|an\s+)?(first\s+)?(draft|document|paper|solution|assignment)",
        r"(draft|write|synthesize|re-?generate)\s+(it|the\s+solution|the\s+document|the\s+paper)",
        r"\b(let'?s\s+(draft|write|start|begin|generate))\b",
        r"\b(ready\s+(to|for)\s+(draft|write|generate))\b",
        r"\b(start\s+(drafting|writing))\b",
        r"\b(looks\s+good|proceed|go\s+ahead)\b",
        r"\b(re-?generate\s+from\s+scratch|start\s+over\s+from\s+scratch)\b",
    ]
    for pattern in regex_patterns:
        if re.search(pattern, lowered):
            return True

    # 2. String triggers list for direct and partial matches
    triggers = [
        "generate draft",
        "generate first draft",
        "generate the first draft",
        "generate the draft",
        "generate a draft",
        "regenerate draft",
        "regenerate the draft",
        "regenerate from scratch",
        "produce draft",
        "write draft",
        "create draft",
        "start draft",
        "proceed with draft",
        "looks good, proceed",
        "looks good proceed",
        "looks good",
        "proceed",
        "go ahead",
        "draft it",
        "generate it",
        "let's draft",
        "lets draft",
        "make the draft",
        "first draft",
        "full draft"
    ]
    return any(t in lowered for t in triggers)


def _is_jupyter_notebook_request(
    problem_statement: str = "",
    chat_history: Optional[List[Dict[str, Any]]] = None,
    title: str = ""
) -> bool:
    """Detect whether the assignment instructions or scoping discussion request a Jupyter Notebook."""
    combined_parts = [title or "", problem_statement or ""]
    if chat_history:
        for m in chat_history[-14:]:
            combined_parts.append(str(m.get("content") or ""))
    combined = " ".join(combined_parts).lower()
    notebook_markers = (
        "jupyter notebook",
        "jupyter",
        ".ipynb",
        "ipynb",
        "colab notebook",
        "google colab",
        "executable code cells",
        "markdown explanations and executable code cells",
        "code cells",
    )
    return any(marker in combined for marker in notebook_markers)


def _extract_pinned_constraints(chat_history: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Extract persistent user constraints from ALL earlier turns so turn-1 rules never fall off the window."""
    if not chat_history:
        return []
    constraint_re = re.compile(
        r"\b(no\s+(python\s+)?code|without\s+(python\s+)?code|remove\s+all\s+(python\s+)?code|"
        r"no\s+(math|mathematical)\s+(formulas|equations)|without\s+(math|mathematical)\s+(formulas|equations)|"
        r"ieee|acm|apa|mla|nature|word\s+limit|max\s+\d+\s+(words|pages)|"
        r"mentor|advisor|supervisor|must\s+include|do\s+not\s+include|strictly|exclude|keep\s+it\s+concise)\b",
        flags=re.IGNORECASE,
    )
    pinned: List[str] = []
    seen: set = set()
    for m in chat_history:
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        text = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()
        if not text or not constraint_re.search(text):
            continue
        snippet = text[:180] + ("..." if len(text) > 180 else "")
        key = snippet.lower()
        if key not in seen:
            seen.add(key)
            pinned.append(snippet)
    return pinned[:8]


def _format_recent_dialogue_lines(
    messages: Optional[List[Dict[str, Any]]],
    *,
    user_label: str = "STUDENT",
    assistant_label: str = "CO-PILOT",
    user_char_limit: Optional[int] = None,
    assistant_char_limit: int = 1200,
    latest_assistant_char_limit: int = 2500,
    include_notebook_metadata: bool = False,
) -> List[str]:
    """Format recent chat turns with generous budget for the latest assistant reply."""
    valid = [m for m in (messages or []) if isinstance(m, dict)]
    last_assistant_idx = max(
        (i for i, m in enumerate(valid) if str(m.get("role") or "").lower() != "user"),
        default=-1,
    )
    lines: List[str] = []
    for i, m in enumerate(valid):
        is_user = str(m.get("role") or "user").lower() == "user"
        role = user_label if is_user else assistant_label
        content = str(m.get("content") or "").strip()
        limit = user_char_limit if is_user else (
            latest_assistant_char_limit if i == last_assistant_idx else assistant_char_limit
        )
        if limit and len(content) > limit:
            content = content[:limit] + "..."
        if include_notebook_metadata:
            if m.get("code"):
                content += f"\n[Suggested Code]\n{str(m['code'])[:400]}"
            elif isinstance(m.get("actions"), list) and m["actions"]:
                act_desc = ", ".join(
                    f"{a.get('type')}({a.get('title') or a.get('cell_index', '')})"
                    for a in m["actions"][:4]
                    if isinstance(a, dict)
                )
                if act_desc:
                    content += f"\n[Proposed Actions: {act_desc}]"
        if content:
            lines.append(f"{role}: {content}")
    return lines


def _format_working_memory_dialogue(
    chat_history: Optional[List[Dict[str, Any]]],
    recent_window: int = 6,
) -> str:
    """Build O(1)-bounded working memory: pinned constraints + compressed older turns + recent verbatim window."""
    if not chat_history:
        return "No previous dialogue."

    sections: List[str] = []
    pinned = _extract_pinned_constraints(chat_history)
    if pinned:
        sections.append("PINNED USER CONSTRAINTS (HONOR STRICTLY):\n" + "\n".join(f"- {p}" for p in pinned))

    older = chat_history[:-recent_window] if len(chat_history) > recent_window else []
    if older:
        digest_lines: List[str] = []
        total_chars = 0
        for m in older:
            if not isinstance(m, dict):
                continue
            role = "STUDENT" if m.get("role") == "user" else "CO-PILOT"
            one_line = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()[:120]
            if not one_line:
                continue
            line = f"- {role}: {one_line}"
            if total_chars + len(line) > 800:
                break
            digest_lines.append(line)
            total_chars += len(line)
        if digest_lines:
            sections.append("EARLIER CONVERSATION DIGEST:\n" + "\n".join(digest_lines))

    recent_lines = _format_recent_dialogue_lines(
        chat_history[-recent_window:],
        user_label="STUDENT",
        assistant_label="CO-PILOT",
        assistant_char_limit=1200,
        latest_assistant_char_limit=2500,
    )
    if recent_lines:
        sections.append("RECENT VERBATIM DIALOGUE:\n" + "\n".join(recent_lines))

    return "\n\n".join(sections) if sections else "No previous dialogue."


def generate_first_draft(
    course_name: str,
    title: str,
    problem_statement: str,
    chat_history: List[Dict[str, Any]],
    course_context: str,
    model_name: Optional[str] = None,
    session_id: Optional[str] = None,
    request_id: Optional[str] = None,
) -> str:
    """Synthesize a complete, rigorous, course-grounded first draft (Jupyter Notebook or Academic Document)."""
    t_draft = time.perf_counter()
    is_notebook = _is_jupyter_notebook_request(problem_statement, chat_history, title)
    logger.info(
        f"[Studio Draft] Generating first draft course='{course_name}' title='{title}' "
        f"mode={'notebook' if is_notebook else 'academic_paper'} model={model_name or 'auto'}"
    )

    if is_notebook:
        system_prompt = (
            f"You are an expert Data Science & Machine Learning Lab Instructor and Student Co-Pilot for {course_name}. "
            "The assignment requires a complete, authentic, executable **Jupyter Notebook (.ipynb)** solution—NOT an academic research paper.\n\n"
            "STRICT JUPYTER NOTEBOOK FORMATTING GUIDELINES:\n"
            "1. NOTEBOOK CELL STRUCTURE & DESCRIPTIVE PART HEADINGS: Output a clean, alternating sequence of Markdown cells and executable Python code cells fenced with ```python ... ```. Put an explicit Markdown heading mapping each requested part label to a concise question title (e.g., `## 1a: Load Dataset and Inspect Missing Values`, `## 3c: Compare Validation RMSE Across Models`) above its answer—never emit bare number-only headings like `## 1a`, and never merge distinct parts or skip later tasks.\n"
            "2. NO ACADEMIC PAPER BOILERPLATE: Do NOT wrap the solution in a journal paper format (no 'Abstract', no 'Literature Review', no fabricated '## References' journal bibliography unless explicitly requested).\n"
            "3. COMPLETE, RUNNABLE PYTHON CODE & WORKSPACE REUSE: Every ```python block must be clean and executable in sequence (reuse cleaned DataFrames/models across cells without reloading raw uncleaned CSVs mid-notebook; import and call any uploaded workspace `.py` helper modules using their exact signatures; never tune hyperparameters or thresholds on the test split—use training CV / out-of-fold predictions).\n"
            "4. HONOR ALL LOCKED-IN PREFERENCES & WRITTEN ANSWERS: Strictly follow every requirement, seed, split ratio, from-scratch constraint, by-hand mathematical derivation, and exact N-sentence written explanation requested in the prompt.\n"
            "5. MATHEMATICAL CLARITY: Use LaTeX math ($...$ inline, $$...$$ display) inside Markdown explanation cells where helpful, and connect interpretations to the underlying technical concepts without mentioning the course name, course code, phrases like 'taught in course sessions', or internal lecture video timestamps.\n"
            f"6. AUTHENTIC HUMAN ENGINEERING VOICE: {_ANTI_AI_STYLE_RULE} Never include `**Reasoning**:` meta-blocks, `# Step 1:` tutorial fluff comments, or `=== Section ===` banner prints.\n"
            "7. DIRECT OUTPUT ONLY: Output ONLY the notebook Markdown and ```python code cells—never output a conversational confirmation or ask the user to say 'Generate First Draft'."
        )
    else:
        system_prompt = (
            f"You are the Lead Academic Writer and Researcher for {course_name}. "
            "Your task is to write a comprehensive, rigorous, publication-grade academic document/solution draft "
            "based on the problem statement and discussion.\n\n"
            "STRICT GROUNDING & FORMATTING GUIDELINES:\n"
            "1. STRICT USER FORMAT & CONSTRAINT PRECEDENCE: Always honor the exact deliverable format, layout, methodology, and preferences locked in during the discussion.\n"
            "2. Default Academic Structure (when no custom layout is requested): Use Markdown headings (# Title, ## Section, ### Subsection). Include an Abstract / Overview, Theoretical Formulation, Detailed Exposition / Derivations, Practical Analysis / Examples, Conclusion, and conclude with an authoritative '## References' section.\n"
            "3. Mathematical Rigor: Format all formulas using standard LaTeX math ($...$ inline, $$...$$ display equations). Show step-by-step mathematical logic and deductions.\n"
            "4. Scholarly Literature & External Citations: All citations in the document and any '## References' section MUST cite authentic, peer-reviewed scientific literature from the Verified External Academic Literature Pool below or explicitly supplied user sources. NEVER invent papers, DOIs, authors, or years from memory, and NEVER cite internal course lecture video titles or timestamps (e.g. do NOT write '[Live session -3, 1:23:13]' or '[Lecture 4, 18:30]'). Every inline citation MUST appear in '## References' with its verified DOI/URL when available.\n"
            "5. Standalone Academic Framing (No Course Self-References): NEVER mention the course name, course code, curriculum/syllabus title (e.g. do NOT write 'Within the curriculum of ...', 'Grounded in the methodological frameworks of ...', 'in this course', or 'taught in course sessions') anywhere in the document unless the user explicitly asks to include it. Write as an independent, publication-grade work.\n"
            "6. Tables & Code: If comparing methods, architectures, or complexities, provide structured Markdown tables. If code is requested, provide clean, executable Python code blocks. If the student specifies no code, exclude all code.\n"
            "7. Tone: Scholarly, authentic, objective, publication-grade. Output ONLY the complete document/solution content in markdown—never output a conversational confirmation or ask the user to say 'Generate First Draft'.\n"
            f"8. {_ANTI_AI_STYLE_RULE}"
        )

    lit_context_str = ""
    if not is_notebook:
        try:
            from backend.studio_verification_service import gather_verified_literature_context
            lit_res = gather_verified_literature_context(
                f"{title} {problem_statement[:180]}",
                course_name=course_name,
                limit=5,
            )
            lit_context_str = lit_res.get("formatted_context") or ""
            logger.info(
                f"[Studio Draft] Literature pool retrieved: {len(lit_res.get('papers', []))} verified papers"
            )
        except Exception as lit_err:
            logger.warning(f"[Studio Draft Literature Notice]: {lit_err}")

    ws_files_block = ""
    if session_id:
        try:
            from backend.colab_kernel_service import get_dataset_schema_context, rehydrate_session_files_from_gcs
            rehydrate_session_files_from_gcs(session_id, course_name)
            ds_ctx = get_dataset_schema_context(session_id)
            if ds_ctx:
                ws_files_block = f"Uploaded Workspace Files, Datasets & Documents:\n{ds_ctx}\n\n"
        except Exception as ws_err:
            logger.warning("[StudioDraft] state=workspace_ctx_failed session_id=%s error=%s", session_id, ws_err)

    discussion_summary = _format_working_memory_dialogue(chat_history, recent_window=6)
    format_instruction = (
        "Generate the complete, executable Jupyter Notebook solution as alternating Markdown cells and ```python code cells."
        if is_notebook
        else "Generate the complete, exhaustive first draft in Markdown with LaTeX math."
    )
    lit_block = f"{lit_context_str}\n\n" if lit_context_str else ""
    user_prompt = (
        f"Document Title: {title}\n"
        f"Course: {course_name}\n"
        f"Original Problem Statement:\n{problem_statement}\n\n"
        f"{ws_files_block}"
        f"Discussion & Outline History:\n{discussion_summary}\n\n"
        f"Course Knowledge Base:\n{course_context}\n\n"
        f"{lit_block}"
        f"{format_instruction}"
    )

    is_complex_nb = is_notebook and _is_complex_multipart_notebook_prompt(problem_statement)
    effective_model = model_name
    if is_complex_nb and not (effective_model or "").strip():
        effective_model = os.getenv("NOTEBOOK_AGENT_MODEL", "gemini-4-carbon").strip() or "gemini-4-carbon"

    draft = _call_studio_llm(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        task_type=TaskType.ASSIGNMENT,
        max_tokens=16384 if is_complex_nb else 8192,
        timeout=120 if is_complex_nb else 75,
        thinking_budget=2048,
        total_deadline_sec=130.0 if is_complex_nb else 95.0,
        preferred_model=effective_model,
        request_id=request_id,
        course_name=course_name,
    )
    clean_draft = draft.strip()
    if _is_offline_fallback(clean_draft):
        raise RuntimeError("LLM providers are temporarily unavailable. Please retry generating the draft shortly.")
    draft_ms = int(round((time.perf_counter() - t_draft) * 1000))
    logger.info(
        f"[Studio Draft] Completed first draft in {draft_ms}ms "
        f"(chars={len(clean_draft)}, mode={'notebook' if is_notebook else 'academic_paper'})"
    )
    return clean_draft


def refine_existing_draft(
    course_name: str,
    current_draft: str,
    user_feedback: str,
    course_context: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
    model_name: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Tuple[str, str]:
    """Iteratively revise the existing draft according to user critique and conversational history, returning (updated_draft, explanation)."""
    system_prompt = (
        f"You are the Lead Academic Editor, Co-Pilot, and Research Collaborator for {course_name}.\n"
        "The student is actively working on their assignment/research draft and providing ongoing feedback, adjustments, and corrections.\n\n"
        "CORE EDITING RULES:\n"
        "1. STRICT USER CONSTRAINT PRECEDENCE: The student's instructions, corrections, and scope guidelines ALWAYS override generic course templates. "
        "If the student instructs to remove code or theoretical equations, completely eliminate them. "
        "If the student states specific institutional requirements (e.g. mentor name, 4-semester trajectory, first-semester scope, mentor communication cadence), strictly integrate them.\n"
        "2. PRESERVE VERIFIED ACADEMIC REFERENCES & EXCLUDE COURSE/LECTURE SELF-REFERENCES: Keep an authentic '## References' section citing verified peer-reviewed scientific literature (with DOIs/URLs where known) matching all inline citations in the text. NEVER invent unverified papers or DOIs, remove any internal course video/lecture timestamps (e.g. [Lecture 4, 18:30] or 'Live session -3'), and NEVER mention the course name, course code, or phrases like 'in this course' / 'taught in course sessions' inside the document text unless the user explicitly asks to include it.\n"
        "3. FULL DIALOGUE AWARENESS: Maintain full continuity with the conversation history. Understand references like 'you have not updated' or 'remove formulas' in the context of prior messages.\n"
        "4. RIGOROUS & POLISHED REVISION: Produce a publication-grade, well-organized markdown document reflecting all cumulative feedback.\n"
        f"5. {_ANTI_AI_STYLE_RULE}\n"
        "6. OUTPUT FORMAT REQUIREMENTS:\n"
        "   Structure your response into two distinct, clearly tagged sections:\n\n"
        "   <explanation>\n"
        "   A natural, conversational response to the student summarizing what was changed, what was added (e.g. mentor communication cadence), "
        "   what was removed according to their instructions, and answering any specific questions or concerns they raised.\n"
        "   </explanation>\n\n"
        "   <updated_draft>\n"
        "   The complete, updated markdown document text.\n"
        "   </updated_draft>\n\n"
        "   (Alternatively, if returning JSON, provide an object with 'explanation' and 'updated_draft' keys)."
    )

    # Build bounded working-memory dialogue (pinned constraints + earlier digest + recent 6 turns)
    dialogue_history = _format_working_memory_dialogue(chat_history, recent_window=6)

    user_prompt = (
        f"FULL CONVERSATION CONTEXT & CUMULATIVE CONSTRAINTS:\n"
        f"{dialogue_history}\n\n"
        f"LATEST STUDENT MESSAGE / EDIT REQUEST:\n"
        f"{user_feedback}\n\n"
        f"CURRENT DOCUMENT DRAFT TO REVISE:\n"
        f"{current_draft}\n\n"
        f"COURSE BACKGROUND (Reference only; student instructions take precedence):\n"
        f"{course_context}\n\n"
        "Please revise the document and provide your response with <explanation> and <updated_draft>."
    )

    t_refine = time.perf_counter()
    logger.info(
        f"[Studio Refine] Starting draft revision course='{course_name}' "
        f"current_chars={len(current_draft or '')} feedback='{user_feedback[:80]}' model={model_name or 'auto'}"
    )
    try:
        raw_res = _call_studio_llm(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            task_type=TaskType.ASSIGNMENT,
            max_tokens=8192,
            thinking_budget=1024,
            total_deadline_sec=95.0,
            preferred_model=model_name,
            request_id=request_id,
            course_name=course_name,
        )

        res_str = raw_res.strip()

        # Check if response is JSON (either from test mocks or json-formatted output)
        if (res_str.startswith("{") and "updated_draft" in res_str) or '"updated_draft"' in res_str:
            try:
                clean_json = re.sub(r"^```(?:json)?\s*", "", res_str, flags=re.MULTILINE)
                clean_json = re.sub(r"\s*```$", "", clean_json, flags=re.MULTILINE)
                from backend.latex_utils import safe_json_loads_with_latex, repair_corrupted_latex_text
                data = safe_json_loads_with_latex(clean_json)
                if data.get("updated_draft"):
                    updated = repair_corrupted_latex_text(data["updated_draft"]).strip()
                    expl = repair_corrupted_latex_text(data.get("explanation", "I have updated the draft according to your feedback."))
                    logger.info(f"[Studio Refine] Parsed JSON revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(updated)})")
                    return updated, expl
            except Exception:
                pass

        # Tag-based extraction (<explanation> and <updated_draft>)
        expl_match = re.search(r"<explanation>(.*?)</explanation>", res_str, re.DOTALL | re.IGNORECASE)
        draft_match = re.search(r"<updated_draft>(.*?)</updated_draft>", res_str, re.DOTALL | re.IGNORECASE)

        if expl_match and draft_match:
            expl = expl_match.group(1).strip()
            updated = draft_match.group(1).strip()
            logger.info(f"[Studio Refine] Parsed tagged revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(updated)})")
            return updated, expl
        elif draft_match:
            updated = draft_match.group(1).strip()
            expl = re.sub(r"<updated_draft>.*?</updated_draft>", "", res_str, flags=re.DOTALL | re.IGNORECASE).strip()
            if not expl:
                expl = "I have revised the draft to address your latest feedback and conversation context."
            logger.info(f"[Studio Refine] Parsed draft-tag revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(updated)})")
            return updated, expl
        elif expl_match:
            expl = expl_match.group(1).strip()
            updated = re.sub(r"<explanation>.*?</explanation>", "", res_str, flags=re.DOTALL | re.IGNORECASE).strip()
            if not updated:
                updated = current_draft
            logger.info(f"[Studio Refine] Parsed explanation-tag revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(updated)})")
            return updated, expl

        if res_str.startswith("__STUDIO_OFFLINE_FALLBACK__:"):
            logger.warning("[Studio Refine] LLM offline fallback detected; preserving existing draft.")
            return current_draft, "LLM providers are temporarily unavailable or rate-limited. Your existing draft was preserved—please try again shortly."

        # If model returned markdown document directly with a conversational intro
        parts = res_str.split("\n\n", 1)
        if len(parts) == 2 and not parts[0].strip().startswith("#") and len(parts[0].strip()) < 500:
            updated = parts[1].strip()
            logger.info(f"[Studio Refine] Parsed prose+markdown revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(updated)})")
            return updated, parts[0].strip()

        logger.info(f"[Studio Refine] Parsed raw markdown revision in {int(round((time.perf_counter() - t_refine) * 1000))}ms (updated_chars={len(res_str)})")
        return res_str, "I have updated your draft based on your latest instructions and conversation context."

    except Exception as e:
        logger.error(f"[Studio Refine Error]: {e}")
        return current_draft, f"I encountered an issue revising the draft ({str(e)[:100]}). Please try again."


def _is_scoping_placeholder_draft(draft_text: str) -> bool:
    """Detect conversational scoping replies mistakenly saved as a draft by earlier builds."""
    text = (draft_text or "").strip()
    if not text:
        return True
    lowered = text.lower()
    has_draft_prompt = (
        "say 'generate first draft'" in lowered
        or 'say "generate first draft"' in lowered
        or "say **'generate first draft'**" in lowered
        or ("whenever you are ready" in lowered and "generate first draft" in lowered)
    )
    has_markdown_heading = bool(re.search(r"^#{1,3}\s+\S", text, flags=re.MULTILINE))
    return has_draft_prompt and not has_markdown_heading


def _classify_studio_turn_intent(
    user_message: str,
    has_existing_draft: bool,
    course_name: str,
    preferred_model: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """Ask the LLM to classify a Studio chat turn without regex heuristics."""
    sys_prompt = (
        "You are an intent router for an academic Assignment Studio co-pilot.\n"
        "Read the student's message literally (including negations like 'do not draft yet' or 'let's discuss first') "
        "and return strict JSON: {\"intent\": \"discuss\" | \"conceptual_qa\" | \"generate_draft\" | \"regenerate_draft\" | \"refine_draft\"}.\n"
        "- 'discuss': scoping, planning, brainstorming, or asking NOT to write/edit the draft yet.\n"
        "- 'conceptual_qa': asking a clarifying/conceptual question about the existing draft without editing it.\n"
        "- 'generate_draft': explicitly asking to generate/write the first draft now.\n"
        "- 'regenerate_draft': explicitly asking to start over / regenerate the draft from scratch.\n"
        "- 'refine_draft': asking to edit, expand, fix, or update the existing draft."
    )
    used: List[str] = []
    try:
        raw = _call_studio_llm(
            system_prompt=sys_prompt,
            user_prompt=f"has_existing_draft={has_existing_draft}\nStudent message:\n{user_message}",
            task_type=TaskType.ASSIGNMENT,
            json_mode=True,
            max_tokens=128,
            preferred_model=preferred_model,
            model_out=used,
            timeout=15,
            groq_timeout=12,
            thinking_budget=256,
            total_deadline_sec=20.0,
            request_id=request_id,
            course_name=course_name,
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.MULTILINE)
        parsed = json.loads(cleaned)
        intent = str(parsed.get("intent") or "").strip().lower()
        if intent in ("discuss", "conceptual_qa", "generate_draft", "regenerate_draft", "refine_draft"):
            return intent, (used[-1] if used else preferred_model)
    except Exception as exc:
        logger.warning("[StudioChat] state=intent_classifier_fallback error=%s", exc)
    return ("refine_draft" if has_existing_draft else "discuss"), (used[-1] if used else preferred_model)


def studio_chat_turn(
    session_id: str,
    course_name: str,
    user_message: str,
    user_email: Optional[str] = None,
    model_name: Optional[str] = None,
    action: Optional[str] = None,
    rewind_to_index: Optional[int] = None,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Handle one conversational turn in the Studio session.
    Reuses session-cached course knowledge and routes between:
    - Step 3: Draft Generation (if requested)
    - Step 4a: Pure Q&A about an existing draft (without rewriting the draft)
    - Step 4b: Iterative Refinement (if draft exists and edit is requested)
    - Step 2: Ongoing Discussion & Scoping (if still in planning)
    """
    clean_msg = (user_message or "").strip()
    t_start = time.perf_counter()
    tracker = _StepTracker(progress_callback)
    tracker.start("session", "Loading session & conversation state")
    record = db_manager.get_assignment_by_id(session_id)
    if not record:
        tracker.finish("session", "Session not found", status="error")
        raise ValueError(f"Session with ID '{session_id}' not found.")

    cname = record.get("course_name") or course_name
    title = record.get("title") or "Assignment Studio"
    problem_statement = record.get("problem_statement") or ""
    current_draft = record.get("draft_markdown") or ""
    chat_history = list(record.get("chat_history") or [])
    if rewind_to_index is not None:
        clamped_idx = max(0, min(int(rewind_to_index), len(chat_history)))
        logger.info(
            "[Studio Chat] state=rewinding session_id=%s prev_turns=%s rewind_to_index=%s",
            session_id, len(chat_history), clamped_idx,
        )
        chat_history = chat_history[:clamped_idx]
    citations = record.get("citations") or []
    current_status = record.get("status") or "discussing"
    active_model = (model_name or "").strip() or record.get("selected_model") or None
    session_detail = f"{len(chat_history)} prior msg(s) · draft {len(current_draft):,} chars · status={current_status}"
    if rewind_to_index is not None:
        session_detail = f"Rewound to turn #{len(chat_history) + 1} · draft {len(current_draft):,} chars"
    tracker.finish("session", "Loaded session context", detail=session_detail)
    logger.info(
        f"[Studio Chat] Turn started session_id={session_id} course='{cname}' "
        f"action={action or 'auto'} prev_status={current_status} "
        f"existing_draft_chars={len(current_draft)} model={active_model or 'auto'}"
    )

    # Reuse session-cached course knowledge; fetch once on cache miss
    tracker.start("knowledge", "Gathering course lectures & workspace files", detail=f"Course: {cname}")
    cached_know = _get_session_knowledge_cache(session_id)
    knowledge_source = "cached"
    if cached_know is not None:
        course_context = cached_know.get("formatted_context") or ""
        if not citations and cached_know.get("citations"):
            citations = cached_know["citations"]
    else:
        knowledge_source = "fresh RAG"
        knowledge = gather_course_knowledge(cname, f"{problem_statement} {clean_msg}", user_email=user_email, top_cues=12)
        _set_session_knowledge_cache(session_id, knowledge)
        course_context = knowledge["formatted_context"]
        if knowledge["citations"]:
            citations = knowledge["citations"]
    has_ws_ctx = False
    try:
        from backend.colab_kernel_service import get_dataset_schema_context, rehydrate_session_files_from_gcs
        rehydrate_session_files_from_gcs(session_id, cname)
        ds_ctx = get_dataset_schema_context(session_id)
        if ds_ctx:
            has_ws_ctx = True
            course_context = f"{ds_ctx}\n\n{course_context}"
    except Exception as ws_err:
        logger.warning("[StudioChat] state=workspace_ctx_failed session_id=%s error=%s", session_id, ws_err)
    know_parts = [cname, knowledge_source, f"{len(citations)} reference(s)", f"{len(course_context):,} chars"]
    if has_ws_ctx:
        know_parts.append("workspace files attached")
    tracker.finish("knowledge", "Course & workspace context ready", detail=" · ".join(know_parts))

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    user_msg_obj = {
        "message_id": _new_message_id(),
        "role": "user",
        "content": clean_msg,
        "timestamp": now_iso
    }
    chat_history.append(user_msg_obj)

    from backend.llm_audit import new_request_id
    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
    req_id = new_request_id()
    has_existing_draft = bool(current_draft and current_draft.strip()) and not _is_scoping_placeholder_draft(current_draft)

    tracker.start("intent", "Understanding request intent with model")
    if action == "generate_draft":
        turn_intent = "generate_draft"
        intent_model = active_model
    else:
        turn_intent, intent_model = _classify_studio_turn_intent(
            user_message=clean_msg,
            has_existing_draft=has_existing_draft,
            course_name=cname,
            preferred_model=active_model,
            request_id=req_id,
        )

    is_draft_request = turn_intent in ("generate_draft", "regenerate_draft")
    is_explicit_regenerate = turn_intent == "regenerate_draft"

    will_call_llm = True
    if is_draft_request and not is_explicit_regenerate and has_existing_draft:
        will_call_llm = False

    # Persist user message immediately so in-flight progress is never lost across tab switches
    db_manager.update_studio_session(
        assignment_id=session_id,
        chat_history=chat_history,
        draft_markdown=current_draft,
        citations=citations,
        status="generating" if will_call_llm else current_status,
        selected_model=active_model
    )

    model_hint = resolve_model_display_name(intent_model or active_model) or intent_model or active_model or "Auto Router"
    intent_desc_map = {
        "generate_draft": "Reusing existing draft (no LLM call)" if (not is_explicit_regenerate and has_existing_draft) else "First draft generation (thinking_budget=2048)",
        "regenerate_draft": "Regenerating draft from scratch (thinking_budget=2048)",
        "conceptual_qa": "Conceptual Q&A on current draft (preserving draft · budget=1024)",
        "refine_draft": "Iterative draft refinement (thinking_budget=1024)",
        "discuss": "Assignment scoping & discussion (thinking_budget=1024)",
    }
    tracker.finish(
        "intent",
        "Planned co-pilot action",
        detail=f"{intent_desc_map.get(turn_intent, turn_intent)} · Model: {model_hint}",
    )

    try:
        # Case A: User triggers First Draft Generation / Preview
        if is_draft_request:
            if not is_explicit_regenerate and has_existing_draft:
                logger.info(f"[Studio Chat] Reusing existing draft for {session_id} without re-triggering LLM")
                ai_reply = (
                    f"I have displayed your draft in the **Preview Pane** on the right.\n\n"
                    f"You can review the rendered document, make direct edits in 'Edit Raw' mode, or tell me what you'd like to refine "
                    f"(e.g., expand proofs, add diagrams, adjust tone, or include more examples), or click **'Compile to PDF'** when ready!"
                )
                current_status = "drafting"
            else:
                logger.info(f"[Studio Chat] Generating first draft via LLM for {session_id} using model {active_model}")
                tracker.start("llm", "Synthesizing first draft", detail=f"Model: {model_hint}")
                new_draft = generate_first_draft(
                    cname,
                    title,
                    problem_statement,
                    chat_history,
                    course_context,
                    model_name=active_model,
                    session_id=session_id,
                    request_id=req_id,
                )
                tracker.finish("llm", "First draft synthesized", detail=f"Model: {model_hint} · {len(new_draft):,} chars generated")
                ai_reply = (
                    f"I have synthesized the **First Draft** of your document based on our discussion and grounded it in the "
                    f"course concepts from **{cname}**.\n\n"
                    f"You can review the rendered document on the right pane. Let me know what you'd like to refine "
                    f"(e.g., expand proofs, add diagrams, adjust tone, or include more examples), or click **'Compile to PDF'** "
                    f"when ready!"
                )
                current_draft = new_draft
                current_status = "drafting"

        # Case B1: Draft exists, user asks a pure conceptual/clarifying question -> answer in chat without rewriting draft
        elif has_existing_draft and turn_intent == "conceptual_qa":
            logger.info(f"[Studio Chat] Answering conceptual Q&A without rewriting draft for {session_id}")
            tracker.start("llm", "Formulating conceptual explanation", detail=f"Model: {model_hint}")
            qa_system = (
                f"You are the LectureScribe Assignment Studio Co-Pilot for {cname}. "
                "The student is asking a clarifying or conceptual question about their current draft. "
                "Answer directly, concisely, and accurately in chat without rewriting their document. "
                "Let them know you can update the draft if they'd like any changes applied."
            )
            recent_history = _format_working_memory_dialogue(chat_history, recent_window=6)
            ai_reply = _call_studio_llm(
                system_prompt=qa_system,
                user_prompt=(
                    f"Current Draft (excerpt):\n{current_draft[:6000]}\n\n"
                    f"Working Memory:\n{recent_history}\n\n"
                    f"Course Context:\n{course_context[:3000]}\n\n"
                    f"Student Question:\n{clean_msg}"
                ),
                task_type=TaskType.ASSIGNMENT,
                max_tokens=STUDIO_DISCUSSION_MAX_TOKENS,
                timeout=45,
                groq_timeout=30,
                thinking_budget=1024,
                total_deadline_sec=60.0,
                preferred_model=active_model,
                request_id=req_id,
                course_name=cname,
            )
            if _is_offline_fallback(ai_reply):
                ai_reply = "LLM providers are temporarily unavailable. Your draft was preserved—please try asking again shortly."
                tracker.finish("llm", "Model temporarily unavailable", status="warning")
            else:
                tracker.finish("llm", "Answer ready", detail=f"Model: {model_hint} · Existing draft preserved")
            current_status = current_status if current_status in ("drafting", "refining", "completed") else "drafting"

        # Case B2: Draft already exists -> User is refining it (Step 4)
        elif has_existing_draft and turn_intent == "refine_draft":
            logger.info(f"[Studio Chat] Refining existing draft for {session_id} using model {active_model}")
            tracker.start("llm", "Refining draft sections", detail=f"Model: {model_hint}")
            updated_draft, explanation = refine_existing_draft(
                course_name=cname,
                current_draft=current_draft,
                user_feedback=clean_msg,
                course_context=course_context,
                chat_history=chat_history,
                model_name=active_model,
                request_id=req_id,
            )
            current_draft = updated_draft
            ai_reply = explanation
            current_status = "refining"
            tracker.finish("llm", "Draft updated", detail=f"Model: {model_hint} · {len(current_draft):,} chars in draft")

        # Case C: Discussion / scoping phase (Step 2)
        else:
            logger.info(f"[Studio Chat] Continuing discussion for {session_id} using model {active_model}")
            tracker.start("llm", "Drafting scoping response", detail=f"Model: {model_hint}")
            system_prompt = (
                f"You are the LectureScribe Assignment Studio Co-Pilot for {cname}. "
                "You are discussing the problem statement, refining the outline, and answering questions before drafting.\n"
                "Keep the discussion thorough, collaborative, and grounded in course concepts. "
                "Do not generate or overwrite the draft when the student wants to discuss first."
            )
            recent_history = _format_working_memory_dialogue(chat_history, recent_window=6)
            ai_reply = _call_studio_llm(
                system_prompt=system_prompt,
                user_prompt=f"Working Memory:\n{recent_history}\n\nCourse Context:\n{course_context}\n\nRespond to the user's latest message:",
                task_type=TaskType.ASSIGNMENT,
                max_tokens=STUDIO_DISCUSSION_MAX_TOKENS,
                timeout=45,
                groq_timeout=30,
                thinking_budget=1024,
                total_deadline_sec=60.0,
                preferred_model=active_model,
                request_id=req_id,
                course_name=cname,
            )
            if _is_offline_fallback(ai_reply):
                ai_reply = "LLM providers are temporarily unavailable. Please try sending your message again shortly."
                tracker.finish("llm", "Model temporarily unavailable", status="warning")
            else:
                tracker.finish("llm", "Response formulated", detail=f"Model: {model_hint}")
            current_status = current_status if has_existing_draft else "discussing"
    except Exception as llm_err:
        logger.exception("[Studio Chat] state=llm_failed session_id=%s req_id=%s error=%s", session_id, req_id, llm_err)
        tracker.finish("llm", "Co-pilot generation interrupted", status="error", detail=str(llm_err)[:160])
        ai_reply = f"I encountered a temporary issue processing your request ({str(llm_err)[:120]}). Please click **'Preview'** or send your message again."
        current_status = "drafting" if current_draft.strip() else "discussing"

    tracker.start("persist", "Saving conversation & draft state")
    response_time_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    gen_at = utc_now_iso()
    friendly_model = resolve_model_display_name(active_model) or active_model
    tracker.finish("persist", "Saved conversation state", detail=f"Status: {current_status}")
    thinking_steps = tracker.snapshot()
    assistant_msg_obj = {
        "message_id": _new_message_id(),
        "role": "assistant",
        "content": ai_reply,
        "model": friendly_model,
        "model_used": friendly_model,
        "response_time_ms": response_time_ms,
        "request_id": req_id,
        "generated_at": gen_at,
        "timestamp": gen_at,
        "thinking_steps": thinking_steps,
    }
    chat_history.append(assistant_msg_obj)

    updated_record = db_manager.update_studio_session(
        assignment_id=session_id,
        chat_history=chat_history,
        draft_markdown=current_draft,
        citations=citations,
        status=current_status,
        selected_model=active_model
    )
    logger.info(
        f"[Studio Chat] Turn completed session_id={session_id} req_id={req_id} new_status={current_status} "
        f"draft_chars={len(current_draft)} citations={len(citations)} steps={len(thinking_steps)} elapsed={response_time_ms}ms"
    )

    return {
        "status": "success",
        "session_id": session_id,
        "reply": ai_reply,
        "user_message": user_msg_obj,
        "assistant_message": assistant_msg_obj,
        "chat_history": chat_history,
        "draft_markdown": current_draft,
        "citations": citations,
        "selected_model": active_model,
        "model": friendly_model,
        "generated_at": gen_at,
        "studio_status": current_status,
        "response_time_ms": response_time_ms,
        "request_id": req_id,
        "thinking_steps": thinking_steps,
        "record": updated_record
    }


def update_studio_draft(session_id: str, draft_markdown: str) -> Dict[str, Any]:
    """Save manual direct edits from 'Edit Raw' mode."""
    updated = db_manager.update_studio_session(
        assignment_id=session_id,
        draft_markdown=draft_markdown
    )
    return {
        "status": "success",
        "session_id": session_id,
        "draft_markdown": draft_markdown,
        "record": updated
    }


# =====================================================================
# 4. ACADEMIC PDF COMPILATION (STEP 5)
# =====================================================================

def render_academic_document_to_html(
    markdown_content: str,
    course_name: str,
    title: str,
    author: Optional[str] = None,
    citations: Optional[List[Dict[str, Any]]] = None,
    figures: Optional[Dict[str, str]] = None,
    show_header_meta: bool = True,
    layout_tier: int = 0,
) -> str:
    """Render markdown + LaTeX math into a styled academic HTML document ready for PDF compilation."""
    from backend.latex_utils import format_markdown_inline_with_math, render_latex_math_to_html

    author_display = (author or "Academic Researcher / Student").strip()

    # Replace placeholder name if actual author name is known
    if author_display and author_display != "Academic Researcher / Student":
        markdown_content = re.sub(r"\[Your Name\]", author_display, markdown_content, flags=re.IGNORECASE)

    def format_inline(text: str) -> str:
        return format_markdown_inline_with_math(text)

    def _norm_title(val: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", (val or "").lower())

    norm_header_title = _norm_title(title)

    # Markdown-to-HTML parser for academic blocks (supports multi-line math, lists, tables, quotes, code)
    html_body: List[str] = []
    lines = markdown_content.splitlines()
    num_lines = len(lines)
    in_code_block = False
    code_block_lines: List[str] = []
    in_math_block = False
    math_block_end_delim = "$$"
    math_block_lines: List[str] = []
    list_type: Optional[str] = None  # "ul" | "ol"
    in_table = False
    table_rows: List[List[str]] = []
    seen_first_content = False

    # Layout tier compaction parameters for dynamic page-budget fitting (0=default .. 3=compact)
    tier = max(0, min(int(layout_tier or 0), 3))
    tier_cfg = {
        0: {"margin": "20mm 20mm 22mm 20mm", "font_pt": "10.8pt", "line_h": "1.52", "fig_h": "270px", "pair_figs": False},
        1: {"margin": "16mm 17mm 18mm 17mm", "font_pt": "10.2pt", "line_h": "1.45", "fig_h": "215px", "pair_figs": True},
        2: {"margin": "14mm 15mm 16mm 15mm", "font_pt": "9.7pt", "line_h": "1.38", "fig_h": "175px", "pair_figs": True},
        3: {"margin": "12mm 13mm 14mm 13mm", "font_pt": "9.2pt", "line_h": "1.32", "fig_h": "148px", "pair_figs": True},
    }[tier]
    pending_figure_htmls: List[str] = []

    def flush_pending_figures() -> List[str]:
        nonlocal pending_figure_htmls
        if not pending_figure_htmls:
            return []
        flushed: List[str] = []
        if tier_cfg["pair_figs"] and len(pending_figure_htmls) >= 2:
            i = 0
            while i < len(pending_figure_htmls):
                if i + 1 < len(pending_figure_htmls):
                    flushed.append(
                        f"<div class='figure-grid-2col'>{pending_figure_htmls[i]}{pending_figure_htmls[i + 1]}</div>"
                    )
                    i += 2
                else:
                    flushed.append(pending_figure_htmls[i])
                    i += 1
        else:
            flushed.extend(pending_figure_htmls)
        pending_figure_htmls = []
        return flushed

    def close_open_tags():
        nonlocal list_type, in_table, table_rows
        out: List[str] = flush_pending_figures()
        if list_type:
            out.append(f"</{list_type}>")
            list_type = None
        if in_table:
            out.append("<table class='academic-table'>")
            for idx, r in enumerate(table_rows):
                if idx == 0:
                    out.append("<thead><tr>")
                    for cell in r:
                        out.append(f"<th>{format_inline(cell)}</th>")
                    out.append("</tr></thead><tbody>")
                else:
                    out.append("<tr>")
                    for cell in r:
                        out.append(f"<td>{format_inline(cell)}</td>")
                    out.append("</tr>")
            if table_rows:
                out.append("</tbody>")
            out.append("</table>")
            in_table = False
            table_rows = []
        return out

    def _next_nonempty_line(start_idx: int) -> str:
        for j in range(start_idx, num_lines):
            cand = lines[j].strip()
            if cand:
                return cand
        return ""

    for idx, line in enumerate(lines):
        sline = line.strip()

        # Multi-line display math block ($$ ... $$ or \[ ... \])
        if in_math_block:
            if sline == math_block_end_delim or sline.endswith(math_block_end_delim):
                if sline != math_block_end_delim:
                    math_block_lines.append(sline[:-len(math_block_end_delim)])
                rendered_math = render_latex_math_to_html("\n".join(math_block_lines))
                html_body.append(f"<div class='math-display'>{rendered_math}</div>")
                math_block_lines = []
                in_math_block = False
            else:
                math_block_lines.append(line)
            continue

        # Code block boundaries
        if sline.startswith("```"):
            seen_first_content = True
            if in_code_block:
                code_text = html.escape("\n".join(code_block_lines))
                html_body.append(f"<pre class='academic-code'><code>{code_text}</code></pre>")
                code_block_lines = []
                in_code_block = False
            else:
                html_body.extend(close_open_tags())
                in_code_block = True
                code_block_lines = []
            continue

        if in_code_block:
            code_block_lines.append(line)
            continue

        # Display math blocks (single-line or opening delimiter)
        if sline.startswith("$$"):
            seen_first_content = True
            html_body.extend(close_open_tags())
            rest = sline[2:]
            if rest.endswith("$$") and len(rest) >= 2:
                rendered_math = render_latex_math_to_html(rest[:-2])
                html_body.append(f"<div class='math-display'>{rendered_math}</div>")
            else:
                in_math_block = True
                math_block_end_delim = "$$"
                math_block_lines = [rest] if rest.strip() else []
            continue

        if sline.startswith(r"\["):
            seen_first_content = True
            html_body.extend(close_open_tags())
            rest = sline[2:]
            if rest.endswith(r"\]"):
                rendered_math = render_latex_math_to_html(rest[:-2])
                html_body.append(f"<div class='math-display'>{rendered_math}</div>")
            else:
                in_math_block = True
                math_block_end_delim = r"\]"
                math_block_lines = [rest] if rest.strip() else []
            continue

        # Markdown tables
        if sline.startswith("|") and sline.endswith("|"):
            seen_first_content = True
            if not in_table:
                html_body.extend(close_open_tags())
                in_table = True
                table_rows = []
            # Skip separator line |---|---| or |:---|:---|
            if set(sline.replace("|", "").strip()) <= {"-", " ", ":"}:
                continue
            cells = [c for c in sline.split("|")[1:-1]]
            table_rows.append(cells)
            continue
        elif in_table:
            html_body.extend(close_open_tags())

        # Embedded report figures: ![Caption](figure://fig_N) resolved strictly against allowlisted base64 figures
        fig_match = re.search(r"!\[([^\]]*)\]\(figure://([A-Za-z0-9_\-]+)\)", sline)
        if fig_match:
            seen_first_content = True
            if list_type or in_table:
                html_body.extend(close_open_tags())
            fig_caption = html.escape(fig_match.group(1).strip() or "Figure")
            fig_id = fig_match.group(2).strip()
            fig_b64 = (figures or {}).get(fig_id, "")
            if fig_b64:
                clean_b64 = re.sub(r"\s+", "", str(fig_b64))
                fig_html = (
                    "<figure class='academic-figure'>"
                    f"<img src='data:image/png;base64,{clean_b64}' alt='{fig_caption}' />"
                    f"<figcaption>{fig_caption}</figcaption>"
                    "</figure>"
                )
                pending_figure_htmls.append(fig_html)
            continue

        # Flush any buffered consecutive figures before non-empty, non-figure content
        if sline != "" and pending_figure_htmls:
            html_body.extend(flush_pending_figures())

        # Horizontal rules / section dividers (e.g. ---, ***, ___) -> Suppress from academic PDF
        if re.match(r"^([-*_]\s*){3,}$", sline):
            html_body.extend(close_open_tags())
            continue

        # Headings
        if sline.startswith("# "):
            html_body.extend(close_open_tags())
            heading_text = sline[2:].strip()
            # Suppress leading H1 if it duplicates the assignment title in header-meta
            if show_header_meta and not seen_first_content and norm_header_title and _norm_title(heading_text) == norm_header_title:
                seen_first_content = True
                continue
            seen_first_content = True
            html_body.append(f"<h1 class='doc-title'>{format_inline(heading_text)}</h1>")
            continue

        if sline.startswith("## "):
            seen_first_content = True
            html_body.extend(close_open_tags())
            html_body.append(f"<h2 class='section-h2'>{format_inline(sline[3:].strip())}</h2>")
            continue

        if sline.startswith("### "):
            seen_first_content = True
            html_body.extend(close_open_tags())
            html_body.append(f"<h3 class='section-h3'>{format_inline(sline[4:].strip())}</h3>")
            continue

        if sline.startswith("#### "):
            seen_first_content = True
            html_body.extend(close_open_tags())
            html_body.append(f"<h4 class='section-h4'>{format_inline(sline[5:].strip())}</h4>")
            continue

        # Unordered lists (-, *, •)
        if sline.startswith("- ") or sline.startswith("* ") or sline.startswith("• "):
            seen_first_content = True
            if list_type != "ul":
                html_body.extend(close_open_tags())
                html_body.append("<ul class='academic-list'>")
                list_type = "ul"
            item_text = format_inline(sline[2:].strip())
            html_body.append(f"<li>{item_text}</li>")
            continue

        # Ordered lists (1. , 2. , ...)
        ol_match = re.match(r"^(\d+)\.\s+(.*)$", sline)
        if ol_match:
            seen_first_content = True
            item_num = int(ol_match.group(1))
            if list_type != "ol":
                html_body.extend(close_open_tags())
                start_attr = f" start='{item_num}'" if item_num != 1 else ""
                html_body.append(f"<ol class='academic-list'{start_attr}>")
                list_type = "ol"
            item_text = format_inline(ol_match.group(2).strip())
            html_body.append(f"<li>{item_text}</li>")
            continue

        if sline.startswith("> "):
            seen_first_content = True
            html_body.extend(close_open_tags())
            callout = format_inline(sline[2:].strip())
            html_body.append(f"<blockquote class='academic-quote'>{callout}</blockquote>")
            continue

        if sline == "":
            # Keep an open list intact across blank lines if the next block continues the same list type
            if list_type:
                nxt = _next_nonempty_line(idx + 1)
                if list_type == "ul" and (nxt.startswith("- ") or nxt.startswith("* ") or nxt.startswith("• ")):
                    continue
                if list_type == "ol" and re.match(r"^\d+\.\s+", nxt):
                    continue
            html_body.extend(close_open_tags())
            continue

        seen_first_content = True
        html_body.extend(close_open_tags())
        para = format_inline(sline)
        html_body.append(f"<p class='academic-para'>{para}</p>")

    html_body.extend(close_open_tags())

    full_html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{html.escape(title)}</title>
    <style>
        @page {{
            size: A4;
            margin: {tier_cfg["margin"]};
            @bottom-right {{
                content: "Page " counter(page) " of " counter(pages);
                font-family: 'Times New Roman', Georgia, serif;
                font-size: 8.5pt;
                color: #64748b;
            }}
        }}
        body {{
            font-family: 'Times New Roman', Times, 'Liberation Serif', Georgia, serif;
            font-size: {tier_cfg["font_pt"]};
            line-height: {tier_cfg["line_h"]};
            color: #1e293b;
            margin: 0;
            padding: 0;
        }}
        .header-meta {{
            text-align: center;
            border-bottom: 2px solid #0f172a;
            padding-bottom: 12px;
            margin-bottom: 22px;
        }}
        .header-title {{
            font-size: 20pt;
            font-weight: bold;
            color: #0f172a;
            margin: 4px 0;
            line-height: 1.25;
        }}
        .doc-title {{
            font-size: 16pt;
            font-weight: bold;
            color: #0f172a;
            margin: 18px 0 10px 0;
            line-height: 1.25;
            page-break-after: avoid;
        }}
        .section-h2 {{
            font-size: 13.5pt;
            font-weight: bold;
            color: #0f172a;
            border-bottom: 1px solid #cbd5e1;
            padding-bottom: 4px;
            margin-top: 20px;
            margin-bottom: 10px;
            page-break-after: avoid;
        }}
        .section-h3 {{
            font-size: 11.5pt;
            font-weight: bold;
            color: #1e293b;
            margin-top: 15px;
            margin-bottom: 6px;
            page-break-after: avoid;
        }}
        .section-h4 {{
            font-size: 10.5pt;
            font-weight: bold;
            font-style: italic;
            color: #334155;
            margin-top: 12px;
            margin-bottom: 4px;
            page-break-after: avoid;
        }}
        .academic-para {{
            margin-top: 0;
            margin-bottom: 10px;
            text-align: justify;
            line-height: 1.55;
            hyphens: auto;
        }}
        .academic-list {{
            margin: 6px 0 12px 0;
            padding-left: 22px;
            text-align: left;
        }}
        .academic-list li {{
            margin-bottom: 6px;
        }}
        .academic-figure {{
            margin: 10px auto;
            text-align: center;
            page-break-inside: avoid;
            break-inside: avoid;
        }}
        .academic-figure img {{
            max-width: 96%;
            max-height: {tier_cfg["fig_h"]};
            object-fit: contain;
            border: 1px solid #e2e8f0;
            border-radius: 4px;
            padding: 3px;
            background: #ffffff;
        }}
        .academic-figure figcaption {{
            font-size: 8.5pt;
            color: #475569;
            margin-top: 4px;
            font-style: italic;
        }}
        .figure-grid-2col {{
            display: flex;
            flex-direction: row;
            justify-content: space-between;
            align-items: flex-start;
            gap: 12px;
            margin: 10px 0;
            page-break-inside: avoid;
            break-inside: avoid;
        }}
        .figure-grid-2col .academic-figure {{
            flex: 1 1 48%;
            max-width: 49%;
            margin: 0;
        }}
        .figure-grid-2col .academic-figure img {{
            max-width: 100%;
            max-height: {tier_cfg["fig_h"]};
        }}
        sub, sup {{
            font-size: 72%;
            line-height: 0;
            position: relative;
            vertical-align: baseline;
            font-style: normal;
        }}
        sub {{
            bottom: -0.25em;
        }}
        sup {{
            top: -0.5em;
        }}
        .math-display {{
            text-align: center;
            font-family: 'Cambria Math', 'Latin Modern Math', 'Times New Roman', serif;
            font-size: 11.5pt;
            line-height: 1.5;
            background: #f8fafc;
            border-left: 3px solid #3b82f6;
            padding: 10px 14px;
            margin: 12px 0;
            page-break-inside: avoid;
            break-inside: avoid;
        }}
        .math-inline {{
            font-family: 'Cambria Math', 'Latin Modern Math', 'Times New Roman', serif;
            font-style: italic;
        }}
        .math-rm, .math-fn, .math-bb {{
            font-style: normal;
        }}
        .math-bf {{
            font-weight: bold;
            font-style: normal;
        }}
        .math-it {{
            font-style: italic;
        }}
        .math-tt {{
            font-family: 'Courier New', Courier, monospace;
            font-style: normal;
            font-size: 92%;
        }}
        .math-frac, .math-binom {{
            display: inline-table;
            vertical-align: middle;
            text-align: center;
            margin: 0 0.16em;
            border-collapse: collapse;
            line-height: 1.15;
        }}
        .math-frac-row {{
            display: table-row;
        }}
        .math-frac-num {{
            display: table-cell;
            border-bottom: 1px solid currentColor;
            padding: 0 0.22em 0.12em 0.22em;
            font-size: 90%;
        }}
        .math-frac-den {{
            display: table-cell;
            padding: 0.12em 0.22em 0 0.22em;
            font-size: 90%;
        }}
        .math-binom-num, .math-binom-den {{
            display: table-cell;
            padding: 0.04em 0.18em;
            font-size: 90%;
        }}
        .math-xarrow {{
            display: inline-table;
            vertical-align: middle;
            text-align: center;
            margin: 0 0.3em;
            border-collapse: collapse;
            line-height: 1.0;
        }}
        .math-xarrow-top {{
            display: table-row;
            font-size: 76%;
            font-style: normal;
            color: #1e40af;
        }}
        .math-xarrow-line {{
            display: table-row;
            font-size: 120%;
            font-style: normal;
        }}
        .math-xarrow-bot {{
            display: table-row;
            font-size: 76%;
            font-style: normal;
        }}
        .math-accent {{
            position: relative;
            display: inline-block;
            padding-top: 0.25em;
            margin: 0 0.06em;
        }}
        .math-accent-mark {{
            position: absolute;
            left: 0;
            right: 0;
            top: -0.08em;
            text-align: center;
            font-size: 62%;
            line-height: 1;
            font-style: normal;
        }}
        .math-accent-base {{
            display: inline;
        }}
        .math-overline {{
            border-top: 1px solid currentColor;
            padding-top: 0.05em;
        }}
        .math-underline {{
            border-bottom: 1px solid currentColor;
            padding-bottom: 0.05em;
        }}
        .math-sqrt {{
            border-top: 1px solid currentColor;
            padding: 0 0.16em;
            margin-left: 0.05em;
        }}
        .math-subsup {{
            display: inline-table;
            vertical-align: middle;
            border-collapse: collapse;
            font-size: 72%;
            line-height: 1.0;
            font-style: normal;
            margin-left: 0.05em;
        }}
        .math-sup {{
            display: table-row;
            text-align: left;
        }}
        .math-sub {{
            display: table-row;
            text-align: left;
        }}
        .math-boxed {{
            border: 1px solid currentColor;
            padding: 0.15em 0.35em;
        }}
        .math-matrix, .math-aligned {{
            display: inline-table;
            vertical-align: middle;
            border-collapse: collapse;
            margin: 0 0.2em;
        }}
        .math-matrix td, .math-aligned td {{
            padding: 0.12em 0.45em;
            text-align: center;
        }}
        .math-aligned td:first-child {{
            text-align: right;
        }}
        .math-aligned td:nth-child(2) {{
            text-align: left;
        }}
        .math-matrix-bmatrix {{
            border-left: 1.5px solid currentColor;
            border-right: 1.5px solid currentColor;
            padding: 0 0.2em;
        }}
        .math-matrix-vmatrix {{
            border-left: 1px solid currentColor;
            border-right: 1px solid currentColor;
            padding: 0 0.2em;
        }}
        .math-cases {{
            border-left: 2px solid currentColor;
            padding-left: 0.35em;
            display: inline-block;
            vertical-align: middle;
        }}
        .inline-code {{
            font-family: 'Courier New', Courier, monospace;
            font-size: 9.5pt;
            background: #f1f5f9;
            padding: 1px 4px;
            border-radius: 3px;
        }}
        .academic-code {{
            background: #f1f5f9;
            border: 1px solid #e2e8f0;
            border-radius: 4px;
            padding: 10px 14px;
            font-family: 'Courier New', Courier, monospace;
            font-size: 9pt;
            line-height: 1.4;
            color: #0f172a;
            overflow-x: auto;
            margin: 12px 0;
            page-break-inside: avoid;
        }}
        .academic-table {{
            width: 100%;
            border-collapse: collapse;
            margin: 14px 0;
            font-size: 9.5pt;
            line-height: 1.42;
            table-layout: auto;
        }}
        .academic-table thead {{
            display: table-header-group;
        }}
        .academic-table tr {{
            page-break-inside: avoid;
            break-inside: avoid;
        }}
        .academic-table th, .academic-table td {{
            border: 1px solid #cbd5e1;
            padding: 7px 9px;
            text-align: left;
            vertical-align: top;
            overflow-wrap: break-word;
        }}
        .academic-table th {{
            background-color: #f8fafc;
            font-weight: bold;
            color: #0f172a;
        }}
        .academic-quote {{
            border-left: 3px solid #64748b;
            margin: 12px 0;
            padding-left: 14px;
            font-style: italic;
            color: #334155;
            text-align: left;
        }}
        .references-section {{
            margin-top: 24px;
            padding-top: 12px;
            border-top: 2px solid #e2e8f0;
        }}
        .references-list {{
            font-size: 9.5pt;
            color: #475569;
            padding-left: 20px;
        }}
        .references-list li {{
            margin-bottom: 6px;
        }}
    </style>
</head>
<body>
    {f'<div class="header-meta"><div class="header-title">{html.escape(title)}</div></div>' if show_header_meta else ''}

    {"".join(html_body)}
</body>
</html>
"""
    return full_html


def compile_studio_pdf(
    session_id: str,
    course_name: str,
    title: Optional[str] = None,
    author: Optional[str] = None,
    draft_markdown: Optional[str] = None
) -> Dict[str, Any]:
    """
    Compile the current studio draft markdown into an academic PDF, persist to GCS, and update status.
    """
    t_pdf = time.perf_counter()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    slug = to_course_slug(clean_course)
    record = db_manager.get_assignment_by_id(session_id) or {}

    doc_title = (title or record.get("title") or "Academic Assignment Solution").strip()
    content_to_compile = (draft_markdown or record.get("draft_markdown") or "").strip()
    if not content_to_compile:
        content_to_compile = f"# {doc_title}\n\n*Draft in progress. No content recorded yet.*"

    citations = record.get("citations") or []
    author_name = author or record.get("user_email") or "Student / Researcher"

    # Render HTML: respect explicit draft_markdown edits over stale stored notebook_json
    stored_nb = record.get("notebook_json")
    has_explicit_draft = bool(draft_markdown and draft_markdown.strip())
    has_code_fences = bool(re.search(r"```(?:python|py)\s*\n", content_to_compile, re.IGNORECASE))
    use_stored_nb = (
        isinstance(stored_nb, dict)
        and bool(stored_nb.get("cells"))
        and not has_explicit_draft
        and (not content_to_compile or has_code_fences)
    )
    render_mode = "notebook" if (use_stored_nb or has_code_fences) else "academic_html"
    logger.info(
        f"[Studio PDF] Compiling PDF session_id={session_id} course='{clean_course}' "
        f"title='{doc_title}' mode={render_mode} chars={len(content_to_compile)}"
    )
    if use_stored_nb:
        from backend.assignment_service import render_notebook_to_html
        html_doc = render_notebook_to_html(stored_nb, clean_course, doc_title)
    elif has_code_fences:
        from backend.assignment_service import render_notebook_to_html, build_ipynb_structure
        parsed_nb = build_ipynb_structure(parse_markdown_to_notebook_cells(content_to_compile))
        html_doc = render_notebook_to_html(parsed_nb, clean_course, doc_title)
    else:
        html_doc = render_academic_document_to_html(
            markdown_content=content_to_compile,
            course_name=clean_course,
            title=doc_title,
            author=author_name,
            citations=citations
        )

    # Convert to PDF bytes via WeasyPrint (with SSRF/LFI-safe url_fetcher) or ReportLab fallback
    pdf_bytes = None
    try:
        import weasyprint
        from backend.assignment_auth import safe_weasyprint_url_fetcher
        t_wp = time.perf_counter()
        pdf_bytes = weasyprint.HTML(string=html_doc, url_fetcher=safe_weasyprint_url_fetcher).write_pdf()
        logger.info(
            f"[Studio PDF] WeasyPrint compiled {len(pdf_bytes)} bytes in "
            f"{int(round((time.perf_counter() - t_wp) * 1000))}ms (session_id={session_id})"
        )
    except Exception as wp_err:
        logger.warning(f"[Studio WeasyPrint Notice] WeasyPrint error: {wp_err}. Using ReportLab fallback.")

    if not pdf_bytes:
        # ReportLab fallback
        try:
            from reportlab.lib.pagesizes import letter
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib import colors

            buf = io.BytesIO()
            doc = SimpleDocTemplate(buf, pagesize=letter, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
            styles = getSampleStyleSheet()
            h1 = ParagraphStyle('H1', parent=styles['Heading1'], fontSize=16, leading=20, textColor=colors.HexColor('#0f172a'))
            h2 = ParagraphStyle('H2', parent=styles['Heading2'], fontSize=12, leading=16, textColor=colors.HexColor('#1e40af'))
            p = ParagraphStyle('P', parent=styles['BodyText'], fontSize=10, leading=14, textColor=colors.HexColor('#1e293b'))

            story = [
                Paragraph(f"<b>{html.escape(doc_title)}</b>", h1),
                Spacer(1, 14)
            ]
            seen_first_rl = False
            norm_doc_title = re.sub(r"[^a-z0-9]+", "", doc_title.lower())
            for line in content_to_compile.splitlines():
                sline = line.strip()
                if sline.startswith("# "):
                    htext = sline[2:].strip()
                    if not seen_first_rl and norm_doc_title and re.sub(r"[^a-z0-9]+", "", htext.lower()) == norm_doc_title:
                        seen_first_rl = True
                        continue
                    seen_first_rl = True
                    story.append(Paragraph(f"<b>{html.escape(htext)}</b>", h1))
                elif sline.startswith("## "):
                    seen_first_rl = True
                    story.append(Paragraph(f"<b>{html.escape(sline[3:].strip())}</b>", h2))
                elif re.match(r"^([-*_]\s*){3,}$", sline):
                    continue
                elif sline:
                    seen_first_rl = True
                    story.append(Paragraph(html.escape(sline), p))
                story.append(Spacer(1, 4))

            doc.build(story)
            pdf_bytes = buf.getvalue()
        except Exception as rl_err:
            logger.error(f"[Studio ReportLab Fallback Error]: {rl_err}")
            # Minimal PDF bytes fallback
            pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>\nendobj\n4 0 obj\n<< /Length 44 >>\nstream\nBT /F1 12 Tf 72 712 Td (Academic Report) Tj ET\nendstream\nendobj\nxref\n0 5\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000216 00000 n \ntrailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n308\n%%EOF"

    # Persist PDF to GCS
    clean_filename = re.sub(r"[^\w\-]+", "_", doc_title.lower()) + ".pdf"
    pdf_blob = gcs_storage_service.get_assignment_blob_path(slug, session_id, clean_filename)
    gcs_uploaded = True
    try:
        gcs_storage_service.upload_blob_bytes(pdf_blob, pdf_bytes, content_type="application/pdf")
    except Exception as gcs_err:
        gcs_uploaded = False
        logger.warning(f"[Studio GCS Upload Notice]: {gcs_err}")

    # Update database record status only with valid blob pointer
    updated = db_manager.update_studio_session(
        assignment_id=session_id,
        pdf_blob_name=pdf_blob if gcs_uploaded else None,
        status="completed" if gcs_uploaded else "drafting",
        title=doc_title
    )
    logger.info(
        f"[Studio PDF] Completed session_id={session_id} blob='{pdf_blob}' uploaded={gcs_uploaded} "
        f"bytes={len(pdf_bytes)} elapsed={int(round((time.perf_counter() - t_pdf) * 1000))}ms"
    )

    return {
        "status": "completed" if gcs_uploaded else "error",
        "session_id": session_id,
        "title": doc_title,
        "pdf_blob_name": pdf_blob if gcs_uploaded else None,
        "pdf_filename": clean_filename,
        "pdf_url": f"/api/course/{slug}/assignments/{session_id}/download/pdf" if gcs_uploaded else None,
        "record": updated
    }


def parse_markdown_to_notebook_cells(markdown_text: str) -> List[Dict[str, Any]]:
    """Parse studio markdown (with fenced ```python code blocks) or raw .ipynb JSON into cell dicts."""
    raw = (markdown_text or "").strip()
    if not raw:
        return []

    if raw.startswith("{") and '"cells"' in raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed.get("cells"), list):
                cells = []
                for c in parsed["cells"]:
                    ctype = "code" if c.get("cell_type") == "code" else "markdown"
                    src = c.get("source", "")
                    if isinstance(src, list):
                        src = "".join(str(x) for x in src)
                    else:
                        src = str(src or "")
                    if src.strip():
                        cells.append({"cell_type": ctype, "source": src})
                if cells:
                    return cells
        except Exception:
            pass

    cells: List[Dict[str, Any]] = []
    fence_re = re.compile(r"```(?:python|py)\s*\n([\s\S]*?)```", re.IGNORECASE)
    last_idx = 0
    for m in fence_re.finditer(raw):
        before = raw[last_idx:m.start()].strip()
        if before:
            cells.append({"cell_type": "markdown", "source": before})
        code = (m.group(1) or "").rstrip("\n")
        if code.strip():
            cells.append({"cell_type": "code", "source": code})
        last_idx = m.end()

    tail = raw[last_idx:].strip()
    if tail:
        cells.append({"cell_type": "markdown", "source": tail})

    return cells


def compile_studio_ipynb(
    session_id: str,
    course_name: str,
    title: Optional[str] = None,
    draft_markdown: Optional[str] = None,
    execute: bool = True
) -> Dict[str, Any]:
    """
    Compile the current studio draft into a complete, executed Jupyter Notebook (.ipynb),
    persist it to GCS and PostgreSQL, and return the notebook JSON + download URL.
    """
    from backend.assignment_service import execute_code_cells, build_ipynb_structure

    t_nb = time.perf_counter()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    slug = to_course_slug(clean_course)
    record = db_manager.get_assignment_by_id(session_id) or {}

    doc_title = (title or record.get("title") or "Assignment_Notebook").strip()
    content_to_compile = (draft_markdown or record.get("draft_markdown") or "").strip()
    if not content_to_compile:
        content_to_compile = f"# {doc_title}\n\n*Draft in progress.*"

    raw_cells = parse_markdown_to_notebook_cells(content_to_compile)
    if not raw_cells:
        raw_cells = [{"cell_type": "markdown", "source": content_to_compile}]
    t_step = time.perf_counter()
    logger.info(
        f"[Studio IPYNB] Step 1/5 Loaded DB record & parsed markdown session_id={session_id} "
        f"course='{clean_course}' title='{doc_title}' raw_cells={len(raw_cells)} execute={execute} "
        f"elapsed={int(round((t_step - t_nb) * 1000))}ms"
    )

    def _to_unexecuted_nb_cells(cells: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out_cells: List[Dict[str, Any]] = []
        for c in cells:
            src_lines = c["source"].splitlines()
            source_arr = [ln + "\n" for ln in src_lines[:-1]] + ([src_lines[-1]] if src_lines else [])
            if c["cell_type"] == "code":
                out_cells.append({
                    "cell_type": "code",
                    "execution_count": None,
                    "metadata": {},
                    "outputs": [],
                    "source": source_arr,
                })
            else:
                out_cells.append({
                    "cell_type": "markdown",
                    "metadata": {},
                    "source": source_arr,
                })
        return out_cells

    t_exec = time.perf_counter()
    if execute:
        try:
            from backend.colab_kernel_service import get_session_work_dir, rehydrate_session_files_from_gcs
            rehydrate_session_files_from_gcs(session_id, clean_course)
            session_work_dir = get_session_work_dir(session_id)
            final_cells = execute_code_cells(raw_cells, work_dir=session_work_dir)
        except Exception as exec_err:
            logger.warning(f"[Studio IPYNB Exec Notice]: {exec_err}. Exporting unexecuted cells.")
            final_cells = _to_unexecuted_nb_cells(raw_cells)
    else:
        final_cells = _to_unexecuted_nb_cells(raw_cells)
    logger.info(
        f"[Studio IPYNB] Step 2/5 Cell execution step finished session_id={session_id} "
        f"execute={execute} final_cells={len(final_cells)} elapsed={int(round((time.perf_counter() - t_exec) * 1000))}ms"
    )

    t_build = time.perf_counter()
    notebook_obj = build_ipynb_structure(final_cells)
    notebook_json_str = json.dumps(notebook_obj, indent=2)
    logger.info(
        f"[Studio IPYNB] Step 3/5 Built nbformat v4 JSON session_id={session_id} "
        f"bytes={len(notebook_json_str.encode('utf-8'))} elapsed={int(round((time.perf_counter() - t_build) * 1000))}ms"
    )

    stripped_title = re.sub(r"(?:\.ipynb)+$", "", doc_title.strip(), flags=re.IGNORECASE)
    clean_base = re.sub(r"[^\w\-]+", "_", stripped_title).strip("_") or "assignment_solution"
    ipynb_filename = f"{clean_base}.ipynb"
    ipynb_blob = gcs_storage_service.get_assignment_blob_path(slug, session_id, ipynb_filename)
    t_gcs = time.perf_counter()
    gcs_uploaded = True
    try:
        gcs_storage_service.upload_blob_bytes(
            ipynb_blob,
            notebook_json_str.encode("utf-8"),
            content_type="application/x-ipynb+json",
        )
    except Exception as gcs_err:
        gcs_uploaded = False
        logger.warning(f"[Studio IPYNB GCS Upload Notice]: {gcs_err}")
    logger.info(
        f"[Studio IPYNB] Step 4/5 GCS upload session_id={session_id} blob='{ipynb_blob}' "
        f"uploaded={gcs_uploaded} elapsed={int(round((time.perf_counter() - t_gcs) * 1000))}ms"
    )

    t_db = time.perf_counter()
    updated = db_manager.update_studio_session(
        assignment_id=session_id,
        draft_markdown=content_to_compile,
        notebook_json=notebook_obj,
        notebook_blob_name=ipynb_blob if gcs_uploaded else None,
        status="completed" if gcs_uploaded else "drafting",
        title=doc_title,
    )
    logger.info(
        f"[Studio IPYNB] Step 5/5 PostgreSQL update_studio_session session_id={session_id} "
        f"elapsed={int(round((time.perf_counter() - t_db) * 1000))}ms"
    )

    code_cell_count = sum(1 for c in final_cells if c.get("cell_type") == "code")
    logger.info(
        f"[Studio IPYNB] Completed session_id={session_id} cells={len(final_cells)} "
        f"code_cells={code_cell_count} blob='{ipynb_blob}' uploaded={gcs_uploaded} elapsed={int(round((time.perf_counter() - t_nb) * 1000))}ms"
    )
    return {
        "status": "completed" if gcs_uploaded else "error",
        "session_id": session_id,
        "title": doc_title,
        "notebook_blob_name": ipynb_blob if gcs_uploaded else None,
        "ipynb_filename": ipynb_filename,
        "download_ipynb_url": f"/api/course/assignment/{session_id}/download/ipynb" if gcs_uploaded else None,
        "notebook_json": notebook_obj,
        "cell_count": len(final_cells),
        "code_cell_count": code_cell_count,
        "record": updated,
    }


# =====================================================================
# 5. INTERACTIVE COLAB NOTEBOOK EXECUTION, CELL CO-PILOT & LMS SUBMIT
# =====================================================================

def _source_to_str(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src or "")


def _str_to_source_lines(text: str) -> List[str]:
    lines = (text or "").splitlines()
    if not lines:
        return []
    return [ln + "\n" for ln in lines[:-1]] + [lines[-1]]


def notebook_json_to_markdown(notebook_json: Dict[str, Any]) -> str:
    """Convert canonical nbformat v4 cells back to studio draft_markdown for bidirectional sync."""
    cells = notebook_json.get("cells") if isinstance(notebook_json, dict) else []
    parts: List[str] = []
    for c in cells or []:
        src = _source_to_str(c.get("source")).strip("\n")
        if not src.strip():
            continue
        if c.get("cell_type") == "code":
            parts.append(f"```python\n{src}\n```")
        else:
            parts.append(src)
    return "\n\n".join(parts)


def _resolve_and_persist_cell_output(
    session_id: str,
    cell_index: int,
    code: str,
    exec_res: Dict[str, Any],
    notebook_json: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    from backend.assignment_service import build_ipynb_structure

    nb_obj = notebook_json
    if not isinstance(nb_obj, dict) or not isinstance(nb_obj.get("cells"), list):
        record = db_manager.get_assignment_by_id(session_id) or {}
        nb_obj = record.get("notebook_json")
        if not isinstance(nb_obj, dict) or not isinstance(nb_obj.get("cells"), list):
            parsed = parse_markdown_to_notebook_cells(record.get("draft_markdown") or "")
            nb_obj = build_ipynb_structure([
                (
                    {
                        "cell_type": "code",
                        "execution_count": None,
                        "metadata": {},
                        "outputs": [],
                        "source": _str_to_source_lines(c["source"]),
                    }
                    if c["cell_type"] == "code"
                    else {
                        "cell_type": "markdown",
                        "metadata": {},
                        "source": _str_to_source_lines(c["source"]),
                    }
                )
                for c in parsed
            ])

    cells = list(nb_obj.get("cells") or [])
    if 0 <= cell_index < len(cells):
        updated_cell = dict(cells[cell_index])
        updated_cell["cell_type"] = "code"
        updated_cell["source"] = _str_to_source_lines(code or "")
        updated_cell["execution_count"] = exec_res.get("execution_count")
        updated_cell["outputs"] = exec_res.get("outputs", [])
        cells[cell_index] = updated_cell
        nb_obj = {**nb_obj, "cells": cells}
        try:
            db_manager.update_studio_session(
                assignment_id=session_id,
                notebook_json=nb_obj,
                draft_markdown=notebook_json_to_markdown(nb_obj),
            )
        except Exception as exc:
            logger.exception(
                "[ColabCell] state=persist_failed session_id=%s cell_index=%s error=%s",
                session_id,
                cell_index,
                exc,
            )
    return nb_obj


def execute_studio_notebook_cell(
    session_id: str,
    course_name: str,
    cell_index: int,
    code: str,
    notebook_json: Optional[Dict[str, Any]] = None,
    timeout_sec: Optional[int] = None,
) -> Dict[str, Any]:
    """Execute a single Python code cell in the persistent per-session kernel and persist outputs."""
    from backend.colab_kernel_service import (
        DEFAULT_CELL_TIMEOUT_SEC,
        colab_kernel_manager,
        list_session_files,
    )

    resolved_timeout = DEFAULT_CELL_TIMEOUT_SEC if timeout_sec is None else timeout_sec
    logger.info(
        "[ColabCell] state=start mode=sync session_id=%s course_name=%s cell_index=%s timeout_sec=%s code_len=%s",
        session_id,
        course_name,
        cell_index,
        resolved_timeout,
        len(code or ""),
    )
    exec_res = colab_kernel_manager.execute_cell(session_id, code or "", timeout_sec=resolved_timeout)
    nb_obj = _resolve_and_persist_cell_output(session_id, cell_index, code, exec_res, notebook_json)
    status = exec_res.get("status", "ok")
    log_fn = logger.warning if status != "ok" else logger.info
    log_fn(
        "[ColabCell] state=done mode=sync session_id=%s course_name=%s cell_index=%s status=%s exec_count=%s elapsed_ms=%s outputs=%s",
        session_id,
        course_name,
        cell_index,
        status,
        exec_res.get("execution_count"),
        exec_res.get("elapsed_ms", 1),
        len(exec_res.get("outputs", [])),
    )

    return {
        "status": status,
        "cell_index": cell_index,
        "execution_count": exec_res.get("execution_count"),
        "elapsed_ms": exec_res.get("elapsed_ms", 1),
        "outputs": exec_res.get("outputs", []),
        "notebook_json": nb_obj,
        "files": list_session_files(session_id, course_name),
        "kernel": colab_kernel_manager.get_status(session_id),
    }


def stream_studio_notebook_cell(
    session_id: str,
    course_name: str,
    cell_index: int,
    code: str,
    notebook_json: Optional[Dict[str, Any]] = None,
    timeout_sec: Optional[int] = None,
):
    """Yield SSE JSON payloads while executing a code cell in the persistent session kernel."""
    from backend.colab_kernel_service import (
        DEFAULT_CELL_TIMEOUT_SEC,
        colab_kernel_manager,
        list_session_files,
    )

    resolved_timeout = DEFAULT_CELL_TIMEOUT_SEC if timeout_sec is None else timeout_sec
    stream_events = 0
    completed = False
    logger.info(
        "[ColabCell] state=start mode=stream session_id=%s course_name=%s cell_index=%s timeout_sec=%s code_len=%s",
        session_id,
        course_name,
        cell_index,
        resolved_timeout,
        len(code or ""),
    )
    try:
        for event in colab_kernel_manager.execute_cell_stream(session_id, code or "", timeout_sec=resolved_timeout):
            if event.get("type") == "stream":
                stream_events += 1
                yield f"data: {json.dumps(event)}\n\n"
            else:
                completed = True
                nb_obj = _resolve_and_persist_cell_output(session_id, cell_index, code, event, notebook_json)
                status = event.get("status", "ok")
                log_fn = logger.warning if status != "ok" else logger.info
                log_fn(
                    "[ColabCell] state=done mode=stream session_id=%s course_name=%s cell_index=%s status=%s exec_count=%s elapsed_ms=%s stream_events=%s outputs=%s",
                    session_id,
                    course_name,
                    cell_index,
                    status,
                    event.get("execution_count"),
                    event.get("elapsed_ms", 1),
                    stream_events,
                    len(event.get("outputs", [])),
                )
                done_payload = {
                    "type": "done",
                    "status": status,
                    "cell_index": cell_index,
                    "execution_count": event.get("execution_count"),
                    "elapsed_ms": event.get("elapsed_ms", 1),
                    "outputs": event.get("outputs", []),
                    "notebook_json": nb_obj,
                    "files": list_session_files(session_id, course_name),
                    "kernel": colab_kernel_manager.get_status(session_id),
                }
                yield f"data: {json.dumps(done_payload)}\n\n"
    except GeneratorExit:
        if not completed:
            logger.warning(
                "[ColabCell] state=client_disconnected session_id=%s course_name=%s cell_index=%s stream_events=%s",
                session_id,
                course_name,
                cell_index,
                stream_events,
            )
        raise
    except Exception as exc:
        logger.exception(
            "[ColabCell] state=stream_failed session_id=%s course_name=%s cell_index=%s stream_events=%s error=%s",
            session_id,
            course_name,
            cell_index,
            stream_events,
            exc,
        )
        raise


def import_studio_notebook_ipynb(
    session_id: str,
    course_name: str,
    filename: str,
    content_bytes: bytes,
) -> Dict[str, Any]:
    """Parse an uploaded .ipynb file and load its cells, outputs, and title into the session."""
    from backend.assignment_service import build_ipynb_structure

    try:
        parsed = json.loads(content_bytes.decode("utf-8-sig"))
    except Exception as exc:
        raise ValueError(f"Invalid .ipynb JSON file: {exc}") from exc

    raw_cells = parsed.get("cells") if isinstance(parsed, dict) else None
    if not isinstance(raw_cells, list):
        raise ValueError("Uploaded .ipynb file must contain a 'cells' array.")

    norm_cells: List[Dict[str, Any]] = []
    for c in raw_cells:
        if not isinstance(c, dict):
            continue
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src = _source_to_str(c.get("source"))
        if ctype == "code":
            norm_cells.append({
                "cell_type": "code",
                "execution_count": c.get("execution_count"),
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "outputs": c.get("outputs") if isinstance(c.get("outputs"), list) else [],
                "source": _str_to_source_lines(src),
            })
        else:
            norm_cells.append({
                "cell_type": "markdown",
                "metadata": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                "source": _str_to_source_lines(src),
            })

    if not norm_cells:
        norm_cells = [{"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": [""]}]

    nb_obj = build_ipynb_structure(norm_cells)
    synced_md = notebook_json_to_markdown(nb_obj)
    clean_title = os.path.basename((filename or "").strip()) or "Imported_Notebook.ipynb"
    if not clean_title.lower().endswith(".ipynb"):
        clean_title = f"{clean_title}.ipynb"

    updated = db_manager.update_studio_session(
        assignment_id=session_id,
        notebook_json=nb_obj,
        draft_markdown=synced_md,
        title=clean_title,
    )
    logger.info(
        f"[Colab Import IPYNB] Imported '{clean_title}' ({len(norm_cells)} cells) into session_id={session_id}"
    )
    return {
        "status": "success",
        "session_id": session_id,
        "title": clean_title,
        "notebook_json": nb_obj,
        "draft_markdown": synced_md,
        "record": updated,
    }


def execute_studio_notebook_all(
    session_id: str,
    course_name: str,
    cells: Optional[List[Dict[str, Any]]] = None,
    draft_markdown: Optional[str] = None,
    restart_first: bool = False,
    timeout_sec: Optional[int] = None,
) -> Dict[str, Any]:
    """Execute all code cells in sequence inside the persistent session kernel."""
    from backend.colab_kernel_service import (
        DEFAULT_CELL_TIMEOUT_SEC,
        colab_kernel_manager,
        list_session_files,
    )
    from backend.assignment_service import build_ipynb_structure

    resolved_timeout = DEFAULT_CELL_TIMEOUT_SEC if timeout_sec is None else timeout_sec
    if restart_first:
        colab_kernel_manager.restart_kernel(session_id)

    record = db_manager.get_assignment_by_id(session_id) or {}
    raw_cells = cells
    if not raw_cells:
        md = (draft_markdown or record.get("draft_markdown") or "").strip()
        raw_cells = parse_markdown_to_notebook_cells(md)

    total_code_cells = sum(1 for c in (raw_cells or []) if c.get("cell_type") == "code")
    logger.info(
        "[ColabRunAll] state=start session_id=%s course_name=%s total_cells=%s code_cells=%s restart_first=%s timeout_sec=%s",
        session_id,
        course_name,
        len(raw_cells or []),
        total_code_cells,
        restart_first,
        resolved_timeout,
    )

    final_cells: List[Dict[str, Any]] = []
    executed_code_cells = 0
    had_error = False

    for idx, c in enumerate(raw_cells or []):
        ctype = "code" if c.get("cell_type") == "code" else "markdown"
        src_str = _source_to_str(c.get("source"))
        if ctype == "code":
            res = colab_kernel_manager.execute_cell(session_id, src_str, timeout_sec=resolved_timeout)
            executed_code_cells += 1
            cell_status = res.get("status", "ok")
            if cell_status != "ok":
                had_error = True
                logger.warning(
                    "[ColabRunAll] state=cell_error session_id=%s course_name=%s cell_index=%s step=%s/%s status=%s elapsed_ms=%s",
                    session_id,
                    course_name,
                    idx,
                    executed_code_cells,
                    total_code_cells,
                    cell_status,
                    res.get("elapsed_ms", 1),
                )
            else:
                logger.info(
                    "[ColabRunAll] state=cell_done session_id=%s course_name=%s cell_index=%s step=%s/%s elapsed_ms=%s",
                    session_id,
                    course_name,
                    idx,
                    executed_code_cells,
                    total_code_cells,
                    res.get("elapsed_ms", 1),
                )
            final_cells.append({
                "cell_type": "code",
                "execution_count": res.get("execution_count"),
                "metadata": c.get("metadata") or {},
                "outputs": res.get("outputs", []),
                "source": _str_to_source_lines(src_str),
            })
        else:
            final_cells.append({
                "cell_type": "markdown",
                "metadata": c.get("metadata") or {},
                "source": _str_to_source_lines(src_str),
            })

    nb_obj = build_ipynb_structure(final_cells)
    synced_md = notebook_json_to_markdown(nb_obj)
    try:
        db_manager.update_studio_session(
            assignment_id=session_id,
            notebook_json=nb_obj,
            draft_markdown=synced_md,
        )
    except Exception as exc:
        logger.exception(
            "[ColabRunAll] state=persist_failed session_id=%s course_name=%s error=%s",
            session_id,
            course_name,
            exc,
        )

    final_status = "completed_with_errors" if had_error else "ok"
    logger.info(
        "[ColabRunAll] state=done session_id=%s course_name=%s status=%s executed_code_cells=%s/%s",
        session_id,
        course_name,
        final_status,
        executed_code_cells,
        total_code_cells,
    )
    return {
        "status": final_status,
        "executed_code_cells": executed_code_cells,
        "notebook_json": nb_obj,
        "draft_markdown": synced_md,
        "files": list_session_files(session_id, course_name),
        "kernel": colab_kernel_manager.get_status(session_id),
    }


COMPLEX_PROMPT_MIN_CHARS = 900
MAX_PINNED_BRIEF_CHARS = 16000
_STANDALONE_NB_PLACEHOLDER_PREFIX = "Standalone LectureScribe Notebook for"


def _is_complex_multipart_notebook_prompt(text: str) -> bool:
    """Detect multi-part lab briefs (e.g., Tasks 1a..7b, 'from scratch') that warrant a frontier reasoning model."""
    clean = (text or "").strip()
    if len(clean) >= COMPLEX_PROMPT_MIN_CHARS:
        return True
    lower = clean.lower()
    subpart_hits = sum(
        1 for tok in ("1a", "1b", "2a", "2b", "3a", "4a", "5a", "6a", "7a", "task 1", "task 2", "task 3")
        if tok in lower
    )
    return subpart_hits >= 3 or ("from scratch" in lower and subpart_hits >= 2)


def _extract_pinned_assignment_brief(
    session_id: str,
    current_message: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Preserve the full multi-part assignment brief untruncated across all follow-up turns."""
    saved_stmt = ""
    try:
        rec = db_manager.get_assignment_by_id(session_id)
        if isinstance(rec, dict):
            raw_stmt = str(rec.get("problem_statement") or "").strip()
            if raw_stmt and not raw_stmt.startswith(_STANDALONE_NB_PLACEHOLDER_PREFIX):
                saved_stmt = raw_stmt
    except Exception:
        pass
    if len(saved_stmt) >= 400:
        return saved_stmt[:MAX_PINNED_BRIEF_CHARS]

    candidates: List[str] = []
    for m in (chat_history or []):
        if isinstance(m, dict) and str(m.get("role") or "").lower() == "user":
            txt = str(m.get("content") or "").strip()
            if len(txt) >= 600 or _is_complex_multipart_notebook_prompt(txt):
                candidates.append(txt)
    cur = (current_message or "").strip()
    if len(cur) >= 600 or _is_complex_multipart_notebook_prompt(cur):
        candidates.append(cur)
    if not candidates:
        return saved_stmt[:MAX_PINNED_BRIEF_CHARS]

    best = max(candidates, key=len)[:MAX_PINNED_BRIEF_CHARS]
    if session_id and len(best) > len(saved_stmt):
        try:
            db_manager.update_studio_session(assignment_id=session_id, problem_statement=best)
        except Exception:
            pass
    return best


def _resolve_session_pinned_model(
    session_id: str,
    explicit_model: Optional[str] = None,
    prompt_hint: str = "",
) -> Tuple[str, bool]:
    """Return (target_model, should_persist_pin) using live LLM-Pulse/DB telemetry instead of exhausted defaults."""
    clean_explicit = (explicit_model or "").strip()
    if clean_explicit:
        return clean_explicit, True
    is_complex = _is_complex_multipart_notebook_prompt(prompt_hint)
    env_agent = os.getenv("NOTEBOOK_AGENT_MODEL", "").strip()
    env_fast = os.getenv("NOTEBOOK_CHAT_MODEL", "").strip()

    telemetry_best = ""
    telemetry_degraded = False
    try:
        candidates = llm_router.get_candidate_models(TaskType.ASSIGNMENT)
        if candidates:
            telemetry_best = candidates[0].name
        telemetry_snap = llm_router._get_general_telemetry_snapshot()
    except Exception:
        telemetry_snap = {}

    agent_default = env_agent or telemetry_best or "gemini-4-hydrogen"
    base_fast = env_fast or "gemini-3.8-flash"
    fast_default = (
        telemetry_best
        if (not env_fast and telemetry_best and llm_router._is_model_degraded(base_fast, telemetry_snap))
        else base_fast
    )
    try:
        rec = db_manager.get_assignment_by_id(session_id)
        if isinstance(rec, dict):
            existing = str(rec.get("selected_model") or "").strip()
            if existing:
                telemetry_degraded = llm_router._is_model_degraded(existing, telemetry_snap)
                if telemetry_degraded and telemetry_best and telemetry_best != existing:
                    logger.info(
                        "[NotebookContext] state=repin_degraded session_id=%s prev_model=%s next_model=%s",
                        session_id,
                        existing,
                        telemetry_best,
                    )
                    return telemetry_best, True
                if is_complex and existing == fast_default and agent_default != fast_default:
                    logger.info(
                        "[NotebookContext] state=upgrade_model session_id=%s next_model=%s",
                        session_id,
                        agent_default,
                    )
                    return agent_default, True
                return existing, False
    except Exception as exc:
        logger.warning("[NotebookContext] state=resolve_model_fallback session_id=%s error=%s", session_id, exc)
    target = agent_default if is_complex else fast_default
    return target, True


def _persist_session_pinned_model(session_id: str, model_name: Optional[str]) -> None:
    if not session_id or not model_name:
        return
    try:
        db_manager.update_studio_session(assignment_id=session_id, selected_model=model_name)
    except Exception:
        pass


def colab_cell_assist(
    session_id: str,
    course_name: str,
    cell_source: str,
    action: str = "fix",
    error_traceback: str = "",
    surrounding_cells: Optional[List[Dict[str, Any]]] = None,
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Cell-aware Co-Pilot: fix tracebacks, explain code, add visualizations, or optimize a single cell."""
    t_start = time.perf_counter()
    from backend.colab_kernel_service import (
        _detect_kernel_hardware,
        get_dataset_schema_context,
        get_kernel_environment_context,
        rehydrate_session_files_from_gcs,
    )
    from backend.rubric_spec_service import format_rubric_spec_for_prompt, parse_assignment_rubric_spec

    clean_action = (action or "fix").strip().lower()
    if clean_action not in ("fix", "explain", "visualize", "optimize", "generate"):
        clean_action = "fix"

    try:
        rehydrate_session_files_from_gcs(session_id, course_name)
    except Exception as rehyd_err:
        logger.warning("[CellAssist] state=rehydrate_failed session_id=%s error=%s", session_id, rehyd_err)
    ds_ctx = get_dataset_schema_context(session_id)
    env_ctx = get_kernel_environment_context()
    context_snippets = []
    for sc in (surrounding_cells or [])[-6:]:
        ctype = sc.get("cell_type", "code")
        src = _source_to_str(sc.get("source"))[:600]
        context_snippets.append(f"[{ctype.upper()} CELL]\n{src}")
    surrounding_str = "\n\n".join(context_snippets) or "No surrounding cells."

    action_instructions = {
        "fix": "Diagnose the Python error/traceback and return the corrected, runnable Python code for this cell.",
        "explain": "Explain clearly what this code cell does and how it connects to the underlying course concepts. Keep updated_source identical to the original code.",
        "visualize": "Enhance this Python cell to add clean, informative Matplotlib/Seaborn visualizations with labeled axes and titles.",
        "optimize": "Refactor and optimize this Python cell for clarity, vectorization, and clean idiomatic data-science style.",
        "generate": "Write a complete, clean, executable Python code cell that fulfills the user's request, using any uploaded workspace dataset files and surrounding notebook variables where relevant.",
    }[clean_action]

    system_prompt = (
        f"You are the LectureScribe Colab Cell Co-Pilot for {course_name}. "
        f"Your task: {action_instructions}\n"
        "Write clean, direct, human-grade Python (no `# Step 1:` tutorial fluff comments or `===` banner prints; import and call any workspace `.py` helper modules directly; never leak test-set labels into training/CV selection).\n"
        "Strictly obey KERNEL SANDBOX & INSTALLED PACKAGES: never leave an uninstalled import broken after stripping an install command—either use `%pip install -q <package>` when pip installs are enabled, or rewrite using installed libraries.\n\n"
        "Respond strictly as JSON with keys:\n"
        '- "explanation": concise 1-3 sentence explanation of the fix/change/concept.\n'
        '- "updated_source": the complete Python code for this cell (plain Python only, no markdown fences).'
    )
    user_prompt = (
        f"{env_ctx}\n\n"
        f"{ds_ctx}\n\n"
        f"SURROUNDING NOTEBOOK CONTEXT:\n{surrounding_str}\n\n"
        f"TARGET CELL CODE:\n{cell_source}\n\n"
        + (f"ERROR TRACEBACK:\n{error_traceback}\n\n" if error_traceback else "")
        + "Return valid JSON with 'explanation' and 'updated_source'."
    )

    from backend.llm_audit import new_request_id
    req_id = new_request_id()
    pinned_model, should_pin = _resolve_session_pinned_model(session_id, model_name, prompt_hint=cell_source)
    used_models: List[str] = []
    raw = _call_studio_llm(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=2048,
        preferred_model=pinned_model,
        model_out=used_models,
        timeout=20,
        groq_timeout=18,
        request_id=req_id,
        course_name=course_name,
    )
    actual_model = used_models[-1] if used_models else pinned_model
    if should_pin and pinned_model and actual_model == pinned_model:
        _persist_session_pinned_model(session_id, actual_model)

    updated_source = cell_source
    explanation = f"Completed '{clean_action}' assist for this cell."
    try:
        cleaned = re.sub(r"^```(?:json)?\s*", "", raw.strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            if parsed.get("updated_source"):
                code_str = str(parsed["updated_source"]).strip()
                code_str = re.sub(r"^```(?:python|py)?\s*\n?", "", code_str)
                code_str = re.sub(r"\n?```$", "", code_str).strip()
                updated_source = code_str
            if parsed.get("explanation"):
                explanation = str(parsed["explanation"]).strip()
    except Exception:
        explanation = raw.strip()[:600] if raw else explanation

    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
    response_time_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    friendly_model = resolve_model_display_name(actual_model) or actual_model
    gen_at = utc_now_iso()
    return {
        "status": "success",
        "action": clean_action,
        "explanation": explanation,
        "updated_source": updated_source,
        "model": friendly_model,
        "model_used": actual_model,
        "pinned_model": pinned_model,
        "fallback_used": bool(pinned_model and actual_model and actual_model != pinned_model),
        "response_time_ms": response_time_ms,
        "generated_at": gen_at,
        "request_id": req_id,
    }


def _summarize_cell_outputs(outputs: Any, max_chars: int = 500) -> str:
    """Compactly summarize Jupyter cell outputs (stdout, stderr, tracebacks, display data) for LLM context."""
    if not isinstance(outputs, list) or not outputs:
        return ""
    stream_cap = max(280, int(max_chars))
    result_cap = max(220, int(max_chars))
    err_cap = max(300, min(1200, int(max_chars)))
    parts: List[str] = []
    for out in outputs[:6]:
        if not isinstance(out, dict):
            continue
        otype = out.get("output_type")
        if otype == "stream":
            txt = out.get("text", "")
            if isinstance(txt, list):
                txt = "".join(str(x) for x in txt)
            stream_name = out.get("name") or "stdout"
            if str(txt).strip():
                parts.append(f"[{stream_name}] {str(txt).strip()[:stream_cap]}")
        elif otype == "error":
            ename = out.get("ename") or "Error"
            evalue = out.get("evalue") or ""
            tb = out.get("traceback") or []
            tb_tail = "\n".join(str(x) for x in tb[-3:]) if isinstance(tb, list) else str(tb)
            parts.append(f"[ERROR {ename}: {evalue}] {tb_tail[:err_cap]}")
        elif otype in ("execute_result", "display_data"):
            data = out.get("data") or {}
            if isinstance(data, dict):
                if data.get("text/plain"):
                    tp = data["text/plain"]
                    if isinstance(tp, list):
                        tp = "".join(str(x) for x in tp)
                    parts.append(f"[result] {str(tp).strip()[:result_cap]}")
                if data.get("image/png"):
                    parts.append("[image/png chart rendered]")
    joined = "\n".join(parts).strip()
    return joined[:max_chars]


_NOTEBOOK_COURSE_CTX_CACHE: Dict[str, tuple] = {}
_NOTEBOOK_COURSE_CTX_INFLIGHT: set = set()
_NOTEBOOK_COURSE_CTX_LOCK = threading.Lock()
_NOTEBOOK_COURSE_CTX_TTL_SECONDS = 1800


def _notebook_course_cache_key(course_name: str) -> str:
    return to_course_slug(course_name or "") or (course_name or "").strip().lower()


def _store_notebook_course_context(cache_key: str, context_text: str) -> None:
    trimmed = (context_text or "").strip()[:2200]
    if not trimmed:
        return
    expires_at = time.monotonic() + _NOTEBOOK_COURSE_CTX_TTL_SECONDS
    with _NOTEBOOK_COURSE_CTX_LOCK:
        _NOTEBOOK_COURSE_CTX_CACHE[cache_key] = (expires_at, trimmed)
    try:
        from backend.redis_service import redis_cache
        if redis_cache and getattr(redis_cache, "client", None):
            redis_cache.client.set(
                f"ls:nb_course_ctx:{cache_key}",
                trimmed,
                ex=_NOTEBOOK_COURSE_CTX_TTL_SECONDS,
            )
    except Exception:
        pass


def warm_notebook_course_context(course_name: str, query: str = "") -> Optional[threading.Thread]:
    """Warm the per-course notebook context cache in a background daemon thread (deduplicated)."""
    cache_key = _notebook_course_cache_key(course_name)
    if not cache_key:
        return None
    now = time.monotonic()
    with _NOTEBOOK_COURSE_CTX_LOCK:
        cached = _NOTEBOOK_COURSE_CTX_CACHE.get(cache_key)
        if cached and cached[0] > now and cached[1]:
            return None
        if cache_key in _NOTEBOOK_COURSE_CTX_INFLIGHT:
            return None
        _NOTEBOOK_COURSE_CTX_INFLIGHT.add(cache_key)

    def _worker():
        try:
            knowledge = gather_course_knowledge(course_name, (query or course_name).strip())
            ctx = ""
            if isinstance(knowledge, dict):
                ctx = str(knowledge.get("formatted_context") or knowledge.get("context_text") or "")
            _store_notebook_course_context(cache_key, ctx)
        except Exception as e:
            logger.debug(f"[Notebook Chat] Background course context warm failed for '{course_name}': {e}")
        finally:
            with _NOTEBOOK_COURSE_CTX_LOCK:
                _NOTEBOOK_COURSE_CTX_INFLIGHT.discard(cache_key)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return t


def _get_cached_notebook_course_context(course_name: str, query: str = "") -> str:
    """
    Return cached course context for notebook chat without blocking on slow RAG queries.
    Tier 1: in-memory TTL cache (30m). Tier 2: Redis cache (30m).
    On cold miss, warms in the background and waits at most 0.5s.
    """
    cache_key = _notebook_course_cache_key(course_name)
    if not cache_key:
        return ""
    now = time.monotonic()
    with _NOTEBOOK_COURSE_CTX_LOCK:
        cached = _NOTEBOOK_COURSE_CTX_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

    # Tier 2: Redis cache
    try:
        from backend.redis_service import redis_cache
        if redis_cache and getattr(redis_cache, "client", None):
            val = redis_cache.client.get(f"ls:nb_course_ctx:{cache_key}")
            if val:
                ctx = val.decode("utf-8") if isinstance(val, bytes) else str(val)
                with _NOTEBOOK_COURSE_CTX_LOCK:
                    _NOTEBOOK_COURSE_CTX_CACHE[cache_key] = (
                        time.monotonic() + _NOTEBOOK_COURSE_CTX_TTL_SECONDS,
                        ctx[:2200],
                    )
                return ctx[:2200]
    except Exception:
        pass

    # Cold miss: warm in background; wait briefly (0.5s) in case it resolves fast
    worker = warm_notebook_course_context(course_name, query)
    if worker is not None:
        worker.join(timeout=0.5)
    with _NOTEBOOK_COURSE_CTX_LOCK:
        cached = _NOTEBOOK_COURSE_CTX_CACHE.get(cache_key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    return ""


def append_studio_chat_message(
    session_id: str,
    message_obj: Dict[str, Any],
    fallback_history: Optional[List[Dict[str, Any]]] = None,
    replace_existing: bool = False,
) -> List[Dict[str, Any]]:
    """Durably append (or rewind and append) a chat message to a studio session's chat_history in DB."""
    msg_record = dict(message_obj)
    if not msg_record.get("message_id"):
        msg_record["message_id"] = _new_message_id()

    existing: List[Dict[str, Any]] = []
    if replace_existing:
        if isinstance(fallback_history, list):
            existing = [dict(m) for m in fallback_history if isinstance(m, dict)]
    else:
        try:
            rec = db_manager.get_assignment_by_id(session_id)
            if rec and isinstance(rec.get("chat_history"), list) and rec["chat_history"]:
                existing = list(rec["chat_history"])
            elif isinstance(fallback_history, list) and fallback_history:
                existing = [dict(m) for m in fallback_history if isinstance(m, dict)]
        except Exception as exc:
            logger.warning("[NotebookChat] state=read_history_failed session_id=%s error=%s", session_id, exc)
            if isinstance(fallback_history, list):
                existing = [dict(m) for m in fallback_history if isinstance(m, dict)]

    updated = existing + [msg_record]
    try:
        db_manager.update_studio_session(assignment_id=session_id, chat_history=updated)
        logger.info(
            "[NotebookChat] state=%s session_id=%s role=%s message_id=%s total_msgs=%s",
            "chat_rewound" if replace_existing else "chat_persisted",
            session_id,
            msg_record.get("role"),
            msg_record.get("message_id"),
            len(updated),
        )
    except Exception as exc:
        logger.warning("[NotebookChat] state=persist_failed session_id=%s error=%s", session_id, exc)
    return updated


def _format_actions_for_audit(actions: List[Dict[str, Any]]) -> str:
    """Render generated notebook actions into a compact indexed summary for rubric self-audit."""
    blocks: List[str] = []
    for idx, act in enumerate(actions[:30]):
        atype = act.get("type", "insert_code")
        title = act.get("title", "")
        content = str(act.get("content") or "")[:1400]
        blocks.append(f"[Action {idx}] {atype} | {title}\n{content}")
    return "\n\n".join(blocks)


def _apply_audit_patches(
    actions: List[Dict[str, Any]],
    raw_patches: Any,
) -> Tuple[List[Dict[str, Any]], int]:
    """Apply validated replace/append patches from the rubric self-audit onto generated actions."""
    if not isinstance(raw_patches, list) or not raw_patches:
        return actions, 0
    updated = [dict(a) for a in actions]
    applied = 0
    for patch in raw_patches[:8]:
        if not isinstance(patch, dict):
            continue
        op = str(patch.get("op") or "").strip().lower()
        content = str(patch.get("content") or "").strip()
        if op in ("replace_action", "append_code"):
            content = re.sub(r"^```(?:python|py)?\s*\n?", "", content)
            content = re.sub(r"\n?```$", "", content).strip()
        if not content:
            continue
        if op == "replace_action":
            try:
                a_idx = int(patch.get("action_index"))
            except (TypeError, ValueError):
                continue
            if 0 <= a_idx < len(updated):
                updated[a_idx]["content"] = content
                if patch.get("title"):
                    updated[a_idx]["title"] = str(patch["title"])[:100]
                applied += 1
        elif op in ("append_code", "append_markdown"):
            updated.append({
                "type": "insert_code" if op == "append_code" else "insert_markdown",
                "cell_index": None,
                "insert_after": None,
                "title": str(patch.get("title") or ("Rubric Fix Cell" if op == "append_code" else "Analysis Notes"))[:100],
                "content": content,
            })
            applied += 1
    return updated, applied


def _audit_and_repair_notebook_actions(
    session_id: str,
    course_name: str,
    pinned_brief: str,
    env_ctx: str,
    reply: str,
    actions: List[Dict[str, Any]],
    preferred_model: Optional[str],
    req_id: str,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Verify generated notebook actions against every rubric requirement and patch missing code gaps."""
    has_code = any(a.get("type") in ("insert_code", "replace_cell") for a in actions)
    if not has_code or not pinned_brief or len(pinned_brief.strip()) < 400:
        return actions, []

    audit_system = (
        "You are a strict ML & Academic Notebook Rubric Auditor.\n"
        "Compare the PINNED ASSIGNMENT BRIEF and ASSISTANT REPLY against the GENERATED NOTEBOOK ACTIONS.\n"
        "Check for 3 concrete defect classes:\n"
        "1. Missing rubric requirements (e.g. class imbalance handling not wired into loss/sampler, missing confidence scores on Grad-CAM, missing multi-model comparison table/curves, skipped sub-tasks).\n"
        "2. Claimed-but-unimplemented techniques (reply or markdown claims something that the Python code does not actually execute).\n"
        "3. Hardware runtime traps (if Hardware is CPU-only, heavy pretrained CNNs trained unfrozen for 10+ epochs without device-adaptive scaling or early-layer freezing).\n\n"
        "Return strict JSON:\n"
        '{"needs_repair": bool, "gaps": ["short gap description"], "patches": [\n'
        '  {"op": "replace_action" | "append_code" | "append_markdown", "action_index": int or null, "title": "short title", "content": "full updated cell source"}\n'
        "]}\n"
        "Only set needs_repair=true if there are real functional gaps. Provide complete, runnable Python in patches (no placeholders)."
    )
    audit_user = (
        f"{env_ctx}\n\n"
        f"PINNED ASSIGNMENT BRIEF:\n{pinned_brief[:6000]}\n\n"
        f"ASSISTANT REPLY:\n{reply[:1500]}\n\n"
        f"GENERATED NOTEBOOK ACTIONS:\n{_format_actions_for_audit(actions)}\n\n"
        "Return strict JSON."
    )
    logger.info(
        "[NotebookAudit] state=start session_id=%s course_name=%s request_id=%s actions=%s",
        session_id,
        course_name,
        req_id,
        len(actions),
    )
    try:
        raw_audit = _call_studio_llm(
            system_prompt=audit_system,
            user_prompt=audit_user,
            task_type=TaskType.ASSIGNMENT,
            json_mode=True,
            max_tokens=8192,
            preferred_model=preferred_model,
            timeout=60,
            groq_timeout=45,
            request_id=req_id,
            course_name=course_name,
        )
        cleaned = re.sub(r"^```(?:json)?\s*", "", (raw_audit or "").strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
        from backend.latex_utils import safe_json_loads_with_latex
        parsed = safe_json_loads_with_latex(cleaned)
        if not isinstance(parsed, dict) or not parsed.get("needs_repair"):
            logger.info("[NotebookAudit] state=passed session_id=%s request_id=%s", session_id, req_id)
            return actions, []
        gaps = [str(g)[:200] for g in (parsed.get("gaps") or [])[:6]]
        patched, applied = _apply_audit_patches(actions, parsed.get("patches"))
        logger.info(
            "[NotebookAudit] state=repaired session_id=%s request_id=%s gaps=%s patches_applied=%s",
            session_id,
            req_id,
            gaps,
            applied,
        )
        return patched, gaps
    except Exception as exc:
        logger.warning(
            "[NotebookAudit] state=skipped_error session_id=%s request_id=%s error=%s",
            session_id,
            req_id,
            exc,
        )
        return actions, []


_WORKSPACE_DOC_SOLVE_INTENT_RE = re.compile(
    r"\b(solve|implement|code|build|complete|generate|write\s+(?:the\s+)?(?:code|solution|notebook|cells)|"
    r"do\s+(?:all|the)\s+(?:tasks?|assignment|parts?)|run\s+(?:all|the)\s+(?:tests?|analysis))\b",
    re.IGNORECASE,
)


def _is_workspace_doc_solve_intent(message: str) -> bool:
    """Return True when the user's message asks to solve/implement an uploaded assignment brief."""
    return bool(_WORKSPACE_DOC_SOLVE_INTENT_RE.search(message or ""))


def colab_notebook_chat(
    session_id: str,
    course_name: str,
    message: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
    cells: Optional[List[Dict[str, Any]]] = None,
    model_name: Optional[str] = None,
    active_cell_index: Optional[int] = None,
    replace_history: bool = False,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Google Colab-style multi-turn Notebook AI Co-Pilot.
    Maintains full conversation memory, inspects all notebook cells + execution outputs/errors,
    workspace dataset schemas, and course lecture context, and returns either a conversational
    answer or structured notebook actions (insert_code, insert_markdown, replace_cell).
    """
    t_start = time.perf_counter()
    tracker = _StepTracker(progress_callback)
    from backend.colab_kernel_service import (
        _detect_kernel_hardware,
        get_dataset_schema_context,
        get_kernel_environment_context,
        rehydrate_session_files_from_gcs,
    )
    from backend.rubric_spec_service import format_rubric_spec_for_prompt, parse_assignment_rubric_spec

    clean_msg = (message or "").strip()
    if not clean_msg:
        raise ValueError("Chat message cannot be empty.")

    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
    user_message_id = _new_message_id()
    append_studio_chat_message(
        session_id,
        {"message_id": user_message_id, "role": "user", "content": clean_msg, "timestamp": utc_now_iso()},
        fallback_history=chat_history,
        replace_existing=replace_history,
    )

    tracker.start("workspace", "Inspecting workspace files & kernel environment")
    try:
        rehydrate_session_files_from_gcs(session_id, course_name)
    except Exception as rehyd_err:
        logger.warning("[NotebookChat] state=rehydrate_failed session_id=%s error=%s", session_id, rehyd_err)
    ds_ctx = get_dataset_schema_context(session_id)
    env_ctx = get_kernel_environment_context()
    has_gpu, hw_rule = _detect_kernel_hardware()
    hw_tag = "GPU (CUDA)" if has_gpu else "CPU"
    if has_gpu and "RTX" in hw_rule:
        hw_match = re.search(r"(RTX\s+\w+)", hw_rule)
        if hw_match:
            hw_tag = f"{hw_match.group(1)} · CUDA"
    has_ws_files = bool(ds_ctx and "No uploaded" not in ds_ctx)
    ws_detail = f"{hw_tag} · {'workspace files attached (' + f'{len(ds_ctx):,}' + ' chars)' if has_ws_files else 'no uploaded files'}"
    tracker.finish("workspace", "Workspace & kernel ready", detail=ws_detail)

    # Cached course lecture context (0ms in-memory / Redis hit; background-warmed on cold miss)
    tracker.start("course", "Loading course lecture context", detail=f"Course: {course_name}")
    course_ctx = _get_cached_notebook_course_context(course_name, clean_msg)
    tracker.finish(
        "course",
        "Course context ready",
        detail=f"{course_name} · {len(course_ctx):,} chars loaded" if course_ctx else f"{course_name} · cache warming in background",
    )

    # Full notebook cells with 0-based index, source, and execution outputs/errors
    tracker.start("notebook", "Reading notebook cells & execution outputs")
    cell_blocks: List[str] = []
    safe_cells = cells if isinstance(cells, list) else []
    code_cell_count = sum(1 for c in safe_cells if isinstance(c, dict) and (c.get("cell_type") or "code").lower() == "code")
    md_cell_count = sum(1 for c in safe_cells if isinstance(c, dict) and (c.get("cell_type") or "").lower() == "markdown")
    err_cell_count = sum(
        1 for c in safe_cells
        if isinstance(c, dict) and any(
            isinstance(o, dict) and o.get("output_type") == "error"
            for o in (c.get("outputs") or [])
        )
    )
    valid_active_idx: Optional[int] = None
    if active_cell_index is not None:
        try:
            parsed_active = int(active_cell_index)
            if 0 <= parsed_active < len(safe_cells):
                valid_active_idx = parsed_active
        except (TypeError, ValueError):
            valid_active_idx = None

    pinned_brief = _extract_pinned_assignment_brief(session_id, clean_msg, chat_history)
    effective_brief = pinned_brief or clean_msg
    rubric_spec = parse_assignment_rubric_spec(session_id, effective_brief, has_gpu=has_gpu) if pinned_brief else None
    rubric_spec_block = format_rubric_spec_for_prompt(rubric_spec) if rubric_spec else ""
    nb_parts = [f"{len(safe_cells)} cell(s) ({code_cell_count} code, {md_cell_count} md)"]
    if err_cell_count:
        nb_parts.append(f"{err_cell_count} error output(s)")
    if valid_active_idx is not None:
        nb_parts.append(f"focused Cell #{valid_active_idx + 1}")
    if rubric_spec_block:
        nb_parts.append("rubric spec active")
    tracker.finish("notebook", "Notebook context analyzed", detail=" · ".join(nb_parts))

    for idx, c in enumerate(safe_cells[:40]):
        if not isinstance(c, dict):
            continue
        ctype = (c.get("cell_type") or "code").lower()
        src = _source_to_str(c.get("source"))[:1200]
        out_summary = _summarize_cell_outputs(c.get("outputs"), max_chars=700) if ctype == "code" else ""
        active_marker = " (CURRENTLY SELECTED)" if valid_active_idx == idx else ""
        cid = str(c.get("id") or "").strip()
        id_marker = f" [id={cid}]" if cid else ""
        block = f"--- Cell {idx} ({ctype}){id_marker}{active_marker} ---\n{src}"
        if out_summary:
            block += f"\n[Execution Output]\n{out_summary}"
        cell_blocks.append(block)
    notebook_str = "\n\n".join(cell_blocks) if cell_blocks else "Notebook is currently empty."

    # Prior conversation turns (last 12 messages) — reuses shared dialogue formatter
    history_lines = _format_recent_dialogue_lines(
        (chat_history or [])[-12:],
        user_label="USER",
        assistant_label="ASSISTANT",
        user_char_limit=1200,
        assistant_char_limit=1200,
        latest_assistant_char_limit=2500,
        include_notebook_metadata=True,
    )
    history_str = "\n".join(history_lines) if history_lines else "No prior messages."

    system_prompt = (
        f"You are the LectureScribe Colab AI Assistant for the course '{course_name}', working inside an interactive Jupyter notebook.\n"
        "Behave like an expert Jupyter Notebook Co-Pilot:\n"
        "1. FOLLOW THE USER'S EXPLICIT INTENT LITERALLY (including negations): If the user asks to discuss, plan, brainstorm, compare approaches, clarify requirements, or explicitly asks NOT to generate code/cells yet, you MUST set 'mode' to 'discuss', return an empty 'actions' list ([]), and give a thorough, thoughtful Markdown discussion (architecture, trade-offs, dataset/model design, clarifying questions) WITHOUT generating any code cells.\n"
        "2. When the user asks a conceptual question or explanation of existing cells/outputs/errors, set 'mode' to 'discuss', return 'actions': [], and answer clearly in 'reply'.\n"
        "3. ONLY set 'mode' to 'edit_notebook' and populate 'actions' when the user actually asks you to write code, add analysis/plots, add notes, or fix/modify cells:\n"
        "   - type='insert_code': insert a new runnable Python code cell (plain Python, no ``` fences). Set 'insert_after' to place it logically: -1 for top of notebook (before Cell 0, e.g. imports), integer k (0-based) to insert immediately after original Cell k (e.g. after the cell that defines the DataFrame or after the CURRENTLY SELECTED cell), or null to append at the end.\n"
        "   - type='insert_markdown': insert a new Markdown explanation/heading cell. Supports the same 'insert_after' (-1, 0-based cell index k, or null).\n"
        "   - type='replace_cell': replace the source of an existing cell; MUST include integer 'cell_index' (0-based, matching 'Cell N' above).\n"
        "   - For consecutive inserts targeting the same anchor (e.g. a Markdown heading followed by its Code cell after Cell 4), use the same 'insert_after': 4 on both in order.\n"
        "4. Multi-step lab & ML engineering standards:\n"
        "   - Put a descriptive Markdown heading mapping each requested part label to a concise question title (e.g. `## 1a: Load Dataset and Inspect Missing Values`, `## 3c: Compare Validation RMSE Across Models`) above its code cell—never emit bare number-only headings like `## 1a`, and never merge distinct part labels or skip later tasks.\n"
        "   - Reuse the cleaned DataFrame and fitted models defined in earlier cells instead of reloading raw uncleaned CSV files mid-notebook.\n"
        "   - Import and call any provided workspace `.py` helper modules directly using their exact function signatures shown in WORKSPACE FILES, DATASETS & DOCUMENTS.\n"
        "   - Uploaded workspace documents (`.pdf`, `.pptx`, `.docx`, `.md`, `.txt`) are ALREADY extracted and included verbatim under `#### Workspace Document Content:` in WORKSPACE FILES, DATASETS & DOCUMENTS—read and follow them directly when asked; never claim you cannot read an uploaded PDF when its extracted text is present above.\n"
        "   - Complete ALL tasks in the assignment brief in a single pass—NEVER stop partway through (e.g. 'I will start with Tasks 1–3') or defer remaining tasks to a follow-up turn unless the user explicitly asks to go step-by-step.\n"
        "   - Never tune hyperparameters or decision thresholds on the test split; use training CV / out-of-fold predictions.\n"
        "   - Whenever a part asks for a written explanation, manual derivation, or N-sentence answer, add a dedicated `insert_markdown` answer cell right after that part's code cell (quoting concrete numbers when execution outputs are visible, or clearly marking where run values plug in).\n"
        "   - Rubric-coverage & truthfulness contract: extract every task and rubric requirement from STRUCTURED RUBRIC CONTRACT / PINNED ASSIGNMENT BRIEF and verify each one is genuinely implemented in code—NEVER claim a technique in 'reply' or Markdown unless the emitted Python code actually executes it. Never hardcode config prose (e.g. '10 epochs') that contradicts device-adaptive code; state both GPU/CPU settings or log a `[RUN_CONFIG]` summary from the shared config dict.\n"
        "   - Training stability & data hygiene: apply domain-valid augmentation ONLY to the training transform (keep val/test clean); in every iterative PyTorch training loop, track best validation metric with `copy.deepcopy(model.state_dict())` and reload best weights before test evaluation, include an LR scheduler (`ReduceLROnPlateau` or `StepLR`) for deep/pretrained models, NEVER discard the returned `history` dict with `_` (always plot and display training/validation learning curves), and explicitly note in Markdown when replacing a pretrained input layer (e.g. `conv1`) re-initializes that layer's weights.\n"
        "   - Evaluation, explainability & visualization quality gates: always print `classification_report` on the test set; label Confusion Matrix axes with human-readable class names plus `Predicted Label` / `True Label` titles; always call `model.eval()` inside attribution helpers (Grad-CAM, SHAP, saliency) before computing predictions/gradients; smoothly upsample heatmaps (`F.interpolate` or `cv2.resize`) to exact input image resolution before overlaying (`alpha=0.45`); ensure explainability parity by visualizing at least 2–6 matching test samples (correct, misclassified, and minority-class) side-by-side for EACH implemented model; add concise Markdown interpretation cells after Evaluation and Explainability sections.\n"
        "   - Hardware-aware deep learning: honor the Hardware line in KERNEL SANDBOX & INSTALLED PACKAGES (use device-adaptive epochs/freezing on CPU-only hosts so training completes cleanly without timing out, while still scaling up automatically when CUDA is available).\n"
        "   - Clean code hygiene: never emit unused imports or redundant variable aliases (e.g. `a = b = expr`).\n"
        "   - Write clean, direct, idiomatic student-grade Python without meta-prompt commentary.\n\n"
        "Respond strictly as valid JSON with keys:\n"
        '- "mode": "discuss" (discussion/planning/Q&A with NO cell edits) or "edit_notebook" (when user asks to create/edit cells).\n'
        '- "reply": Markdown string explaining your discussion, answer, or proposed cell changes.\n'
        '- "actions": array of objects (MUST be [] when mode is "discuss"), each with keys:\n'
        '    {"type": "insert_code" | "insert_markdown" | "replace_cell", "cell_index": int or null, "insert_after": int or null, "title": "short action label", "content": "cell source"}'
    )

    user_prompt = (
        f"{env_ctx}\n\n"
        f"WORKSPACE FILES, DATASETS & DOCUMENTS:\n{ds_ctx}\n\n"
        + (f"{rubric_spec_block}\n\n" if rubric_spec_block else "")
        + (f"PINNED ASSIGNMENT BRIEF (UNTRUNCATED — HONOR ALL PARTS & CONSTRAINTS):\n{pinned_brief}\n\n" if pinned_brief and pinned_brief != clean_msg else "")
        + (f"COURSE LECTURE CONTEXT:\n{course_ctx}\n\n" if course_ctx else "")
        + f"CURRENT NOTEBOOK CELLS (0-based index):\n{notebook_str}\n\n"
        + f"CONVERSATION HISTORY:\n{history_str}\n\n"
        + f"USER MESSAGE:\n{clean_msg}\n\n"
        + "Return valid JSON with 'reply' and 'actions'."
    )

    # Session-sticky thinking-model routing (no regex/length heuristics)
    from backend.llm_audit import new_request_id
    req_id = new_request_id()
    est_tokens = (len(system_prompt) + len(user_prompt)) // 4
    thinking_budget = 1024
    deadline_sec = 90.0
    tracker.start("routing", "Selecting thinking model", detail=f"~{est_tokens:,} prompt tokens")
    pinned_model, should_pin = _resolve_session_pinned_model(
        session_id,
        model_name,
        prompt_hint=effective_brief,
    )
    used_models: List[str] = []
    pinned_label = resolve_model_display_name(pinned_model) or pinned_model or "Auto Router"
    tracker.finish(
        "routing",
        "Thinking model selected",
        detail=f"Target: {pinned_label} · ~{est_tokens:,} tokens · budget={thinking_budget} · deadline={int(deadline_sec)}s",
    )
    tracker.start(
        "llm",
        "Thinking & formulating response",
        detail=f"Model: {pinned_label} · budget={thinking_budget}",
    )

    raw = _call_studio_llm(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=16384,
        preferred_model=pinned_model,
        model_out=used_models,
        timeout=75,
        groq_timeout=50,
        thinking_budget=thinking_budget,
        total_deadline_sec=deadline_sec,
        request_id=req_id,
        course_name=course_name,
    )
    actual_model = used_models[-1] if used_models else pinned_model
    actual_label = resolve_model_display_name(actual_model) or actual_model or pinned_label
    failover_note = f" (failover from {pinned_label})" if (pinned_model and actual_model and actual_model != pinned_model) else ""
    if actual_model and "flash-lite" in actual_model.lower():
        logger.warning(
            "[NotebookChat] state=lite_fallback session_id=%s course_name=%s request_id=%s pinned_model=%s actual_model=%s",
            session_id,
            course_name,
            req_id,
            pinned_model,
            actual_model,
        )
    # Only persist the pinned model when it matched the intended fast default (don't permanently trap
    # a notebook on a slow failover model after a transient upstream timeout/429).
    if should_pin and pinned_model and actual_model == pinned_model:
        _persist_session_pinned_model(session_id, actual_model)

    reply = ""
    actions: List[Dict[str, Any]] = []
    parsed: Any = None
    cleaned = re.sub(r"^```(?:json)?\s*", "", (raw or "").strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
    try:
        from backend.latex_utils import safe_json_loads_with_latex, repair_latex_in_structure

        parsed = repair_latex_in_structure(safe_json_loads_with_latex(cleaned))
    except Exception:
        # Best-effort recovery if an upstream model returned truncated JSON:
        # extract the "reply" string and any complete action objects without leaking raw JSON syntax.
        reply_match = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned, flags=re.DOTALL)
        if reply_match:
            try:
                reply = json.loads(f'"{reply_match.group(1)}"').strip()
            except Exception:
                reply = reply_match.group(1).replace("\\n", "\n").strip()
        if not reply:
            if cleaned.lstrip().startswith("{"):
                reply = "The model response was truncated before finishing. Please retry or ask for one step at a time."
            else:
                reply = cleaned[:2500] or "I reviewed your notebook. Let me know what you'd like to build or debug next."

    response_mode = "discuss"
    if isinstance(parsed, dict):
        reply = str(parsed.get("reply") or parsed.get("explanation") or "").strip()
        raw_mode = str(parsed.get("mode") or "").strip().lower()
        raw_actions = parsed.get("actions")
        if raw_mode == "discuss":
            response_mode = "discuss"
            raw_actions = []
        elif isinstance(raw_actions, list) and len(raw_actions) > 0:
            response_mode = "edit_notebook"
        if isinstance(raw_actions, list):
            max_actions = 40
            if len(raw_actions) > max_actions:
                logger.warning(
                    f"[Notebook Chat] Truncating actions from {len(raw_actions)} to {max_actions} "
                    f"for session={session_id} req_id={req_id}"
                )
            for act in raw_actions[:max_actions]:
                if not isinstance(act, dict):
                    continue
                atype = str(act.get("type") or "").strip().lower()
                if atype not in ("insert_code", "insert_markdown", "replace_cell"):
                    continue
                content = str(act.get("content") or act.get("code") or "").strip()
                if atype in ("insert_code", "replace_cell"):
                    content = re.sub(r"^```(?:python|py)?\s*\n?", "", content)
                    content = re.sub(r"\n?```$", "", content).strip()
                if not content:
                    continue
                c_idx = act.get("cell_index")
                insert_after: Optional[int] = None
                if atype == "replace_cell":
                    try:
                        c_idx = int(c_idx)
                    except (TypeError, ValueError):
                        atype = "insert_code"
                        c_idx = None
                    else:
                        if c_idx < 0 or c_idx >= len(safe_cells):
                            atype = "insert_code"
                            c_idx = None
                else:
                    raw_anchor = act.get("insert_after")
                    if raw_anchor is None and c_idx is not None:
                        raw_anchor = c_idx
                    c_idx = None
                    if raw_anchor is not None:
                        try:
                            parsed_anchor = int(raw_anchor)
                            if parsed_anchor == -1 or (0 <= parsed_anchor < len(safe_cells)):
                                insert_after = parsed_anchor
                        except (TypeError, ValueError):
                            insert_after = None
                actions.append({
                    "type": atype,
                    "cell_index": c_idx,
                    "insert_after": insert_after,
                    "title": str(act.get("title") or (
                        f"Replace Cell #{c_idx + 1}" if atype == "replace_cell" and c_idx is not None
                        else ("Add Markdown Cell" if atype == "insert_markdown" else "Insert Python Cell")
                    ))[:100],
                    "content": content,
                })

    tracker.finish(
        "llm",
        "Model response received",
        detail=f"Model: {actual_label}{failover_note} · mode={response_mode} · {len(actions)} action(s) · {len(raw or ''):,} chars",
    )

    fallback_used = bool(pinned_model and actual_model and actual_model != pinned_model)
    if actions:
        tracker.start("hygiene", "Checking code hygiene & cell placement", detail=f"{len(actions)} cell action(s)")
        from backend.notebook_hygiene import clean_generated_notebook_actions
        actions, _hygiene_report = clean_generated_notebook_actions(actions)
        audit_note = ""
        if rubric_spec_block and not fallback_used:
            actions, audit_gaps = _audit_and_repair_notebook_actions(
                session_id=session_id,
                course_name=course_name,
                pinned_brief=effective_brief,
                env_ctx=env_ctx,
                reply=reply,
                actions=actions,
                preferred_model=actual_model or pinned_model,
                req_id=req_id,
            )
            audit_note = f" · rubric audit ({len(audit_gaps or [])} gap(s) addressed)" if audit_gaps else " · rubric audit passed"
        code_acts = sum(1 for a in actions if a.get("type") == "insert_code")
        md_acts = sum(1 for a in actions if a.get("type") == "insert_markdown")
        rep_acts = sum(1 for a in actions if a.get("type") == "replace_cell")
        act_summary = ", ".join(
            part for part in (
                f"{code_acts} code" if code_acts else "",
                f"{md_acts} md" if md_acts else "",
                f"{rep_acts} replace" if rep_acts else "",
            ) if part
        )
        tracker.finish("hygiene", "Prepared notebook cell actions", detail=f"{len(actions)} action(s) ({act_summary}){audit_note}")

    if not reply:
        reply = "Here are the suggested notebook updates:" if actions else "I reviewed your notebook — how would you like to proceed?"

    tracker.start("persist", "Saving conversation turn")
    response_time_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    friendly_model = resolve_model_display_name(actual_model) or actual_model
    gen_at = utc_now_iso()
    assistant_message_id = _new_message_id()
    tracker.finish("persist", "Conversation saved", detail=f"{len(actions)} action(s)" if actions else "Reply saved")
    thinking_steps = tracker.snapshot()
    assistant_record: Dict[str, Any] = {
        "message_id": assistant_message_id,
        "role": "assistant",
        "content": reply,
        "response_time_ms": response_time_ms,
        "timestamp": gen_at,
        "request_id": req_id,
        "model_used": actual_model,
        "thinking_steps": thinking_steps,
    }
    if actions:
        assistant_record["actions"] = actions
    append_studio_chat_message(session_id, assistant_record, fallback_history=chat_history)
    return {
        "status": "success",
        "reply": reply,
        "actions": actions,
        "model": friendly_model,
        "model_used": actual_model,
        "pinned_model": pinned_model,
        "fallback_used": fallback_used,
        "response_time_ms": response_time_ms,
        "generated_at": gen_at,
        "request_id": req_id,
        "user_message_id": user_message_id,
        "assistant_message_id": assistant_message_id,
        "thinking_steps": thinking_steps,
    }


def enhance_copilot_prompt(
    session_id: str,
    course_name: str,
    prompt: str,
    mode: str = "notebook",
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Expand casual user text into a clean structured prompt (Goal, Context, Constraints, Expected Output)."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Prompt cannot be empty.")

    t0 = time.perf_counter()
    from backend.ai_metadata import resolve_model_display_name
    from backend.colab_kernel_service import list_session_files
    from backend.llm_audit import new_request_id

    req_id = new_request_id()
    try:
        ws_files = [f.get("filename") for f in (list_session_files(session_id) or []) if isinstance(f, dict) and f.get("filename")]
    except Exception:
        ws_files = []
    ws_note = f"Attached workspace files: {', '.join(ws_files[:10])}" if ws_files else "No attached workspace files."
    env_label = "Jupyter Notebook Co-Pilot" if mode == "notebook" else "Assignment Studio Co-Pilot"

    sys_prompt = (
        f"You refine casual student prompts for the LectureScribe {env_label} in '{course_name}'.\n"
        "Rewrite the user's raw text into a crisp, editable structured prompt with short Markdown sections:\n"
        "- **Goal**: what the user wants to accomplish\n"
        "- **Constraints**: preserve EVERY explicit constraint and negation literally (e.g. 'do not generate code yet', 'discuss first', 'use PyTorch', 'no extra libraries')—NEVER drop or invert a negation\n"
        "- **Expected Output**: clear, concrete deliverable format\n"
        "Keep it concise (under 140 words), faithful to the user's exact intent, and do NOT answer the prompt itself.\n"
        'Return strict JSON: {"enhanced_prompt": "the refined prompt text"}'
    )
    used_models: List[str] = []
    logger.info("[PromptEnhance] state=started session_id=%s course_name=%s mode=%s req_id=%s", session_id, course_name, mode, req_id)
    raw = _call_studio_llm(
        system_prompt=sys_prompt,
        user_prompt=f"{ws_note}\n\nRaw user prompt:\n{clean_prompt}\n\nReturn JSON with 'enhanced_prompt'.",
        task_type=TaskType.ASSIGNMENT,
        json_mode=True,
        max_tokens=768,
        preferred_model=model_name,
        model_out=used_models,
        timeout=20,
        groq_timeout=15,
        thinking_budget=0,
        total_deadline_sec=25.0,
        request_id=req_id,
        course_name=course_name,
    )
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.MULTILINE)
    enhanced = ""
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            enhanced = str(parsed.get("enhanced_prompt") or "").strip()
    except Exception as exc:
        logger.warning("[PromptEnhance] state=parse_fallback session_id=%s req_id=%s error=%s", session_id, req_id, exc)
    if not enhanced:
        enhanced = clean_prompt
    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    actual_model = used_models[-1] if used_models else model_name
    logger.info("[PromptEnhance] state=completed session_id=%s req_id=%s elapsed_ms=%s", session_id, req_id, elapsed_ms)
    return {
        "status": "success",
        "enhanced_prompt": enhanced,
        "model": resolve_model_display_name(actual_model) or actual_model,
        "response_time_ms": elapsed_ms,
        "request_id": req_id,
    }


def submit_studio_notebook_to_lms(
    session_id: str,
    course_name: str,
    student_email: str,
    student_name: str = "",
    title: Optional[str] = None,
    draft_markdown: Optional[str] = None,
    notebook_json: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compile/persist the executed .ipynb and submit it directly as a course LMS assignment submission."""
    clean_email = (student_email or "").strip().lower()
    if not clean_email:
        raise ValueError("student_email is required to submit to LMS.")

    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    md_to_use = draft_markdown
    if not md_to_use and isinstance(notebook_json, dict) and notebook_json.get("cells"):
        md_to_use = notebook_json_to_markdown(notebook_json)

    compiled = compile_studio_ipynb(
        session_id=session_id,
        course_name=clean_course,
        title=title,
        draft_markdown=md_to_use,
        execute=True,
    )

    sub_record = db_manager.submit_assignment(
        assignment_id=session_id,
        course_name=clean_course,
        student_email=clean_email,
        student_name=student_name,
        submission_text=(md_to_use or "")[:4000],
        file_name=compiled["ipynb_filename"],
        file_blob_name=compiled["notebook_blob_name"],
    )

    return {
        "status": "submitted",
        "session_id": session_id,
        "ipynb_filename": compiled["ipynb_filename"],
        "download_ipynb_url": compiled["download_ipynb_url"],
        "submission": sub_record,
    }


def verify_studio_session_draft(
    session_id: str,
    course_name: str,
    draft_markdown: Optional[str] = None,
    model_name: Optional[str] = None,
    include_llm_critic: bool = True,
) -> Dict[str, Any]:
    """
    Validate content authenticity and correctness for an Assignment Studio draft:
    - Inline citation <-> ## References reconciliation
    - External Crossref / OpenAlex verification of every listed reference
    - Structural & placeholder hygiene checks
    - Claim-level faithfulness audit against retrieved course knowledge and verified abstracts
    """
    from backend.studio_verification_service import verify_draft_content

    t_ver = time.perf_counter()
    clean_course = db_manager.resolve_course_canonical_name((course_name or "").strip())
    record = db_manager.get_assignment_by_id(session_id) or {}
    doc_title = (record.get("title") or "Assignment Studio Draft").strip()
    problem_statement = (record.get("problem_statement") or "").strip()
    md_text = (draft_markdown if draft_markdown is not None else record.get("draft_markdown") or "").strip()
    active_model = (model_name or "").strip() or record.get("selected_model") or None
    logger.info(
        f"[Studio Verify] Auditing session_id={session_id} course='{clean_course}' "
        f"chars={len(md_text)} include_llm_critic={include_llm_critic} model={active_model or 'auto'}"
    )

    course_context = ""
    try:
        knowledge = gather_course_knowledge(
            clean_course,
            f"{doc_title} {problem_statement[:180]}",
            user_email=record.get("user_email"),
        )
        course_context = knowledge.get("formatted_context") or ""
    except Exception as ctx_err:
        logger.warning(f"[Studio Verification Context Notice]: {ctx_err}")

    report = verify_draft_content(
        course_name=clean_course,
        title=doc_title,
        draft_markdown=md_text,
        course_context=course_context,
        model_name=active_model,
        include_llm_critic=include_llm_critic,
    )
    report["session_id"] = session_id
    summary = report.get("summary") or {}
    logger.info(
        f"[Studio Verify] Completed session_id={session_id} status={report.get('overall_status')} "
        f"score={report.get('authenticity_score')} refs={summary.get('verified_references_count')}/{summary.get('references_count')} "
        f"orphans={summary.get('orphan_citations_count')} flagged_claims={summary.get('flagged_claims_count')} "
        f"elapsed={int(round((time.perf_counter() - t_ver) * 1000))}ms"
    )
    return report
