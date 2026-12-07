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
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse

logger = logging.getLogger("lecturescribe.mentioned_links")

# Curated registry of authoritative academic/medical/AI journals, portals, and datasets.
# Uses plain lowercase phrase aliases (and optional context_keywords for ambiguous acronyms)
# instead of regexes—preventing LLM URL hallucinations while staying easy to maintain.
CURATED_EXPLORE_REGISTRY: List[Dict[str, Any]] = [
    {
        "name": "JAMA (Journal of the American Medical Association)",
        "url": "https://jamanetwork.com/journals/jama",
        "url_aliases": ["jamanetwork.com"],
        "link_type": "journal",
        "default_description": "Peer-reviewed medical journal covering clinical research, healthcare policy, and medical AI.",
        "aliases": ("jama", "jama network", "journal of the american medical association"),
    },
    {
        "name": "NEJM (New England Journal of Medicine)",
        "url": "https://www.nejm.org/",
        "link_type": "journal",
        "default_description": "Leading peer-reviewed medical journal publishing clinical trials and medical breakthroughs.",
        "aliases": ("nejm", "new england journal of medicine"),
    },
    {
        "name": "NEJM AI",
        "url": "https://ai.nejm.org/",
        "link_type": "journal",
        "default_description": "NEJM's dedicated journal for artificial intelligence and machine learning in clinical medicine.",
        "aliases": ("nejm ai",),
    },
    {
        "name": "The Lancet",
        "url": "https://www.thelancet.com/",
        "link_type": "journal",
        "default_description": "Global peer-reviewed medical journal covering clinical medicine and public health.",
        "aliases": ("the lancet", "lancet"),
    },
    {
        "name": "The Lancet Digital Health",
        "url": "https://www.thelancet.com/journals/landig/home",
        "link_type": "journal",
        "default_description": "Open-access Lancet journal focused on digital health, clinical AI, and biomedical informatics.",
        "aliases": ("lancet digital health", "the lancet digital health"),
    },
    {
        "name": "Nature Medicine",
        "url": "https://www.nature.com/nm/",
        "link_type": "journal",
        "default_description": "High-impact journal publishing translational biomedical research and healthcare AI studies.",
        "aliases": ("nature medicine",),
    },
    {
        "name": "Nature Digital Medicine (npj Digital Medicine)",
        "url": "https://www.nature.com/npjdigitalmed/",
        "link_type": "journal",
        "default_description": "Open-access Nature Partner Journal dedicated to digital medicine and clinical AI.",
        "aliases": ("npj digital medicine", "nature digital medicine"),
    },
    {
        "name": "BMJ (British Medical Journal)",
        "url": "https://www.bmj.com/",
        "link_type": "journal",
        "default_description": "International peer-reviewed medical journal covering clinical practice and healthcare research.",
        "aliases": ("bmj", "british medical journal"),
    },
    {
        "name": "PubMed",
        "url": "https://pubmed.ncbi.nlm.nih.gov/",
        "url_aliases": ["ncbi.nlm.nih.gov/pubmed"],
        "link_type": "portal",
        "default_description": "NCBI's free biomedical literature search engine indexing MEDLINE and life science journals.",
        "aliases": ("pubmed", "medline"),
    },
    {
        "name": "PubMed Central (PMC)",
        "url": "https://pmc.ncbi.nlm.nih.gov/",
        "url_aliases": ["ncbi.nlm.nih.gov/pmc"],
        "link_type": "portal",
        "default_description": "Free full-text archive of biomedical and life sciences journal literature at NIH/NLM.",
        "aliases": ("pubmed central", "pmc"),
    },
    {
        "name": "ClinicalTrials.gov",
        "url": "https://clinicaltrials.gov/",
        "link_type": "portal",
        "default_description": "Registry and results database of publicly and privately supported clinical studies worldwide.",
        "aliases": ("clinicaltrials gov", "clinical trials gov"),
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
        "aliases": ("samd",),
        "contextual_aliases": {
            "fda": ("ai", "ml", "samd", "device", "devices", "medical"),
        },
    },
    {
        "name": "World Health Organization (WHO) Digital Health",
        "url": "https://www.who.int/health-topics/digital-health",
        "url_aliases": ["who.int"],
        "link_type": "guideline",
        "default_description": "WHO guidelines and global governance frameworks for ethics and AI in healthcare.",
        "aliases": ("world health organization",),
        "contextual_aliases": {
            "who": ("ai", "digital", "health", "guideline", "guidelines", "ethics"),
        },
    },
    {
        "name": "PhysioNet",
        "url": "https://physionet.org/",
        "link_type": "dataset",
        "default_description": "Open-access repository of physiologic signals and clinical datasets (including MIMIC).",
        "aliases": ("physionet",),
    },
    {
        "name": "MIMIC Clinical Database",
        "url": "https://physionet.org/content/mimiciv/",
        "url_aliases": ["mimic.mit.edu", "physionet.org/content/mimiciii"],
        "link_type": "dataset",
        "default_description": "De-identified critical care electronic health record dataset widely used in healthcare ML.",
        "aliases": ("mimic", "mimic iii", "mimic iv", "mimic 3", "mimic 4"),
    },
    {
        "name": "arXiv",
        "url": "https://arxiv.org/",
        "link_type": "portal",
        "default_description": "Open-access preprint archive for computer science, machine learning, statistics, and quantitative biology.",
        "aliases": ("arxiv",),
    },
    {
        "name": "Google Scholar",
        "url": "https://scholar.google.com/",
        "link_type": "portal",
        "default_description": "Broad academic search engine for scholarly articles, citations, and conference papers.",
        "aliases": ("google scholar",),
    },
    {
        "name": "IEEE Xplore",
        "url": "https://ieeexplore.ieee.org/",
        "link_type": "journal",
        "default_description": "Digital library of IEEE journals, transactions, and engineering/AI conference proceedings.",
        "aliases": ("ieee xplore", "ieee transactions"),
    },
    {
        "name": "Papers with Code",
        "url": "https://paperswithcode.com/",
        "link_type": "portal",
        "default_description": "Curated ML research papers paired with open-source code implementations and benchmarks.",
        "aliases": ("papers with code",),
    },
    {
        "name": "Hugging Face",
        "url": "https://huggingface.co/",
        "link_type": "tool",
        "default_description": "Open-source hub for pretrained models, datasets, and ML demos.",
        "aliases": ("hugging face", "huggingface"),
    },
    {
        "name": "Kaggle",
        "url": "https://www.kaggle.com/",
        "link_type": "dataset",
        "default_description": "Data science platform hosting public datasets, notebooks, and ML competitions.",
        "aliases": ("kaggle",),
    },
    {
        "name": "UCI Machine Learning Repository",
        "url": "https://archive.ics.uci.edu/",
        "link_type": "dataset",
        "default_description": "Classic benchmark collection of machine learning datasets maintained by UC Irvine.",
        "aliases": ("uci ml repository", "uci machine learning repository"),
    },
]

