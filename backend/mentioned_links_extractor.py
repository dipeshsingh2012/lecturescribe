"""
Mentioned Journals, Research Portals & Explore Links Extractor
--------------------------------------------------------------
Standalone extractor that scans course lecture transcripts (with timestamps)
and slide decks to discover journals (e.g., JAMA, NEJM, The Lancet, Nature Medicine),
research portals (PubMed, ClinicalTrials.gov, arXiv), datasets (PhysioNet, MIMIC, Kaggle),
and recommended external websites that professors mention for students to explore.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse

logger = logging.getLogger("lecturescribe.mentioned_links")

# Curated registry of authoritative academic/medical/AI journals, portals, and datasets.
# Prevents LLM URL hallucinations and guarantees verified canonical HTTPS links.
CURATED_EXPLORE_REGISTRY: List[Dict[str, Any]] = [
    {
        "name": "JAMA (Journal of the American Medical Association)",
        "url": "https://jamanetwork.com/journals/jama",
        "url_aliases": ["jamanetwork.com"],
        "link_type": "journal",
        "default_description": "Peer-reviewed medical journal covering clinical research, healthcare policy, and medical AI.",
        "patterns": [r"\bjama\b", r"\bjama\s+network\b", r"journal of the american medical association"],
    },
    {
        "name": "NEJM (New England Journal of Medicine)",
        "url": "https://www.nejm.org/",
        "link_type": "journal",
        "default_description": "Leading peer-reviewed medical journal publishing clinical trials and medical breakthroughs.",
        "patterns": [r"\bnejm\b", r"new england journal of medicine"],
    },
    {
        "name": "NEJM AI",
        "url": "https://ai.nejm.org/",
        "link_type": "journal",
        "default_description": "NEJM's dedicated journal for artificial intelligence and machine learning in clinical medicine.",
        "patterns": [r"\bnejm\s+ai\b"],
    },
    {
        "name": "The Lancet",
        "url": "https://www.thelancet.com/",
        "link_type": "journal",
        "default_description": "Global peer-reviewed medical journal covering clinical medicine and public health.",
        "patterns": [r"\bthe\s+lancet\b", r"\blancet\b"],
    },
    {
        "name": "The Lancet Digital Health",
        "url": "https://www.thelancet.com/journals/landig/home",
        "link_type": "journal",
        "default_description": "Open-access Lancet journal focused on digital health, clinical AI, and biomedical informatics.",
        "patterns": [r"lancet\s+digital\s+health"],
    },
    {
        "name": "Nature Medicine",
        "url": "https://www.nature.com/nm/",
        "link_type": "journal",
        "default_description": "High-impact journal publishing translational biomedical research and healthcare AI studies.",
        "patterns": [r"\bnature\s+medicine\b"],
    },
    {
        "name": "Nature Digital Medicine (npj Digital Medicine)",
        "url": "https://www.nature.com/npjdigitalmed/",
        "link_type": "journal",
        "default_description": "Open-access Nature Partner Journal dedicated to digital medicine and clinical AI.",
        "patterns": [r"npj\s+digital\s+medicine", r"nature\s+digital\s+medicine"],
    },
    {
        "name": "BMJ (British Medical Journal)",
        "url": "https://www.bmj.com/",
        "link_type": "journal",
        "default_description": "International peer-reviewed medical journal covering clinical practice and healthcare research.",
        "patterns": [r"\bbmj\b", r"british medical journal"],
    },
    {
        "name": "PubMed",
        "url": "https://pubmed.ncbi.nlm.nih.gov/",
        "url_aliases": ["ncbi.nlm.nih.gov/pubmed"],
        "link_type": "portal",
        "default_description": "NCBI's free biomedical literature search engine indexing MEDLINE and life science journals.",
        "patterns": [r"\bpubmed\b", r"\bmedline\b"],
    },
    {
        "name": "PubMed Central (PMC)",
        "url": "https://pmc.ncbi.nlm.nih.gov/",
        "url_aliases": ["ncbi.nlm.nih.gov/pmc"],
        "link_type": "portal",
        "default_description": "Free full-text archive of biomedical and life sciences journal literature at NIH/NLM.",
        "patterns": [r"\bpubmed\s+central\b", r"\bpmc\b"],
    },
    {
        "name": "ClinicalTrials.gov",
        "url": "https://clinicaltrials.gov/",
        "link_type": "portal",
        "default_description": "Registry and results database of publicly and privately supported clinical studies worldwide.",
        "patterns": [r"clinicaltrials\.gov", r"\bclinical\s+trials\.gov\b"],
    },
    {
        "name": "FDA AI/ML-Enabled Medical Devices",
        "url": "https://www.fda.gov/medical-devices/software-medical-device-samd/artificial-intelligence-and-machine-learning-aiml-enabled-medical-devices",
        "url_aliases": [
            "fda.gov",
            "fda.gov/medical-devices",
            "fda.gov/medical-devices/software-medical-device-samd",
        ],
        "link_type": "guideline",
        "default_description": "Official U.S. FDA catalog of authorized AI/ML-enabled medical devices and SaMD guidance.",
        "patterns": [r"\bfda\b.{0,30}\b(?:ai|ml|samd|device|medical\s+device)", r"\bsamd\b"],
    },
    {
        "name": "World Health Organization (WHO) Digital Health",
        "url": "https://www.who.int/health-topics/digital-health",
        "url_aliases": ["who.int"],
        "link_type": "guideline",
        "default_description": "WHO guidelines and global governance frameworks for ethics and AI in healthcare.",
        "patterns": [r"\bwho\b.{0,25}\b(?:ai|digital\s+health|guideline|ethics)", r"world health organization"],
    },
    {
        "name": "PhysioNet",
        "url": "https://physionet.org/",
        "link_type": "dataset",
        "default_description": "Open-access repository of physiologic signals and clinical datasets (including MIMIC).",
        "patterns": [r"\bphysionet\b"],
    },
    {
        "name": "MIMIC Clinical Database",
        "url": "https://physionet.org/content/mimiciv/",
        "url_aliases": ["mimic.mit.edu", "physionet.org/content/mimiciii"],
        "link_type": "dataset",
        "default_description": "De-identified critical care electronic health record dataset widely used in healthcare ML.",
        "patterns": [r"\bmimic(?:\s*[-–]?\s*(?:iii|iv|3|4))?\b"],
    },
    {
        "name": "arXiv",
        "url": "https://arxiv.org/",
        "link_type": "portal",
        "default_description": "Open-access preprint archive for computer science, machine learning, statistics, and quantitative biology.",
        "patterns": [r"\barxiv\b"],
    },
    {
        "name": "Google Scholar",
        "url": "https://scholar.google.com/",
        "link_type": "portal",
        "default_description": "Broad academic search engine for scholarly articles, citations, and conference papers.",
        "patterns": [r"\bgoogle\s+scholar\b"],
    },
    {
        "name": "IEEE Xplore",
        "url": "https://ieeexplore.ieee.org/",
        "link_type": "journal",
        "default_description": "Digital library of IEEE journals, transactions, and engineering/AI conference proceedings.",
        "patterns": [r"\bieee\s+xplore\b", r"\bieee\s+transactions\b"],
    },
    {
        "name": "Papers with Code",
        "url": "https://paperswithcode.com/",
        "link_type": "portal",
        "default_description": "Curated ML research papers paired with open-source code implementations and benchmarks.",
        "patterns": [r"papers\s+with\s+code"],
    },
    {
        "name": "Hugging Face",
        "url": "https://huggingface.co/",
        "link_type": "tool",
        "default_description": "Open-source hub for pretrained models, datasets, and ML demos.",
        "patterns": [r"\bhugging\s*face\b"],
    },
    {
        "name": "Kaggle",
        "url": "https://www.kaggle.com/",
        "link_type": "dataset",
        "default_description": "Data science platform hosting public datasets, notebooks, and ML competitions.",
        "patterns": [r"\bkaggle\b"],
    },
    {
        "name": "UCI Machine Learning Repository",
        "url": "https://archive.ics.uci.edu/",
        "link_type": "dataset",
        "default_description": "Classic benchmark collection of machine learning datasets maintained by UC Irvine.",
        "patterns": [r"\buci\s+(?:ml|machine\s+learning)\s+repository\b"],
    },
]

_URL_REGEX = re.compile(r"https?://[^\s<>\"'\)\]\},;]+", re.IGNORECASE)
_EXCLUDED_DOMAINS = {
    "localhost",
    "127.0.0.1",
    "video.lecturescribe.local",
    "learning.iiitdwd.ac.in",
    "drive.google.com",
    "docs.google.com",
    "zoom.us",
    "meet.google.com",
    "vimeo.com",
    "player.vimeo.com",
    "storage.googleapis.com",
}


_TRACKING_QUERY_PARAMS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "source",
}


def normalize_explore_url(raw_url: str) -> str:
    """Validate and normalize an external HTTP(S) URL; strips fragments and tracking params."""
    u = (raw_url or "").strip().rstrip(".,;:!?)]}")
    if not u:
        return ""
    if not u.lower().startswith(("http://", "https://")):
        return ""
    try:
        parsed = urlparse(u)
    except Exception:
        return ""
    netloc_lower = (parsed.netloc or "").lower()
    if netloc_lower == "dx.doi.org":
        netloc_lower = "doi.org"
    host = netloc_lower.split(":")[0]
    if not host or "." not in host:
        return ""
    if host in _EXCLUDED_DOMAINS or any(host.endswith(f".{d}") for d in _EXCLUDED_DOMAINS):
        return ""
    scheme = "https" if parsed.scheme.lower() == "http" else parsed.scheme.lower()
    path = parsed.path or "/"
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    query_str = urlencode(filtered_q)
    return f"{scheme}://{netloc_lower}{path}" + (f"?{query_str}" if query_str else "")


def canonical_url_key(url: str) -> str:
    """Normalized deduplication key (host without www/m + trimmed path + non-tracking query)."""
    try:
        parsed = urlparse(normalize_explore_url(url) or url.strip())
        host = (parsed.netloc or "").lower()
        for prefix in ("www.", "m."):
            if host.startswith(prefix):
                host = host[len(prefix):]
        path = (parsed.path or "").lower()
        for suffix in ("/index.html", "/index.htm", "/home"):
            if path.endswith(suffix):
                path = path[: -len(suffix)]
        path = path.rstrip("/")
        query = f"?{parsed.query.lower()}" if parsed.query else ""
        return f"{host}{path}{query}"
    except Exception:
        return (url or "").strip().lower()


def canonical_name_key(name: str) -> str:
    """Normalized entity name key for deduplicating equivalent titles."""
    text = (name or "").strip().lower()
    text = re.sub(r"^the\s+", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return text


def match_curated_entry(name: str = "", url: str = "") -> Optional[Dict[str, Any]]:
    """
    Map an extracted link (from LLM or raw URL regex) to its canonical curated registry entry
    when it refers to the same journal/portal/dataset/guideline.
    Avoids collapsing specific deep paper URLs unless the name itself is an exact journal match.
    """
    ukey = canonical_url_key(url) if url else ""
    clean_name = (name or "").strip()
    name_norm = canonical_name_key(clean_name)

    for entry in CURATED_EXPLORE_REGISTRY:
        entry_ukey = canonical_url_key(entry["url"])
        alias_ukeys = {entry_ukey} | {canonical_url_key(f"https://{a}") for a in entry.get("url_aliases", [])}
        if ukey and ukey in alias_ukeys:
            return entry

        if clean_name:
            entry_name_norm = canonical_name_key(entry["name"])
            short_name = entry["name"].split("(")[0].strip()
            short_norm = canonical_name_key(short_name)
            if name_norm in (entry_name_norm, short_norm):
                return entry
            for pat in entry.get("patterns", []):
                try:
                    if re.fullmatch(pat, clean_name, flags=re.IGNORECASE):
                        return entry
                except re.error:
                    continue
    return None


def _is_generic_description(desc: str) -> bool:
    d = (desc or "").strip().lower()
    return (
        not d
        or d.startswith("external resource mentioned")
        or d.startswith("external link referenced")
        or d.startswith("recommended ")
    )


def _derive_url_display_name(url: str) -> str:
    """Derive a distinct, readable label for an explicit URL when no human title is available."""
    try:
        parsed = urlparse(normalize_explore_url(url) or url.strip())
        host = (parsed.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = (parsed.path or "").strip("/")
        if host == "doi.org" and path:
            return f"DOI: {path[:80]}"
        if path:
            short_path = path if len(path) <= 48 else f"{path[:45]}..."
            return f"{host}/{short_path}"
        return host
    except Exception:
        return (url or "").strip()[:80]


def _is_bare_hostname(name: str, url: str) -> bool:
    n = (name or "").strip().lower().replace("www.", "")
    if not n:
        return True
    if n.startswith("doi: "):
        return True
    try:
        parsed = urlparse(normalize_explore_url(url) or url)
        host = (parsed.netloc or "").lower().replace("www.", "")
        if n == host:
            return True
        path = (parsed.path or "").strip("/").lower()
        if path and n == f"{host}/{path}":
            return True
        return False
    except Exception:
        return False


def _merge_link_items(existing: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Merge duplicate link metadata, preserving the richer title, description, and timestamped video source."""
    merged = dict(existing)

    # Prefer human-readable name over bare domain hostname
    if _is_bare_hostname(merged.get("name", ""), merged.get("url", "")) and not _is_bare_hostname(
        incoming.get("name", ""), incoming.get("url", "")
    ):
        merged["name"] = incoming["name"]

    # Prefer richer, non-generic description
    ex_desc = str(merged.get("description") or "").strip()
    in_desc = str(incoming.get("description") or "").strip()
    if in_desc and (
        (_is_generic_description(ex_desc) and not _is_generic_description(in_desc))
        or (not _is_generic_description(in_desc) and len(in_desc) > len(ex_desc))
    ):
        merged["description"] = in_desc[:300]

    # Preserve clickable transcript timestamp if existing only came from slides
    if not merged.get("source_video_id") and incoming.get("source_video_id"):
        merged["source_video_id"] = incoming.get("source_video_id", "")
        merged["source_lecture_title"] = incoming.get("source_lecture_title", "") or merged.get("source_lecture_title", "")
        merged["source_timestamp"] = incoming.get("source_timestamp", "")
        if incoming.get("source_quote"):
            merged["source_quote"] = incoming.get("source_quote", "")
        merged["source_type"] = incoming.get("source_type") or "transcript"
    elif not merged.get("source_quote") and incoming.get("source_quote"):
        merged["source_quote"] = incoming.get("source_quote", "")

    return merged


