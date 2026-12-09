"""
backend/studio_verification_service.py

Multi-stage authenticity & correctness verification for Assignment Studio drafts:
1. Grounded external literature retrieval via OpenAlex / Crossref / Semantic Scholar before drafting.
2. Deterministic citation & bibliography auditing (inline citations <-> ## References,
   DOI & Crossref/OpenAlex verification, placeholder & leaked lecture-timestamp checks).
3. Claim-level faithfulness critic pass comparing prose & attributions against
   retrieved course context and verified paper abstracts.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

logger = logging.getLogger("lecturescribe.studio_verification")

CROSSREF_WORKS_API = "https://api.crossref.org/works"
OPENALEX_WORKS_API = "https://api.openalex.org/works"
REQUEST_TIMEOUT_SEC = 5.0

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\]\)\},;\"'>]+)", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "using",
    "based", "toward", "towards", "study", "analysis", "review", "survey",
    "approach", "method", "methods", "framework", "system", "systems",
    "research", "academic", "paper", "journal", "proceedings", "et", "al",
})


def _strip_code_and_math(markdown_text: str) -> str:
    """Remove fenced code blocks and display math blocks so citation regexes only inspect prose."""
    cleaned = re.sub(r"```[\s\S]*?```", " ", markdown_text or "")
    cleaned = re.sub(r"\$\$[\s\S]*?\$\$", " ", cleaned)
    cleaned = re.sub(r"\\\[[\s\S]*?\\\]", " ", cleaned)
    return cleaned


def _split_body_and_references(markdown_text: str) -> Tuple[str, str]:
    """Split a Markdown document into (body_before_references, references_section_text)."""
    lines = (markdown_text or "").splitlines()
    ref_idx = None
    for idx, line in enumerate(lines):
        if re.match(r"^\s*#{1,3}\s*references\b", line, re.IGNORECASE):
            ref_idx = idx
            break
    if ref_idx is None:
        return markdown_text or "", ""
    return "\n".join(lines[:ref_idx]), "\n".join(lines[ref_idx + 1:])


def _significant_tokens(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}


def gather_verified_literature_context(
    query: str,
    course_name: str = "",
    limit: int = 5
) -> Dict[str, Any]:
    """
    Retrieve real academic papers via reading_extractor.search_academic_literature()
    and format them into a prompt-ready Verified Literature Pool.
    """
    clean_q = re.sub(r"\s+", " ", (query or "").strip())[:240]
    if len(clean_q) < 4:
        return {"papers": [], "formatted_context": ""}

    t0 = time.perf_counter()
    logger.info(f"[Studio Literature] Querying external academic APIs query='{clean_q[:80]}' course='{course_name}' limit={limit}")
    papers: List[Dict[str, Any]] = []
    try:
        from backend.reading_extractor import search_academic_literature
        raw_results = search_academic_literature(clean_q, limit=limit, course_name=course_name) or []
        for item in raw_results:
            title = (item.get("title") or "").strip()
            if not title:
                continue
            papers.append({
                "title": title,
                "author": (item.get("author") or "Unknown").strip(),
                "year": str(item.get("publication_year") or "").strip(),
                "journal": (item.get("journal") or item.get("publisher") or "").strip(),
                "doi": (item.get("doi") or "").strip(),
                "url": (item.get("preview_url") or item.get("direct_pdf_url") or "").strip(),
                "abstract": (item.get("abstract") or "").strip()[:450],
                "provider": (item.get("source_provider") or "academic_api").strip(),
            })
    except Exception as exc:
        logger.warning(f"[Studio Literature Retrieval Notice]: {exc}")
        return {"papers": [], "formatted_context": ""}

    logger.info(
        f"[Studio Literature] Retrieved {len(papers)} papers in "
        f"{int(round((time.perf_counter() - t0) * 1000))}ms"
    )
    if not papers:
        return {"papers": [], "formatted_context": ""}

    lines = [
        "### Verified External Academic Literature Pool (Cite ONLY verified entries below or explicitly supplied user sources):"
    ]
    for idx, p in enumerate(papers, 1):
        doi_str = f"DOI: {p['doi']}" if p["doi"] else (f"URL: {p['url']}" if p["url"] else "No DOI")
        venue_str = f" | Venue: {p['journal']}" if p["journal"] else ""
        abs_str = f"\n   Abstract: {p['abstract']}" if p["abstract"] else ""
        lines.append(
            f"{idx}. {p['author']} ({p['year'] or 'n.d.'}). \"{p['title']}\"{venue_str} | {doi_str}{abs_str}"
        )

    return {
        "papers": papers,
        "formatted_context": "\n".join(lines),
    }


def parse_inline_citations(markdown_text: str) -> List[Dict[str, Any]]:
    """
    Extract inline citations from document prose (excluding the ## References section):
    - Parenthetical author-year: (Booth et al., 2016), (Kitchenham, 2004; Creswell & Creswell, 2018)
    - Narrative author-year: Booth et al. (2016), Creswell & Creswell (2018)
    - Numeric bracket citations: [1], [1, 3] (ignoring [MM:SS] timestamps and markdown links [text](url))
    """
    body, _ = _split_body_and_references(markdown_text)
    prose = _strip_code_and_math(body)
    found: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()

    # 1. Parenthetical citations: (... YYYY ...)
    for m in re.finditer(r"\(([^()\n]{3,140})\)", prose):
        inner = m.group(1).strip()
        if not _YEAR_RE.search(inner):
            continue
        for part in inner.split(";"):
            part = part.strip()
            ym = _YEAR_RE.search(part)
            if not ym:
                continue
            year = ym.group(1)
            prefix = part[:ym.start()].strip().rstrip(",").strip()
            # Filter out non-citation parentheticals like "(see Section 2, 2020)" without proper noun
            author_tokens = re.findall(r"[A-Z][A-Za-z\-']+", prefix)
            if not author_tokens:
                continue
            surname = author_tokens[0]
            key = f"{surname.lower()}:{year}"
            if key not in seen_keys:
                seen_keys.add(key)
                found.append({
                    "raw": part,
                    "type": "author_year",
                    "author_hint": surname,
                    "year": year,
                })

    # 2. Narrative citations: Author (YYYY) or Author et al. (YYYY)
    for m in re.finditer(
        r"\b([A-Z][A-Za-z\-']+(?:\s+(?:&|and)\s+[A-Z][A-Za-z\-']+|\s+et\s+al\.?)?)\s*\(((?:19|20)\d{2}[a-z]?)\)",
        prose,
    ):
        author_part = m.group(1).strip()
        year = re.sub(r"[a-z]$", "", m.group(2))
        surname = re.findall(r"[A-Z][A-Za-z\-']+", author_part)[0]
        key = f"{surname.lower()}:{year}"
        if key not in seen_keys:
            seen_keys.add(key)
            found.append({
                "raw": f"{author_part} ({m.group(2)})",
                "type": "author_year",
                "author_hint": surname,
                "year": year,
            })

    # 3. Numeric bracket citations: [1], [2, 5] (not [MM:SS] and not markdown links [...](...))
    for m in re.finditer(r"\[(\d+(?:\s*,\s*\d+)*)\](?!\s*\()", prose):
        nums = [int(x.strip()) for x in m.group(1).split(",") if x.strip().isdigit()]
        for n in nums:
            key = f"num:{n}"
            if key not in seen_keys:
                seen_keys.add(key)
                found.append({
                    "raw": f"[{n}]",
                    "type": "numeric",
                    "index": n,
                })

    return found


def parse_references_section(markdown_text: str) -> List[Dict[str, Any]]:
    """Parse entries under ## References into structured reference dicts."""
    _, ref_text = _split_body_and_references(markdown_text)
    if not ref_text.strip():
        return []

    entries: List[Dict[str, Any]] = []
    # Merge wrapped lines belonging to a single reference entry (numbered, bulleted, or blank-line separated APA)
    raw_items: List[str] = []
    saw_blank = False
    for line in ref_text.splitlines():
        sline = line.strip()
        if not sline:
            saw_blank = True
            continue
        is_explicit_start = bool(re.match(r"^(?:\d+[.)]|[-*•]|\[\d+\])\s+", sline))
        is_apa_start = bool(re.match(r"^[A-Z][A-Za-z\-']+,\s+[A-Z]", sline))
        if is_explicit_start or saw_blank or (is_apa_start and raw_items and _YEAR_RE.search(raw_items[-1])):
            raw_items.append(sline)
        elif raw_items:
            raw_items[-1] = f"{raw_items[-1]} {sline}"
        else:
            raw_items.append(sline)
        saw_blank = False

    for idx, raw in enumerate(raw_items, 1):
        num_m = re.match(r"^(?:\[(\d+)\]|(\d+)[.)])\s+(.*)$", raw)
        if num_m:
            ref_index = int(num_m.group(1) or num_m.group(2))
            body = num_m.group(3).strip()
        else:
            ref_index = idx
            body = re.sub(r"^[-*•]\s+", "", raw).strip()

        doi_m = _DOI_RE.search(body)
        doi = doi_m.group(1).rstrip(".,;)") if doi_m else ""
        ym = _YEAR_RE.search(body)
        year = ym.group(1) if ym else ""

        # Author hint: first capitalized surname or acronym before the year / first comma
        pre_year = body[:ym.start()] if ym else body.split(".")[0]
        author_tokens = re.findall(r"[A-Z][A-Za-z0-9\-']+", pre_year)
        author_hint = author_tokens[0] if author_tokens else ""

        # Title hint: segment after '(YYYY).' or after first '.'
        title_hint = body
        if ym:
            after_year = body[ym.end():].lstrip(").: ,")
            # Strip trailing venue/DOI after first period if long enough
            first_clause = after_year.split(".")[0].strip()
            if len(first_clause) >= 8:
                title_hint = first_clause

        entries.append({
            "index": ref_index,
            "raw": raw,
            "body": body,
            "doi": doi,
            "year": year,
            "author_hint": author_hint,
            "title_hint": title_hint,
        })

    return entries


def _match_candidate(entry: Dict[str, Any], cand_title: str, cand_authors: List[str], cand_year: str) -> bool:
    """Determine if an external Crossref/OpenAlex work matches a reference entry."""
    entry_year = entry.get("year") or ""
    if entry_year and cand_year and abs(int(entry_year) - int(cand_year)) > 1:
        return False

    author_hint = (entry.get("author_hint") or "").lower()
    author_ok = True
    if author_hint and cand_authors:
        joined_authors = " ".join(cand_authors).lower()
        author_ok = author_hint in joined_authors

    entry_tokens = _significant_tokens(entry.get("title_hint") or entry.get("body") or "")
    cand_tokens = _significant_tokens(cand_title)
    if not entry_tokens or not cand_tokens:
        return author_ok and bool(entry_year and cand_year)

    overlap = len(entry_tokens & cand_tokens) / max(1, min(len(entry_tokens), len(cand_tokens)))
    return overlap >= 0.45 and (author_ok or overlap >= 0.7)


def verify_reference_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """
    Verify a parsed bibliography entry against Crossref and OpenAlex.
    Returns verification metadata with status ('verified' | 'unverified'), matched DOI, URL, and abstract.
    """
    doi = (entry.get("doi") or "").strip()
    headers = {"User-Agent": "LectureScribe/1.0 (mailto:support@lecturescribe.ai)"}

    # 1. Direct DOI lookup via Crossref (highest confidence)
    if doi:
        try:
            r = requests.get(f"{CROSSREF_WORKS_API}/{doi}", headers=headers, timeout=REQUEST_TIMEOUT_SEC)
            if r.status_code == 200:
                msg = r.json().get("message", {})
                title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (msg.get("title") or [""])[0])).strip()
                authors = [
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in (msg.get("author") or [])
                ]
                issued = (msg.get("issued", {}).get("date-parts") or [[None]])[0]
                year = str(issued[0]) if issued and issued[0] else ""
                has_metadata = bool((entry.get("title_hint") or "").strip() or (entry.get("author_hint") or "").strip())
                if not title or not has_metadata or _match_candidate(entry, title, authors, year):
                    logger.info(f"[Studio Verify Ref] Verified via crossref_doi: '{title[:60]}' ({year}) doi={doi}")
                    return {
                        **entry,
                        "status": "verified",
                        "source": "crossref_doi",
                        "matched_title": title,
                        "matched_authors": authors[:5],
                        "matched_year": year,
                        "verified_doi": doi,
                        "verified_url": f"https://doi.org/{doi}",
                        "abstract": re.sub(r"<[^>]+>", "", msg.get("abstract") or "").strip()[:500],
                    }
                logger.warning(
                    f"[Studio Verify Ref] DOI mismatch detected for doi={doi}: "
                    f"Crossref title='{title[:60]}' did not match reference metadata."
                )
        except Exception as exc:
            logger.warning(f"[Verify DOI Crossref Notice]: {exc}")

    query_text = (entry.get("title_hint") or entry.get("body") or "").strip()
    if entry.get("author_hint") and entry["author_hint"].lower() not in query_text.lower():
        query_text = f"{entry['author_hint']} {query_text}"
    if entry.get("year") and entry["year"] not in query_text:
        query_text = f"{query_text} {entry['year']}"

    # 2. Bibliographic search via Crossref
    try:
        r = requests.get(
            CROSSREF_WORKS_API,
            params={"query.bibliographic": query_text[:240], "rows": 3},
            headers=headers,
            timeout=REQUEST_TIMEOUT_SEC,
        )
        if r.status_code == 200:
            items = r.json().get("message", {}).get("items", [])
            for item in items:
                title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (item.get("title") or [""])[0])).strip()
                authors = [
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in (item.get("author") or [])
                ]
                issued = (item.get("issued", {}).get("date-parts") or [[None]])[0]
                year = str(issued[0]) if issued and issued[0] else ""
                c_doi = (item.get("DOI") or "").strip()
                if _match_candidate(entry, title, authors, year):
                    logger.info(f"[Studio Verify Ref] Verified via crossref_search: '{title[:60]}' ({year}) doi={c_doi}")
                    return {
                        **entry,
                        "status": "verified",
                        "source": "crossref_search",
                        "matched_title": title,
                        "matched_authors": authors[:5],
                        "matched_year": year,
                        "verified_doi": c_doi,
                        "verified_url": f"https://doi.org/{c_doi}" if c_doi else (item.get("URL") or ""),
                        "abstract": re.sub(r"<[^>]+>", "", item.get("abstract") or "").strip()[:500],
                    }
    except Exception as exc:
        logger.warning(f"[Verify Crossref Search Notice]: {exc}")

    # 3. Bibliographic search via OpenAlex (captures arXiv/books/conference abstracts too)
    try:
        r = requests.get(
            OPENALEX_WORKS_API,
            params={"search": query_text[:200], "per-page": 3},
            headers=headers,
            timeout=REQUEST_TIMEOUT_SEC,
        )
        if r.status_code == 200:
            works = r.json().get("results", [])
            for w in works:
                title = (w.get("display_name") or w.get("title") or "").strip()
                authors = [
                    (auth.get("author") or {}).get("display_name", "")
                    for auth in (w.get("authorships") or [])
                ]
                year = str(w.get("publication_year") or "")
                raw_doi = (w.get("doi") or "").replace("https://doi.org/", "").strip()
                if _match_candidate(entry, title, authors, year):
                    logger.info(f"[Studio Verify Ref] Verified via openalex: '{title[:60]}' ({year}) doi={raw_doi}")
                    return {
                        **entry,
                        "status": "verified",
                        "source": "openalex",
                        "matched_title": title,
                        "matched_authors": authors[:5],
                        "matched_year": year,
                        "verified_doi": raw_doi,
                        "verified_url": f"https://doi.org/{raw_doi}" if raw_doi else (w.get("id") or ""),
                        "abstract": "",
                    }
    except Exception as exc:
        logger.warning(f"[Verify OpenAlex Notice]: {exc}")

    logger.info(f"[Studio Verify Ref] Unverified reference entry: '{entry.get('raw', '')[:80]}'")
    return {
        **entry,
        "status": "unverified",
        "source": "none",
        "matched_title": "",
        "matched_authors": [],
        "matched_year": "",
        "verified_doi": doi,
        "verified_url": "",
        "abstract": "",
    }


