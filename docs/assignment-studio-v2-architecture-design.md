# Design Doc: Assignment Studio v2 — Rubric-First Notebook, Artifact Registry & Page-Budget PDF Engine

## 1. Goals & Architectural Principles
Upgrade LectureScribe's Assignment Studio pipeline (notebook generation → kernel execution → academic report PDF) with **generalized, assignment-agnostic** contracts, static/runtime validators, and deterministic layout controls so arbitrary course assignments consistently score near-full marks.

### Non-Goals
- No assignment-specific hardcoding (every rule is parameterized by the parsed brief contract and runtime telemetry).
- No breaking changes to existing `/notebook/chat`, `/notebook/execute-cell-stream`, `/notebook/generate-report`, or `/notebook/compile-report-pdf` request/response contracts.
- No new heavy third-party Python dependencies (uses stdlib `ast`, `json`, `re`, plus already-installed `weasyprint`, `pypdf`, `pydantic`).

---

## 2. System Architecture & Data Flow

```mermaid
flowchart TD
    B[Assignment Brief + Runtime Hardware] --> P[1. Rubric-First Planner<br/>rubric_spec_service.py]
    P -->|AssignmentRubricSpec JSON| NB[2. Notebook Generator<br/>assignment_studio_service.py]
    NB --> HYG[AST Static Hygiene Gate<br/>notebook_hygiene.py]
    HYG -->|Clean .ipynb| K[3. Persistent Kernel<br/>colab_kernel_service.py]
    K -->|Captures PNGs + titles/axes + stdout| ART[artifacts.json<br/>Session Artifact Registry]
    K -->|Executed outputs| EX[Execution Metadata<br/>epochs, device, metrics]
    P --> REP[4. Report Generator<br/>notebook_report_service.py]
    ART --> REP
    EX --> REP
    REP --> HTML[Academic HTML + 2-col Figure Grids]
    HTML --> FIT[Dynamic Page-Budget Fitter<br/>WeasyPrint Document.pages]
    FIT -->|pages > max_pages: pair plots & tighten| HTML
    FIT -->|within budget| QA[Rubric QA Validator + PDF Output]
```

---

## 3. Component Specifications & Contracts

### Pillar 1: Rubric-First Planner & Specification Parser (`backend/rubric_spec_service.py`)
Parse any assignment brief into a validated Pydantic v2 contract (`ConfigDict(extra="forbid")`):
```python
class DeliverableSpec(BaseModel):
    min_pages: Optional[int] = None
    max_pages: Optional[int] = None
    required_sections: List[str] = []
    required_appendices: List[str] = []
    requires_colab_link: bool = False

class RubricCriterion(BaseModel):
    name: str
    marks: Optional[float] = None
    requirements: List[str] = []

class RuntimeConstraints(BaseModel):
    hardware: str = "cpu"  # "cpu" | "gpu"
    dataset_notes: str = ""
    class_imbalance: bool = False
    time_budget_sec: int = 600

class AssignmentRubricSpec(BaseModel):
    title: str
    deliverables: DeliverableSpec
    required_metrics: List[str] = []
    required_plots: List[str] = []
    rubric_weights: List[RubricCriterion] = []
    constraints: RuntimeConstraints
```
- **Reuse & Caching**: Uses `_call_studio_llm(TaskType.ASSIGNMENT, json_mode=True)` with deterministic regex/heuristic fallback for page-range extraction (`3–4 pages`, `3-4 pages`) when offline or in tests. Cached in-memory per `(session_id, brief_hash)` so follow-up turns incur 0ms extra latency.
- **Proportional Depth Allocation**: Passed directly into both `colab_notebook_chat` and `generate_studio_notebook_report` so high-weight rubric criteria receive deeper implementation, validation, and report coverage.

### Pillar 2: Generalized Notebook Code & ML Standards (`backend/notebook_hygiene.py` + `backend/assignment_studio_service.py`)
1. **Generalized System Prompt Standards** (added to `colab_notebook_chat`):
   - **Zero-mismatch prose vs. code**: Never hardcode config values (epochs, LR, batch size, checkpointing) in Markdown prose unless dynamically printed from a shared `CONFIG` dict actually used by the code.
   - **Best-checkpoint & stability defaults**: Every iterative training loop tracks best validation metric via `copy.deepcopy(model.state_dict())`, reloads best weights before test evaluation, uses an LR scheduler (`ReduceLROnPlateau` or `StepLR`) for deep/pretrained models, and logs a structured `[RUN_CONFIG]` stdout line (`device`, `epochs`, `batch_size`, `best_val_metric`, `arch_mods`).
   - **Explainability & visualization gates**: Call `model.eval()` before attribution (Grad-CAM, SHAP, saliency); upsample heatmaps smoothly (`F.interpolate` / `cv2.resize`) to input resolution; plot multi-sample grids (3–6 examples: correct, misclassified, minority class) comparing all implemented models side-by-side with human-readable axis/class labels.
   - **Grounded inline narrative**: After major evaluation/plot cells, emit concise interpretation Markdown cells referencing actual executed stdout/tables.
2. **AST Static Hygiene Gate (`backend/notebook_hygiene.py`)**:
   - Pure Python stdlib `ast` analyzer (`audit_notebook_code_hygiene(cells)`) checking across cells in execution order:
     - Unused imports (`import foo` / `from a import b` never referenced in any cell).
     - Redundant chained assignment aliases (`a = b = expr` where `b` is never used).
     - Undefined name references (cross-cell scope aware, ignoring builtins & IPython magics).
   - Auto-fixes safe unused imports (`strip_unused_imports`) and feeds any remaining hygiene warnings into the existing `_audit_and_repair_notebook_actions` pass.

