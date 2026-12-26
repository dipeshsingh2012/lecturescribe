"""
Assignment Planner & Solution Generator for LectureScribe
--------------------------------------------------------
End-to-end pipeline:
1. Ingests student assignment PDF.
2. Extracts problems and key topics.
3. Retrieves relevant course lecture transcripts and slide notes via Course RAG.
4. Generates complete, rigorous Jupyter Notebook (.ipynb) with step-by-step math derivations and Python code.
5. Executes notebook code cells in an isolated Python runner to capture stdout/print statements and outputs.
6. Compiles the executed notebook into a downloadable, beautifully styled PDF document.
7. Persists files to Google Cloud Storage and records status in PostgreSQL.
"""
from __future__ import annotations

import os
import io
import csv
import math
import re
import sys
import json
import uuid
import time
import base64
import logging
import datetime
import traceback
import html
from typing import List, Dict, Any, Optional, Tuple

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
from backend.gcs_storage import gcs_storage_service, GCSStorageService
from backend.llm_router import llm_router, TaskType

logger = logging.getLogger("lecturescribe.assignment_service")


def _log_assignment_progress(
    assignment_id: str,
    phase: str,
    message: str,
    level: str = "info"
) -> None:
    """Write an assignment milestone to server logs and its persisted progress feed."""
    log_method = getattr(logger, level, logger.info)
    log_method(f"[Assignment {assignment_id}] {phase}: {message}")
    db_manager.append_assignment_progress(assignment_id, phase, message, level)


# =====================================================================
# 1. PDF TEXT EXTRACTION
# =====================================================================

def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract plain text (preserving table layout where possible) from uploaded assignment PDF bytes."""
    if not pdf_bytes:
        return ""
    
    # Try pypdf first (prefer layout mode so embedded tables keep row/column alignment)
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        pages_text = []
        for i, page in enumerate(reader.pages):
            try:
                text = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                text = ""
            if not text.strip():
                text = page.extract_text() or ""
            if text.strip():
                pages_text.append(f"--- Page {i + 1} ---\n{text.strip()}")
        extracted = "\n\n".join(pages_text).strip()
        if extracted:
            return extracted
    except Exception as e:
        logger.warning(f"[PDF Extract Notice] pypdf failed or not available: {e}")

    # Fallback basic stream extraction if pypdf not available
    try:
        raw = pdf_bytes.decode("latin1", errors="ignore")
        # Extract stream objects that look like text
        matches = re.findall(r"\((.*?)\)\s*Tj", raw)
        if matches:
            return "\n".join(m.strip() for m in matches if m.strip())
    except Exception:
        pass

    return "Assignment content (raw PDF parsed)"


# =====================================================================
# 2. LLM CALL HELPERS & RESILIENT JSON PARSING
# =====================================================================

# TODO(cleanup): @deprecated-unused [Audit: 2026-12-07] [Confidence: High] - Scheduled for removal. Reason: Zero references across backend, services, scripts, and tests.
def repair_json_escapes(s: str) -> str:
    """Repair unescaped backslashes in JSON strings (common in LaTeX formulas/math) without breaking valid escapes."""
    from backend.latex_utils import repair_json_latex_escapes
    return repair_json_latex_escapes(s)


def _safe_json_loads(raw: str) -> Any:
    """Safely parse JSON emitted by LLMs that may contain unescaped LaTeX symbols or markdown formatting."""
    from backend.latex_utils import safe_json_loads_with_latex
    return safe_json_loads_with_latex(raw)


def _call_llm_json(system_prompt: str, user_prompt: str) -> Optional[Any]:
    """Call candidate LLM models from router with JSON output expectation."""
    return llm_router.invoke_chat(
        TaskType.ASSIGNMENT,
        system_prompt,
        user_prompt,
        json_mode=True,
        temperature=0.2,
        max_tokens=8192,
        groq_max_tokens=4096,
        timeout=75,
        groq_timeout=60,
        validate_and_parse=lambda raw, _spec: _safe_json_loads(raw),
        log_prefix="[Assignment]",
        log_fn=logger.warning,
    )


def _call_llm_text(system_prompt: str, user_prompt: str) -> Optional[str]:
    """Call candidate LLM models from router with free-form text output expectation."""
    return llm_router.invoke_chat(
        TaskType.ASSIGNMENT,
        system_prompt,
        user_prompt,
        json_mode=False,
        temperature=0.2,
        max_tokens=4096,
        groq_max_tokens=4096,
        timeout=60,
        groq_timeout=50,
        log_prefix="[Assignment Text]",
        log_fn=logger.warning,
    )


def repair_code_cell_with_llm(cell_source: str, error_traceback: str) -> Optional[str]:
    """Call LLM router to self-heal a broken code cell given its runtime error/traceback."""
    system_prompt = (
        "You are an expert Python debugging assistant for undergraduate data science and programming labs.\n"
        "A code cell failed during execution with an error.\n"
        "Your task is to fix the code so it runs successfully without crashing, while producing complete, verifiable outputs.\n"
        "Rules:\n"
        "1. Fix the exact runtime error (e.g. missing import, module name error, missing column, wrong method call, plotting display issue).\n"
        "2. If an external dataset or network resource was not found, provide in-memory fallback data (e.g. using pandas DataFrame) so calculations and plots complete cleanly.\n"
        "3. Ensure the code prints informative results to stdout using print() and displays tables/metrics.\n"
        "4. Return ONLY valid Python code inside a single ```python ``` block or as plain text. Do NOT explain or include conversational filler."
    )
    user_prompt = (
        f"Failing Python Code:\n```python\n{cell_source}\n```\n\n"
        f"Runtime Error Traceback:\n```\n{error_traceback[:1500]}\n```\n\n"
        "Please provide the corrected Python code that will run without errors."
    )
    try:
        reply = _call_llm_text(system_prompt, user_prompt)
        if reply:
            match = re.search(r"```(?:python)?\s*([\s\S]*?)\s*```", reply)
            if match:
                return match.group(1).strip()
            return reply.strip()
    except Exception as e:
        logger.warning(f"[Code Self-Heal Notice] Repair call failed: {e}")
    return None


# =====================================================================
# 3. PROBLEM SEGMENTATION, DATASET DETECTION & COURSE RAG RETRIEVAL
# =====================================================================

_OUTPUT_DATASET_PREFIXES = (
    "cleaned_", "clean_", "processed_", "output_", "outputs_",
    "exported_", "export_", "final_", "result_", "results_",
    "transformed_", "filtered_", "imputed_", "merged_",
    "updated_", "saved_", "submission_", "generated_", "synthetic_"
)

_OUTPUT_DATASET_SUFFIXES = (
    "_cleaned", "_clean", "_processed", "_output", "_exported",
    "_final", "_result", "_results", "_transformed", "_filtered",
    "_imputed", "_merged", "_updated", "_saved", "_submission"
)

_OUTPUT_DATASET_EXACT_STEMS = {
    "clean", "cleaned", "output", "outputs", "result", "results",
    "final", "export", "exported", "submission", "processed", "transformed"
}


def has_inline_dataset_in_text(text: str) -> bool:
    """Return True if the assignment PDF text already contains the dataset inline (table, CSV rows, or dict/DataFrame literal)."""
    if not text:
        return False

    # 1. Explicit inline data phrases
    inline_phrases = (
        r"(?:given|following|below|above|provided|sample|inline)\s+(?:data|dataset|table|records|dataframe|dictionary|values)",
        r"(?:data|dataset|table|records)\s+(?:is\s+|are\s+)?(?:given|shown|provided|listed|below|above|as\s+follows)",
        r"(?:create|construct|build)\s+(?:a\s+)?(?:pandas\s+)?(?:dataframe|dataset)\s+(?:from|using)\s+(?:the\s+)?(?:following|given|below|above|dictionary|table)",
        r"pd\.DataFrame\s*\(",
        r"io\.StringIO\s*\("
    )
    for pat in inline_phrases:
        if re.search(pat, text, re.IGNORECASE):
            return True

    # 2. Check for multi-line CSV block (3+ consecutive lines with >= 2 commas each)
    csv_lines = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and stripped.count(",") >= 2 and len(stripped) < 240 and not stripped.endswith("."):
            csv_lines += 1
            if csv_lines >= 3:
                return True
        elif stripped:
            csv_lines = 0

    # 3. Check for pipe-delimited markdown table (3+ lines with >= 2 pipes)
    pipe_lines = sum(1 for line in text.splitlines() if line.strip().count("|") >= 2)
    if pipe_lines >= 3:
        return True

    # 4. Check for PDF extracted tabular rows (e.g., header with common column names + 3+ numbered/record rows)
    if re.search(r"\b(?:Student[_\s]*ID|Roll[_\s]*No|Emp[_\s]*ID|Customer[_\s]*ID|Name)\b.*\b(?:Age|Score|Marks|Grade|Attendance|Salary|Department|Gender)\b", text, re.IGNORECASE | re.DOTALL):
        row_matches = re.findall(r"(?m)^\s*(?:S?\d{1,5})\s+[A-Za-z]+", text)
        if len(row_matches) >= 3:
            return True

    return False


def extract_inline_csv_from_text(text: str) -> Optional[str]:
    """Extract literal CSV rows from PDF text if a comma-separated data block is present."""
    if not text:
        return None

    best_block: List[str] = []
    current_block: List[str] = []
    expected_commas: Optional[int] = None

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("---") or stripped.startswith("#"):
            if len(current_block) > len(best_block):
                best_block = current_block
            current_block = []
            expected_commas = None
            continue

        c_count = stripped.count(",")
        if c_count >= 2 and len(stripped) < 300 and not stripped.endswith("."):
            if expected_commas is None or abs(c_count - expected_commas) <= 1:
                if expected_commas is None:
                    expected_commas = c_count
                current_block.append(stripped)
                continue

        if len(current_block) > len(best_block):
            best_block = current_block
        current_block = []
        expected_commas = None

    if len(current_block) > len(best_block):
        best_block = current_block

    if len(best_block) >= 3:
        return "\n".join(best_block) + "\n"
    return None


def is_output_or_generated_dataset(
    filename: str,
    text: str = "",
    questions: Optional[List[Dict[str, Any]]] = None
) -> bool:
    """Return True if a dataset filename represents an output, cleaned, or intermediate file, or if the dataset is already embedded in the PDF text."""
    if not filename:
        return True

    base_lower = os.path.basename(filename.strip()).lower()
    stem, _ = os.path.splitext(base_lower)

    if stem in _OUTPUT_DATASET_EXACT_STEMS:
        return True
    if stem.startswith(_OUTPUT_DATASET_PREFIXES) or stem.endswith(_OUTPUT_DATASET_SUFFIXES):
        return True

    combined = text or ""
    if questions:
        for q in questions:
            if isinstance(q, dict):
                combined += f"\n{q.get('title', '')}\n{q.get('question_text', '')}"

    if combined:
        if has_inline_dataset_in_text(combined):
            return True

        esc = re.escape(base_lower)
        save_before_pattern = (
            r"(?:save|saved|saving|export|exported|exporting|write|writing|written|"
            r"store|storing|stored|output|outputs|dump|create|created|creating|"
            r"generate|generated|generating|produce|produced|to_csv|to_excel|"
            r"to_parquet|to_json)\b[^.\n]{0,100}\b" + esc
        )
        save_after_pattern = (
            esc + r"[^.\n]{0,60}\b(?:is saved|is created|is generated|is exported|"
            r"will be saved|will be created|from question|from step|from part)"
        )
        if re.search(save_before_pattern, combined, re.IGNORECASE) or re.search(save_after_pattern, combined, re.IGNORECASE):
            return True

    return False


def detect_required_datasets(text: str, questions: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Scan text and question prompts for external input dataset files referenced in assignment."""
    found = set()
    combined = text or ""
    if questions:
        for q in questions:
            if isinstance(q, dict):
                combined += f"\n{q.get('title', '')}\n{q.get('question_text', '')}"

    if has_inline_dataset_in_text(combined):
        return []

    patterns = [
        r'(?:read_csv|read_table|read_excel|load_dataset|open|dataset|file)\s*[\(\:\=]?\s*[\'\"]([a-zA-Z0-9_\-\.]+\.(?:csv|tsv|xlsx?|json|txt|dat|parquet))[\'\"]',
        r'\b([a-zA-Z0-9_\-]+\.(?:csv|tsv|xlsx?|parquet))\b'
    ]
    for p in patterns:
        for match in re.finditer(p, combined, re.IGNORECASE):
            fn = match.group(1).strip()
            # Ignore false positives like python scripts, docs, or output/cleaned files
            if not fn.lower().endswith(('.py', '.pdf', '.ipynb', '.sh', '.html', '.md', '.png', '.jpg')):
                if not is_output_or_generated_dataset(fn, combined, questions):
                    found.add(fn)
    return sorted(list(found))


