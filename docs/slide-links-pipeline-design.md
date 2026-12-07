# Slide & PDF Link Extraction, Analysis, Grouping & Surfacing — Technical Design

## 1. Problem Statement & Goals

### Problem
When students study lecture slides and PDFs uploaded to LectureScribe, many valuable external links (papers, DOIs, GitHub repos, datasets, tools, videos, clinical guidelines) are missed or poorly surfaced because:
1. **Clickable hyperlinks are ignored**: `extract_text_from_pdf()` only calls `page.extract_text()` (ignoring PDF `/Annots` → `/A` → `/URI`), and `extract_text_from_pptx()` only reads `paragraph.text` (ignoring `run.hyperlink.address`, `shape.click_action.hyperlink.address`, and grouped shapes).
2. **End-of-deck truncation**: `format_slides_for_llm(..., max_chars=12000)` and `slides_blob[:20000]` truncate decks before reaching "References" / "Further Reading" slides at the end of presentations.
3. **Narrow URL matching**: Only explicit single-line `https?://` URLs are matched; bare domains (`github.com/...`, `www.physionet.org`), DOIs (`10.1056/...`), arXiv IDs (`arXiv:2303.08774`), and line-wrapped PDF URLs are missed.
4. **Weak analysis & flat presentation**: Slide URLs get bare hostnames, generic descriptions, hardcoded `link_type="portal"`, and no deck/slide provenance (`source_video_id=""`, `source_lecture_title="Course Slides"`). In the UI, links appear only as an ungrouped flat grid in Course Library and are not surfaced inside the Lecture Workspace.
5. **Manual-only trigger**: Uploading a new PDF/PPTX deck does not extract its links until the user manually clicks "Scan Lectures for Links".

### Goals
- Extract **100% of external links** from `.pdf` and `.pptx` decks (embedded annotations/relationships + visible URLs + bare domains + DOIs + arXiv IDs) across **all slides/pages without character truncation**.
- Preserve exact provenance (`source_video_id`, deck title in `source_lecture_title`, `"Slide N"` in `source_timestamp`, `"slide_pdf"` / `"slide_ppt"` in `source_type`).
- Classify and enrich discovered slide links via deterministic domain heuristics + batched LLM analysis (clean human title, accurate `link_type`, concise 1-sentence study relevance description).
- Automatically extract links in a non-blocking background thread on `.pdf`/`.pptx` upload.
- Group, filter, and search links in `CourseLibrary.jsx` (by Category or by Source Deck/Lecture), and surface per-lecture slide/transcript links inline inside `LectureResourcesShelf.jsx`.

### Non-Goals
- No new database tables or destructive migrations (reuses `lecturescribe_course_links`).
- No scraping or live HTTP fetching of external link targets during upload/scan (offline-safe, fast, and immune to publisher paywalls/rate limits).

---

## 2. Reused Architecture & Shared Modules