def reconcile_citations(
    inline_citations: List[Dict[str, Any]],
    references: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Reconcile inline citations against ## References.
    Returns (orphan_inline_citations, unused_references).
    """
    ref_indices = {r.get("index") for r in references}
    orphans: List[Dict[str, Any]] = []
    used_ref_indices: Set[int] = set()

    for cit in inline_citations:
        if cit["type"] == "numeric":
            idx = cit["index"]
            if idx in ref_indices:
                used_ref_indices.add(idx)
            else:
                orphans.append(cit)
        else:
            ahint = (cit.get("author_hint") or "").lower()
            year = cit.get("year") or ""
            matched_ref = None
            for r in references:
                r_body = (r.get("body") or "").lower()
                if ahint and ahint in r_body and (not year or year in r_body):
                    matched_ref = r
                    break
            if matched_ref:
                used_ref_indices.add(matched_ref["index"])
            else:
                orphans.append(cit)

    unused = [r for r in references if r.get("index") not in used_ref_indices]
    return orphans, unused


def _detect_structural_issues(markdown_text: str, course_name: str = "") -> List[Dict[str, str]]:
    """Detect leaked lecture timestamps, course-name self-references, or unfilled placeholders."""
    issues: List[Dict[str, str]] = []
    text = markdown_text or ""

    if re.search(r"\[(?:Your Name|Insert [^\]]+|TODO|TBD)\]", text, re.IGNORECASE):
        issues.append({
            "severity": "warning",
            "category": "placeholder",
            "message": "Draft contains an unfilled template placeholder (e.g., [Your Name] or [Insert ...]).",
        })

    if re.search(r"\[(?:Lecture\s+\d+|Live\s+session[^\]]*),?\s*\d{1,2}:\d{2}(?::\d{2})?\]", text, re.IGNORECASE):
        issues.append({
            "severity": "warning",
            "category": "internal_timestamp",
            "message": "Draft cites internal lecture video timestamps instead of formal academic references.",
        })

    clean_course = (course_name or "").strip()
    if clean_course and len(clean_course) >= 4 and clean_course.lower() in text.lower():
        issues.append({
            "severity": "warning",
            "category": "course_self_reference",
            "message": f"Draft mentions the internal course name '{clean_course}', which should be omitted from standalone deliverables.",
        })

    return issues


def _run_llm_faithfulness_critic(
    course_name: str,
    title: str,
    draft_markdown: str,
    course_context: str,
    verified_refs: List[Dict[str, Any]],
    model_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Run a structured LLM critic pass checking key factual claims, citations, and formulas
    against retrieved course context and Crossref/OpenAlex-verified reference metadata.
    """
    from backend.assignment_studio_service import _call_studio_llm
    from backend.latex_utils import safe_json_loads_with_latex
    from backend.llm_router import TaskType

    ref_lines = []
    for r in verified_refs:
        status = r.get("status", "unverified")
        if status == "verified":
            abs_part = f" | Abstract: {r['abstract']}" if r.get("abstract") else ""
            ref_lines.append(
                f"- [VERIFIED] {r.get('matched_title') or r.get('title_hint')} "
                f"({r.get('matched_year') or r.get('year')}) DOI: {r.get('verified_doi')}{abs_part}"
            )
        else:
            ref_lines.append(f"- [UNVERIFIED] {r.get('raw')}")

    refs_block = "\n".join(ref_lines) if ref_lines else "No ## References section present."

    system_prompt = (
        f"You are an Academic Rigor & Fact-Checking Auditor for {course_name}. "
        "Audit the draft below against the Provided Course Context and Verified Literature References.\n"
        "Identify up to 8 key factual, quantitative, bibliographic, or technical claims in the draft and classify each:\n"
        "- 'verified_course': directly supported by the Provided Course Context.\n"
        "- 'verified_literature': directly supported by a [VERIFIED] reference and its abstract/metadata.\n"
        "- 'logical_derivation': standard mathematical formula, definition, or structural framing.\n"
        "- 'needs_review': specific version numbers, benchmarks, statistics, or citations that are unsupported, "
        "contradicted, or tied to an [UNVERIFIED] or missing reference.\n\n"
        "Respond ONLY with valid JSON matching:\n"
        '{"claims": [{"claim": "...", "verdict": "verified_course|verified_literature|logical_derivation|needs_review", '
        '"evidence": "...", "suggested_fix": "..."}]}'
    )

    user_prompt = (
        f"Document Title: {title}\n\n"
        f"Course Context:\n{(course_context or 'None provided.')[:3000]}\n\n"
        f"Reference Verification Results:\n{refs_block[:2500]}\n\n"
        f"Draft to Audit:\n{(draft_markdown or '')[:6000]}"
    )

    t_critic = time.perf_counter()
    logger.info(
        f"[Studio Critic] Running claim-level faithfulness audit "
        f"(refs={len(verified_refs)}, draft_chars={len(draft_markdown or '')}, model={model_name or 'auto'})"
    )
    try:
        raw = _call_studio_llm(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            task_type=TaskType.ASSIGNMENT,
            max_tokens=1800,
            json_mode=True,
            preferred_model=model_name,
        )
        parsed = safe_json_loads_with_latex(raw)
        claims = parsed.get("claims") if isinstance(parsed, dict) else []
        if not isinstance(claims, list):
            logger.info(f"[Studio Critic] No structured claims returned in {int(round((time.perf_counter() - t_critic) * 1000))}ms")
            return []
        valid_verdicts = {"verified_course", "verified_literature", "logical_derivation", "needs_review"}
        normalized: List[Dict[str, Any]] = []
        for c in claims[:10]:
            if not isinstance(c, dict) or not c.get("claim"):
                continue
            verdict = str(c.get("verdict") or "needs_review").strip().lower()
            if verdict not in valid_verdicts:
                verdict = "needs_review"
            normalized.append({
                "claim": str(c.get("claim")).strip(),
                "verdict": verdict,
                "evidence": str(c.get("evidence") or "").strip(),
                "suggested_fix": str(c.get("suggested_fix") or "").strip(),
            })
        flagged = sum(1 for c in normalized if c["verdict"] == "needs_review")
        logger.info(
            f"[Studio Critic] Audited {len(normalized)} claims (flagged={flagged}) in "
            f"{int(round((time.perf_counter() - t_critic) * 1000))}ms"
        )
        return normalized
    except Exception as exc:
        logger.warning(f"[Studio Faithfulness Critic Notice]: {exc}")
        return []


_AI_CLICHE_PATTERNS = (
    r"\bdelve\s+into\b",
    r"\bit\s+is\s+worth\s+noting\b",
    r"\bmultifaceted\b",
    r"\bcomprehensive\s+framework\b",
    r"\bplays?\s+a\s+pivotal\s+role\b",
    r"\btapestry\b",
    r"\bever-evolving\s+landscape\b",
    r"\bin\s+today'?s\s+rapidly\b",
)


def run_constraint_verifier(
    draft_markdown: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Deterministic check for cumulative negative student constraints and AI-cliché prose patterns."""
    issues: List[Dict[str, Any]] = []
    draft_text = draft_markdown or ""

    # 1. AI-cliché style check (helps keep prose natural & publication-ready)
    cliche_hits = [pat for pat in _AI_CLICHE_PATTERNS if re.search(pat, draft_text, flags=re.IGNORECASE)]
    if len(cliche_hits) >= 3:
        issues.append({
            "type": "ai_style_warning",
            "severity": "warning",
            "message": f"Draft contains {len(cliche_hits)} formulaic AI-cliché phrases; consider rewriting in a more direct scholarly voice.",
        })

    user_msgs = " ".join(
        str(m.get("content") or "")
        for m in (chat_history or [])
        if isinstance(m, dict) and m.get("role") == "user"
    ).lower()
    if not user_msgs:
        return issues

    if re.search(r"\b(no|without|remove\s+all)\s+(python\s+)?code\b", user_msgs):
        if re.search(r"```", draft_text):
            issues.append({
                "type": "constraint_violation",
                "severity": "error",
                "message": "Draft still contains fenced code blocks despite user instruction requesting no code.",
            })
    if re.search(r"\b(no|without|remove\s+all)\s+(math|mathematical)\s+(formulas|equations)\b", user_msgs):
        if re.search(r"\$\$[\s\S]+?\$\$", draft_text):
            issues.append({
                "type": "constraint_violation",
                "severity": "error",
                "message": "Draft still contains display math equations despite user instruction requesting no formulas.",
            })
    return issues


def verify_draft_content(
    course_name: str,
    title: str,
    draft_markdown: str,
    course_context: str = "",
    model_name: Optional[str] = None,
    include_llm_critic: bool = True,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Run the full authenticity & correctness audit on a Studio draft:
    - Inline citation extraction & reconciliation against ## References
    - Parallel Crossref / OpenAlex verification for every listed reference
    - Structural, placeholder & negative-constraint hygiene checks
    - Optional LLM claim-faithfulness critic pass
    """
    from concurrent.futures import ThreadPoolExecutor

    draft = (draft_markdown or "").strip()
    inline_cits = parse_inline_citations(draft)
    parsed_refs = parse_references_section(draft)
    if len(parsed_refs) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(parsed_refs))) as pool:
            verified_refs = list(pool.map(verify_reference_entry, parsed_refs))
    else:
        verified_refs = [verify_reference_entry(ref) for ref in parsed_refs]
    orphan_cits, unused_refs = reconcile_citations(inline_cits, verified_refs)
    structural_issues = _detect_structural_issues(draft, course_name=course_name)
    structural_issues.extend(run_constraint_verifier(draft, chat_history=chat_history))

    claims: List[Dict[str, Any]] = []
    if include_llm_critic and draft:
        claims = _run_llm_faithfulness_critic(
            course_name=course_name,
            title=title,
            draft_markdown=draft,
            course_context=course_context,
            verified_refs=verified_refs,
            model_name=model_name,
        )

    verified_ref_count = sum(1 for r in verified_refs if r["status"] == "verified")
    unverified_ref_count = sum(1 for r in verified_refs if r["status"] != "verified")
    flagged_claims = [c for c in claims if c["verdict"] == "needs_review"]

    # Compute authenticity score (0-100)
    score = 100
    score -= min(40, len(orphan_cits) * 12)
    score -= min(40, unverified_ref_count * 15)
    score -= min(30, len(flagged_claims) * 10)
    score -= min(15, len(structural_issues) * 5)
    score = max(0, score)

    has_errors = len(orphan_cits) > 0 or unverified_ref_count > 0 or len(flagged_claims) > 0
    has_warnings = len(unused_refs) > 0 or len(structural_issues) > 0
    overall_status = "issues_found" if has_errors else ("warnings" if has_warnings else "verified")

    return {
        "status": "success",
        "overall_status": overall_status,
        "authenticity_score": score,
        "summary": {
            "inline_citations_count": len(inline_cits),
            "references_count": len(verified_refs),
            "verified_references_count": verified_ref_count,
            "unverified_references_count": unverified_ref_count,
            "orphan_citations_count": len(orphan_cits),
            "unused_references_count": len(unused_refs),
            "flagged_claims_count": len(flagged_claims),
            "total_claims_checked": len(claims),
        },
        "references": verified_refs,
        "orphan_citations": orphan_cits,
        "unused_references": unused_refs,
        "structural_issues": structural_issues,
        "claims": claims,
    }
