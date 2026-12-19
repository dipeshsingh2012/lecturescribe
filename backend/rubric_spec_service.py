"""
Rubric-First Planner & Specification Parser for Assignment Studio v2.

Parses arbitrary assignment briefs into a structured Pydantic v2 JSON contract
(`AssignmentRubricSpec`) capturing page budgets, required sections/appendices,
metrics, plots, rubric weights, and hardware/runtime constraints.
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("lecturescribe.rubric_spec")


class DeliverableSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_pages: Optional[int] = None
    max_pages: Optional[int] = None
    required_sections: List[str] = Field(default_factory=list)
    required_appendices: List[str] = Field(default_factory=list)
    requires_colab_link: bool = False


class RubricCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    marks: Optional[float] = None
    requirements: List[str] = Field(default_factory=list)


class RuntimeConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hardware: str = "cpu"
    dataset_notes: str = ""
    class_imbalance: bool = False
    time_budget_sec: int = 600


class AssignmentRubricSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = "Academic Assignment"
    deliverables: DeliverableSpec = Field(default_factory=DeliverableSpec)
    required_metrics: List[str] = Field(default_factory=list)
    required_plots: List[str] = Field(default_factory=list)
    rubric_weights: List[RubricCriterion] = Field(default_factory=list)
    constraints: RuntimeConstraints = Field(default_factory=RuntimeConstraints)


_SPEC_CACHE: Dict[Tuple[str, str, str], AssignmentRubricSpec] = {}

_METRIC_PATTERNS = (
    ("Accuracy", r"\baccuracy\b"),
    ("Precision", r"\bprecision\b"),
    ("Recall", r"\brecall\b"),
    ("F1-Score", r"\bf1[\s\-]?score\b|\bmacro[\s\-]?f1\b"),
    ("Confusion Matrix", r"\bconfusion\s+matrix\b"),
    ("AUC / ROC", r"\bauc\b|\broc\b"),
    ("RMSE / MAE", r"\brmse\b|\bmae\b"),
    ("R2 Score", r"\br2\b|\br\^2\b"),
)

_PLOT_PATTERNS = (
    ("confusion_matrix", r"\bconfusion\s+matrix\b"),
    ("roc_curve", r"\broc\s+curve\b|\bmulticlass\s+roc\b"),
    ("learning_curve", r"\blearning\s+curve\b|\btraining\s+curve\b|\bloss\s+curve\b"),
    ("gradcam_grid", r"\bgrad[\s\-]?cam\b|\bexplainability\b|\bsaliency\b|\bshap\b"),
    ("class_distribution", r"\bimbalance\b|\bclass\s+distribution\b"),
)

_SECTION_KEYWORDS = (
    ("Methodology", r"\bmethodology\b"),
    ("Experiments and Results", r"\bexperiments?\s+(?:and|&)\s+results?\b"),
    ("Explainability", r"\bexplainability\b|\bgrad[\s\-]?cam\b|\binterpretability\b"),
    ("Discussion", r"\bdiscussion\b|\bchallenges?\b|\binference\b"),
)


def parse_page_range(text: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract (min_pages, max_pages) from free-form text like '3-4 pages' or 'max 5 pages'."""
    clean = str(text or "")
    m_range = re.search(r"(\d{1,2})\s*(?:[-–—]|to)\s*(\d{1,2})\s*pages?\b", clean, re.IGNORECASE)
    if m_range:
        lo, hi = int(m_range.group(1)), int(m_range.group(2))
        return (min(lo, hi), max(lo, hi))
    m_single = re.search(r"(?:max(?:imum)?|up\s+to|within)?\s*(\d{1,2})\s*pages?\b", clean, re.IGNORECASE)
    if m_single:
        val = int(m_single.group(1))
        return (val, val)
    return (None, None)


def _extract_rubric_criteria(brief_text: str) -> List[RubricCriterion]:
    criteria: List[RubricCriterion] = []
    for line in (brief_text or "").splitlines():
        m = re.match(r"^\s*([A-Za-z][A-Za-z0-9\s&/\-]{2,42}?)\s*(?:\t|\s{2,}|[:\-–])\s*(\d{1,3}(?:\.\d+)?)\s*(?:marks?|pts?|points?)?\s*$", line)
        if not m:
            continue
        name = m.group(1).strip()
        if name.lower() in ("total", "criteria", "submission deadline", "case study assignment"):
            continue
        marks = float(m.group(2))
        if 0 < marks <= 100:
            criteria.append(RubricCriterion(name=name, marks=marks))
    return criteria[:12]