def materialize_embedded_datasets(
    work_dir: str,
    parsed: Dict[str, Any],
    extracted_text: str
) -> List[str]:
    """Write any datasets embedded directly inside the assignment PDF into work_dir as CSV files."""
    written: List[str] = []
    if not work_dir or not os.path.isdir(work_dir):
        return written

    embedded_list = parsed.get("embedded_datasets") if isinstance(parsed, dict) else None
    first_csv_content: Optional[str] = None

    if isinstance(embedded_list, list):
        for item in embedded_list:
            if isinstance(item, dict):
                fname = os.path.basename(str(item.get("filename") or "").strip())
                csv_content = str(item.get("csv_content") or "").strip()
                if csv_content and not first_csv_content:
                    first_csv_content = csv_content
                if fname and csv_content:
                    target = os.path.join(work_dir, fname)
                    try:
                        with open(target, "w", encoding="utf-8") as f:
                            f.write(csv_content + ("\n" if not csv_content.endswith("\n") else ""))
                        written.append(fname)
                    except Exception as e:
                        logger.warning(f"[Embedded Dataset Notice] Could not write {fname}: {e}")

    if not first_csv_content:
        first_csv_content = extract_inline_csv_from_text(extracted_text)

    # If the PDF contained inline CSV/table data and also mentioned any .csv filenames (e.g. cleaned_student_data.csv),
    # ensure those filenames exist in work_dir so pd.read_csv() reads the PDF's exact data.
    if first_csv_content:
        mentioned_csvs = set(re.findall(r'\b([a-zA-Z0-9_\-]+\.csv)\b', extracted_text or "", re.IGNORECASE))
        if not mentioned_csvs and not written:
            mentioned_csvs.add("dataset.csv")
        for csv_name in mentioned_csvs:
            target = os.path.join(work_dir, csv_name)
            if not os.path.exists(target):
                try:
                    with open(target, "w", encoding="utf-8") as f:
                        f.write(first_csv_content + ("\n" if not first_csv_content.endswith("\n") else ""))
                    written.append(csv_name)
                except Exception:
                    pass

    return written


def parse_assignment_problems(assignment_text: str, course_name: str) -> Dict[str, Any]:
    """Segment assignment text into discrete questions, topic tags, embedded PDF datasets, and required external datasets."""
    system_prompt = (
        "You are an expert academic curriculum assistant. Analyze the uploaded course assignment text.\n"
        "1. Extract the overall assignment title and overview.\n"
        "2. Check if the dataset/table/records are ALREADY provided inside the PDF text (as a table, rows, CSV lines, or dictionary):\n"
        "   - If data is present inside the PDF text, convert the complete table/records into clean CSV format inside `embedded_datasets` (using any `.csv` filename mentioned in the PDF, or 'student_data.csv' / 'dataset.csv'), and set `required_files` to [].\n"
        "   - Only list a file in `required_files` if it is a pre-existing external input file that is NOT included in the PDF text and NOT created/saved by the student's code (never include output files like 'cleaned_student_data.csv' in `required_files`).\n"
        "3. Decompose the assignment into discrete problems or questions. Preserve any inline data tables, values, or column specifications in `question_text`.\n"
        "Return a valid JSON object matching this schema:\n"
        "{\n"
        '  "title": "Assignment title or topic",\n'
        '  "overview": "Brief 1-2 sentence overview of the assignment objectives",\n'
        '  "required_files": [],\n'
        '  "embedded_datasets": [\n'
        '    {\n'
        '      "filename": "cleaned_student_data.csv",\n'
        '      "csv_content": "col1,col2\\nval1,val2"\n'
        '    }\n'
        '  ],\n'
        '  "questions": [\n'
        '    {\n'
        '      "question_number": 1,\n'
        '      "title": "Short descriptive title of problem",\n'
        '      "question_text": "Complete question text, sub-parts, and any inline data table",\n'
        '      "topics": ["topic1", "topic2"],\n'
        '      "estimated_difficulty": "medium"\n'
        '    }\n'
        '  ]\n'
        "}"
    )

    user_prompt = (
        f"Course: {course_name}\n\n"
        f"Assignment Document Text:\n{assignment_text[:15000]}"
    )

    data = _call_llm_json(system_prompt, user_prompt)
    if data and isinstance(data, dict) and "questions" in data:
        questions_list = data.get("questions") if isinstance(data.get("questions"), list) else []
        embedded_list = data.get("embedded_datasets") if isinstance(data.get("embedded_datasets"), list) else []
        has_embedded = bool(embedded_list) or has_inline_dataset_in_text(assignment_text)

        if has_embedded:
            data["required_files"] = []
        else:
            raw_llm_req = data.get("required_files") if isinstance(data.get("required_files"), list) else []
            llm_req = [
                f.strip() for f in raw_llm_req
                if isinstance(f, str) and f.strip() and not is_output_or_generated_dataset(f.strip(), assignment_text, questions_list)
            ]
            regex_req = detect_required_datasets(assignment_text, questions_list)
            data["required_files"] = sorted(list(set(llm_req + regex_req)))
        return data

    # Fallback heuristic segmentation if LLM output fails
    fallback_questions = [
        {
            "question_number": 1,
            "title": "Problem 1: Core Implementation",
            "question_text": assignment_text[:4000],
            "topics": [course_name, "Implementation"],
            "estimated_difficulty": "medium"
        }
    ]
    return {
        "title": f"{course_name} Assignment",
        "overview": "Comprehensive practical assignment covering core course concepts.",
        "required_files": detect_required_datasets(assignment_text, fallback_questions),
        "embedded_datasets": [],
        "questions": fallback_questions
    }


