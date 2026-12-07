"""
Slide and Document Parser for LectureScribe
-------------------------------------------
Extracts structured text from professor slide decks (.pptx, .ppt, .pdf)
including titles, bullet points, table text, and speaker notes.
Operates on both file paths and raw bytes without vector chunking.
"""
from __future__ import annotations

import io
import re
import logging
import traceback
from typing import List, Dict, Any, Optional, Union

logger = logging.getLogger("lecturescribe.slide_parser")

try:
    import pptx
except ImportError:
    pptx = None

try:
    import pypdf
except ImportError:
    pypdf = None


def _is_external_http_url(url: str) -> bool:
    """Return True when url is an HTTP(S) external link."""
    cleaned = (url or "").strip().lower()
    return cleaned.startswith(("http://", "https://"))


def _append_unique_link(
    links: List[Dict[str, str]],
    seen_urls: set,
    raw_url: str,
    anchor_text: str = "",
) -> None:
    """Append an external hyperlink once per slide, preserving first non-empty anchor text."""
    url = (raw_url or "").strip()
    if not _is_external_http_url(url):
        return
    clean_anchor = re.sub(r"\s+", " ", (anchor_text or "")).strip()[:160]
    if url in seen_urls:
        if clean_anchor:
            for item in links:
                if item["url"] == url and not item.get("anchor_text"):
                    item["anchor_text"] = clean_anchor
                    break
        return
    seen_urls.add(url)
    links.append({"url": url, "anchor_text": clean_anchor})


def _extract_text_frame_links(
    text_frame: Any,
    links: List[Dict[str, str]],
    seen_urls: set,
) -> None:
    """Extract clickable run-level hyperlinks from a PPTX text frame."""
    for paragraph in getattr(text_frame, "paragraphs", []):
        for run in getattr(paragraph, "runs", []):
            try:
                address = run.hyperlink.address if run.hyperlink else None
                if address:
                    _append_unique_link(links, seen_urls, address, run.text or paragraph.text or "")
            except Exception:
                continue


def _collect_pptx_shape_content(
    shape: Any,
    slide: Any,
    text_fragments: List[str],
    links: List[Dict[str, str]],
    seen_urls: set,
    current_title: str,
) -> str:
    """Recursively extract text and hyperlinks from a PPTX shape (including tables and groups)."""
    slide_title = current_title

    # Shape-level click action hyperlink (e.g., linked image, button, or card)
    try:
        click_url = shape.click_action.hyperlink.address if shape.click_action and shape.click_action.hyperlink else None
        if click_url:
            fallback_anchor = shape.text_frame.text.strip() if getattr(shape, "has_text_frame", False) else ""
            _append_unique_link(links, seen_urls, click_url, fallback_anchor)
    except Exception:
        pass

    if getattr(shape, "has_text_frame", False):
        frame_text = "\n".join([p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()])
        if frame_text:
            if shape == slide.shapes.title or (not slide_title and shape.name.lower().startswith("title")):
                slide_title = frame_text.replace("\n", " ").strip()
            text_fragments.append(frame_text)
        _extract_text_frame_links(shape.text_frame, links, seen_urls)

    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            row_cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if row_cells:
                text_fragments.append(" | ".join(row_cells))
            for cell in row.cells:
                if getattr(cell, "text_frame", None):
                    _extract_text_frame_links(cell.text_frame, links, seen_urls)

    # Recurse into grouped shapes so nested callouts and linked badges are not missed
    nested_shapes = getattr(shape, "shapes", None)
    if nested_shapes is not None:
        for child_shape in nested_shapes:
            slide_title = _collect_pptx_shape_content(
                child_shape, slide, text_fragments, links, seen_urls, slide_title
            )

    return slide_title


def extract_text_from_pptx(source: Union[str, bytes]) -> List[Dict[str, Any]]:
    """
    Extract text and embedded hyperlinks per slide from a PowerPoint presentation (.pptx).
    Returns a list of dicts:
        [{'slide_number': int, 'title': str, 'text': str, 'notes': str, 'links': [{'url': str, 'anchor_text': str}]}]
    """
    if not pptx:
        logger.warning("[SlideParser] python-pptx library is not installed; skipping PPTX extraction.")
        return []

    source_desc = f"{len(source)} bytes" if isinstance(source, bytes) else str(source)
    logger.debug(f"[SlideParser] Starting PPTX extraction from source: {source_desc}")

    try:
        if isinstance(source, bytes):
            prs = pptx.Presentation(io.BytesIO(source))
        else:
            prs = pptx.Presentation(source)
    except Exception as e:
        logger.error(f"[SlideParser] Error parsing PPTX from {source_desc}: {e}\n{traceback.format_exc()}")
        return []

    results: List[Dict[str, Any]] = []

    for idx, slide in enumerate(prs.slides, start=1):
        slide_title = ""
        text_fragments: List[str] = []
        notes_text = ""
        slide_links: List[Dict[str, str]] = []
        seen_urls: set = set()

        for shape in slide.shapes:
            slide_title = _collect_pptx_shape_content(
                shape, slide, text_fragments, slide_links, seen_urls, slide_title
            )

        # Check speaker notes (and any hyperlinks placed inside notes)
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes_text = slide.notes_slide.notes_text_frame.text.strip()
                _extract_text_frame_links(slide.notes_slide.notes_text_frame, slide_links, seen_urls)
        except Exception:
            pass

        # Fallback: inspect external slide relationships so SmartArt/XML hyperlinks are still captured
        try:
            for rel in getattr(slide.part, "rels", {}).values():
                if getattr(rel, "is_external", False):
                    _append_unique_link(slide_links, seen_urls, getattr(rel, "target_ref", ""), "")
        except Exception:
            pass

        full_slide_text = "\n".join(text_fragments).strip()
        if full_slide_text or notes_text or slide_links:
            results.append({
                "slide_number": idx,
                "title": slide_title or f"Slide {idx}",
                "text": full_slide_text,
                "notes": notes_text,
                "links": slide_links,
            })

    total_chars = sum(len(s.get("text", "")) for s in results)
    total_links = sum(len(s.get("links", [])) for s in results)
    logger.info(
        f"[SlideParser] PPTX extracted successfully: {len(results)} slides, "
        f"{total_chars} chars, {total_links} embedded hyperlinks."
    )
    return results