def parse_assignment_rubric_spec(
    session_id: str,
    brief_text: str,
    *,
    has_gpu: bool = False,
    default_target_pages: str = "",
) -> AssignmentRubricSpec:
    """Deterministically parse an assignment brief into a cached AssignmentRubricSpec contract."""
    clean_brief = (brief_text or "").strip()
    hw = "gpu" if has_gpu else "cpu"
    brief_hash = hashlib.sha1(f"{clean_brief}|{default_target_pages}".encode("utf-8", errors="ignore")).hexdigest()[:16]
    cache_key = (session_id or "", brief_hash, hw)
    cached = _SPEC_CACHE.get(cache_key)
    if cached is not None:
        return cached

    min_p, max_p = parse_page_range(clean_brief)
    if max_p is None and default_target_pages:
        min_p, max_p = parse_page_range(f"{default_target_pages} pages")

    title_match = re.search(r"^\s*Title\s*:\s*(.+)$", clean_brief, re.IGNORECASE | re.MULTILINE)
    title = title_match.group(1).strip()[:160] if title_match else "Academic Assignment"

    req_sections = [label for label, pat in _SECTION_KEYWORDS if re.search(pat, clean_brief, re.IGNORECASE)]
    req_appendices: List[str] = []
    if re.search(r"appendix[\s\-]?a|gen[\s\-]?ai.*prompts?|prompts?\s+used", clean_brief, re.IGNORECASE):
        req_appendices.append("Appendix-A: GenAI tool/version and prompts used for code and report creation")

    req_metrics = [label for label, pat in _METRIC_PATTERNS if re.search(pat, clean_brief, re.IGNORECASE)]
    req_plots = [label for label, pat in _PLOT_PATTERNS if re.search(pat, clean_brief, re.IGNORECASE)]
    criteria = _extract_rubric_criteria(clean_brief)

    spec = AssignmentRubricSpec(
        title=title,
        deliverables=DeliverableSpec(
            min_pages=min_p,
            max_pages=max_p,
            required_sections=req_sections,
            required_appendices=req_appendices,
            requires_colab_link=bool(re.search(r"google\s+colab\s+link|colab\s+link", clean_brief, re.IGNORECASE)),
        ),
        required_metrics=req_metrics,
        required_plots=req_plots,
        rubric_weights=criteria,
        constraints=RuntimeConstraints(
            hardware=hw,
            class_imbalance=bool(re.search(r"imbalance|weighted\s+loss|minority\s+class", clean_brief, re.IGNORECASE)),
            time_budget_sec=600,
        ),
    )
    _SPEC_CACHE[cache_key] = spec
    logger.info(
        "[RubricSpec] state=parsed session_id=%s pages=%s-%s metrics=%s plots=%s criteria=%s hw=%s",
        session_id,
        min_p,
        max_p,
        len(req_metrics),
        len(req_plots),
        len(criteria),
        hw,
    )
    return spec


def format_rubric_spec_for_prompt(spec: AssignmentRubricSpec) -> str:
    """Format AssignmentRubricSpec into a compact prompt contract block for LLM planners."""
    page_str = (
        f"{spec.deliverables.min_pages}-{spec.deliverables.max_pages} pages"
        if spec.deliverables.min_pages and spec.deliverables.max_pages
        else "concise academic length"
    )
    weights_str = ", ".join(
        f"{c.name} ({int(c.marks) if c.marks and c.marks.is_integer() else c.marks}m)"
        for c in spec.rubric_weights
    )
    lines = [
        "STRUCTURED RUBRIC CONTRACT:",
        f"- Deliverables: report target={page_str}; sections={spec.deliverables.required_sections or ['Methodology', 'Experiments and Results', 'Discussion']}; appendices={spec.deliverables.required_appendices or ['none']}; colab_link={spec.deliverables.requires_colab_link}",
        f"- Required Metrics: {', '.join(spec.required_metrics) if spec.required_metrics else 'as specified in brief'}",
        f"- Required Plots: {', '.join(spec.required_plots) if spec.required_plots else 'as specified in brief'}",
        f"- Constraints: hardware={spec.constraints.hardware}, class_imbalance={spec.constraints.class_imbalance}, time_budget_sec={spec.constraints.time_budget_sec}",
    ]
    if weights_str:
        lines.append(f"- Rubric Weights (allocate depth proportionally): {weights_str}")
    return "\n".join(lines)