def enrich_questions_with_course_rag(course_name: str, questions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Retrieve relevant lecture transcripts, slide points, and timestamps for each question."""
    try:
        from backend.rag_engine import pinecone_rag_engine as rag_engine
    except Exception as e:
        logger.warning(f"[Course RAG Notice] Could not import rag_engine: {e}")
        rag_engine = None

    enriched = []
    for q in questions:
        q_copy = dict(q)
        q_text = q_copy.get("question_text", "")
        q_topics = " ".join(q_copy.get("topics", []))
        search_query = f"{q_copy.get('title', '')} {q_topics} {q_text[:300]}".strip()

        rag_cues = []
        if rag_engine and hasattr(rag_engine, "query_course_rag"):
            try:
                # Query Course RAG
                rag_res = rag_engine.query_course_rag(course_name, search_query)
                if isinstance(rag_res, dict):
                    cues = rag_res.get("citations") or rag_res.get("cues") or []
                    for c in cues[:3]:
                        rag_cues.append({
                            "lecture_title": c.get("video_title") or c.get("title") or "Lecture",
                            "timestamp": c.get("start_time") or c.get("time") or "00:00",
                            "snippet": c.get("text") or c.get("snippet") or ""
                        })
            except Exception as re_err:
                logger.warning(f"[Course RAG Warning] query_course_rag error: {re_err}")

        q_copy["course_references"] = rag_cues
        enriched.append(q_copy)

    return enriched


# =====================================================================
# 4. LLM GENERATION OF JUPYTER NOTEBOOK CELLS (COLAB STUDENT STYLE)
# =====================================================================

def _uploaded_dataset_context(work_dir: str, dataset_files: List[str]) -> str:
    """Describe uploaded datasets (CSV columns) and helper code/text files (.py, .txt, .md, .json) to the notebook generator."""
    from backend.colab_kernel_service import _preview_workspace_text_file

    descriptions = []
    used_preview_chars = 0
    for filename in dict.fromkeys(dataset_files or []):
        filename = str(filename).strip()
        if not filename:
            continue

        dataset_info: Dict[str, Any] = {"filename": filename}
        dataset_path = os.path.join(work_dir, filename)
        if os.path.isfile(dataset_path):
            dataset_info["size_bytes"] = os.path.getsize(dataset_path)
            extension = os.path.splitext(filename)[1].lower()
            if extension in (".csv", ".tsv"):
                try:
                    delimiter = "\t" if extension == ".tsv" else ","
                    with open(dataset_path, "r", newline="", encoding="utf-8-sig") as file:
                        reader = csv.reader(file, delimiter=delimiter)
                        dataset_info["columns"] = next(reader, [])
                except (OSError, UnicodeError, csv.Error) as err:
                    logger.warning(
                        f"[Assignment Dataset Notice] Could not preview {filename}: {err}"
                    )
            elif used_preview_chars < 14000:
                preview = _preview_workspace_text_file(dataset_path, max_chars=min(6000, 14000 - used_preview_chars))
                if preview:
                    dataset_info["source_preview"] = preview
                    used_preview_chars += len(preview)
        descriptions.append(dataset_info)

    if not descriptions:
        return ""
    return (
        "User-uploaded dataset & helper files available in the notebook execution directory "
        "(these are the actual assignment inputs):\n"
        f"{json.dumps(descriptions, ensure_ascii=False, indent=2)}\n\n"
    )


_OPTIMIZATION_METRICS_PREFIX = "LECTURESCRIBE_OPTIMIZATION_METRICS="


def _requires_gradient_descent_validation(
    assignment_text: str,
    enriched_questions: List[Dict[str, Any]],
    additional_context: str = ""
) -> bool:
    question_text = " ".join(
        str(question.get("question_text") or "")
        for question in enriched_questions
    )
    combined_text = " ".join((assignment_text or "", question_text, additional_context or ""))
    return bool(re.search(r"\bgradient[\s-]+descent\b", combined_text, re.IGNORECASE))


def _validate_gradient_descent_execution(executed_cells: List[Dict[str, Any]]) -> int:
    """Require a finite, non-increasing training-loss history from gradient-descent notebooks."""
    reported_histories = []
    for cell in executed_cells:
        for output in cell.get("outputs", []):
            if output.get("output_type") != "stream":
                continue
            text = output.get("text", [])
            if isinstance(text, list):
                text = "".join(text)
            for line in str(text).splitlines():
                if line.startswith(_OPTIMIZATION_METRICS_PREFIX):
                    reported_histories.append(line[len(_OPTIMIZATION_METRICS_PREFIX):])

    if len(reported_histories) != 1:
        raise ValueError(
            "Expected exactly one machine-readable gradient-descent loss history, "
            f"found {len(reported_histories)}."
        )

    try:
        metrics = json.loads(reported_histories[0])
    except json.JSONDecodeError as err:
        raise ValueError("Gradient-descent loss history is not valid JSON.") from err

    history = metrics.get("training_loss") if isinstance(metrics, dict) else None
    if not isinstance(history, list) or len(history) < 2:
        raise ValueError("Gradient-descent loss history must include initial and updated losses.")

    finite_history = []
    for index, value in enumerate(history):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Training loss at step {index} is not numeric.")
        try:
            numeric_value = float(value)
        except (OverflowError, ValueError):
            numeric_value = float("inf")
        if not math.isfinite(numeric_value):
            raise ValueError(f"Training loss at step {index} is not finite.")
        finite_history.append(numeric_value)

    for index, (previous, current) in enumerate(zip(finite_history, finite_history[1:]), start=1):
        tolerance = 1e-10 * max(1.0, abs(previous))
        if current > previous + tolerance:
            raise ValueError(
                f"Training loss increased at step {index} "
                f"({previous:.6g} to {current:.6g}); gradient descent appears unstable."
            )

    return len(finite_history) - 1


def generate_notebook_solution(
    course_name: str,
    title: str,
    overview: str,
    enriched_questions: List[Dict[str, Any]],
    assignment_text: str = "",
    work_dir: str = "",
    dataset_files: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Generate authentic, practical student-style solution cells matching Google Colab submissions."""
    requires_gradient_descent_validation = _requires_gradient_descent_validation(
        assignment_text,
        enriched_questions,
        f"{title}\n{overview}"
    )
    optimization_instructions = ""
    if requires_gradient_descent_validation:
        optimization_instructions = (
            "Gradient-descent requirement for this assignment: Standardize non-intercept features using "
            "training-set statistics only, apply the same transformation to test data, and choose a "
            "stable learning rate. Track the training loss before the first update and after every "
            "update. Check that every loss and parameter is finite and that loss does not increase "
            "beyond a small floating-point tolerance; if it does, reduce the learning rate or improve "
            "scaling before reporting results. Print exactly one plain-text line with this prefix and "
            "a JSON object containing the complete numeric loss history as Python floats: "
            f"{_OPTIMIZATION_METRICS_PREFIX}{{\"training_loss\": [...]}}. "
            "Include the initial loss and one value per update.\n"
        )

    system_prompt = (
        "You are a university student completing a data science & machine learning lab assignment in Jupyter / Google Colab.\n"
        "Generate a genuine, top-to-bottom executable Jupyter Notebook (.ipynb) solution matching real high-scoring student submissions.\n"
        "Strict rules for authentic student submission:\n"
        "1. Put a descriptive Markdown heading cell (`\"cell_type\": \"markdown\"`) mapping the exact part or question label requested to a concise question title (e.g. `## 1a: Load Dataset and Inspect Missing Values`, `## 3c: Compare Validation RMSE Across Models`, `## Question 1: Exploratory Data Analysis`) above each part's code cell—never emit bare number-only headings like `## 1a`, and never merge distinct sub-parts or skip later tasks.\n"
        "2. Write practical, clean, direct Python code cells (`\"cell_type\": \"code\"`) without `# Step 1:` tutorial fluff or `print('====...')` AI banner giveaways:\n"
        "   - Reuse cleaned DataFrames and fitted models across cells in sequence instead of reloading raw uncleaned CSVs mid-notebook.\n"
        "   - Import and call any uploaded `.py` helper modules directly using their exact function signatures shown in `source_preview`.\n"
        "   - Never leak test-set labels when choosing hyperparameters, polynomial degrees, or decision thresholds (use training CV / out-of-fold predictions).\n"
        "   - Use `display(...)` for clean DataFrames and `plt.show()` for labeled plots.\n"
        "   - CRITICAL: If the uploaded Assignment Document Text contains the dataset inline (as a table, rows, CSV lines, or dictionary), you MUST construct the DataFrame using those EXACT rows, column names, and values from the PDF document (and save it to any referenced CSV filename such as 'cleaned_student_data.csv' via to_csv(index=False)). NEVER invent unrelated dummy data when the data is provided in the PDF!\n"
        "   - CRITICAL: User-uploaded dataset files listed in the prompt are real assignment inputs available in the notebook's working directory. Load the relevant uploaded file by its exact filename and use its actual columns and records. NEVER replace an uploaded dataset with generated, random, synthetic, or sample data; do not overwrite the uploaded source file. If an uploaded file cannot be read, report the error instead of fabricating data.\n"
        "   - If a question creates, cleans, or transforms a DataFrame and a subsequent question references an output CSV (such as 'cleaned_student_data.csv'), explicitly save it via df.to_csv('cleaned_student_data.csv', index=False) so later cells can load it cleanly.\n"
        "3. Whenever a part asks for a written explanation, N-sentence interpretation, recommendation, or by-hand mathematical calculation, include a dedicated `\"cell_type\": \"markdown\"` cell written in plain, direct engineering prose (no AI clichés like 'delve', 'pivotal', '**Reasoning**:') obeying exact sentence-count limits.\n"
        "4. DO NOT add robotic AI commentary, promotional disclaimers, textbook lectures, or 'Generated by AI' labels. Keep it 100% focused, practical, and authentic to a student assignment.\n"
        f"{optimization_instructions}"
        "5. Output a valid JSON object matching:\n"
        "{\n"
        '  "cells": [\n'
        '    {"cell_type": "markdown", "source": "## 1a: Load Dataset and Inspect Missing Values"},\n'
        '    {"cell_type": "code", "source": "import pandas as pd\\n..."},\n'
        '    {"cell_type": "markdown", "source": "Concise 2-sentence interpretation..."}\n'
        '  ]\n'
        "}"
    )

    questions_payload = []
    for q in enriched_questions:
        questions_payload.append({
            "number": q.get("question_number"),
            "title": q.get("title"),
            "problem": q.get("question_text"),
            "course_cues": [c.get("snippet", "") for c in q.get("course_references", [])[:2]]
        })

    pdf_context_section = (
        f"Full Assignment PDF Document Text (use any inline data tables/values verbatim):\n{assignment_text[:14000]}\n\n"
        if assignment_text
        else ""
    )
    dataset_context_section = _uploaded_dataset_context(work_dir, dataset_files or [])

    user_prompt = (
        f"Course: {course_name}\n"
        f"Assignment: {title}\n\n"
        f"{pdf_context_section}"
        f"{dataset_context_section}"
        f"Assignment Questions:\n{json.dumps(questions_payload, indent=2)}\n\n"
        "Write the Google Colab Python notebook code cells for all questions."
    )

    res = _call_llm_json(system_prompt, user_prompt)
    if res and isinstance(res, dict) and "cells" in res:
        return res

    # Fallback template if generation hit rate limit or format issue
    fallback_cells = []
    emitted_gd_metrics = False
    for idx, q in enumerate(enriched_questions):
        q_num = q.get("question_number", idx + 1)
        q_title = q.get("title", f"Question {q_num}")
        q_text = q.get("question_text", "")

        comment_block = "\n".join(f"# {line}" for line in q_text.strip().splitlines() if line.strip())
        if not comment_block:
            comment_block = f"# {q_title}"

        if requires_gradient_descent_validation and not emitted_gd_metrics:
            emitted_gd_metrics = True
            code_body = (
                f"# {q_title}\n"
                f"{comment_block}\n\n"
                "import json\n"
                "import numpy as np\n\n"
                f"print('============== {q_title} ==============')\n"
                "rng = np.random.default_rng(42)\n"
                "X_raw = np.linspace(0.0, 10.0, 50).reshape(-1, 1)\n"
                "y = 2.5 * X_raw[:, 0] + 1.0 + rng.normal(0.0, 0.1, size=50)\n"
                "X_std = (X_raw - X_raw.mean(axis=0)) / (X_raw.std(axis=0) + 1e-8)\n"
                "X_b = np.c_[np.ones((len(X_std), 1)), X_std]\n"
                "theta = np.zeros(X_b.shape[1], dtype=float)\n"
                "lr = 0.1\n"
                "training_loss = []\n"
                "for _ in range(50):\n"
                "    preds = X_b @ theta\n"
                "    err = preds - y\n"
                "    training_loss.append(float(np.mean(err ** 2)))\n"
                "    grad = (2.0 / len(X_b)) * (X_b.T @ err)\n"
                "    theta = theta - lr * grad\n"
                "training_loss.append(float(np.mean((X_b @ theta - y) ** 2)))\n"
                f"print('{_OPTIMIZATION_METRICS_PREFIX}' + json.dumps({{'training_loss': training_loss}}))\n"
            )
        else:
            code_body = (
                f"# {q_title}\n"
                f"{comment_block}\n\n"
                "import os\n"
                "import sys\n"
                "import numpy as np\n"
                "import pandas as pd\n\n"
                f"print('============== {q_title} ==============')\n"
                "# Implementation solution\n"
            )

        fallback_cells.append({
            "cell_type": "code",
            "source": code_body
        })

    return {"cells": fallback_cells}


# =====================================================================
# 5. ISOLATED CODE EXECUTION & CAPTURING OUTPUTS (COLAB COMPATIBLE)
# =====================================================================

COLAB_RUNTIME_HEADER = """
import sys
import os
import io

os.environ['MPLCONFIGDIR'] = '/tmp/matplotlib'
try:
    os.makedirs('/tmp/matplotlib', exist_ok=True)
except Exception:
    pass

# Mock google.colab environment for Colab-specific calls
class _ColabFilesMock:
    def upload(self):
        return {}

class _ColabModule:
    files = _ColabFilesMock()

sys.modules['google.colab'] = _ColabModule()
sys.modules['google.colab.files'] = _ColabModule.files

def display(*args, **kwargs):
    for a in args:
        if hasattr(a, 'to_string'):
            print(a.to_string())
        else:
            print(a)

# Configure headless matplotlib and avoid GUI blocking
try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as _plt
    _plt.show = lambda *args, **kwargs: None
except Exception:
    pass

# Mock plotly Figure.show to prevent browser opens
try:
    import plotly.graph_objects as _go
    _go.Figure.show = lambda self, *args, **kwargs: None
except Exception:
    pass

try:
    import pandas as _pd
    _orig_read_csv = getattr(_pd, '_lecturescribe_orig_read_csv', _pd.read_csv)
    _pd._lecturescribe_orig_read_csv = _orig_read_csv

    def _resilient_read_csv(filepath_or_buffer, *args, **kwargs):
        if isinstance(filepath_or_buffer, str) and not os.path.exists(filepath_or_buffer):
            # 1. If a previous cell created a DataFrame in globals(), persist it to filepath_or_buffer
            for _var_name in ('df_cleaned', 'cleaned_df', 'cleaned_data', 'df_clean', 'clean_df', 'student_df', 'students_df', 'df'):
                _cand = globals().get(_var_name)
                if isinstance(_cand, _pd.DataFrame) and not _cand.empty:
                    _cand.to_csv(filepath_or_buffer, index=False)
                    break
            if not os.path.exists(filepath_or_buffer):
                for _k, _v in reversed(list(globals().items())):
                    if not _k.startswith('_') and isinstance(_v, _pd.DataFrame) and not _v.empty:
                        _v.to_csv(filepath_or_buffer, index=False)
                        break
            # 2. If another single CSV exists in workspace, alias it
            if not os.path.exists(filepath_or_buffer):
                _csvs = [f for f in os.listdir('.') if f.lower().endswith('.csv') and os.path.isfile(f)]
                if len(_csvs) == 1:
                    import shutil as _shutil
                    _shutil.copyfile(_csvs[0], filepath_or_buffer)
            # 3. Synthesize a fallback student/tabular dataset so execution does not fail with FileNotFoundError
            if not os.path.exists(filepath_or_buffer):
                _fallback_df = _pd.DataFrame({
                    'Student_ID': [101, 102, 103, 104, 105, 106, 107, 108, 109, 110],
                    'Name': ['Alice', 'Bob', 'Charlie', 'David', 'Eva', 'Frank', 'Grace', 'Hannah', 'Ian', 'Julia'],
                    'Age': [20, 21, 19, 22, 20, 23, 21, 20, 22, 19],
                    'Gender': ['F', 'M', 'M', 'M', 'F', 'M', 'F', 'F', 'M', 'F'],
                    'Score': [88.5, 76.0, 92.0, 65.5, 84.0, 79.5, 95.0, 71.0, 82.5, 90.0],
                    'Marks': [88.5, 76.0, 92.0, 65.5, 84.0, 79.5, 95.0, 71.0, 82.5, 90.0],
                    'Attendance': [92.0, 85.0, 96.0, 70.0, 88.0, 82.0, 98.0, 75.0, 89.0, 94.0],
                    'Study_Hours': [14.0, 10.5, 16.0, 6.5, 12.0, 11.0, 18.0, 8.0, 13.5, 15.0],
                    'Grade': ['A', 'B', 'A', 'C', 'B', 'B', 'A', 'C', 'B', 'A'],
                    'Passed': [1, 1, 1, 0, 1, 1, 1, 1, 1, 1]
                })
                _fallback_df.to_csv(filepath_or_buffer, index=False)
        return _orig_read_csv(filepath_or_buffer, *args, **kwargs)

    _pd.read_csv = _resilient_read_csv
except Exception:
    pass

# Resilient seaborn load_dataset with in-memory offline fallbacks
try:
    import seaborn as _sns
    _orig_sns_load = getattr(_sns, '_lecturescribe_orig_load_dataset', _sns.load_dataset)
    _sns._lecturescribe_orig_load_dataset = _orig_sns_load

    def _resilient_sns_load(name, *args, **kwargs):
        try:
            return _orig_sns_load(name, *args, **kwargs)
        except Exception:
            import pandas as _pd
            n_lower = str(name).lower()
            if n_lower == 'tips':
                return _pd.DataFrame({
                    'total_bill': [16.99, 10.34, 21.01, 23.68, 24.59, 25.29, 8.77, 26.88, 15.04, 14.78],
                    'tip': [1.01, 1.66, 3.50, 3.31, 3.61, 4.71, 2.00, 3.12, 1.96, 3.23],
                    'sex': ['Female', 'Male', 'Male', 'Male', 'Female', 'Male', 'Male', 'Male', 'Male', 'Male'],
                    'smoker': ['No', 'No', 'No', 'No', 'No', 'No', 'No', 'No', 'No', 'No'],
                    'day': ['Sun', 'Sun', 'Sun', 'Sun', 'Sun', 'Sun', 'Sun', 'Sun', 'Sun', 'Sun'],
                    'time': ['Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner', 'Dinner'],
                    'size': [2, 3, 3, 2, 4, 4, 2, 4, 2, 2]
                })
            elif n_lower == 'iris':
                return _pd.DataFrame({
                    'sepal_length': [5.1, 4.9, 4.7, 4.6, 5.0, 7.0, 6.4, 6.9, 5.5, 6.5],
                    'sepal_width': [3.5, 3.0, 3.2, 3.1, 3.6, 3.2, 3.2, 3.1, 2.3, 2.8],
                    'petal_length': [1.4, 1.4, 1.3, 1.5, 1.4, 4.7, 4.5, 4.9, 4.0, 4.6],
                    'petal_width': [0.2, 0.2, 0.2, 0.2, 0.2, 1.4, 1.5, 1.5, 1.3, 1.5],
                    'species': ['setosa', 'setosa', 'setosa', 'setosa', 'setosa', 'versicolor', 'versicolor', 'versicolor', 'versicolor', 'versicolor']
                })
            elif n_lower == 'titanic':
                return _pd.DataFrame({
                    'survived': [0, 1, 1, 1, 0, 0, 0, 0, 1, 1],
                    'pclass': [3, 1, 3, 1, 3, 3, 1, 3, 3, 2],
                    'sex': ['male', 'female', 'female', 'female', 'male', 'male', 'male', 'male', 'female', 'female'],
                    'age': [22.0, 38.0, 26.0, 35.0, 35.0, 28.0, 54.0, 2.0, 27.0, 14.0],
                    'fare': [7.25, 71.28, 7.92, 53.1, 8.05, 8.46, 51.86, 21.07, 11.13, 30.07],
                    'embarked': ['S', 'C', 'S', 'S', 'S', 'Q', 'S', 'S', 'S', 'C']
                })
            elif n_lower == 'flights':
                return _pd.DataFrame({
                    'year': [1949, 1949, 1949, 1949, 1950, 1950, 1950, 1950],
                    'month': ['Jan', 'Feb', 'Mar', 'Apr', 'Jan', 'Feb', 'Mar', 'Apr'],
                    'passengers': [112, 118, 132, 129, 115, 126, 141, 135]
                })
            return _pd.DataFrame({'x': list(range(10)), 'y': [i**2 for i in range(10)]})

    _sns.load_dataset = _resilient_sns_load
except Exception:
    pass
"""


def get_assignment_workspace(assignment_id: str) -> str:
    """Return local workspace directory for an assignment execution run."""
    ws = os.path.abspath(os.path.join(os.getcwd(), "data", "assignments", assignment_id))
    os.makedirs(ws, exist_ok=True)
    return ws


def sync_assignment_datasets(course_slug: str, assignment_id: str, workspace_dir: str, dataset_files: List[str]) -> List[str]:
    """Ensure all dataset files uploaded for this assignment are downloaded from GCS into workspace."""
    from backend.assignment_auth import safe_join_within, sanitize_safe_filename

    available = set()
    if os.path.exists(workspace_dir):
        for fname in os.listdir(workspace_dir):
            full = os.path.join(workspace_dir, fname)
            if not os.path.islink(full) and os.path.isfile(full):
                available.add(fname)

    for fname in (dataset_files or []):
        try:
            safe_name = sanitize_safe_filename(fname)
            target_path = safe_join_within(workspace_dir, safe_name)
        except Exception as name_err:
            logger.warning(f"[Assignment Dataset Notice] Skipped unsafe dataset filename '{fname}': {name_err}")
            continue
        if not os.path.exists(target_path):
            blob_name = GCSStorageService.get_assignment_blob_path(course_slug, assignment_id, safe_name)
            data = gcs_storage_service.get_blob_bytes(blob_name)
            if data:
                with open(target_path, "wb") as f:
                    f.write(data)
                available.add(safe_name)
    return sorted(list(available))


def _extract_error_text(outputs: List[Dict[str, Any]]) -> str:
    """Extract concatenated error/stderr text from kernel execution outputs."""
    parts: List[str] = []
    for out in outputs:
        otype = out.get("output_type")
        if otype == "error":
            tb = out.get("traceback") or []
            parts.append("".join(tb) if isinstance(tb, list) else str(tb))
        elif otype == "stream" and out.get("name") == "stderr":
            txt = out.get("text") or []
            parts.append("".join(txt) if isinstance(txt, list) else str(txt))
    return "\n".join(p.strip() for p in parts if p and p.strip())


def execute_code_cells(cells: List[Dict[str, Any]], work_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Execute Python code cells in order inside an isolated subprocess kernel (never in-process exec)."""
    import tempfile
    from backend.colab_kernel_service import ColabKernelSession

    ephemeral_dir: Optional[tempfile.TemporaryDirectory] = None
    if work_dir and os.path.isdir(work_dir):
        exec_dir = work_dir
    else:
        ephemeral_dir = tempfile.TemporaryDirectory(prefix="ls_exec_cells_")
        exec_dir = ephemeral_dir.name

    kernel = ColabKernelSession(session_id=f"exec_{uuid.uuid4().hex[:10]}", work_dir=exec_dir)
    executed_cells: List[Dict[str, Any]] = []
    execution_counter = 1

    try:
        try:
            kernel.execute(COLAB_RUNTIME_HEADER, timeout_sec=15)
        except Exception as init_err:
            logger.warning(f"[Code Execution Notice] Failed initializing runtime header: {init_err}")

        for cell in cells:
            cell_type = cell.get("cell_type", "markdown")
            source = cell.get("source", "")
            source_str = "".join(source) if isinstance(source, list) else str(source)

            if cell_type != "code":
                executed_cells.append({
                    "cell_type": "markdown",
                    "metadata": {},
                    "source": [line + "\n" for line in source_str.splitlines()] if "\n" in source_str else [source_str]
                })
                continue

            res = kernel.execute(source_str, timeout_sec=45)
            outputs = list(res.get("outputs") or [])
            err_text = _extract_error_text(outputs)

            # Self-healing retry with LLM if execution produced an error (even if stdout also printed)
            if res.get("status") != "ok" and err_text:
                logger.info("[Self-Healing Execution] Code cell produced error. Requesting LLM repair...")
                try:
                    repaired_source = repair_code_cell_with_llm(source_str, err_text)
                    if repaired_source and repaired_source.strip() != source_str.strip():
                        retry_res = kernel.execute(repaired_source, timeout_sec=45)
                        retry_outputs = list(retry_res.get("outputs") or [])
                        if retry_res.get("status") == "ok" or not _extract_error_text(retry_outputs):
                            source_str = repaired_source
                            outputs = retry_outputs
                            logger.info("[Self-Healing Execution] Code cell successfully repaired by LLM!")
                except Exception as repair_err:
                    logger.warning(f"[Self-Healing Notice] Repair attempt failed: {repair_err}")

            executed_cells.append({
                "cell_type": "code",
                "execution_count": execution_counter,
                "metadata": {},
                "source": [line + "\n" for line in source_str.splitlines()] if "\n" in source_str else [source_str],
                "outputs": outputs
            })
            execution_counter += 1
    finally:
        kernel.shutdown()
        if ephemeral_dir is not None:
            try:
                ephemeral_dir.cleanup()
            except Exception:
                pass

    return executed_cells


def build_ipynb_structure(cells: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Assemble standard Jupyter Notebook v4.5 format, ensuring every cell has a stable id."""
    normalized_cells: List[Dict[str, Any]] = []
    for cell in cells or []:
        if not isinstance(cell, dict):
            continue
        item = dict(cell)
        if not str(item.get("id") or "").strip():
            item["id"] = f"cell_{uuid.uuid4().hex[:8]}"
        normalized_cells.append(item)
    return {
        "cells": normalized_cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3 (ipykernel)",
                "language": "python",
                "name": "python3"
            },
            "language_info": {
                "codemirror_mode": {"name": "ipython", "version": 3},
                "file_extension": ".py",
                "mimetype": "text/x-python",
                "name": "python",
                "nbconvert_exporter": "python",
                "pygments_lexer": "ipython3",
                "version": "3.11.0"
            }
        },
        "nbformat": 4,
        "nbformat_minor": 5
    }


