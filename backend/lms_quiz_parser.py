"""
Moodle / LMS Quiz HTML Parser
-----------------------------
Zero-dependency standard-library HTML parser (`html.parser`) that extracts
structured questions, options, student selections, correct answers, and attempt
metadata from Moodle quiz review HTML pages (e.g., BAZ / Boost themes).

Imported quizzes are tagged with `source: "original_lms"` and
`is_original_lms: True` so they are distinguished from AI-generated quizzes
and can serve as pattern/style exemplars for future AI quiz generation.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import re
import time
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse


def _clean_text(text: str) -> str:
    """Normalize whitespace, strip MS Word artifacts, and unescape HTML entities."""
    if not text:
        return ""
    s = html_lib.unescape(text)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_compare(text: str) -> str:
    """Normalized key for matching option text against Moodle's `.rightanswer` text."""
    return re.sub(r"[^a-z0-9]+", " ", _clean_text(text).lower()).strip()


def _classes_of(attrs: Dict[str, str]) -> set:
    return set((attrs.get("class") or "").split())


class _MoodleQuizParser(HTMLParser):
    """Stateful single-pass parser for Moodle `mod/quiz/review.php` pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._depth = 0

        # Page-level metadata
        self.canonical_url: str = ""
        self.page_title: str = ""
        self.quiz_title: str = ""
        self.course_name: str = ""
        self.summary_info: Dict[str, str] = {}

        # Tracking regions by (tag, start_depth)
        self._in_title_depth: Optional[int] = None
        self._in_h1_quiz_title_depth: Optional[int] = None
        self._in_crumb_depth: Optional[int] = None
        self._in_crumb_a_depth: Optional[int] = None
        self._in_mnav_course_depth: Optional[int] = None

        self._in_infobox_depth: Optional[int] = None
        self._in_infobox_title_depth: Optional[int] = None
        self._in_infobox_val_depth: Optional[int] = None
        self._cur_infobox_key: List[str] = []
        self._cur_infobox_val: List[str] = []

        # Question state
        self.questions: List[Dict[str, Any]] = []
        self._q_depth: Optional[int] = None
        self._cur_q: Optional[Dict[str, Any]] = None

        self._qno_depth: Optional[int] = None
        self._state_depth: Optional[int] = None
        self._grade_depth: Optional[int] = None
        self._qtext_depth: Optional[int] = None
        self._answer_depth: Optional[int] = None
        self._opt_depth: Optional[int] = None
        self._cur_opt: Optional[Dict[str, Any]] = None
        self._answernumber_depth: Optional[int] = None
        self._rightanswer_depth: Optional[int] = None
        self._skip_depth: Optional[int] = None

    def handle_starttag(self, tag: str, attrs_list: List[Tuple[str, Optional[str]]]) -> None:
        self._depth += 1
        tag_l = tag.lower()
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs_list}
        classes = _classes_of(attrs)

        # Skip script/style/svg/noscript content completely
        if tag_l in ("script", "style", "svg", "noscript") and self._skip_depth is None:
            self._skip_depth = self._depth
            return
        if self._skip_depth is not None:
            return

        # Canonical URL
        if tag_l == "link" and attrs.get("rel", "").lower() == "canonical" and attrs.get("href"):
            self.canonical_url = attrs["href"].strip()
            return

        # <title>
        if tag_l == "title" and self._in_title_depth is None:
            self._in_title_depth = self._depth
            return

        # Quiz title header
        if tag_l == "h1" and "sa-qah-title" in classes and self._in_h1_quiz_title_depth is None:
            self._in_h1_quiz_title_depth = self._depth
            return

        # Breadcrumb course name
        if tag_l == "nav" and "ba-crumb" in classes and self._in_crumb_depth is None:
            self._in_crumb_depth = self._depth
            return
        if self._in_crumb_depth is not None and tag_l == "a" and not self.course_name and self._in_crumb_a_depth is None:
            self._in_crumb_a_depth = self._depth
            return
        if tag_l == "a" and "ba-mnav-course" in classes and not self.course_name and self._in_mnav_course_depth is None:
            self._in_mnav_course_depth = self._depth
            return

        # Attempt summary infoboxes
        if "rui-infobox" in classes and self._in_infobox_depth is None:
            self._in_infobox_depth = self._depth
            self._cur_infobox_key = []
            self._cur_infobox_val = []
            return
        if self._in_infobox_depth is not None:
            if "rui-infobox-title" in classes and self._in_infobox_title_depth is None:
                self._in_infobox_title_depth = self._depth
                return
            if any(c.startswith("rui-infobox-content") for c in classes) and self._in_infobox_val_depth is None:
                self._in_infobox_val_depth = self._depth
                return

        # Question container: <div id="question-..." class="que multichoice ...">
        if tag_l == "div" and "que" in classes and self._q_depth is None:
            qid_attr = attrs.get("id", "")
            slot_match = re.search(r"-(\d+)$", qid_attr)
            slot_num = int(slot_match.group(1)) if slot_match else (len(self.questions) + 1)
            self._q_depth = self._depth
            self._cur_q = {
                "slot": slot_num,
                "qno_parts": [],
                "state_parts": [],
                "grade_parts": [],
                "qtext_parts": [],
                "options": [],
                "rightanswer_parts": [],
                "qtype": "multichoice" if "multichoice" in classes else ("truefalse" if "truefalse" in classes else "other"),
                "is_correct": "correct" in classes and "incorrect" not in classes,
            }
            return

        if self._cur_q is None:
            return

        # Inside a question
        if ("rui-qno" in classes or "qno" in classes) and self._qno_depth is None:
            self._qno_depth = self._depth
            return
        if "state" in classes and self._state_depth is None and self._qtext_depth is None and self._answer_depth is None:
            self._state_depth = self._depth
            return
        if "grade" in classes and self._grade_depth is None and self._qtext_depth is None and self._answer_depth is None:
            self._grade_depth = self._depth
            return
        if "qtext" in classes and self._qtext_depth is None:
            self._qtext_depth = self._depth
            return
        if "answer" in classes and self._answer_depth is None:
            self._answer_depth = self._depth
            return

        if self._answer_depth is not None:
            if tag_l == "div" and ("r0" in classes or "r1" in classes) and self._opt_depth is None:
                self._opt_depth = self._depth
                self._cur_opt = {
                    "text_parts": [],
                    "checked": False,
                    "marked_correct": "correct" in classes and "incorrect" not in classes,
                    "marked_incorrect": "incorrect" in classes,
                }
                return
            if self._cur_opt is not None:
                if tag_l == "input":
                    if "checked" in attrs:
                        self._cur_opt["checked"] = True
                    return
                if "answernumber" in classes and self._answernumber_depth is None:
                    self._answernumber_depth = self._depth
                    return

        if "rightanswer" in classes and self._rightanswer_depth is None:
            self._rightanswer_depth = self._depth
            return

    def handle_startendtag(self, tag: str, attrs_list: List[Tuple[str, Optional[str]]]) -> None:
        # Handle self-closing tags like <input ... /> and <link ... />
        self.handle_starttag(tag, attrs_list)
        self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self._skip_depth is not None or not data:
            return

        if self._in_title_depth is not None:
            self.page_title += data
        if self._in_h1_quiz_title_depth is not None:
            self.quiz_title += data
        if self._in_crumb_a_depth is not None:
            self.course_name += data
        if self._in_mnav_course_depth is not None:
            self.course_name += data

        if self._in_infobox_title_depth is not None:
            self._cur_infobox_key.append(data)
        if self._in_infobox_val_depth is not None:
            self._cur_infobox_val.append(data)

        if self._cur_q is None:
            return

        if self._qno_depth is not None:
            self._cur_q["qno_parts"].append(data)
        elif self._state_depth is not None:
            self._cur_q["state_parts"].append(data)
        elif self._grade_depth is not None:
            self._cur_q["grade_parts"].append(data)
        elif self._qtext_depth is not None:
            self._cur_q["qtext_parts"].append(data)
        elif self._cur_opt is not None and self._answernumber_depth is None:
            self._cur_opt["text_parts"].append(data)
        elif self._rightanswer_depth is not None:
            self._cur_q["rightanswer_parts"].append(data)

    def handle_endtag(self, tag: str) -> None:
        cur_depth = self._depth
        self._depth = max(0, self._depth - 1)

        if self._skip_depth is not None:
            if cur_depth == self._skip_depth:
                self._skip_depth = None
            return

        if self._in_title_depth == cur_depth:
            self._in_title_depth = None
        if self._in_h1_quiz_title_depth == cur_depth:
            self._in_h1_quiz_title_depth = None
        if self._in_crumb_a_depth == cur_depth:
            self._in_crumb_a_depth = None
            self.course_name = _clean_text(self.course_name)
        if self._in_crumb_depth == cur_depth:
            self._in_crumb_depth = None
        if self._in_mnav_course_depth == cur_depth:
            self._in_mnav_course_depth = None
            self.course_name = _clean_text(self.course_name)

        if self._in_infobox_title_depth == cur_depth:
            self._in_infobox_title_depth = None
        if self._in_infobox_val_depth == cur_depth:
            self._in_infobox_val_depth = None
        if self._in_infobox_depth == cur_depth:
            k = _clean_text("".join(self._cur_infobox_key)).lower()
            v = _clean_text("".join(self._cur_infobox_val))
            if k and v:
                self.summary_info[k] = v
            self._in_infobox_depth = None

        if self._answernumber_depth == cur_depth:
            self._answernumber_depth = None
        if self._opt_depth == cur_depth:
            if self._cur_q is not None and self._cur_opt is not None:
                opt_text = _clean_text("".join(self._cur_opt["text_parts"]))
                if opt_text:
                    self._cur_q["options"].append({
                        "text": opt_text,
                        "checked": self._cur_opt["checked"],
                        "marked_correct": self._cur_opt["marked_correct"],
                        "marked_incorrect": self._cur_opt["marked_incorrect"],
                    })
            self._opt_depth = None
            self._cur_opt = None
        if self._answer_depth == cur_depth:
            self._answer_depth = None
        if self._qno_depth == cur_depth:
            self._qno_depth = None
        if self._state_depth == cur_depth:
            self._state_depth = None
        if self._grade_depth == cur_depth:
            self._grade_depth = None
        if self._qtext_depth == cur_depth:
            self._qtext_depth = None
        if self._rightanswer_depth == cur_depth:
            self._rightanswer_depth = None
        if self._q_depth == cur_depth:
            if self._cur_q is not None:
                self.questions.append(self._cur_q)
            self._q_depth = None
            self._cur_q = None


def _resolve_correct_index(options: List[Dict[str, Any]], right_answer_raw: str) -> int:
    """Resolve the 0-based index of the correct option from `.rightanswer` or option CSS classes."""
    # Strip Moodle prefix like "The correct answer is: " or "The correct answer is '"
    cleaned_ra = _clean_text(right_answer_raw)
    cleaned_ra = re.sub(r"^the\s+correct\s+answer\s+is\s*:?\s*", "", cleaned_ra, flags=re.IGNORECASE).strip()
    cleaned_ra = cleaned_ra.strip("'\"")

    if cleaned_ra:
        ra_norm = _norm_compare(cleaned_ra)
        # 1. Exact normalized match
        for idx, opt in enumerate(options):
            if _norm_compare(opt["text"]) == ra_norm:
                return idx
        # 2. Substring fallback
        for idx, opt in enumerate(options):
            opt_norm = _norm_compare(opt["text"])
            if opt_norm and (opt_norm in ra_norm or ra_norm in opt_norm):
                return idx

    # 3. Fallback to option div marked `.correct`
    for idx, opt in enumerate(options):
        if opt.get("marked_correct"):
            return idx

    return 0


def parse_moodle_quiz_html(
    html_content: str,
    course_name_override: Optional[str] = None,
    quiz_title_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Parse a Moodle quiz review HTML page into LectureScribe's normalized `CourseQuiz`
    schema, tagged with `source: "original_lms"` and `is_original_lms: True`.
    """
    if not html_content or not html_content.strip():
        raise ValueError("HTML content is empty.")

    parser = _MoodleQuizParser()
    parser.feed(html_content)
    parser.close()

    # Resolve quiz title
    detected_quiz_title = _clean_text(parser.quiz_title)
    if not detected_quiz_title and parser.page_title:
        detected_quiz_title = _clean_text(parser.page_title.split(":")[0].split("|")[0])
    quiz_title = _clean_text(quiz_title_override or "") or detected_quiz_title or "Imported LMS Quiz"

    # Resolve course name
    detected_course = _clean_text(parser.course_name)
    course_name = _clean_text(course_name_override or "") or detected_course or "Course"

    # Extract attempt & cmid from canonical URL
    attempt_id = ""
    cmid = ""
    if parser.canonical_url:
        try:
            qs = parse_qs(urlparse(parser.canonical_url).query)
            attempt_id = (qs.get("attempt") or [""])[0].strip()
            cmid = (qs.get("cmid") or [""])[0].strip()
        except Exception:
            pass

    normalized_questions: List[Dict[str, Any]] = []
    imported_answers: Dict[str, int] = {}
    score_count = 0

    for idx, raw_q in enumerate(parser.questions):
        qtext = _clean_text("".join(raw_q.get("qtext_parts") or []))
        opts = raw_q.get("options") or []
        if not qtext or len(opts) < 2:
            continue

        qno_str = _clean_text("".join(raw_q.get("qno_parts") or []))
        try:
            q_id = int(qno_str) if qno_str.isdigit() else (idx + 1)
        except Exception:
            q_id = idx + 1

        right_answer_raw = _clean_text("".join(raw_q.get("rightanswer_parts") or []))
        correct_index = _resolve_correct_index(opts, right_answer_raw)
        correct_text = opts[correct_index]["text"] if 0 <= correct_index < len(opts) else ""

        selected_idx: Optional[int] = None
        for o_idx, opt in enumerate(opts):
            if opt.get("checked"):
                selected_idx = o_idx
                break

        if selected_idx is not None:
            imported_answers[str(q_id)] = selected_idx
            if selected_idx == correct_index:
                score_count += 1

        state_text = _clean_text("".join(raw_q.get("state_parts") or ""))
        grade_text = _clean_text("".join(raw_q.get("grade_parts") or ""))

        normalized_questions.append({
            "id": q_id,
            "question": qtext,
            "options": [o["text"] for o in opts],
            "correct_index": correct_index,
            "explanation": f"Official {quiz_title} (Original LMS) answer: {correct_text}." if correct_text else "",
            "lecture_title": f"{quiz_title} (Original LMS)",
            "lms_state": state_text,
            "lms_grade": grade_text,
        })

    if not normalized_questions:
        raise ValueError(
            "No multiple-choice questions were found in the provided HTML. "
            "Make sure you copied the full page source from a Moodle quiz review page."
        )

    # Deterministic quiz_id for idempotent re-imports
    if attempt_id and cmid:
        quiz_id = f"lms_attempt_{attempt_id}_cmid_{cmid}"
    elif attempt_id:
        quiz_id = f"lms_attempt_{attempt_id}"
    else:
        sig_basis = quiz_title + "|" + "|".join(q["question"] for q in normalized_questions[:3])
        digest = hashlib.sha256(sig_basis.encode("utf-8")).hexdigest()[:12]
        quiz_id = f"lms_import_{digest}"

    lms_meta = {
        "attempt_id": attempt_id,
        "cmid": cmid,
        "url": parser.canonical_url,
        "status": parser.summary_info.get("status", ""),
        "started_at": parser.summary_info.get("started", ""),
        "completed_at": parser.summary_info.get("completed", ""),
        "duration": parser.summary_info.get("duration", ""),
        "grade": parser.summary_info.get("grade", ""),
        "detected_course_name": detected_course,
        "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    quiz_data = {
        "quiz_id": quiz_id,
        "quiz_title": quiz_title,
        "course_name": course_name,
        "source": "original_lms",
        "is_original_lms": True,
        "source_label": "Original LMS",
        "lms_meta": lms_meta,
        "questions": normalized_questions,
    }

    return {
        "quiz_id": quiz_id,
        "quiz_title": quiz_title,
        "course_name": course_name,
        "source": "original_lms",
        "is_original_lms": True,
        "source_label": "Original LMS",
        "lms_meta": lms_meta,
        "question_count": len(normalized_questions),
        "score": score_count,
        "imported_answers": imported_answers,
        "quiz_data": quiz_data,
    }