VALID_LINK_TYPES = (
    "paper",
    "journal",
    "notebook",
    "repo",
    "dataset",
    "tool",
    "video",
    "guideline",
    "docs",
    "portal",
)

MAX_LLM_ENRICH_BATCH = 35
MAX_SNIPPET_CHARS = 220
CONTEXT_WINDOW_WORDS = 8

_TOKEN_STRIP_CHARS = ".,;:!?()[]{}<>\"'`"
_URL_CONTINUATION_SUFFIXES = ("/", "-", "_", "=", "%", "&", "?")
_NON_CONTINUATION_PREFIXES = (
    "http://",
    "https://",
    "slide ",
    "figure ",
    "table ",
    "references",
)

_GENERIC_ANCHOR_TEXTS = {
    "link",
    "here",
    "click here",
    "read more",
    "more",
    "source",
    "url",
    "website",
    "site",
    "paper",
    "article",
    "pdf",
    "ref",
    "reference",
}

# Hosts commonly written without an explicit https:// scheme on slides
_KNOWN_BARE_HOSTS = frozenset({
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "kaggle.com",
    "huggingface.co",
    "colab.research.google.com",
    "nbviewer.org",
    "nbviewer.jupyter.org",
    "mybinder.org",
    "deepnote.com",
    "observablehq.com",
    "lightning.ai",
    "raw.githubusercontent.com",
    "arxiv.org",
    "biorxiv.org",
    "medrxiv.org",
    "openreview.net",
    "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "physionet.org",
    "clinicaltrials.gov",
    "archive.ics.uci.edu",
    "zenodo.org",
    "paperswithcode.com",
    "scholar.google.com",
    "youtu.be",
    "youtube.com",
    "pytorch.org",
    "tensorflow.org",
    "scikit-learn.org",
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "ai.google.dev",
    "fda.gov",
    "who.int",
    "nejm.org",
    "thelancet.com",
    "jamanetwork.com",
    "nature.com",
    "bmj.com",
    "ieee.org",
    "ieeexplore.ieee.org",
    "doi.org",
})

# TLDs accepted for arbitrary bare host/path tokens (e.g., stanford.edu/class/cs229)
_ACADEMIC_BARE_TLDS = frozenset({"org", "edu", "gov", "io", "ai", "dev"})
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