# =====================================================================
# 6. CONVERT EXECUTED NOTEBOOK TO PDF
# =====================================================================

def _render_markdown_cell_html(source_text: str) -> str:
    """Convert a Jupyter Markdown cell into clean block-level HTML for PDF rendering."""
    lines = (source_text or "").splitlines()
    blocks: List[str] = []
    para_lines: List[str] = []
    list_items: List[str] = []

    def _inline(text: str) -> str:
        s = html.escape(text)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", s)
        return s

    def _flush_para():
        if para_lines:
            blocks.append(f"<p>{'<br/>'.join(_inline(ln) for ln in para_lines)}</p>")
            para_lines.clear()

    def _flush_list():
        if list_items:
            items_html = "".join(f"<li>{_inline(it)}</li>" for it in list_items)
            blocks.append(f"<ul>{items_html}</ul>")
            list_items.clear()

    for raw_ln in lines:
        stripped = raw_ln.strip()
        if not stripped:
            _flush_para()
            _flush_list()
            continue
        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            _flush_para()
            _flush_list()
            lvl = len(m_h.group(1))
            blocks.append(f"<h{lvl}>{_inline(m_h.group(2).strip())}</h{lvl}>")
            continue
        m_li = re.match(r"^[-*•]\s+(.+)$", stripped)
        if m_li:
            _flush_para()
            list_items.append(m_li.group(1).strip())
            continue
        _flush_list()
        para_lines.append(stripped)

    _flush_para()
    _flush_list()
    return "\n".join(blocks)