def _extract_pdf_page_links(page: Any) -> List[Dict[str, str]]:
    """Extract external /URI link annotations from a pypdf PageObject."""
    links: List[Dict[str, str]] = []
    seen_urls: set = set()
    annots = page.get("/Annots")
    if not annots:
        return links

    try:
        annot_list = annots.get_object() if hasattr(annots, "get_object") else annots
    except Exception:
        return links

    if not isinstance(annot_list, list):
        return links

    for annot_ref in annot_list:
        try:
            annot_obj = annot_ref.get_object() if hasattr(annot_ref, "get_object") else annot_ref
            if not isinstance(annot_obj, dict):
                continue
            action = annot_obj.get("/A")
            if action is None:
                continue
            action_obj = action.get_object() if hasattr(action, "get_object") else action
            if not isinstance(action_obj, dict):
                continue
            uri = action_obj.get("/URI")
            if uri:
                anchor = str(annot_obj.get("/Contents") or "").strip()
                _append_unique_link(links, seen_urls, str(uri), anchor)
        except Exception:
            continue

    return links


def extract_text_from_pdf(source: Union[str, bytes]) -> List[Dict[str, Any]]:
    """
    Extract text and /URI link annotations per page from a PDF slide deck.
    Returns a list of dicts:
        [{'slide_number': int, 'title': str, 'text': str, 'notes': '', 'links': [{'url': str, 'anchor_text': str}]}]
    """
    if not pypdf:
        logger.warning("[SlideParser] pypdf library is not installed; skipping PDF extraction.")
        return []

    source_desc = f"{len(source)} bytes" if isinstance(source, bytes) else str(source)
    logger.debug(f"[SlideParser] Starting PDF extraction from source: {source_desc}")

    try:
        if isinstance(source, bytes):
            reader = pypdf.PdfReader(io.BytesIO(source))
        else:
            reader = pypdf.PdfReader(source)
    except Exception as e:
        logger.error(f"[SlideParser] Error parsing PDF from {source_desc}: {e}\n{traceback.format_exc()}")
        return []

    results: List[Dict[str, Any]] = []
    total_pages = len(reader.pages)
    logger.debug(f"[SlideParser] PDF contains {total_pages} total pages.")

    for idx, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
            clean_text = raw_text.strip()
            page_links = _extract_pdf_page_links(page)
            if clean_text or page_links:
                first_line = clean_text.split("\n")[0][:100].strip() if clean_text else ""
                results.append({
                    "slide_number": idx,
                    "title": first_line or f"Slide {idx}",
                    "text": clean_text,
                    "notes": "",
                    "links": page_links,
                })
        except Exception as pe:
            logger.debug(f"[SlideParser] Warning extracting page {idx}/{total_pages}: {pe}")
            continue

    total_chars = sum(len(s.get("text", "")) for s in results)
    total_links = sum(len(s.get("links", [])) for s in results)
    logger.info(
        f"[SlideParser] PDF extracted successfully: {len(results)}/{total_pages} non-empty pages, "
        f"{total_chars} chars, {total_links} embedded hyperlinks."
    )
    return results


def parse_slide_document(
    source: Union[str, bytes],
    filename: str = ""
) -> List[Dict[str, Any]]:
    """
    Auto-detect file extension and parse slide deck text.
    """
    fn = filename.lower()
    source_desc = f"{len(source)} bytes" if isinstance(source, bytes) else str(source)
    logger.info(f"[SlideParser] Parsing slide document '{filename or 'unnamed'}' ({source_desc})")

    if fn.endswith(".pptx"):
        return extract_text_from_pptx(source)
    elif fn.endswith(".pdf"):
        return extract_text_from_pdf(source)
    else:
        # Try pptx first, then pdf
        logger.debug(f"[SlideParser] Extension unknown for '{filename}', trying PPTX then PDF fallback...")
        res = extract_text_from_pptx(source)
        if not res:
            res = extract_text_from_pdf(source)
        return res


def format_slides_for_llm(slides_data: List[Dict[str, Any]], max_chars: int = 25000) -> str:
    """Format extracted slides into a compact text block for LLM prompt ingestion."""
    if not slides_data:
        logger.debug("[SlideParser] format_slides_for_llm received empty slides_data.")
        return ""

    lines: List[str] = []
    total_len = 0
    truncated = False
    for s in slides_data:
        block = f"[Slide {s['slide_number']}: {s['title']}]\n{s['text']}"
        if s.get("notes"):
            block += f"\n(Speaker Notes: {s['notes']})"
        if total_len + len(block) > max_chars:
            lines.append("... [Slide deck truncated for brevity]")
            truncated = True
            break
        lines.append(block)
        total_len += len(block)

    formatted = "\n\n".join(lines)
    logger.debug(f"[SlideParser] Formatted {len(slides_data)} slides into {len(formatted)} chars (truncated={truncated}, limit={max_chars}).")
    return formatted
