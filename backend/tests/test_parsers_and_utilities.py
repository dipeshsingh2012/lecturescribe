"""Comprehensive unit tests for latex_utils, slide_parser, video_client, calendar_parser,
studio_verification_service, and colab_kernel_service edge cases.
"""
import datetime
import io

import pytest


def test_latex_utils_json_repair_and_math_rendering():
    from backend.latex_utils import (
        safe_json_loads_with_latex,
        repair_latex_in_structure,
        render_latex_math_to_html,
        format_markdown_inline_with_math,
    )

    raw_fenced = 'Sure! Here is the JSON:\n```json\n{"formula": "$\\frac{a}{b} + \\theta$", "items": ["x_1"]}\n```'
    parsed = safe_json_loads_with_latex(raw_fenced)
    assert isinstance(parsed, dict)
    assert "frac{a}{b}" in parsed["formula"]

    repaired = repair_latex_in_structure({"nested": ["$\\alpha + \\beta$"]})
    assert "alpha" in repaired["nested"][0]

    html_frac = render_latex_math_to_html(r"\frac{x^2 + 1}{y_i}")
    assert "mfrac" in html_frac or "<span" in html_frac

    inline_html = format_markdown_inline_with_math("Use $E = mc^2$ in calculations.")
    assert "E" in inline_html and "mc" in inline_html


def test_slide_parser_pptx_and_formatting():
    import pptx
    from backend.slide_parser import extract_text_from_pptx, parse_slide_document, format_slides_for_llm

    prs = pptx.Presentation()
    layout = prs.slide_layouts[1]
    slide = prs.slides.add_slide(layout)
    slide.shapes.title.text = "Linear Regression"
    slide.placeholders[1].text = "Minimize squared error loss"
    # Add table
    table_shape = slide.shapes.add_table(2, 2, pptx.util.Inches(1), pptx.util.Inches(3), pptx.util.Inches(4), pptx.util.Inches(1))
    table_shape.table.cell(0, 0).text = "Feature"
    table_shape.table.cell(0, 1).text = "Weight"
    table_shape.table.cell(1, 0).text = "x1"
    table_shape.table.cell(1, 1).text = "0.5"
    slide.notes_slide.notes_text_frame.text = "Emphasize convexity."

    buf = io.BytesIO()
    prs.save(buf)
    pptx_bytes = buf.getvalue()

    slides = extract_text_from_pptx(pptx_bytes)
    assert len(slides) == 1
    assert slides[0]["title"] == "Linear Regression"
    assert "Minimize squared error loss" in slides[0]["text"]
    assert "Feature | Weight" in slides[0]["text"]
    assert slides[0]["notes"] == "Emphasize convexity."

    # Unknown extension auto-detection falls back cleanly
    auto_slides = parse_slide_document(pptx_bytes, filename="deck.unknown")
    assert len(auto_slides) == 1
    assert parse_slide_document(b"not a valid deck", filename="bad.pptx") == []

    formatted = format_slides_for_llm(slides, max_chars=50)
    assert "truncated for brevity" in formatted
    assert format_slides_for_llm([]) == ""


def test_video_client_parsing_and_stream_extraction():
    from backend.video_client import (
        extract_video_id,
        get_text_tracks,
        parse_vtt,
        format_timestamp,
        parse_timestamp_to_seconds,
        format_duration,
        get_video_download_streams,
    )

    assert extract_video_id("987654321") == "987654321"
    assert extract_video_id("https://player.vimeo.com/video/123456?h=abc") == "123456"
    with pytest.raises(ValueError):
        extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    with pytest.raises(ValueError):
        extract_video_id("")

    vtt = "WEBVTT\n\n00:01:02.500 --> 00:01:05.000\n<v Prof>Gradient <b>descent</b></v>\ncontinues.\n"
    segs = parse_vtt(vtt)
    assert len(segs) == 1
    assert segs[0]["text"] == "Gradient descent continues."

    assert format_timestamp("00:04:09.123") == "04:09"
    assert format_timestamp("01:04:09.000") == "1:04:09"
    assert parse_timestamp_to_seconds("[108:04]") == 3600 + 8 * 60 + 4
    assert parse_timestamp_to_seconds("01:02:03") == 3723.0
    assert parse_timestamp_to_seconds(None) == 0.0
    assert format_duration(3661) == "1h 01m 01s"
    assert format_duration(0) == "Unknown"

    cfg = {
        "video": {"title": "Lecture 1", "duration": 125, "owner": {"name": "Prof A"}},
        "request": {
            "text_tracks": [{"lang": "en", "url": "https://example.com/en.vtt"}],
            "files": {"progressive": [{"quality": "720p", "url": "https://cdn.example/720.mp4"}]},
        },
    }
    assert len(get_text_tracks(cfg)) == 1
    streams = get_video_download_streams(cfg, video_id="42")
    assert streams["duration_formatted"] == "2m 05s"
    assert streams["progressive_streams"][0]["url"] == "https://cdn.example/720.mp4"