def mentioned_link_dedup_keys(item: Dict[str, Any]) -> Tuple[str, str]:
    """Return (primary_url_or_curated_key, secondary_name_key) for deduplication."""
    raw_name = str(item.get("name") or "").strip()
    raw_url = str(item.get("url") or "").strip()
    curated = match_curated_entry(raw_name, raw_url)
    if curated:
        ckey = f"curated:{canonical_url_key(curated['url'])}"
        return ckey, canonical_name_key(curated["name"])
    ukey = canonical_url_key(raw_url) if raw_url else ""
    nkey = canonical_name_key(raw_name)
    # Don't use bare hostname or very short strings as a cross-URL name dedup key
    if len(nkey) < 3 or _is_bare_hostname(raw_name, raw_url):
        nkey = ""
    return ukey, nkey


def deduplicate_mentioned_links(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Deduplicate a list of mentioned link records across:
      1. Curated canonical registry aliases (e.g. jamanetwork.com + jamanetwork.com/journals/jama -> JAMA)
      2. Normalized canonical URL keys (ignoring http/https, www/m, trailing slash, fragments, utm_* params)
      3. Normalized entity names (e.g. 'The Lancet' + 'Lancet', duplicate LLM names with minor URL variants)
    Merges richer descriptions and preserves transcript timestamps when collapsing duplicates.
    """
    deduped: List[Dict[str, Any]] = []
    by_url_key: Dict[str, int] = {}
    by_name_key: Dict[str, int] = {}

    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        norm_url = normalize_explore_url(str(item.get("url") or ""))
        if not norm_url:
            continue
        item["url"] = norm_url

        curated = match_curated_entry(str(item.get("name") or ""), norm_url)
        if curated:
            item["url"] = curated["url"]
            item["name"] = curated["name"]
            item["link_type"] = curated["link_type"]
            if _is_generic_description(str(item.get("description") or "")):
                item["description"] = curated["default_description"]
        else:
            # Upgrade bare hostnames (e.g. repeated 'doi.org') into distinct readable labels (e.g. 'DOI: 10.1001/...')
            raw_name = str(item.get("name") or "").strip()
            host_only = (urlparse(norm_url).netloc or "").lower().replace("www.", "")
            if not raw_name or raw_name.lower().replace("www.", "") == host_only:
                derived = _derive_url_display_name(norm_url)
                if derived:
                    item["name"] = derived
                if host_only == "doi.org" and (item.get("link_type") or "portal") == "portal":
                    item["link_type"] = "journal"

        ukey, nkey = mentioned_link_dedup_keys(item)
        existing_idx: Optional[int] = None
        if ukey and ukey in by_url_key:
            existing_idx = by_url_key[ukey]
        elif nkey and nkey in by_name_key:
            existing_idx = by_name_key[nkey]

        if existing_idx is not None:
            deduped[existing_idx] = _merge_link_items(deduped[existing_idx], item)
            # Register any new keys pointing to this merged slot
            new_u, new_n = mentioned_link_dedup_keys(deduped[existing_idx])
            if new_u:
                by_url_key[new_u] = existing_idx
            if new_n:
                by_name_key[new_n] = existing_idx
            if ukey:
                by_url_key[ukey] = existing_idx
            if nkey:
                by_name_key[nkey] = existing_idx
        else:
            idx = len(deduped)
            deduped.append(item)
            if ukey:
                by_url_key[ukey] = idx
            if nkey:
                by_name_key[nkey] = idx

    return deduped


def _extract_snippet_around(text: str, start: int, end: int, radius: int = 90) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    snippet = re.sub(r"\s+", " ", text[lo:hi]).strip()
    return snippet[:220]


def _scan_deterministic_mentions(
    lectures: List[Dict[str, Any]],
    slides_text: str = "",
) -> List[Dict[str, Any]]:
    """
    Fast deterministic pass over lecture cues and slide text:
    1. Matches curated academic/medical/AI journals, portals, and datasets with exact timestamps.
    2. Extracts explicit external https:// URLs from slides and transcripts.
    """
    found_by_key: Dict[str, Dict[str, Any]] = {}

    def _register(item: Dict[str, Any]) -> None:
        norm = normalize_explore_url(item.get("url", ""))
        if not norm:
            return
        item["url"] = norm
        key = canonical_url_key(norm)
        if key not in found_by_key:
            found_by_key[key] = item

    # 1. Scan lecture cues for curated registry entries and explicit URLs
    for lec in lectures or []:
        vid = str(lec.get("video_id") or "")
        ltitle = str(lec.get("title") or f"Lecture {vid}")
        cues = lec.get("cues") or []
        for cue in cues:
            if not isinstance(cue, dict):
                continue
            txt = str(cue.get("text") or "").strip()
            if not txt:
                continue
            ts = str(cue.get("time") or "00:00").strip()

            # Check curated registry
            for entry in CURATED_EXPLORE_REGISTRY:
                for pat in entry["patterns"]:
                    m = re.search(pat, txt, flags=re.IGNORECASE)
                    if m:
                        _register({
                            "name": entry["name"],
                            "url": entry["url"],
                            "link_type": entry["link_type"],
                            "description": entry["default_description"],
                            "source_video_id": vid,
                            "source_lecture_title": ltitle,
                            "source_timestamp": ts,
                            "source_quote": _extract_snippet_around(txt, m.start(), m.end()),
                            "source_type": "transcript",
                        })
                        break

            # Check explicit URLs in transcript
            for um in _URL_REGEX.finditer(txt):
                raw_u = um.group(0)
                norm = normalize_explore_url(raw_u)
                if not norm:
                    continue
                host = urlparse(norm).netloc.replace("www.", "")
                _register({
                    "name": host,
                    "url": norm,
                    "link_type": "portal",
                    "description": f"External resource mentioned during {ltitle}.",
                    "source_video_id": vid,
                    "source_lecture_title": ltitle,
                    "source_timestamp": ts,
                    "source_quote": _extract_snippet_around(txt, um.start(), um.end()),
                    "source_type": "transcript",
                })

    # 2. Scan slides text for curated registry entries and explicit URLs
    if slides_text:
        for entry in CURATED_EXPLORE_REGISTRY:
            for pat in entry["patterns"]:
                m = re.search(pat, slides_text, flags=re.IGNORECASE)
                if m:
                    _register({
                        "name": entry["name"],
                        "url": entry["url"],
                        "link_type": entry["link_type"],
                        "description": entry["default_description"],
                        "source_video_id": "",
                        "source_lecture_title": "Course Slides",
                        "source_timestamp": "",
                        "source_quote": _extract_snippet_around(slides_text, m.start(), m.end()),
                        "source_type": "slide_ppt",
                    })
                    break

        for um in _URL_REGEX.finditer(slides_text):
            raw_u = um.group(0)
            norm = normalize_explore_url(raw_u)
            if not norm:
                continue
            host = urlparse(norm).netloc.replace("www.", "")
            _register({
                "name": host,
                "url": norm,
                "link_type": "portal",
                "description": "External link referenced in course slides.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": _extract_snippet_around(slides_text, um.start(), um.end()),
                "source_type": "slide_ppt",
            })

    return list(found_by_key.values())


def _parse_links_json(raw_text: str) -> List[Dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?\s*", "", (raw_text or "").strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        return []
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        m = re.search(r"\[[\s\S]*\]", cleaned)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, list) else []
            except Exception:
                return []
    return []


def extract_mentioned_links(
    course_name: str,
    lectures: List[Dict[str, Any]],
    slides_text: str = "",
) -> List[Dict[str, Any]]:
    """
    Extract journals, research portals, datasets, and external explore links mentioned
    in course lectures and slides. Combines:
      1. Curated canonical registry + explicit URL regex scan (zero hallucination, exact timestamps).
      2. Optional LLM discovery pass to capture any additional journals/portals/tools and enrich context.
    """
    deterministic_items = deduplicate_mentioned_links(_scan_deterministic_mentions(lectures, slides_text))

    # Build compact transcript + slide excerpts for LLM discovery pass
    excerpt_parts: List[str] = []
    lecture_lookup: Dict[str, Tuple[str, str]] = {}
    for lec in (lectures or [])[:25]:
        vid = str(lec.get("video_id") or "")
        ltitle = str(lec.get("title") or f"Lecture {vid}")
        lecture_lookup[vid] = (vid, ltitle)
        cues = lec.get("cues") or []
        if not cues:
            continue
        lines = [f"[{c.get('time') or '00:00'}] {str(c.get('text') or '').strip()}" for c in cues if str(c.get("text") or "").strip()]
        if lines:
            excerpt_parts.append(f"=== Lecture: {ltitle} (video_id={vid}) ===\n" + "\n".join(lines)[:5000])

    transcripts_blob = "\n\n".join(excerpt_parts)[:60000]
    slides_blob = (slides_text or "")[:20000]

    if not transcripts_blob and not slides_blob:
        return deterministic_items

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not groq_key and not gemini_key:
        return deterministic_items

    system_prompt = (
        f"You are an academic research curator for the course '{course_name}'. "
        "Scan the lecture transcripts and slide text to identify Journals, Research Portals, "
        "Datasets, Guidelines, Tools, or Websites that the professor mentions for students to explore "
        "(for example: JAMA, NEJM, The Lancet, Nature Medicine, PubMed, ClinicalTrials.gov, FDA SaMD, "
        "PhysioNet, MIMIC, Kaggle, Hugging Face, arXiv, specialized medical/AI associations, or open datasets).\n"
        "Do NOT include individual textbook titles or internal LMS/Zoom/Google Drive links.\n\n"
        "Return ONLY a valid JSON array of objects with keys:\n"
        "- name: (string) Clear display name of the journal, portal, dataset, or website\n"
        "- url: (string) Official canonical HTTPS homepage URL (must be a real, well-known official URL)\n"
        "- link_type: ('journal' | 'portal' | 'dataset' | 'tool' | 'guideline')\n"
        "- description: (string) 1 concise sentence explaining why the professor mentioned it for students to explore\n"
        "- source_video_id: (string) video_id from the lecture header if from a transcript, else ''\n"
        "- source_lecture_title: (string) Lecture title or 'Course Slides'\n"
        "- source_timestamp: (string) Timestamp like '18:42' if from transcript, else ''\n"
        "- source_quote: (string) Short verbatim phrase where it was mentioned\n\n"
        "If none are mentioned, return []."
    )

    user_prompt = (
        f"Course: {course_name}\n\n"
        f"--- LECTURE TRANSCRIPTS ---\n{transcripts_blob}\n\n"
        f"--- SLIDES TEXT ---\n{slides_blob}\n\n"
        "Return JSON array only:"
    )

    llm_items: List[Dict[str, Any]] = []
    try:
        from backend.llm_router import llm_router, TaskType

        raw = llm_router.invoke_chat(
            task_type=TaskType.SUMMARY_SECTIONS,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=False,
            temperature=0.1,
            max_tokens=2500,
            groq_max_tokens=2500,
            timeout=30,
            groq_timeout=25,
            log_prefix="[MentionedLinks]",
            caller="mentioned_links_extractor",
            course_name=course_name,
        )
        if isinstance(raw, str) and raw.strip():
            llm_items = _parse_links_json(raw)
    except Exception as exc:
        logger.warning(f"[MentionedLinks] LLM discovery pass skipped/failed: {exc}")

    combined: List[Dict[str, Any]] = list(deterministic_items)
    for raw_item in llm_items:
        if not isinstance(raw_item, dict):
            continue
        name = str(raw_item.get("name") or "").strip()
        norm_url = normalize_explore_url(str(raw_item.get("url") or ""))
        if not name or not norm_url:
            continue
        ltype = str(raw_item.get("link_type") or "portal").strip().lower()
        if ltype not in ("journal", "portal", "dataset", "tool", "guideline"):
            ltype = "portal"
        desc = str(raw_item.get("description") or "").strip()[:300]
        svid = str(raw_item.get("source_video_id") or "").strip()
        sltitle = str(raw_item.get("source_lecture_title") or "").strip()
        if svid in lecture_lookup and not sltitle:
            sltitle = lecture_lookup[svid][1]
        sts = str(raw_item.get("source_timestamp") or "").strip()
        squote = str(raw_item.get("source_quote") or "").strip()[:220]

        combined.append({
            "name": name[:160],
            "url": norm_url,
            "link_type": ltype,
            "description": desc or f"Recommended {ltype} mentioned in {course_name}.",
            "source_video_id": svid,
            "source_lecture_title": sltitle or "Course Lecture",
            "source_timestamp": sts,
            "source_quote": squote,
            "source_type": "transcript" if svid else "slide_ppt",
        })

    return deduplicate_mentioned_links(combined)