def _tokenize_stem(text: str) -> set:
    """Lowercase alphanumeric content tokens (length >= 3) for novelty comparison."""
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "what", "which",
        "are", "used", "following", "not", "does", "stand", "when", "how",
        "into", "between", "about", "can", "most", "primarily", "commonly",
    }
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) >= 3 and t not in stop}


def build_lms_style_blueprint(
    reference_quizzes: List[Dict[str, Any]],
    max_exemplars: int = 8,
) -> Dict[str, Any]:
    """
    Analyze one or more Original LMS quizzes and produce a compact Professor Exam Blueprint
    (style metrics + diverse few-shot exemplars + existing stem exclusion list) for
    pattern-matched AI quiz generation.
    """
    all_questions: List[Dict[str, Any]] = []
    ref_titles: List[str] = []
    ref_ids: List[str] = []

    for rq in reference_quizzes or []:
        if not isinstance(rq, dict):
            continue
        qjson = rq.get("quiz_json") if isinstance(rq.get("quiz_json"), dict) else rq
        qs = qjson.get("questions") or []
        if not qs:
            continue
        title = str(qjson.get("quiz_title") or rq.get("quiz_title") or "Original LMS Quiz").strip()
        qid = str(qjson.get("quiz_id") or rq.get("quiz_id") or "").strip()
        if title and title not in ref_titles:
            ref_titles.append(title)
        if qid and qid not in ref_ids:
            ref_ids.append(qid)
        for q in qs:
            if isinstance(q, dict) and str(q.get("question") or "").strip():
                all_questions.append(q)

    if not all_questions:
        return {}

    n = len(all_questions)
    stem_word_counts = [len(str(q.get("question") or "").split()) for q in all_questions]
    opt_word_counts: List[int] = []
    opt_counts: List[int] = []
    fill_blank_cnt = 0
    negative_cnt = 0
    acronym_cnt = 0
    none_of_given_cnt = 0

    for q in all_questions:
        stem = str(q.get("question") or "")
        opts = q.get("options") or []
        opt_counts.append(len(opts))
        for o in opts:
            o_str = str(o or "")
            opt_word_counts.append(len(o_str.split()))
            if re.search(r"\bnone\s+of\s+the\b", o_str, flags=re.IGNORECASE):
                none_of_given_cnt += 1
        if re.search(r"_{3,}|-{4,}", stem):
            fill_blank_cnt += 1
        if re.search(r"\b(?:not|except|least|incorrect)\b", stem, flags=re.IGNORECASE):
            negative_cnt += 1
        if re.search(r"\b(?:stand\s+for|acronym|abbreviation)\b", stem, flags=re.IGNORECASE):
            acronym_cnt += 1

    avg_stem_words = round(sum(stem_word_counts) / max(1, n), 1)
    avg_opt_words = round(sum(opt_word_counts) / max(1, len(opt_word_counts)), 1)
    typical_opts = round(sum(opt_counts) / max(1, len(opt_counts))) or 4

    # Sample evenly spaced exemplars across the quiz for maximum topical/stylistic diversity
    if n <= max_exemplars:
        exemplars = list(all_questions)
    else:
        step = n / float(max_exemplars)
        exemplars = [all_questions[min(n - 1, int(i * step))] for i in range(max_exemplars)]

    exemplar_lines: List[str] = []
    for idx, ex in enumerate(exemplars, start=1):
        opts = ex.get("options") or []
        c_idx = ex.get("correct_index", 0)
        opts_fmt = " | ".join(
            f"{chr(65 + oi)}) {o}" + (" [CORRECT]" if oi == c_idx else "")
            for oi, o in enumerate(opts[:4])
        )
        exemplar_lines.append(f"  {idx}. Q: {ex.get('question')}\n     Options: {opts_fmt}")

    exclusion_stems = [str(q.get("question") or "").strip() for q in all_questions][:40]
    exclusion_block = "\n".join(f"  - {s}" for s in exclusion_stems)

    archetypes = ["direct conceptual/factual recall"]
    if fill_blank_cnt > 0:
        archetypes.append(f"fill-in-the-blank stems ({fill_blank_cnt}/{n})")
    if negative_cnt > 0:
        archetypes.append(f"exclusion/NOT stems ({negative_cnt}/{n})")
    if acronym_cnt > 0:
        archetypes.append(f"acronym/terminology checks ({acronym_cnt}/{n})")
    if none_of_given_cnt > 0:
        archetypes.append("occasional 'None of the given' distractor")

    ref_label = ", ".join(ref_titles) if ref_titles else "Original LMS Quiz"
    prompt_instructions = (
        f"\n=== PROFESSOR EXAM STYLE BLUEPRINT (MODELED ON ORIGINAL LMS: {ref_label}) ===\n"
        f"- Mirror the exact academic tone, conciseness, and difficulty of the professor's Original LMS quiz.\n"
        f"- Target question stem length: ~{avg_stem_words} words (crisp, exam-ready, no unnecessary fluff).\n"
        f"- Target option length: ~{avg_opt_words} words per option, {typical_opts} options per question.\n"
        f"- Observed question archetypes: {', '.join(archetypes)}.\n"
        f"- Representative Original LMS Exemplars (MATCH THIS STYLE & DIFFICULTY):\n"
        + "\n".join(exemplar_lines)
        + "\n- STRICT NOVELTY RULE: Do NOT repeat, copy, or lightly paraphrase any of these existing LMS questions below — create brand-new questions from the course lecture content in the exact same style:\n"
        + exclusion_block
        + "\n=== END EXAM STYLE BLUEPRINT ===\n"
    )

    return {
        "reference_quiz_ids": ref_ids,
        "reference_quiz_titles": ref_titles,
        "reference_label": ref_label,
        "total_reference_questions": n,
        "avg_stem_words": avg_stem_words,
        "avg_option_words": avg_opt_words,
        "typical_option_count": typical_opts,
        "archetypes": archetypes,
        "reference_questions": all_questions,
        "prompt_instructions": prompt_instructions,
    }