def test_calendar_parser_categorize_meeting_and_ical():
    from backend.calendar_parser import (
        categorize_event,
        detect_meeting_platform,
        extract_meeting_info,
        parse_ical_content,
    )

    assert categorize_event("Midsem Examination", "") == "exam"
    assert categorize_event("Pop Quiz 3", "") == "quiz"
    assert categorize_event("Homework 4 Submission", "") == "assignment"
    assert categorize_event("Deep Learning Lab", "") == "lab"
    assert categorize_event("Weekly Lecture Session", "") == "lecture"

    assert detect_meeting_platform("https://zoom.us/j/12345") == "zoom"
    assert detect_meeting_platform("https://meet.google.com/abc-defg-hij") == "meet"
    assert detect_meeting_platform("https://teams.microsoft.com/l/meetup-join/1") == "teams"

    url, plat = extract_meeting_info(
        url_prop="",
        location="https://learning.iiitdwd.ac.in/mod/url/1",
        description="Join at https://meet.google.com/xyz-1234-abc.",
    )
    assert url == "https://meet.google.com/xyz-1234-abc"
    assert plat == "meet"

    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:evt-101\r\n"
        "SUMMARY:Assignment 2 Due\r\n"
        "DTSTART:20261110T120000Z\r\n"
        "DTEND:20261110T130000Z\r\n"
        "DESCRIPTION:Submit via Moodle https://zoom.us/j/999\r\n"
        "CATEGORIES:DS-101\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    events = parse_ical_content(ics)
    assert len(events) == 1
    assert events[0]["category"] == "assignment"
    assert events[0]["meeting_platform"] == "zoom"
    assert parse_ical_content("not valid ics") == []


def test_studio_verification_service_parsing_and_reconcile():
    from backend.studio_verification_service import (
        parse_inline_citations,
        parse_references_section,
        reconcile_citations,
        _detect_structural_issues,
    )

    md = (
        "# Paper\n\n"
        "Prior studies show improvements (Smith et al., 2024; Doe, 2023) and [1].\n"
        "Check [Lecture 2, 12:34] and [TODO] in Course ABC 101.\n\n"
        "## References\n"
        "1. Smith, A. (2024). Neural Architectures.\n"
        "2. Unused, B. (2020). Legacy Methods.\n"
    )
    cits = parse_inline_citations(md)
    refs = parse_references_section(md)
    assert len(cits) >= 3
    assert len(refs) == 2

    orphans, unused = reconcile_citations(cits, refs)
    assert any(o.get("author_hint") == "Doe" for o in orphans)
    assert any(u.get("index") == 2 for u in unused)

    issues = _detect_structural_issues(md, course_name="Course ABC 101")
    cats = {i["category"] for i in issues}
    assert {"placeholder", "internal_timestamp", "course_self_reference"}.issubset(cats)


def test_colab_kernel_security_magics_and_files():
    from backend.colab_kernel_service import (
        _safe_filename,
        colab_kernel_manager,
        upload_session_file,
        list_session_files,
        delete_session_file,
        get_dataset_schema_context,
    )

    assert _safe_filename("../secrets/data file.csv") == "data_file.csv"
    with pytest.raises(ValueError):
        _safe_filename("..")
    with pytest.raises(ValueError):
        _safe_filename("")

    sid = "colab_unit_edge_01"
    try:
        upload_session_file(sid, "ML 101", "scores.tsv", b"id\tscore\n1\t95\n2\t88\n")
        schema = get_dataset_schema_context(sid)
        assert "scores.tsv" in schema and "id, score" in schema

        # Hidden files like .ls_site_packages should never appear in user file list
        files = list_session_files(sid, "ML 101")
        assert all(not f["filename"].startswith(".") for f in files)

        # %%bash and ? docstring introspection
        r_bash = colab_kernel_manager.execute_cell(sid, "%%bash\necho hello_bash\n")
        assert r_bash["status"] == "ok"
        assert "hello_bash" in "".join("".join(o.get("text", [])) for o in r_bash["outputs"] if o["output_type"] == "stream")

        r_help = colab_kernel_manager.execute_cell(sid, "len?")
        assert r_help["status"] == "ok"
        help_txt = "".join("".join(o.get("text", [])) for o in r_help["outputs"] if o["output_type"] == "stream")
        assert "Return the number of items" in help_txt

        assert delete_session_file(sid, "ML 101", "scores.tsv") is True
        assert delete_session_file(sid, "ML 101", "scores.tsv") is False
    finally:
        ks = colab_kernel_manager._sessions.pop(sid, None)
        if ks:
            ks.shutdown()


def test_extract_course_name_rejects_generic_recording_filenames():
    from backend.database import extract_course_name, is_generic_recording_title

    generic_titles = [
        "GMT20261204-125401_Recording_2424x1516",
        "GMT20261204-125401_Recording_1920x1080.mp4",
        "gmt20261204_125401_recording",
        "Screen Recording 2026-12-04 at 12.54.01 PM",
        "zoom_0",
        "video1234567890.mp4",
        "Recording_20261204_125401",
    ]
    for title in generic_titles:
        assert is_generic_recording_title(title) is True, f"Expected generic recording title: {title}"
        assert extract_course_name(title) == "", f"Should not derive course name from: {title}"

    assert extract_course_name("1.6 Introduction to Financial Analytics - Live Session 4 (04/12/2026)") == "1.6 Introduction to Financial Analytics"
    assert extract_course_name("Video Analytics - Session 3") == "Video Analytics"
    assert extract_course_name("Applied Machine Learning - Lecture 12") == "Applied Machine Learning"