def _strip_trailing_url_punctuation(url: str) -> str:
    """Strip trailing prose punctuation while preserving balanced closing brackets inside URLs."""
    u = (url or "").strip()
    while u:
        last = u[-1]
        if last in ".,;:!?\"'`>":
            u = u[:-1]
        elif last == ")" and u.count(")") > u.count("("):
            u = u[:-1]
        elif last == "]" and u.count("]") > u.count("["):
            u = u[:-1]
        elif last == "}" and u.count("}") > u.count("{"):
            u = u[:-1]
        else:
            break
    return u


def normalize_explore_url(raw_url: str) -> str:
    """Validate and normalize an external HTTP(S) URL; strips fragments and tracking params."""
    u = _strip_trailing_url_punctuation(raw_url)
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


def _collapse_whitespace(text: str) -> str:
    return " ".join((text or "").split())


def canonical_name_key(name: str) -> str:
    """Normalized entity name key for deduplicating equivalent titles."""
    text = (name or "").strip().lower()
    if text.startswith("the "):
        text = text[4:].strip()
    alnum_spaced = "".join(ch if ch.isalnum() else " " for ch in text)
    return " ".join(alnum_spaced.split())


def match_curated_entry(name: str = "", url: str = "") -> Optional[Dict[str, Any]]:
    """
    Map an extracted link to its canonical curated registry entry when it refers
    to the same journal, portal, dataset, or guideline.
    Avoids collapsing specific deep paper URLs unless the name itself is an exact match.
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
            short_norm = canonical_name_key(entry["name"].split("(")[0].strip())
            alias_norms = {entry_name_norm, short_norm} | {
                canonical_name_key(a) for a in entry.get("aliases", ())
            }
            if name_norm in alias_norms:
                return entry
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
        if path.lower().endswith(".ipynb"):
            nb_file = path.rsplit("/", 1)[-1]
            return f"{nb_file} ({host})"
        if host == "colab.research.google.com":
            return f"Colab Notebook ({path[:40]})" if path else "Google Colab Notebook"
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


def _is_meaningful_anchor_text(anchor_text: str, url: str) -> bool:
    """Return True when hyperlink anchor text is descriptive enough to serve as a display title."""
    cleaned = _collapse_whitespace(anchor_text)
    if len(cleaned) < 4 or cleaned.lower() in _GENERIC_ANCHOR_TEXTS:
        return False
    if cleaned.lower().startswith(("http://", "https://", "www.")):
        return False
    return not _is_bare_hostname(cleaned, url)


def classify_url_link_type(url: str, anchor_text: str = "", slide_title: str = "") -> str:
    """Deterministically classify an external URL into a canonical study category."""
    norm = normalize_explore_url(url) or (url or "").strip()
    try:
        parsed = urlparse(norm)
        host = (parsed.netloc or "").lower().removeprefix("www.")
        path = (parsed.path or "").lower()
    except Exception:
        return "portal"

    # 1. Academic papers, DOIs, and preprints
    if (
        host in {"doi.org", "biorxiv.org", "medrxiv.org", "openreview.net", "aclanthology.org", "proceedings.mlr.press"}
        or (host == "arxiv.org" and path.startswith(("/abs/", "/pdf/", "/html/")))
        or (host in {"pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov"} and len(path.strip("/")) > 2)
        or (host == "semanticscholar.org" and "/paper/" in path)
    ):
        return "paper"

    # 2. Interactive notebooks & live coding demos (Colab, Jupyter .ipynb, Kaggle Code, Binder, Deepnote)
    if (
        host in {
            "colab.research.google.com",
            "nbviewer.org",
            "nbviewer.jupyter.org",
            "mybinder.org",
            "deepnote.com",
            "observablehq.com",
            "lightning.ai",
        }
        or path.endswith(".ipynb")
        or (host == "kaggle.com" and ("/code/" in path or "/kernels/" in path))
    ):
        return "notebook"

    # 3. Code repositories
    if (
        host in {"github.com", "gitlab.com", "bitbucket.org", "gist.github.com"}
        or host.endswith(".github.io")
    ):
        return "repo"

    # 3. Datasets & benchmarks
    if (
        host in {"physionet.org", "archive.ics.uci.edu", "zenodo.org", "figshare.com", "data.gov", "openml.org"}
        or (host == "kaggle.com" and ("/datasets" in path or "/competitions" in path))
        or (host == "huggingface.co" and "/datasets" in path)
    ):
        return "dataset"

    # 4. Videos & talks
    if host in {"youtube.com", "youtu.be", "m.youtube.com"}:
        return "video"

    # 5. Clinical / regulatory guidelines
    if host in {"fda.gov", "who.int", "cdc.gov", "nice.org.uk", "nih.gov"}:
        return "guideline"

    # 6. Journals & publishers
    if host in {
        "jamanetwork.com",
        "nejm.org",
        "ai.nejm.org",
        "thelancet.com",
        "nature.com",
        "bmj.com",
        "science.org",
        "cell.com",
        "ieeexplore.ieee.org",
        "dl.acm.org",
        "springer.com",
        "link.springer.com",
        "sciencedirect.com",
    }:
        return "journal"

    # 7. Documentation & tutorials
    if (
        host.startswith("docs.")
        or host.endswith(("readthedocs.io", "readthedocs.org"))
        or host in {"pytorch.org", "tensorflow.org", "scikit-learn.org", "pandas.pydata.org", "numpy.org", "developer.mozilla.org"}
        or "/docs/" in path
    ):
        return "docs"

    # 8. AI/ML tools & model hubs
    if host in {"huggingface.co", "streamlit.app", "gradio.app", "wandb.ai", "langchain.com", "openai.com", "anthropic.com", "ai.google.dev"}:
        return "tool"

    # Context fallback from anchor/slide heading
    context = f"{anchor_text} {slide_title}".lower()
    if any(k in context for k in ("colab", "jupyter", "ipynb", "notebook")):
        return "notebook"
    if any(k in context for k in ("dataset", "benchmark", "corpus")):
        return "dataset"
    if any(k in context for k in ("github", "code", "repository")):
        return "repo"
    if any(k in context for k in ("paper", "preprint", "study", "trial", "citation")):
        return "paper"
    return "portal"


def _tokenize_words_with_spans(text: str) -> List[Tuple[str, int, int]]:
    """Split text into lowercase alphanumeric words with exact (start, end) character offsets."""
    tokens: List[Tuple[str, int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i].isalnum():
            start = i
            while i < n and text[i].isalnum():
                i += 1
            tokens.append((text[start:i].lower(), start, i))
        else:
            i += 1
    return tokens


def _find_curated_entry_span(
    word_tokens: List[Tuple[str, int, int]],
    entry: Dict[str, Any],
) -> Optional[Tuple[int, int]]:
    """Locate a curated registry entry in pre-tokenized text via exact phrase or contextual-acronym matching."""
    words = [w for w, _, _ in word_tokens]
    total_words = len(words)

    for alias in entry.get("aliases", ()):
        alias_words = canonical_name_key(alias).split()
        k = len(alias_words)
        if k == 0 or k > total_words:
            continue
        for idx in range(total_words - k + 1):
            if words[idx : idx + k] == alias_words:
                return word_tokens[idx][1], word_tokens[idx + k - 1][2]

    for trigger, required_context in (entry.get("contextual_aliases") or {}).items():
        trigger_lower = trigger.lower()
        required_set = {kw.lower() for kw in required_context}
        for idx, word in enumerate(words):
            if word != trigger_lower:
                continue
            window_lo = max(0, idx - CONTEXT_WINDOW_WORDS)
            window_hi = min(total_words, idx + CONTEXT_WINDOW_WORDS + 1)
            if any(words[j] in required_set for j in range(window_lo, window_hi) if j != idx):
                return word_tokens[idx][1], word_tokens[idx][2]

    return None


def _rejoin_wrapped_urls(text: str) -> str:
    """Rejoin HTTP(S) URLs broken across PDF line wraps using line-by-line inspection."""
    if not text or "\n" not in text:
        return text or ""

    raw_lines = text.splitlines()
    merged: List[str] = []
    for line in raw_lines:
        stripped_next = line.strip()
        if merged and stripped_next:
            prev_line = merged[-1]
            prev_tokens = prev_line.split()
            last_token = prev_tokens[-1] if prev_tokens else ""
            next_lower = stripped_next.lower()
            is_single_url_fragment = " " not in stripped_next
            is_blocked_prefix = next_lower.startswith(_NON_CONTINUATION_PREFIXES) or (
                len(stripped_next) >= 2 and stripped_next[0].isdigit() and stripped_next[1] == "."
            )
            if (
                last_token.lower().startswith(("http://", "https://"))
                and is_single_url_fragment
                and not is_blocked_prefix
                and (
                    last_token.endswith(_URL_CONTINUATION_SUFFIXES)
                    or "/" in stripped_next
                    or "." in stripped_next
                )
            ):
                merged[-1] = prev_line + stripped_next
                continue
        merged.append(line)
    return "\n".join(merged)


def _is_valid_doi_token(token: str) -> bool:
    """Return True for a valid DOI identifier like '10.1056/NEJMoa2022926'."""
    if not token.startswith("10.") or "/" not in token:
        return False
    registrant, _, suffix = token[3:].partition("/")
    return 4 <= len(registrant) <= 9 and registrant.isdigit() and len(suffix) >= 2


def _is_valid_arxiv_id(token: str) -> bool:
    """Return True for modern arXiv IDs like '2303.08774' or '2303.08774v2'."""
    base = token.lower()
    if "v" in base:
        base, _, ver = base.partition("v")
        if not ver.isdigit():
            return False
    left, sep, right = base.partition(".")
    return bool(sep) and len(left) == 4 and left.isdigit() and 4 <= len(right) <= 5 and right.isdigit()


def _parse_bare_domain_token(token: str) -> str:
    """Convert a bare domain token (e.g. 'github.com/org/repo' or 'www.site.org') into an https:// URL."""
    if "@" in token or ".." in token or "." not in token:
        return ""
    lower = token.lower()
    if lower.startswith("www."):
        return f"https://{token}"
    host_part = lower.split("/", 1)[0].split("?", 1)[0]
    if not host_part or any(ch.isspace() for ch in host_part):
        return ""
    if host_part in _KNOWN_BARE_HOSTS:
        return f"https://{token}"
    labels = host_part.split(".")
    if len(labels) < 2 or any(not lbl or not lbl[0].isalnum() for lbl in labels):
        return ""
    tld = labels[-1]
    # Require a path when matching generic academic TLDs to avoid false positives on abbreviations
    if tld in _ACADEMIC_BARE_TLDS and "/" in token and any(ch.isalpha() for ch in labels[-2]):
        return f"https://{token}"
    return ""