def filter_duplicate_lms_questions(
    generated_questions: List[Dict[str, Any]],
    reference_questions: List[Dict[str, Any]],
    threshold: float = 0.72,
) -> List[Dict[str, Any]]:
    """
    Filter out generated questions whose stems have high token-Jaccard overlap
    with any Original LMS reference question, preventing accidental clones.
    """
    if not generated_questions or not reference_questions:
        return list(generated_questions or [])

    ref_token_sets = [_tokenize_stem(str(rq.get("question") or "")) for rq in reference_questions]
    ref_norms = {_norm_compare(str(rq.get("question") or "")) for rq in reference_questions if rq.get("question")}

    kept: List[Dict[str, Any]] = []
    for gq in generated_questions:
        stem = str(gq.get("question") or "").strip()
        if not stem:
            continue
        if _norm_compare(stem) in ref_norms:
            continue
        g_tokens = _tokenize_stem(stem)
        is_clone = False
        if g_tokens:
            for r_tokens in ref_token_sets:
                if not r_tokens:
                    continue
                inter = len(g_tokens & r_tokens)
                union = len(g_tokens | r_tokens)
                if union > 0 and (inter / union) >= threshold:
                    is_clone = True
                    break
        if not is_clone:
            kept.append(gq)

    # Safety fallback: never wipe out the entire quiz if every question tripped the threshold
    return kept if kept else list(generated_questions)