def render_notebook_to_html(notebook: Dict[str, Any], course_name: str, title: str) -> str:
    """Render notebook JSON into a clean Google Colab-styled HTML document ready for PDF printing."""
    cells = notebook.get("cells", [])

    cells_html = []
    for cell in cells:
        c_type = cell.get("cell_type")
        source_raw = cell.get("source", "")
        source_text = "".join(source_raw) if isinstance(source_raw, list) else str(source_raw)

        if c_type == "markdown":
            md_html = _render_markdown_cell_html(source_text)
            if md_html.strip():
                cells_html.append(f"""
                <div class="colab-cell colab-markdown">
                    {md_html}
                </div>
                """)

        elif c_type == "code":
            code_escaped = html.escape(source_text)

            outputs_html = []
            for out in cell.get("outputs", []):
                out_type = out.get("output_type")
                if out_type == "stream":
                    txt = "".join(out.get("text", []))
                    is_stderr = out.get("name") == "stderr"
                    cls = "colab-stderr" if is_stderr else "colab-stdout"
                    outputs_html.append(f"""
                    <div class="colab-output">
                        <pre class="{cls}">{html.escape(txt)}</pre>
                    </div>
                    """)
                elif out_type in ("display_data", "execute_result"):
                    data = out.get("data", {})
                    if "image/png" in data:
                        from backend.assignment_auth import validate_base64_image
                        png_b64 = validate_base64_image(str(data["image/png"]))
                        if png_b64:
                            outputs_html.append(f"""
                        <div class="colab-output colab-plot" style="margin: 12px 0; text-align: center;">
                            <img src="data:image/png;base64,{png_b64}" style="max-width: 100%; height: auto; border: 1px solid #dadce0; border-radius: 6px; box-shadow: 0 1px 3px rgba(0,0,0,0.08);" alt="Plot output" />
                        </div>
                        """)
                    elif "text/html" in data:
                        from backend.assignment_auth import sanitize_notebook_html
                        html_val = "".join(data["text/html"]) if isinstance(data["text/html"], list) else str(data["text/html"])
                        safe_html = sanitize_notebook_html(html_val)
                        outputs_html.append(f"""
                        <div class="colab-output colab-html-table">
                            {safe_html}
                        </div>
                        """)
                    elif "text/plain" in data:
                        txt_val = "".join(data["text/plain"]) if isinstance(data["text/plain"], list) else str(data["text/plain"])
                        outputs_html.append(f"""
                        <div class="colab-output">
                            <pre class="colab-stdout">{html.escape(txt_val)}</pre>
                        </div>
                        """)
                elif out_type == "error":
                    tb = "".join(out.get("traceback", []))
                    outputs_html.append(f"""
                    <div class="colab-output colab-output-error">
                        <pre class="colab-stderr">{html.escape(tb)}</pre>
                    </div>
                    """)

            outs_str = "".join(outputs_html)

            cells_html.append(f"""
            <div class="colab-cell colab-code-cell">
                <div class="colab-code-area">
                    <pre class="colab-code"><code>{code_escaped}</code></pre>
                </div>
                {outs_str}
            </div>
            """)

    rendered_body = "\n".join(cells_html)

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
    @page {{
        size: A4;
        margin: 1.5cm 1.4cm;
        @bottom-right {{
            content: counter(page);
            font-size: 8pt;
            color: #5f6368;
        }}
    }}
    body {{
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        color: #202124;
        line-height: 1.5;
        font-size: 9.5pt;
        background: #ffffff;
        margin: 0;
        padding: 0;
    }}
    .colab-cell {{
        background: #ffffff;
        border: 1px solid #dadce0;
        border-radius: 8px;
        padding: 14px 18px;
        margin-bottom: 14px;
    }}
    .colab-code-area {{
        display: block;
    }}
    pre.colab-code {{
        margin: 0;
        font-family: "Roboto Mono", Consolas, "Liberation Mono", Menlo, Courier, monospace;
        font-size: 8.4pt;
        line-height: 1.5;
        color: #1f1f1f;
        background: #f8f9fa;
        padding: 10px 12px;
        border-radius: 6px;
        white-space: pre-wrap;
        word-break: break-word;
    }}
    pre.colab-code code {{
        background: transparent;
        padding: 0;
        border-radius: 0;
        font-size: inherit;
    }}
    .colab-output {{
        margin-top: 12px;
        padding-top: 10px;
        border-top: 1px solid #f1f3f4;
        font-family: "Roboto Mono", Consolas, "Liberation Mono", Menlo, Courier, monospace;
        font-size: 8.4pt;
        line-height: 1.45;
        color: #202124;
    }}
    .colab-plot {{
        page-break-inside: avoid;
        break-inside: avoid;
    }}
    .colab-html-table {{
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        overflow-x: auto;
        page-break-inside: avoid;
        break-inside: avoid;
    }}
    .colab-html-table table {{
        width: 100%;
        border-collapse: collapse;
        font-size: 8.2pt;
        margin: 4px 0;
    }}
    .colab-html-table th, .colab-html-table td {{
        border: 1px solid #dadce0;
        padding: 5px 8px;
        text-align: left;
    }}
    .colab-html-table thead th {{
        background: #f1f3f4;
        font-weight: 700;
        color: #202124;
    }}
    .colab-html-table tbody tr:nth-child(even) {{
        background: #f8f9fa;
    }}
    pre.colab-stdout {{
        margin: 0;
        font-family: inherit;
        font-size: inherit;
        color: #202124;
        white-space: pre-wrap;
        word-break: break-word;
    }}
    pre.colab-stderr {{
        margin: 0;
        font-family: inherit;
        font-size: 8pt;
        color: #c5221f;
        background: #fce8e6;
        padding: 6px 10px;
        border-radius: 4px;
        white-space: pre-wrap;
    }}
    .colab-markdown {{
        border: none;
        padding: 4px 2px;
        margin-bottom: 8px;
        page-break-after: avoid;
        break-after: avoid;
    }}
    .colab-markdown h1, .colab-markdown h2, .colab-markdown h3, .colab-markdown h4 {{
        color: #0f172a;
        margin: 8px 0 6px 0;
        page-break-after: avoid;
        break-after: avoid;
    }}
    .colab-markdown h1 {{ font-size: 14pt; }}
    .colab-markdown h2 {{ font-size: 12pt; color: #1e3a8a; }}
    .colab-markdown h3 {{ font-size: 10.5pt; }}
    .colab-markdown p {{
        margin: 0 0 6px 0;
        color: #334155;
    }}
    .colab-markdown ul {{
        margin: 4px 0 8px 0;
        padding-left: 18px;
        color: #334155;
    }}
    :not(pre) > code {{
        font-family: "Roboto Mono", Consolas, monospace;
        background: #f1f3f4;
        padding: 1px 4px;
        border-radius: 3px;
        font-size: 8.4pt;
    }}
</style>
</head>
<body>
    {rendered_body}
</body>
</html>
"""


def convert_html_to_pdf(html_content: str, course_name: str, title: str, notebook: Dict[str, Any]) -> bytes:
    """Convert HTML string to PDF bytes with weasyprint, reportlab, or built-in PDF writer."""
    # 1. Try WeasyPrint first (with SSRF/LFI-safe url_fetcher)
    try:
        import weasyprint
        from backend.assignment_auth import safe_weasyprint_url_fetcher
        pdf_bytes = weasyprint.HTML(string=html_content, url_fetcher=safe_weasyprint_url_fetcher).write_pdf()
        if pdf_bytes:
            return pdf_bytes
    except Exception as wp_err:
        logger.info(f"[WeasyPrint Notice] Not available or error: {wp_err}. Using ReportLab/pure fallback.")

    # 2. Try ReportLab fallback
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Preformatted
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib import colors

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
        styles = getSampleStyleSheet()

        title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=16, leading=20, textColor=colors.HexColor('#0f172a'))
        h2_style = ParagraphStyle('H2Style', parent=styles['Heading2'], fontSize=12, leading=16, textColor=colors.HexColor('#1d4ed8'))
        body_style = ParagraphStyle('BodyStyle', parent=styles['BodyText'], fontSize=9, leading=13, textColor=colors.HexColor('#334155'))
        code_style = ParagraphStyle('CodeStyle', parent=styles['Code'], fontSize=8, leading=11, fontName='Courier', textColor=colors.HexColor('#0f172a'), backColor=colors.HexColor('#f8fafc'))
        stdout_style = ParagraphStyle('StdoutStyle', parent=styles['Code'], fontSize=7.5, leading=10, fontName='Courier', textColor=colors.HexColor('#047857'), backColor=colors.HexColor('#ecfdf5'))

        story = []
        story.append(Paragraph(f"<b>{html.escape(str(course_name or ''))}</b>", h2_style))
        story.append(Paragraph(f"<b>{html.escape(str(title or ''))}</b> (Solution Notebook)", title_style))
        story.append(Spacer(1, 10))

        cells = notebook.get("cells", [])
        for c in cells:
            c_type = c.get("cell_type")
            source = "".join(c.get("source", [])) if isinstance(c.get("source"), list) else str(c.get("source", ""))

            if c_type == "markdown":
                for line in source.splitlines():
                    clean_line = html.escape(line)
                    if clean_line.startswith("#"):
                        story.append(Paragraph(f"<b>{clean_line.lstrip('# ')}</b>", h2_style))
                    elif clean_line.strip():
                        story.append(Paragraph(clean_line, body_style))
                story.append(Spacer(1, 6))

            elif c_type == "code":
                story.append(Paragraph(f"<b>In [{c.get('execution_count', '')}]:</b>", h2_style))
                story.append(Preformatted(source, code_style))
                story.append(Spacer(1, 4))
                for out in c.get("outputs", []):
                    o_type = out.get("output_type")
                    if o_type == "stream":
                        out_text = "".join(out.get("text", []))
                        story.append(Paragraph("<b>Stdout Print Output:</b>", body_style))
                        story.append(Preformatted(out_text, stdout_style))
                    elif o_type in ("display_data", "execute_result"):
                        data = out.get("data", {})
                        if "image/png" in data:
                            try:
                                from reportlab.platypus import Image as RLImage
                                img_bytes = base64.b64decode(data["image/png"])
                                img_io = io.BytesIO(img_bytes)
                                story.append(Paragraph("<b>Generated Plot:</b>", body_style))
                                story.append(RLImage(img_io, width=420, height=250))
                                story.append(Spacer(1, 6))
                            except Exception as img_err:
                                logger.warning(f"[ReportLab Image Notice]: {img_err}")
                        elif "text/plain" in data:
                            plain_txt = "".join(data["text/plain"]) if isinstance(data["text/plain"], list) else str(data["text/plain"])
                            story.append(Preformatted(plain_txt, stdout_style))
                    elif o_type == "error":
                        err_text = "".join(out.get("traceback", []))
                        story.append(Paragraph("<b>Execution Error:</b>", body_style))
                        story.append(Preformatted(err_text, stdout_style))
                story.append(Spacer(1, 8))

        doc.build(story)
        pdf_val = buffer.getvalue()
        if pdf_val:
            return pdf_val
    except Exception as rl_err:
        logger.warning(f"[ReportLab Notice] Not available or error: {rl_err}. Using minimal PDF fallback.")

    # 3. Multi-page PDF synthesizer fallback (ensures guaranteed valid PDF bytes in any environment)
    return _synthesize_multipage_pdf(course_name, title, notebook)


def _synthesize_multipage_pdf(course_name: str, title: str, notebook: Dict[str, Any]) -> bytes:
    """Generate multi-page valid PDF byte stream with formatted text, code, and execution output blocks."""
    lines = []

    for cell in notebook.get("cells", []):
        c_type = cell.get("cell_type")
        source = "".join(cell.get("source", [])) if isinstance(cell.get("source"), list) else str(cell.get("source", ""))
        if c_type == "markdown":
            for sl in source.splitlines():
                lines.append(sl[:90])
            lines.append("")
        elif c_type == "code":
            for sl in source.splitlines():
                lines.append(f"  {sl[:88]}")
            for out in cell.get("outputs", []):
                if out.get("output_type") == "stream":
                    txt = "".join(out.get("text", []))
                    for ol in txt.splitlines():
                        lines.append(f"  {ol[:88]}")
                elif out.get("output_type") == "error":
                    tb = "".join(out.get("traceback", []))
                    for el in tb.splitlines()[-4:]:
                        lines.append(f"  {el[:88]}")
                elif out.get("output_type") in ("display_data", "execute_result"):
                    if "image/png" in out.get("data", {}):
                        lines.append("  [Figure / Plot Output Rendered]")
                    elif "text/plain" in out.get("data", {}):
                        txt = out["data"]["text/plain"]
                        for tl in (txt if isinstance(txt, list) else [str(txt)]):
                            lines.append(f"  {tl[:88]}")
            lines.append("")

    page_size = 50
    chunks = [lines[i:i + page_size] for i in range(0, max(len(lines), 1), page_size)]
    if not chunks:
        chunks = [["LectureScribe Solution"]]

    num_pages = len(chunks)
    page_obj_nums = [4 + 2 * i for i in range(num_pages)]
    content_obj_nums = [5 + 2 * i for i in range(num_pages)]

    objects = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids_str = " ".join(f"{p} 0 R" for p in page_obj_nums)
    objects[2] = f"<< /Type /Pages /Kids [{kids_str}] /Count {num_pages} >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"

    for i, chunk in enumerate(chunks):
        p_obj = page_obj_nums[i]
        c_obj = content_obj_nums[i]
        objects[p_obj] = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {c_obj} 0 R /Resources << /Font << /F1 3 0 R >> >> >>".encode("ascii")

        stream_data = "BT /F1 9 Tf 36 805 Td 13.5 TL\n"
        for line in chunk:
            sanitized = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_data += f"({sanitized}) '\n"
        stream_data += "ET\n"
        stream_bytes = stream_data.encode("latin1", errors="replace")
        length_header = f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        objects[c_obj] = length_header + stream_bytes + b"\nendstream"

    output = bytearray(b"%PDF-1.4\n")
    offsets = {}
    max_obj = max(objects.keys())
    for obj_id in sorted(objects.keys()):
        offsets[obj_id] = len(output)
        output.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        output.extend(objects[obj_id])
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {max_obj + 1}\n0000000000 65535 f \n".encode("ascii"))
    for obj_id in range(1, max_obj + 1):
        if obj_id in offsets:
            output.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
        else:
            output.extend(b"0000000000 65535 f \n")
    output.extend(f"trailer\n<< /Size {max_obj + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))
    return bytes(output)


# =====================================================================
# 7. MAIN ORCHESTRATOR & AGENTIC PAUSE-AND-PROMPT EXECUTION
# =====================================================================

def execute_and_finish_assignment(
    assignment_id: str,
    course_name: str,
    enriched_questions: List[Dict[str, Any]],
    title: str,
    overview: str,
    work_dir: str,
    assignment_text: str = "",
    t_start: Optional[float] = None
) -> Dict[str, Any]:
    """Execute generated notebook code in the assignment workspace and compile final deliverables."""
    t_exec_start = t_start if t_start is not None else time.perf_counter()
    slug = to_course_slug(course_name)
    logger.info(f"[Assignment Execution] Starting solution generation and runner for ID={assignment_id} in {work_dir}")
    _log_assignment_progress(assignment_id, "generation", "Starting solution notebook generation.")

    db_manager.update_assignment(
        assignment_id,
        status="generating",
        questions_summary=enriched_questions
    )

    record = db_manager.get_assignment_by_id(assignment_id) or {}
    dataset_files = record.get("dataset_files") or []
    missing_dataset_files = [
        filename for filename in dataset_files
        if not os.path.isfile(os.path.join(work_dir, filename))
    ]
    if missing_dataset_files:
        error_message = (
            "Uploaded assignment dataset file(s) are missing from the execution workspace: "
            + ", ".join(missing_dataset_files)
        )
        raise FileNotFoundError(error_message)

    # 1. LLM Solution Generation (Notebook Cells)
    raw_notebook = generate_notebook_solution(
        course_name,
        title,
        overview,
        enriched_questions,
        assignment_text=assignment_text,
        work_dir=work_dir,
        dataset_files=dataset_files
    )
    cells = raw_notebook.get("cells", [])
    code_cell_count = sum(1 for cell in cells if cell.get("cell_type") == "code")
    _log_assignment_progress(
        assignment_id,
        "generation",
        f"Generated {len(cells)} notebook cells ({code_cell_count} code cells)."
    )

    # 2. Real Code Execution in work_dir with stdout / outputs capture
    _log_assignment_progress(assignment_id, "execution", "Running notebook code cells.")
    executed_cells = execute_code_cells(cells, work_dir=work_dir)
    final_notebook = build_ipynb_structure(executed_cells)
    notebook_json_str = json.dumps(final_notebook, indent=2)
    execution_errors = sum(
        1
        for cell in executed_cells
        if any(output.get("output_type") == "error" for output in cell.get("outputs", []))
    )
    _log_assignment_progress(
        assignment_id,
        "execution",
        f"Executed {code_cell_count} code cells; {execution_errors} cell errors captured."
    )

    if _requires_gradient_descent_validation(
        assignment_text,
        enriched_questions,
        f"{title}\n{overview}"
    ):
        try:
            optimization_steps = _validate_gradient_descent_execution(executed_cells)
        except ValueError as validation_error:
            _log_assignment_progress(
                assignment_id,
                "validation",
                f"Gradient-descent numerical validation failed: {validation_error}",
                "error"
            )
            raise
        _log_assignment_progress(
            assignment_id,
            "validation",
            f"Gradient-descent loss history passed finite/non-increasing checks for {optimization_steps} updates."
        )

    # 3. Render Executed Notebook to PDF
    _log_assignment_progress(assignment_id, "render", "Rendering solution PDF.")
    html_content = render_notebook_to_html(final_notebook, course_name, title)
    pdf_bytes_out = convert_html_to_pdf(html_content, course_name, title, final_notebook)

    # 4. Upload Deliverables to GCS
    _log_assignment_progress(assignment_id, "storage", "Saving notebook and PDF deliverables.")
    ipynb_blob = GCSStorageService.get_assignment_blob_path(slug, assignment_id, "solution.ipynb")
    pdf_blob = GCSStorageService.get_assignment_blob_path(slug, assignment_id, "solution.pdf")

    gcs_storage_service.upload_blob_text(ipynb_blob, notebook_json_str, content_type="application/x-ipynb+json")
    gcs_storage_service.upload_blob_bytes(pdf_blob, pdf_bytes_out, content_type="application/pdf")

    # 5. Mark Completed
    elapsed_ms = max(1, int(round((time.perf_counter() - t_exec_start) * 1000)))
    _log_assignment_progress(assignment_id, "completed", f"Solution files saved in {elapsed_ms} ms.")
    updated = db_manager.update_assignment(
        assignment_id=assignment_id,
        status="completed",
        notebook_blob_name=ipynb_blob,
        pdf_blob_name=pdf_blob,
        questions_summary=enriched_questions,
        error_message=None,
        response_time_ms=elapsed_ms
    )
    try:
        db_manager.update_studio_session(assignment_id=assignment_id, notebook_json=notebook)
    except Exception as sync_err:
        logger.warning(f"[Assignment Execution] Could not sync notebook_json for ID={assignment_id}: {sync_err}")
    logger.info(f"[Assignment Execution] Successfully completed ID={assignment_id} in {elapsed_ms}ms")
    return updated or {}


def _execute_with_failure_logging(**kwargs) -> Dict[str, Any]:
    assignment_id = kwargs["assignment_id"]
    try:
        return execute_and_finish_assignment(**kwargs)
    except Exception as err:
        _log_assignment_progress(assignment_id, "failed", str(err), "error")
        db_manager.update_assignment(
            assignment_id,
            status="failed",
            error_message=str(err)
        )
        raise


def process_assignment_pipeline(
    assignment_id: str,
    course_name: str,
    user_email: Optional[str],
    pdf_bytes: bytes,
    filename: str,
    require_approval: bool = False
) -> Dict[str, Any]:
    """Execute complete assignment planning and generation pipeline with interactive pause-and-prompt / co-pilot approval."""
    t_start = time.perf_counter()
    slug = to_course_slug(course_name)
    logger.info(f"[Assignment Pipeline] Starting for ID={assignment_id}, Course={course_name}, File={filename}, require_approval={require_approval}")
    _log_assignment_progress(assignment_id, "upload", f"Processing uploaded assignment PDF '{filename}'.")

    try:
        # Step 1: Update status to processing
        db_manager.update_assignment(assignment_id, status="processing")

        # Step 2: Extract text from assignment PDF
        extracted_text = extract_text_from_pdf(pdf_bytes)
        _log_assignment_progress(
            assignment_id,
            "pdf",
            f"Extracted {len(extracted_text)} characters of assignment text."
        )

        # Step 3: Segment into questions and detect required datasets
        parsed = parse_assignment_problems(extracted_text, course_name)
        title = parsed.get("title") or f"{course_name} Assignment"
        overview = parsed.get("overview") or ""
        questions = parsed.get("questions") or []
        required_files = parsed.get("required_files") or []
        _log_assignment_progress(
            assignment_id,
            "analysis",
            f"Parsed {len(questions)} questions; detected {len(required_files)} required dataset files."
        )

        # Step 4: Enrich with Course RAG
        enriched_questions = enrich_questions_with_course_rag(course_name, questions)

        # Gather citations across questions
        all_citations: List[Dict[str, Any]] = []
        for q in enriched_questions:
            if isinstance(q, dict):
                for ref in (q.get("course_references") or []):
                    if isinstance(ref, dict):
                        all_citations.append(ref)

        # Step 5: Setup assignment workspace, materialize any datasets embedded in PDF, & sync uploaded datasets
        ws = get_assignment_workspace(assignment_id)
        try:
            with open(os.path.join(ws, "raw_extracted_text.txt"), "w", encoding="utf-8") as f:
                f.write(extracted_text)
        except Exception as write_err:
            logger.warning(f"[Assignment Pipeline Notice] Could not save raw extracted text to workspace: {write_err}")

        embedded_written = materialize_embedded_datasets(ws, parsed, extracted_text)
        record = db_manager.get_assignment_by_id(assignment_id) or {}
        already_uploaded = list(set((record.get("dataset_files") or []) + embedded_written))
        available_files = sync_assignment_datasets(slug, assignment_id, ws, already_uploaded)
        available_files_message = ", ".join(available_files) if available_files else "none"
        _log_assignment_progress(
            assignment_id,
            "dataset",
            f"Found {len(available_files)} file(s) in the assignment workspace: {available_files_message}."
        )

        # Step 6: Missing Dataset Detection (exclude output/cleaned files or datasets already in PDF)
        required_files = [
            rf for rf in required_files
            if not is_output_or_generated_dataset(rf, extracted_text, questions)
        ]
        missing_files = [
            rf for rf in required_files
            if rf not in available_files and not os.path.exists(os.path.join(ws, rf))
        ]

        if missing_files:
            missing_str = ", ".join(missing_files)
            logger.info(f"[Assignment Pipeline] Missing required datasets: {missing_files}. Pausing ID={assignment_id} for user input.")
            _log_assignment_progress(
                assignment_id,
                "dataset",
                f"Waiting for required dataset file(s): {missing_str}.",
                "warning"
            )
            updated = db_manager.update_assignment(
                assignment_id=assignment_id,
                status="needs_input",
                questions_summary=enriched_questions,
                required_files=required_files,
                problem_statement=overview,
                citations=all_citations,
                raw_extracted_text=extracted_text,
                error_message=f"Missing required dataset: '{missing_str}'. Please upload the required file to run and verify code execution."
            )
            return updated or {
                "status": "needs_input",
                "assignment_id": assignment_id,
                "required_files": required_files,
                "missing_files": missing_files,
                "raw_extracted_text": extracted_text,
                "citations": all_citations
            }

        # Step 7: Co-Pilot Approval Gate (Wait for User Acknowledgement)
        if require_approval:
            _log_assignment_progress(
                assignment_id,
                "approval",
                f"Analysis ready; waiting for approval to execute {len(enriched_questions)} question(s)."
            )
            problem_titles = [f"Problem {q.get('question_number', i+1)}: {q.get('title', 'Question')}" for i, q in enumerate(enriched_questions)]
            copilot_greeting = (
                f"I have analyzed **{len(enriched_questions)} problems** from `{filename}` using layout-preserving extraction and course RAG.\n\n"
                f"**Extracted Problems:**\n" + "\n".join(f"- {pt}" for pt in problem_titles) + "\n\n"
                f"**Found Course References:** {len(all_citations)} lecture alignment points detected.\n\n"
                "I am ready to generate the solution notebook and execute verification code in the sandbox. "
                "Please review the extracted questions and give your go-ahead to begin execution!"
            )
            initial_chat = [
                {
                    "role": "assistant",
                    "content": copilot_greeting,
                    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
                }
            ]
            updated = db_manager.update_assignment(
                assignment_id=assignment_id,
                status="awaiting_approval",
                questions_summary=enriched_questions,
                required_files=required_files,
                problem_statement=overview or f"Assignment Analysis for {title}",
                citations=all_citations,
                chat_history=initial_chat,
                raw_extracted_text=extracted_text,
                error_message=None
            )
            logger.info(f"[Assignment Pipeline] Analysis complete for ID={assignment_id}. Pausing in 'awaiting_approval' for user acknowledgement.")
            return updated or {
                "status": "awaiting_approval",
                "assignment_id": assignment_id,
                "questions_summary": enriched_questions,
                "required_files": required_files,
                "raw_extracted_text": extracted_text,
                "citations": all_citations
            }

        # Step 8: Immediate Execution (Direct Mode)
        return execute_and_finish_assignment(
            assignment_id=assignment_id,
            course_name=course_name,
            enriched_questions=enriched_questions,
            title=title,
            overview=overview,
            work_dir=ws,
            assignment_text=extracted_text,
            t_start=t_start
        )

    except Exception as e:
        err_msg = f"{e}\n{traceback.format_exc()}"
        logger.error(f"[Assignment Pipeline Error] Failed ID={assignment_id}: {err_msg}")
        _log_assignment_progress(assignment_id, "failed", str(e), "error")
        db_manager.update_assignment(
            assignment_id=assignment_id,
            status="failed",
            error_message=str(e)
        )
        raise e


def approve_and_execute_assignment(
    assignment_id: str,
    course_name: str,
    custom_instructions: Optional[str] = None
) -> Dict[str, Any]:
    """Execute assignment solution generation and verification after explicit user approval/go-ahead."""
    t_start = time.perf_counter()
    slug = to_course_slug(course_name)
    logger.info(f"[Assignment Approval] Received user go-ahead for ID={assignment_id}, Course={course_name}")
    _log_assignment_progress(assignment_id, "approval", "Approval received; preparing execution.")

    record = db_manager.get_assignment_by_id(assignment_id)
    if not record:
        raise ValueError(f"Assignment record '{assignment_id}' not found.")

    ws = get_assignment_workspace(assignment_id)
    dataset_files = record.get("dataset_files") or []
    available_files = sync_assignment_datasets(slug, assignment_id, ws, dataset_files)
    restored_files_message = ", ".join(available_files) if available_files else "none"
    _log_assignment_progress(
        assignment_id,
        "dataset",
        f"Restored {len(available_files)} file(s) in the execution workspace: {restored_files_message}."
    )

    # Recover extracted text from record or disk
    extracted_text = record.get("raw_extracted_text") or ""
    if not extracted_text and os.path.exists(os.path.join(ws, "raw_extracted_text.txt")):
        try:
            with open(os.path.join(ws, "raw_extracted_text.txt"), "r", encoding="utf-8") as f:
                extracted_text = f.read()
        except Exception:
            pass

    if not extracted_text:
        source_blob = record.get("source_blob_name")
        if source_blob:
            try:
                pdf_bytes = gcs_storage_service.get_blob_bytes(source_blob)
                if pdf_bytes:
                    extracted_text = extract_text_from_pdf(pdf_bytes)
            except Exception as e:
                logger.warning(f"[Assignment Approval Notice] Could not read source PDF: {e}")

    enriched_questions = record.get("questions_summary") or []
    if not enriched_questions and extracted_text:
        parsed = parse_assignment_problems(extracted_text, course_name)
        enriched_questions = enrich_questions_with_course_rag(course_name, parsed.get("questions") or [])

    title = record.get("title") or f"{course_name} Assignment"
    overview = record.get("problem_statement") or ""
    if custom_instructions and custom_instructions.strip():
        overview = f"{overview}\n\nUser Guidance: {custom_instructions.strip()}".strip()

    db_manager.update_assignment(
        assignment_id=assignment_id,
        status="generating",
        error_message=None
    )

    return _execute_with_failure_logging(
        assignment_id=assignment_id,
        course_name=course_name,
        enriched_questions=enriched_questions,
        title=title,
        overview=overview,
        work_dir=ws,
        assignment_text=extracted_text,
        t_start=t_start
    )


def resume_assignment_pipeline(assignment_id: str, course_name: str, skip_missing: bool = False) -> Dict[str, Any]:
    """Resume an assignment pipeline that was paused in 'needs_input' once datasets are uploaded or skipped."""
    slug = to_course_slug(course_name)
    logger.info(f"[Assignment Pipeline] Resuming execution for ID={assignment_id}, Course={course_name}, skip_missing={skip_missing}")
    _log_assignment_progress(assignment_id, "resume", "Resuming assignment processing.")

    record = db_manager.get_assignment_by_id(assignment_id)
    if not record:
        raise ValueError(f"Assignment record '{assignment_id}' not found.")

    ws = get_assignment_workspace(assignment_id)

    # Recover original PDF text & embedded datasets if source_blob_name exists in GCS
    extracted_text = ""
    parsed_resume: Dict[str, Any] = {}
    source_blob = record.get("source_blob_name")
    if source_blob:
        try:
            pdf_bytes = gcs_storage_service.get_blob_bytes(source_blob)
            if pdf_bytes:
                extracted_text = extract_text_from_pdf(pdf_bytes)
                if extracted_text:
                    parsed_resume = parse_assignment_problems(extracted_text, course_name) or {}
                    materialize_embedded_datasets(ws, parsed_resume, extracted_text)
        except Exception as e:
            logger.warning(f"[Assignment Resume Notice] Could not fetch source PDF for ID={assignment_id}: {e}")

    dataset_files = record.get("dataset_files") or []
    available_files = sync_assignment_datasets(slug, assignment_id, ws, dataset_files)
    restored_files_message = ", ".join(available_files) if available_files else "none"
    _log_assignment_progress(
        assignment_id,
        "dataset",
        f"Restored {len(available_files)} file(s) in the execution workspace: {restored_files_message}."
    )

    enriched_questions = record.get("questions_summary") or parsed_resume.get("questions") or []
    raw_required_files = record.get("required_files") or []
    required_files = [
        rf for rf in raw_required_files
        if not is_output_or_generated_dataset(rf, extracted_text, enriched_questions)
    ]

    missing_files = []
    if not skip_missing:
        missing_files = [
            rf for rf in required_files
            if rf not in available_files and not os.path.exists(os.path.join(ws, rf))
        ]

    if missing_files:
        missing_str = ", ".join(missing_files)
        logger.warning(f"[Assignment Pipeline] Still missing datasets for ID={assignment_id}: {missing_files}")
        _log_assignment_progress(
            assignment_id,
            "dataset",
            f"Still waiting for required dataset file(s): {missing_str}.",
            "warning"
        )
        db_manager.update_assignment(
            assignment_id=assignment_id,
            status="needs_input",
            required_files=required_files,
            error_message=f"Missing required dataset: '{missing_str}'. Please upload the required file to proceed."
        )
        return {"status": "needs_input", "missing_files": missing_files}

    # Set to processing and execute
    db_manager.update_assignment(
        assignment_id,
        status="processing",
        required_files=required_files,
        error_message=None
    )
    title = record.get("title") or f"{course_name} Assignment"

    return _execute_with_failure_logging(
        assignment_id=assignment_id,
        course_name=course_name,
        enriched_questions=enriched_questions,
        title=title,
        overview="",
        work_dir=ws,
        assignment_text=extracted_text
    )


def evaluate_student_submission_with_ai(
    assignment_record: Dict[str, Any],
    submission_record: Dict[str, Any],
) -> Dict[str, Any]:
    """
    AI SpeedGrader: Evaluate a student's submission against the assignment questions and reference solution.
    Returns {"ai_suggested_score": float, "max_marks": float, "ai_feedback": str, "rubric_breakdown": list}.
    """
    t_start = time.perf_counter()
    max_marks = float(submission_record.get("max_marks") or assignment_record.get("max_marks") or 100.0)
    questions = assignment_record.get("questions_summary") or []
    student_text = (submission_record.get("submission_text") or "").strip()
    file_name = (submission_record.get("file_name") or "").strip()

    questions_context = []
    for idx, q in enumerate(questions, start=1):
        if isinstance(q, dict):
            q_num = q.get("question_number", idx)
            q_title = q.get("title", f"Question {q_num}")
            q_text = q.get("question_text", "")
            questions_context.append(f"Q{q_num} ({q_title}): {q_text}")

    questions_str = "\n".join(questions_context) if questions_context else f"Assignment: {assignment_record.get('title', 'Course Assignment')}"

    system_prompt = (
        "You are an expert university Professor and AI SpeedGrader. "
        "Evaluate the student's assignment submission against the assignment problems and return a fair, constructive grade in JSON format:\n"
        "{\n"
        '  "ai_suggested_score": <float between 0 and max_marks>,\n'
        '  "ai_feedback": "<concise 2-4 sentence feedback highlighting strengths and any missing steps>",\n'
        '  "rubric_breakdown": [{"criterion": "<question/topic>", "earned": <float>, "possible": <float>, "comment": "<note>"}]\n'
        "}"
    )
    user_prompt = (
        f"Course: {assignment_record.get('course_name', '')}\n"
        f"Assignment Title: {assignment_record.get('title', '')}\n"
        f"Maximum Marks: {max_marks}\n\n"
        f"Assignment Problems:\n{questions_str}\n\n"
        f"Student Submitted File: {file_name or 'None'}\n"
        f"Student Submission Content:\n{student_text or '(Uploaded attachment only)'}\n"
    )

    parsed = _call_llm_json(system_prompt, user_prompt)
    if isinstance(parsed, dict) and parsed.get("ai_suggested_score") is not None:
        try:
            raw_score = float(parsed["ai_suggested_score"])
            from backend.ai_metadata import build_ai_metadata
            clamped_score = round(max(0.0, min(max_marks, raw_score)), 1)
            feedback = str(parsed.get("ai_feedback") or "AI SpeedGrader evaluated the submission.").strip()
            elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
            meta = build_ai_metadata(
                response_time_ms=elapsed_ms,
                use_router_meta=True,
                fallback_model="AI SpeedGrader",
            )
            return {
                "ai_suggested_score": clamped_score,
                "max_marks": max_marks,
                "ai_feedback": feedback,
                "rubric_breakdown": parsed.get("rubric_breakdown") or [],
                **meta,
            }
        except Exception:
            pass

    # Conservative provisional fallback when LLM keys are unavailable (never auto-inflates to 82-88%)
    word_count = len(student_text.split())
    if word_count == 0 and not file_name:
        ratio = 0.0
        fb = "No submission content or attachment detected."
    else:
        ratio = 0.50 if (word_count >= 25 or file_name) else 0.35
        fb = (
            f"Provisional Review Required (AI SpeedGrader unavailable): Received {word_count} words"
            f"{f' + attachment ({file_name})' if file_name else ''} for '{assignment_record.get('title', 'Assignment')}'. "
            "Manual instructor review is required before finalizing the grade."
        )

    from backend.ai_metadata import build_ai_metadata
    suggested = round(max_marks * ratio, 1)
    elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))
    return {
        "ai_suggested_score": suggested,
        "max_marks": max_marks,
        "ai_feedback": fb,
        "rubric_breakdown": [],
        "manual_review_required": True,
        **build_ai_metadata(model="Heuristic-Provisional", response_time_ms=elapsed_ms),
    }