### Pillar 3: Artifact Registry (`artifacts.json`) (`backend/colab_kernel_service.py` + `backend/notebook_report_service.py`)
1. **Kernel-side Figure & Table Capture** (`_KERNEL_WORKER_SCRIPT` in `backend/colab_kernel_service.py`):
   - Whenever `_collect_matplotlib_figures()` captures a Matplotlib figure, inspect its `Axes` metadata (`suptitle`, `ax.get_title()`, `ax.get_xlabel()`, `ax.get_ylabel()`, pixel `width x height`) to infer `plot_type` (`confusion_matrix`, `roc_curve`, `learning_curve`, `gradcam_grid`, `class_distribution`, `sample_grid`, `metric_comparison`, `figure`), `model_name` (if present in titles), and `caption_facts` (exact titles + axis labels).
   - Save PNG to `<work_dir>/.ls_artifacts/<id>.png` and append/update `<work_dir>/artifacts.json` with:
     ```json
     {
       "id": "fig_1",
       "file_path": ".ls_artifacts/fig_1.png",
       "cell_index": 13,
       "plot_type": "confusion_matrix",
       "model_name": "ResNet18",
       "caption_facts": "Title: Confusion Matrix - ResNet18 | X: Predicted | Y: Actual",
       "dimensions": {"width": 700, "height": 500}
     }
     ```
   - Also emit `artifacts` metadata inside each `display_data` output's `metadata.ls_artifact` so figures stay self-describing even when a `.ipynb` is exported/re-imported from Google Colab!
2. **Report-side Strict Artifact Binding** (`backend/notebook_report_service.py`):
   - Load `<work_dir>/artifacts.json` (and merge with `metadata.ls_artifact` / notebook PNG outputs).
   - Pass the exact manifest (`id`, `plot_type`, `model_name`, `caption_facts`) to the report LLM and **forbid referencing or captioning any figure ID not in the manifest**.
   - Post-process / validate every `![caption](figure://fig_N)` against the manifest: reject hallucinated IDs and ensure each caption aligns with `plot_type` + `model_name`.

### Pillar 4: Dynamic Page-Budget PDF Layout Engine (`backend/notebook_report_service.py` + `backend/assignment_studio_service.py`)
1. **2-Column Figure Pairing**:
   - Extend `render_academic_document_to_html` with `.figure-grid-2col` CSS (`display: flex; gap: 12px; page-break-inside: avoid;`) and support pairing adjacent/related square figures (e.g., two confusion matrices or two model Grad-CAM grids) side-by-side automatically when compact layout is enabled.
2. **Deterministic Page-Budget Fitting Loop** (`_fit_pdf_to_page_budget`):
   - Parse `(min_pages, max_pages)` from `AssignmentRubricSpec.deliverables` (or `target_pages` e.g. `"3-4"` → `max_pages=4`).
   - Render with WeasyPrint `HTML(...).render()` and read exact `len(doc.pages)`.
   - If `len(doc.pages) <= max_pages`: emit `doc.write_pdf()` immediately (0 extra work).
   - If `len(doc.pages) > max_pages`, step through bounded layout compaction tiers (max 3 iterations):
     - **Tier 1**: Enable 2-column side-by-side pairing for adjacent figures + tighten figure `max-height` (`290px → 230px`).
     - **Tier 2**: Tighten figure `max-height` (`230px → 185px`), reduce page margins (`0.85in → 0.65in`), and compact vertical spacing (`line-height: 1.42`, `font-size: 9.8pt`).
     - **Tier 3**: Compact table padding (`4px 6px`), figure `max-height: 155px`, `font-size: 9.2pt`, `margin: 0.55in`.
   - Log `[NotebookReport] state=page_budget_fit target_max=%s initial_pages=%s final_pages=%s tier=%s` and return `page_count` in the report response.

---

## 4. Edge Cases & Safeguards
- **Colab-imported `.ipynb` without local `artifacts.json`**: Gracefully reconstructs figure manifest from `notebook_json` PNG outputs + PNG IHDR dimensions + surrounding cell headings/code titles.
- **Unreachable LLM during Rubric Spec parse**: Deterministic fallback parser extracts page range, metrics keywords, and hardware constraints without failing the request.
- **Readability floor on PDF compaction**: Never shrinks body font below `9.2pt` or figures below `155px` height, even if content is extremely long.
- **Backward compatibility**: All new response fields (`page_count`, `layout_tier`, `rubric_spec`) are additive; existing API callers continue working unchanged.

---

## 5. Verification Plan
- `backend/tests/test_rubric_spec_and_hygiene.py`:
  - Rubric spec parsing (page range, required metrics, rubric weights, CPU/GPU constraints).
  - AST hygiene detector (unused imports, redundant aliases, undefined references, cross-cell scoping).
- `backend/tests/test_colab_studio.py`:
  - Kernel execution writes `artifacts.json` with `plot_type`, `caption_facts`, and `dimensions` for Matplotlib figures.
- `backend/tests/test_notebook_report.py`:
  - Report binds figures strictly to `artifacts.json` and rejects hallucinated figure IDs.
  - Dynamic page-budget fitter pairs figures in `.figure-grid-2col` and compacts an overflowing 6-page report down into the `3–4` page budget.