def _iter_whitespace_tokens_with_spans(text: str) -> List[Tuple[str, int, int]]:
    """Split text on whitespace while preserving exact (start, end) character offsets."""
    tokens: List[Tuple[str, int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        if not text[i].isspace():
            start = i
            while i < n and not text[i].isspace():
                i += 1
            tokens.append((text[start:i], start, i))
        else:
            i += 1
    return tokens


def _extract_text_urls_and_identifiers(text: str) -> List[Tuple[str, int, int]]:
    """
    Extract normalized external URLs from raw text using token parsing + urllib.parse (no regexes):
      1. Explicit https?:// URLs (after rejoining PDF line-wrapped URLs)
      2. Bare domains (www.* and common academic/code/data hosts)
      3. DOIs (doi:10.xxxx/... or 10.xxxx/...) -> https://doi.org/...
      4. arXiv IDs (arXiv:YYMM.NNNNN) -> https://arxiv.org/abs/...
    Returns deduplicated (normalized_url, start_offset, end_offset) tuples.
    """
    if not text:
        return []
    prepared = _rejoin_wrapped_urls(text)
    raw_tokens = _iter_whitespace_tokens_with_spans(prepared)
    extracted: List[Tuple[str, int, int]] = []
    seen_keys: set = set()

    def _add(candidate_url: str, start: int, end: int) -> None:
        norm = normalize_explore_url(candidate_url)
        if not norm:
            return
        ckey = canonical_url_key(norm)
        if ckey in seen_keys:
            return
        seen_keys.add(ckey)
        extracted.append((norm, start, end))

    for idx, (raw_tok, start, end) in enumerate(raw_tokens):
        cleaned = _strip_trailing_url_punctuation(raw_tok.lstrip(_TOKEN_STRIP_CHARS))
        if not cleaned:
            continue
        lower = cleaned.lower()

        if lower.startswith(("http://", "https://")):
            _add(cleaned, start, end)
            continue

        if lower.startswith("doi:"):
            doi_val = cleaned[4:].strip(_TOKEN_STRIP_CHARS)
            if _is_valid_doi_token(doi_val):
                _add(f"https://doi.org/{doi_val}", start, end)
            continue

        if _is_valid_doi_token(cleaned):
            _add(f"https://doi.org/{cleaned}", start, end)
            continue

        if lower.startswith("arxiv:"):
            arxiv_val = cleaned[6:].strip(_TOKEN_STRIP_CHARS)
            if not arxiv_val and idx + 1 < len(raw_tokens):
                arxiv_val = raw_tokens[idx + 1][0].strip(_TOKEN_STRIP_CHARS)
            if _is_valid_arxiv_id(arxiv_val):
                _add(f"https://arxiv.org/abs/{arxiv_val}", start, end)
            continue

        bare_url = _parse_bare_domain_token(cleaned)
        if bare_url:
            _add(bare_url, start, end)

    return extracted


def _extract_snippet_around(text: str, start: int, end: int, radius: int = 90) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return _collapse_whitespace(text[lo:hi])[:MAX_SNIPPET_CHARS]


def _scan_deterministic_mentions(
    lectures: List[Dict[str, Any]],
    slides_text: str = "",
    slide_decks: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Fast deterministic pass over lecture cues, structured slide decks (zero truncation),
    and legacy flat slide text:
      1. Extracts embedded PDF /URI and PPTX hyperlinks with exact deck & Slide N provenance.
      2. Matches curated academic/medical/AI journals, portals, and datasets.
      3. Extracts explicit URLs, bare domains, DOIs, and arXiv IDs with domain classification.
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
        else:
            found_by_key[key] = _merge_link_items(found_by_key[key], item)

    # 1. Scan lecture cues for curated registry entries and explicit URLs/identifiers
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
            cue_words = _tokenize_words_with_spans(txt)

            for entry in CURATED_EXPLORE_REGISTRY:
                span = _find_curated_entry_span(cue_words, entry)
                if span:
                    _register({
                        "name": entry["name"],
                        "url": entry["url"],
                        "link_type": entry["link_type"],
                        "description": entry["default_description"],
                        "source_video_id": vid,
                        "source_lecture_title": ltitle,
                        "source_timestamp": ts,
                        "source_quote": _extract_snippet_around(txt, span[0], span[1]),
                        "source_type": "transcript",
                    })

            for norm, start, end in _extract_text_urls_and_identifiers(txt):
                _register({
                    "name": _derive_url_display_name(norm),
                    "url": norm,
                    "link_type": classify_url_link_type(norm),
                    "description": f"External resource mentioned during {ltitle}.",
                    "source_video_id": vid,
                    "source_lecture_title": ltitle,
                    "source_timestamp": ts,
                    "source_quote": _extract_snippet_around(txt, start, end),
                    "source_type": "transcript",
                })

    # 2. Scan structured slide decks (ALL slides/pages, zero truncation, preserving embedded hyperlinks)
    for deck in slide_decks or []:
        if not isinstance(deck, dict):
            continue
        deck_title = str(deck.get("title") or deck.get("filename") or "Course Slides").strip()
        deck_filename = str(deck.get("filename") or "").lower()
        deck_video_id = str(deck.get("video_id") or "").strip()
        deck_source_type = "slide_pdf" if deck_filename.endswith(".pdf") else "slide_ppt"

        for slide in deck.get("slides") or []:
            if not isinstance(slide, dict):
                continue
            slide_num = slide.get("slide_number") or 1
            slide_title = str(slide.get("title") or f"Slide {slide_num}").strip()
            slide_ts = f"Slide {slide_num}"
            combined_slide_text = "\n".join(
                part for part in (str(slide.get("text") or "").strip(), str(slide.get("notes") or "").strip()) if part
            )
            slide_context_quote = _collapse_whitespace(f"{slide_title}: {combined_slide_text}")[:MAX_SNIPPET_CHARS]

            # 2a. Embedded clickable hyperlinks (PDF /Annots /URI and PPTX run/shape links)
            for embedded in slide.get("links") or []:
                if not isinstance(embedded, dict):
                    continue
                norm = normalize_explore_url(str(embedded.get("url") or ""))
                if not norm:
                    continue
                anchor_text = str(embedded.get("anchor_text") or "").strip()
                display_name = (
                    anchor_text if _is_meaningful_anchor_text(anchor_text, norm) else _derive_url_display_name(norm)
                )
                ltype = classify_url_link_type(norm, anchor_text=anchor_text, slide_title=slide_title)
                _register({
                    "name": display_name[:160],
                    "url": norm,
                    "link_type": ltype,
                    "description": f"Linked on {slide_ts} ({slide_title}) of {deck_title}.",
                    "source_video_id": deck_video_id,
                    "source_lecture_title": deck_title,
                    "source_timestamp": slide_ts,
                    "source_quote": slide_context_quote,
                    "source_type": deck_source_type,
                })

            if not combined_slide_text:
                continue

            # 2b. Curated registry mentions on this slide
            slide_words = _tokenize_words_with_spans(combined_slide_text)
            for entry in CURATED_EXPLORE_REGISTRY:
                span = _find_curated_entry_span(slide_words, entry)
                if span:
                    _register({
                        "name": entry["name"],
                        "url": entry["url"],
                        "link_type": entry["link_type"],
                        "description": entry["default_description"],
                        "source_video_id": deck_video_id,
                        "source_lecture_title": deck_title,
                        "source_timestamp": slide_ts,
                        "source_quote": _extract_snippet_around(combined_slide_text, span[0], span[1]),
                        "source_type": deck_source_type,
                    })

            # 2c. Explicit URLs, bare domains, DOIs, and arXiv IDs in slide text/notes
            prepared_slide = _rejoin_wrapped_urls(combined_slide_text)
            for norm, start, end in _extract_text_urls_and_identifiers(combined_slide_text):
                ltype = classify_url_link_type(norm, slide_title=slide_title)
                _register({
                    "name": _derive_url_display_name(norm),
                    "url": norm,
                    "link_type": ltype,
                    "description": f"Referenced on {slide_ts} ({slide_title}) of {deck_title}.",
                    "source_video_id": deck_video_id,
                    "source_lecture_title": deck_title,
                    "source_timestamp": slide_ts,
                    "source_quote": _extract_snippet_around(prepared_slide, start, end),
                    "source_type": deck_source_type,
                })

    # 3. Legacy flat slides_text fallback (backward-compatible for callers without slide_decks)
    if slides_text:
        flat_words = _tokenize_words_with_spans(slides_text)
        for entry in CURATED_EXPLORE_REGISTRY:
            span = _find_curated_entry_span(flat_words, entry)
            if span:
                _register({
                    "name": entry["name"],
                    "url": entry["url"],
                    "link_type": entry["link_type"],
                    "description": entry["default_description"],
                    "source_video_id": "",
                    "source_lecture_title": "Course Slides",
                    "source_timestamp": "",
                    "source_quote": _extract_snippet_around(slides_text, span[0], span[1]),
                    "source_type": "slide_ppt",
                })

        prepared_flat = _rejoin_wrapped_urls(slides_text)
        for norm, start, end in _extract_text_urls_and_identifiers(slides_text):
            _register({
                "name": _derive_url_display_name(norm),
                "url": norm,
                "link_type": classify_url_link_type(norm),
                "description": "External link referenced in course slides.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": _extract_snippet_around(prepared_flat, start, end),
                "source_type": "slide_ppt",
            })

    return list(found_by_key.values())


def _needs_llm_enrichment(item: Dict[str, Any]) -> bool:
    """Return True when a deterministic link still has a bare URL title or generic description."""
    if match_curated_entry(str(item.get("name") or ""), str(item.get("url") or "")):
        return False
    desc = str(item.get("description") or "").strip().lower()
    has_generic_desc = (
        _is_generic_description(desc)
        or desc.startswith("linked on slide ")
        or desc.startswith("referenced on slide ")
    )
    return _is_bare_hostname(str(item.get("name") or ""), str(item.get("url") or "")) or has_generic_desc


def _enrich_discovered_links_with_llm(
    course_name: str,
    items: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Batch-enrich discovered slide/transcript links using the LLM so raw URLs gain
    clean human-readable titles, accurate categories, and 1-sentence study relevance summaries.
    """
    candidates_with_idx = [(i, it) for i, it in enumerate(items) if _needs_llm_enrichment(it)][:MAX_LLM_ENRICH_BATCH]
    if not candidates_with_idx:
        return items

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not groq_key and not gemini_key:
        return items

    compact_payload = [
        {
            "idx": idx,
            "url": it.get("url", ""),
            "current_name": it.get("name", ""),
            "current_type": it.get("link_type", "portal"),
            "source": f"{it.get('source_lecture_title', '')} {it.get('source_timestamp', '')}".strip(),
            "context": str(it.get("source_quote") or "")[:180],
        }
        for idx, it in candidates_with_idx
    ]

    system_prompt = (
        f"You are an academic curriculum curator for '{course_name}'. "
        "You are given external URLs extracted from lecture slides and transcripts along with slide context. "
        "For EACH item, return a clean human-readable title, the best category, and a concise 1-sentence "
        "explanation of why this link matters for the lecture.\n"
        f"Allowed link_type values: {', '.join(VALID_LINK_TYPES)}.\n"
        "Return ONLY a JSON array of objects with keys: idx (int), name (string), link_type (string), description (string). "
        "Do NOT invent or modify URLs."
    )
    user_prompt = f"Links to analyze:\n{json.dumps(compact_payload, ensure_ascii=False)}\n\nReturn JSON array only:"

    try:
        from backend.llm_router import llm_router, TaskType

        raw = llm_router.invoke_chat(
            task_type=TaskType.SUMMARY_SECTIONS,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=False,
            temperature=0.1,
            max_tokens=2200,
            groq_max_tokens=2200,
            timeout=25,
            groq_timeout=20,
            log_prefix="[MentionedLinks:Enrich]",
            caller="mentioned_links_enrichment",
            course_name=course_name,
        )
        enriched_rows = _parse_links_json(raw) if isinstance(raw, str) and raw.strip() else []
    except Exception as exc:
        logger.warning(f"[MentionedLinks] LLM batch enrichment skipped/failed: {exc}")
        return items

    updated = [dict(it) for it in items]
    enriched_count = 0
    for row in enriched_rows:
        if not isinstance(row, dict):
            continue
        try:
            idx = int(row.get("idx"))
        except (TypeError, ValueError):
            continue
        if not (0 <= idx < len(updated)):
            continue
        new_name = str(row.get("name") or "").strip()
        new_type = str(row.get("link_type") or "").strip().lower()
        new_desc = str(row.get("description") or "").strip()
        if new_name and not _is_bare_hostname(new_name, updated[idx].get("url", "")):
            updated[idx]["name"] = new_name[:160]
        if new_type in VALID_LINK_TYPES:
            updated[idx]["link_type"] = new_type
        if new_desc:
            updated[idx]["description"] = new_desc[:300]
        enriched_count += 1

    logger.info(f"[MentionedLinks] LLM batch-enriched {enriched_count}/{len(candidates_with_idx)} slide/transcript links.")
    return updated


def _parse_links_json(raw_text: str) -> List[Dict[str, Any]]:
    """Extract a JSON array from LLM output without regexes (strips optional markdown code fences)."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        first_nl = cleaned.find("\n")
        cleaned = cleaned[first_nl + 1 :] if first_nl != -1 else cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()
    if not cleaned:
        return []
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
                return parsed if isinstance(parsed, list) else []
            except Exception:
                return []
    return []


def extract_mentioned_links(
    course_name: str,
    lectures: List[Dict[str, Any]],
    slides_text: str = "",
    slide_decks: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Extract journals, papers, code repos, datasets, tools, and external links mentioned
    in course lectures and slides. Combines:
      1. Zero-truncation deterministic pass over embedded PDF/PPTX hyperlinks, visible URLs,
         bare domains, DOIs, arXiv IDs, and the curated canonical registry.
      2. Batched LLM enrichment of discovered slide links (clean titles, categories, relevance).
      3. Optional LLM discovery pass over transcripts & slides for implicit mentions.
    """
    deterministic_items = deduplicate_mentioned_links(
        _scan_deterministic_mentions(lectures, slides_text=slides_text, slide_decks=slide_decks)
    )
    enriched_deterministic = _enrich_discovered_links_with_llm(course_name, deterministic_items)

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
        return enriched_deterministic

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not groq_key and not gemini_key:
        return enriched_deterministic

    system_prompt = (
        f"You are an academic research curator for the course '{course_name}'. "
        "Scan the lecture transcripts and slide text to identify Journals, Papers, Interactive Notebooks "
        "(Google Colab, Jupyter .ipynb, Kaggle Code, Binder, Deepnote), Code Repos, "
        "Research Portals, Datasets, Guidelines, Docs, Videos, Tools, or Websites that the professor mentions or demos for students to explore "
        "(for example: JAMA, NEJM, The Lancet, Nature Medicine, PubMed, ClinicalTrials.gov, FDA SaMD, "
        "PhysioNet, MIMIC, Kaggle, Hugging Face, GitHub repos, arXiv, specialized medical/AI associations, or open datasets).\n"
        "Do NOT include individual textbook titles or internal LMS/Zoom/Google Drive links.\n\n"
        "Return ONLY a valid JSON array of objects with keys:\n"
        "- name: (string) Clear display name of the resource\n"
        "- url: (string) Official canonical HTTPS URL (must be a real, well-known official URL)\n"
        f"- link_type: ({' | '.join(repr(t) for t in VALID_LINK_TYPES)})\n"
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

    combined: List[Dict[str, Any]] = list(enriched_deterministic)
    for raw_item in llm_items:
        if not isinstance(raw_item, dict):
            continue
        name = str(raw_item.get("name") or "").strip()
        norm_url = normalize_explore_url(str(raw_item.get("url") or ""))
        if not name or not norm_url:
            continue
        ltype = str(raw_item.get("link_type") or "").strip().lower()
        if ltype not in VALID_LINK_TYPES:
            ltype = classify_url_link_type(norm_url, anchor_text=name)
        desc = str(raw_item.get("description") or "").strip()[:300]
        svid = str(raw_item.get("source_video_id") or "").strip()
        sltitle = str(raw_item.get("source_lecture_title") or "").strip()
        if svid in lecture_lookup and not sltitle:
            sltitle = lecture_lookup[svid][1]
        sts = str(raw_item.get("source_timestamp") or "").strip()
        squote = str(raw_item.get("source_quote") or "").strip()[:MAX_SNIPPET_CHARS]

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