| Layer | Reused Module | Reuse / Extension |
|---|---|---|
| Slide Parsing | [backend/slide_parser.py](file:///home/dipes/projects/lecturescribe/backend/slide_parser.py) | Extend `extract_text_from_pdf()` and `extract_text_from_pptx()` to attach `links: [{"url", "anchor_text"}]` per slide while preserving existing keys (`slide_number`, `title`, `text`, `notes`). |
| Link Extraction | [backend/mentioned_links_extractor.py](file:///home/dipes/projects/lecturescribe/backend/mentioned_links_extractor.py) | Reuse `normalize_explore_url()`, `deduplicate_mentioned_links()`, `CURATED_EXPLORE_REGISTRY`, and `llm_router.invoke_chat(task_type=TaskType.SUMMARY_SECTIONS)`. |
| Persistence | [backend/database.py](file:///home/dipes/projects/lecturescribe/backend/database.py) | Reuse `lecturescribe_course_links` CRUD methods (`get_course_mentioned_links`, `save_course_mentioned_link`, `delete_course_mentioned_link`, `clear_course_mentioned_links`). |
| API Routes | [backend/main.py](file:///home/dipes/projects/lecturescribe/backend/main.py) | Reuse `/api/course/{course_name}/mentioned-links`, `/api/course/{course_name}/mentioned-links/scan`, and `confirm_resource_upload()`. |
| Frontend Shared Helper | `frontend/src/utils/linkCategories.js` *(new DRY helper)* | Single source of truth for link category labels, colors, order, domain formatting, and grouping shared by `CourseLibrary.jsx` and `LectureResourcesShelf.jsx`. |
| Course Library UI | [frontend/src/components/course/CourseLibrary.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/CourseLibrary.jsx) | Upgrade Section 3 ("Journals & Explore Links") with category filter chips, search, and Category/Source grouping. |
| Lecture Workspace UI | [frontend/src/components/lecture/LectureResourcesShelf.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/lecture/LectureResourcesShelf.jsx) | Surface collapsible "Links from This Lecture" inline below uploaded lecture slides. |

---

## 3. Architecture & Data Flow

```mermaid
flowchart LR
    UP["POST /api/resources/confirm-upload<br/>(PDF / PPTX)"] -->|daemon thread| PARSE["slide_parser.py<br/>Text + PDF /Annots /URI +<br/>PPTX run/shape hyperlinks"]
    SCAN["POST /api/course/{c}/mentioned-links/scan"] --> PARSE
    PARSE --> DET["Deterministic Slide & Transcript Scan<br/>(Zero truncation: embedded links +<br/>URLs + wrapped URLs + DOIs + arXiv + bare domains)"]
    DET --> CLASS["Domain Heuristics +<br/>LLM Batch Enrichment<br/>(title, link_type, 1-line relevance)"]
    CLASS --> DEDUP["deduplicate_mentioned_links()<br/>+ lecturescribe_course_links"]
    DEDUP --> LIB["CourseLibrary.jsx<br/>Category Filters + Group by Category/Source + Search"]
    DEDUP --> SHELF["LectureResourcesShelf.jsx<br/>GET .../mentioned-links?video_id=..."]
```

---

## 4. Data Model & API Contracts

### Existing Table (`lecturescribe_course_links`) — Zero Schema Changes
- `link_type` (`VARCHAR(32)`): Expanded canonical taxonomy:
  - `paper` (DOIs, arXiv, PubMed/PMC articles, bioRxiv, OpenReview)
  - `journal` (JAMA, NEJM, Lancet, Nature, IEEE Xplore, etc.)
  - `notebook` (Google Colab, GitHub/GitLab `.ipynb`, Kaggle Code/Kernels, nbviewer, Binder, Deepnote, Observable)
  - `repo` (GitHub, GitLab, Bitbucket)
  - `dataset` (Kaggle, PhysioNet, MIMIC, UCI, Hugging Face datasets, Zenodo)
  - `tool` (Hugging Face, frameworks, interactive demos, web apps)
  - `video` (YouTube, Coursera/MIT OCW videos)
  - `guideline` (FDA, WHO, clinical/regulatory standards)
  - `docs` (ReadTheDocs, official library docs, tutorials)
  - `portal` (general research portals / external websites)
- `source_video_id`: Populated from the uploaded resource's `video_id` (or lecture `video_id` for transcript mentions).
- `source_lecture_title`: Deck title (for slides) or lecture title (for transcripts).
- `source_timestamp`: `"Slide N"` for slide links, `"MM:SS"` for transcript links.
- `source_type`: `"slide_pdf"` | `"slide_ppt"` | `"transcript"`.

### API Changes (Backward-Compatible)
- `GET /api/course/{course_name}/mentioned-links?video_id=<optional>`:
  - Without `video_id`: returns all deduplicated course links (unchanged contract).
  - With `video_id`: filters to links whose `source_video_id == video_id` (case-insensitive trimmed match).
- `POST /api/course/{course_name}/mentioned-links/scan`:
  - Passes untruncated structured `slide_decks` (including `links`, `video_id`, `title`, `filename`) to `extract_mentioned_links()`.
- `POST /api/resources/confirm-upload`:
  - Returns immediately (unchanged response); if the uploaded file is `.pdf` or `.pptx`, starts a daemon thread `_extract_links_for_uploaded_slide()` that extracts and saves new deduplicated links.

---

## 5. Edge Cases, Failure Modes & Observability
- **Malformed PDF annotations / indirect `pypdf` references**: Guarded with `get_object()` resolution and per-annotation `try/except` so one bad annotation never breaks page extraction.
- **Grouped shapes in PPTX**: Recursive shape walker handles nested `MSO_SHAPE_TYPE.GROUP` shapes without infinite recursion.
- **Line-wrapped PDF URLs**: Rejoins `https?://...\n...` continuations when the next line continues a URL path/query token without whitespace-separated prose.
- **Internal / LMS / Zoom / Drive URLs**: Filtered out via `_EXCLUDED_DOMAINS` in `normalize_explore_url()`.
- **LLM offline or quota-exhausted**: Deterministic extraction + domain heuristics still return clean, categorized links with deck + `Slide N` provenance.
- **Observability**: Structured `[SlideParser]` and `[MentionedLinks]` logs report decks scanned, embedded links found, LLM enriched count, and newly saved links.

---

## 6. Verification Strategy
- **Backend (`pytest`)**:
  - Synthesize in-memory PDF with `/Annots` `/URI` link annotation via `pypdf.PdfWriter` and verify `extract_text_from_pdf()` extracts the hidden URL + page number.
  - Synthesize in-memory PPTX with `run.hyperlink.address` via `python-pptx` and verify `extract_text_from_pptx()` extracts URL + anchor text.
  - Verify bare domains, DOIs, arXiv IDs, line-wrapped URLs, and links located past 15,000 chars (end-of-deck References slide) are extracted without truncation.
  - Verify domain classification, LLM batch enrichment, `source_video_id` / `Slide N` provenance, and `?video_id` filtering.
- **Frontend (`vitest`)**:
  - Verify `linkCategories.js` grouping/filtering helpers.
  - Verify `LectureResourcesShelf.jsx` renders per-lecture slide links with `Slide N` provenance and category badges.
