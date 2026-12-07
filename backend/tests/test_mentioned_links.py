import json
import backend.mentioned_links_extractor as mle
import backend.main as main_mod


def test_deterministic_extraction_finds_jama_nejm_pubmed_and_excludes_internal_urls(monkeypatch):
    # Disable LLM call so we isolate the deterministic registry + URL pass
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    lectures = [
        {
            "video_id": "1227770906",
            "title": "AI in Healthcare Session 1",
            "cues": [
                {"time": "12:30", "text": "You should explore JAMA and NEJM for recent clinical AI papers."},
                {"time": "18:45", "text": "Also search PubMed or visit https://www.who.int/health-topics/digital-health"},
                {"time": "20:00", "text": "Join our Zoom at https://zoom.us/j/123456 and check https://drive.google.com/file/d/abc"},
            ],
        }
    ]

    results = mle.extract_mentioned_links("1.7 Introduction to AI in Healthcare", lectures, slides_text="")
    urls = {r["url"] for r in results}

    assert "https://jamanetwork.com/journals/jama" in urls
    assert "https://www.nejm.org/" in urls
    assert "https://pubmed.ncbi.nlm.nih.gov/" in urls
    assert "https://www.who.int/health-topics/digital-health" in urls
    # Internal/Zoom/Drive links must be excluded
    assert not any("zoom.us" in u or "drive.google.com" in u for u in urls)

    jama = next(r for r in results if "jamanetwork.com" in r["url"])
    assert jama["source_video_id"] == "1227770906"
    assert jama["source_timestamp"] == "12:30"
    assert jama["link_type"] == "journal"


def test_scan_get_and_delete_mentioned_links_endpoints(monkeypatch):
    # Use in-memory cache for isolation
    import backend.database as db_mod
    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._mentioned_links_memory_cache.clear()

    monkeypatch.setattr(
        main_mod.db_manager,
        "resolve_course_canonical_name",
        lambda name: "1.7 Introduction to AI in Healthcare",
    )
    monkeypatch.setattr(main_mod.db_manager, "_schema_initialized", False)
    monkeypatch.setattr(
        main_mod.db_manager,
        "_memory_cache",
        {
            "v1": {
                "video_id": "v1",
                "title": "Session 1",
                "course_name": "1.7 Introduction to AI in Healthcare",
                "cues": [{"time": "05:10", "text": "Check JAMA and PhysioNet for clinical datasets."}],
            }
        },
    )
    monkeypatch.setattr(
        main_mod.db_manager,
        "get_saved_video",
        lambda vid: main_mod.db_manager._memory_cache.get(vid),
    )
    monkeypatch.setattr(main_mod.db_manager, "get_course_resources", lambda cname: [])
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    scan_res = main_mod.scan_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare", regenerate=False)
    assert scan_res["status"] == "success"
    assert scan_res["newly_extracted_count"] == 2
    assert scan_res["count"] == 2

    # Second incremental scan should deduplicate and add 0
    scan_res_2 = main_mod.scan_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare", regenerate=False)
    assert scan_res_2["newly_extracted_count"] == 0
    assert scan_res_2["count"] == 2

    # GET endpoint returns both
    get_res = main_mod.get_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare")
    assert get_res["count"] == 2

    # DELETE endpoint removes one
    first_id = get_res["links"][0]["id"]
    del_res = main_mod.delete_course_mentioned_link_endpoint(first_id)
    assert del_res["status"] == "success"
    assert main_mod.get_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare")["count"] == 1


def test_scan_mentioned_links_extracts_from_uploaded_slides(monkeypatch):
    import backend.database as db_mod
    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._mentioned_links_memory_cache.clear()

    monkeypatch.setattr(
        main_mod.db_manager,
        "resolve_course_canonical_name",
        lambda name: "1.7 Introduction to AI in Healthcare",
    )
    monkeypatch.setattr(main_mod.db_manager, "_schema_initialized", False)
    monkeypatch.setattr(main_mod.db_manager, "_memory_cache", {})
    monkeypatch.setattr(
        main_mod.db_manager,
        "get_course_resources",
        lambda cname: [
            {
                "title": "Week 1 Healthcare AI Deck",
                "filename": "week1_ai_healthcare.pdf",
                "file_type": "pdf",
                "blob_name": "slides/week1_ai_healthcare.pdf",
            }
        ],
    )
    monkeypatch.setattr(main_mod.gcs_storage_service, "get_blob_bytes", lambda blob: b"%PDF-1.4 mock")
    monkeypatch.setattr(
        main_mod,
        "parse_slide_document",
        lambda raw, filename="": [{"slide": 1, "text": "Further reading: The Lancet and https://clinicaltrials.gov/"}],
    )
    monkeypatch.setattr(
        main_mod,
        "format_slides_for_llm",
        lambda parsed, max_chars=12000: "Slide 1: Further reading: The Lancet and https://clinicaltrials.gov/",
    )
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    scan_res = main_mod.scan_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare", regenerate=False)
    assert scan_res["status"] == "success"
    urls = {item["url"] for item in scan_res["links"]}
    assert "https://www.thelancet.com/" in urls
    assert "https://clinicaltrials.gov/" in urls


def test_llm_discovery_pass_uses_invoke_chat(monkeypatch):
    from backend import llm_router as lr_mod

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    called = {}

    def fake_invoke_chat(task_type, system_prompt, user_prompt, **kwargs):
        called["task_type"] = task_type
        called["kwargs"] = kwargs
        return json.dumps([
            {
                "name": "Radiology: Artificial Intelligence",
                "url": "https://pubs.rsna.org/journal/ai",
                "link_type": "journal",
                "description": "RSNA journal covering AI applications in medical imaging.",
                "source_video_id": "v1",
                "source_lecture_title": "Session 1",
                "source_timestamp": "14:20",
                "source_quote": "Look at Radiology Artificial Intelligence from RSNA",
            }
        ])

    monkeypatch.setattr(lr_mod.llm_router, "invoke_chat", fake_invoke_chat)

    lectures = [
        {
            "video_id": "v1",
            "title": "Session 1",
            "cues": [{"time": "14:20", "text": "Look at Radiology Artificial Intelligence from RSNA."}],
        }
    ]
    results = mle.extract_mentioned_links("1.7 Introduction to AI in Healthcare", lectures, slides_text="")
    assert called["task_type"] == lr_mod.TaskType.SUMMARY_SECTIONS
    urls = {r["url"] for r in results}
    assert "https://pubs.rsna.org/journal/ai" in urls


def test_deduplication_merges_curated_aliases_url_variants_and_names(monkeypatch):
    from backend import llm_router as lr_mod

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        lr_mod.llm_router,
        "invoke_chat",
        lambda *args, **kwargs: json.dumps([
            {
                "name": "JAMA",
                "url": "https://jamanetwork.com/?utm_source=lecture",
                "link_type": "journal",
                "description": "Leading peer-reviewed clinical medicine journal highlighted by the professor for healthcare AI evaluation papers and clinical trials.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "JAMA",
            },
            {
                "name": "Lancet",
                "url": "https://www.thelancet.com/home#featured",
                "link_type": "journal",
                "description": "Global medical journal.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "Lancet",
            },
            {
                "name": "The Lancet Digital Health",
                "url": "https://www.thelancet.com/journals/landig/home",
                "link_type": "journal",
                "description": "Digital health sister journal of The Lancet.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "Lancet Digital Health",
            },
            {
                "name": "FDA",
                "url": "https://www.fda.gov/",
                "link_type": "guideline",
                "description": "US FDA portal for AI/ML medical device regulation.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "FDA",
            },
            {
                "name": "STAT News",
                "url": "https://www.statnews.com/?utm_campaign=ai",
                "link_type": "portal",
                "description": "Healthcare journalism covering AI in medicine.",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "STAT News",
            },
            {
                "name": "STAT News",
                "url": "http://m.statnews.com/index.html",
                "link_type": "portal",
                "description": "Short desc",
                "source_video_id": "",
                "source_lecture_title": "Course Slides",
                "source_timestamp": "",
                "source_quote": "STAT News",
            },
        ]),
    )

    lectures = [
        {
            "video_id": "v1",
            "title": "Session 1",
            "cues": [
                {"time": "08:15", "text": "Explore JAMA and The Lancet and FDA SaMD guidance."},
            ],
        }
    ]
    slides_text = (
        "Deck 'Week 1':\n"
        "Links: https://jamanetwork.com/ and https://www.fda.gov/medical-devices/ and "
        "http://www.statnews.com/?ref=slide"
    )

    results = mle.extract_mentioned_links("1.7 Introduction to AI in Healthcare", lectures, slides_text=slides_text)
    names = [r["name"] for r in results]
    urls = [r["url"] for r in results]

    # Exactly 1 JAMA, 1 The Lancet, 1 The Lancet Digital Health (kept distinct), 1 FDA, 1 STAT News
    assert len(results) == 5, f"Expected 5 deduped items, got {len(results)}: {list(zip(names, urls))}"
    jama = next(r for r in results if "jamanetwork.com" in r["url"])
    assert jama["source_video_id"] == "v1"
    assert jama["source_timestamp"] == "08:15"
    assert "healthcare AI evaluation" in jama["description"]


def test_scan_cleans_up_preexisting_db_duplicates(monkeypatch):
    import backend.database as db_mod
    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._mentioned_links_memory_cache.clear()
    monkeypatch.setattr(
        main_mod.db_manager,
        "resolve_course_canonical_name",
        lambda name: "1.7 Introduction to AI in Healthcare",
    )
    monkeypatch.setattr(main_mod.db_manager, "_schema_initialized", False)
    monkeypatch.setattr(main_mod.db_manager, "_memory_cache", {})
    monkeypatch.setattr(main_mod.db_manager, "get_course_resources", lambda cname: [])
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # Seed two pre-existing duplicate rows for JAMA (different URL variants)
    main_mod.db_manager.save_course_mentioned_link(
        "1.7 Introduction to AI in Healthcare",
        {"name": "JAMA (Journal of the American Medical Association)", "url": "https://jamanetwork.com/journals/jama", "link_type": "journal"},
    )
    main_mod.db_manager.save_course_mentioned_link(
        "1.7 Introduction to AI in Healthcare",
        {"name": "JAMA", "url": "https://jamanetwork.com/", "link_type": "journal"},
    )

    # GET deduplicates immediately
    get_res = main_mod.get_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare")
    assert get_res["count"] == 1

    # Incremental scan purges the redundant duplicate row from storage
    scan_res = main_mod.scan_course_mentioned_links_endpoint("1-7-introduction-to-ai-in-healthcare", regenerate=False)
    assert scan_res["count"] == 1
    assert len(main_mod.db_manager.get_course_mentioned_links("1.7 Introduction to AI in Healthcare")) == 1


def test_doi_org_deduplication_and_distinct_labels():
    items = [
        {"name": "doi.org", "url": "https://dx.doi.org/10.1001/jama.2020.1234", "link_type": "portal", "description": "External link referenced in course slides."},
        {"name": "doi.org", "url": "https://doi.org/10.1001/jama.2020.1234/", "link_type": "portal", "description": "External link referenced in course slides."},
        {"name": "doi.org", "url": "https://doi.org/10.1038/s41591-020-0123-4", "link_type": "portal", "description": "External link referenced in course slides."},
        {"name": "Nature Medicine Clinical AI Review", "url": "https://doi.org/10.1038/s41591-020-0123-4", "link_type": "journal", "description": "Comprehensive review of clinical AI deployments."},
    ]
    deduped = mle.deduplicate_mentioned_links(items)
    assert len(deduped) == 2
    by_url = {d["url"]: d for d in deduped}
    assert by_url["https://doi.org/10.1001/jama.2020.1234"]["name"] == "DOI: 10.1001/jama.2020.1234"
    assert by_url["https://doi.org/10.1001/jama.2020.1234"]["link_type"] == "journal"
    assert by_url["https://doi.org/10.1038/s41591-020-0123-4"]["name"] == "Nature Medicine Clinical AI Review"


def test_pdf_uri_annotation_extraction_from_slide_parser():
    import io
    import pypdf
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
    from backend.slide_parser import extract_text_from_pdf

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    link_annot = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Link"),
        NameObject("/Rect"): ArrayObject([NumberObject(50), NumberObject(50), NumberObject(200), NumberObject(80)]),
        NameObject("/A"): DictionaryObject({
            NameObject("/S"): NameObject("/URI"),
            NameObject("/URI"): TextStringObject("https://github.com/stanfordmlgroup/chexnet"),
        }),
    })
    page[NameObject("/Annots")] = ArrayObject([writer._add_object(link_annot)])
    buf = io.BytesIO()
    writer.write(buf)

    slides = extract_text_from_pdf(buf.getvalue())
    assert len(slides) == 1
    assert slides[0]["slide_number"] == 1
    assert any(l["url"] == "https://github.com/stanfordmlgroup/chexnet" for l in slides[0]["links"])


def test_pptx_hyperlink_extraction_from_slide_parser():
    import io
    import pptx
    from backend.slide_parser import extract_text_from_pptx

    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "References & Code"
    tf = slide.placeholders[1].text_frame
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = "CheXNet PyTorch Implementation"
    run.hyperlink.address = "https://github.com/stanfordmlgroup/chexnet"

    buf = io.BytesIO()
    prs.save(buf)

    slides = extract_text_from_pptx(buf.getvalue())
    assert len(slides) == 1
    assert slides[0]["links"] == [
        {"url": "https://github.com/stanfordmlgroup/chexnet", "anchor_text": "CheXNet PyTorch Implementation"}
    ]


def test_structured_slide_decks_extract_all_links_without_truncation_and_classify(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # Create 20 filler slides (>15,000 chars) followed by a References slide at the very end
    slides = [
        {"slide_number": i, "title": f"Topic {i}", "text": "Clinical AI background content. " * 40, "notes": "", "links": []}
        for i in range(1, 21)
    ]
    slides.append({
        "slide_number": 21,
        "title": "References & Resources",
        "text": (
            "Check out github.com/medai/ecg-transformer for code.\n"
            "Paper: doi:10.1056/NEJMoa2022926 and arXiv:2303.08774\n"
            "Wrapped URL: https://www.kaggle.com/datasets/\n"
            "paultimothymooney/chest-xray-pneumonia\n"
        ),
        "notes": "Demo talk: https://youtu.be/dQw4w9WgXcQ",
        "links": [
            {"url": "https://openreview.net/forum?id=abc123", "anchor_text": "Clinical Foundation Model Benchmark"}
        ],
    })

    decks = [{
        "title": "Week 5 - Clinical Vision Slides",
        "filename": "week5_vision.pdf",
        "video_id": "vid_week5",
        "slides": slides,
    }]

    results = mle.extract_mentioned_links("AI in Healthcare", lectures=[], slides_text="", slide_decks=decks)
    by_url = {r["url"]: r for r in results}

    assert "https://openreview.net/forum?id=abc123" in by_url
    assert by_url["https://openreview.net/forum?id=abc123"]["name"] == "Clinical Foundation Model Benchmark"
    assert by_url["https://openreview.net/forum?id=abc123"]["link_type"] == "paper"
    assert by_url["https://openreview.net/forum?id=abc123"]["source_video_id"] == "vid_week5"
    assert by_url["https://openreview.net/forum?id=abc123"]["source_timestamp"] == "Slide 21"
    assert by_url["https://openreview.net/forum?id=abc123"]["source_lecture_title"] == "Week 5 - Clinical Vision Slides"
    assert by_url["https://openreview.net/forum?id=abc123"]["source_type"] == "slide_pdf"

    assert "https://github.com/medai/ecg-transformer" in by_url
    assert by_url["https://github.com/medai/ecg-transformer"]["link_type"] == "repo"

    assert "https://doi.org/10.1056/NEJMoa2022926" in by_url
    assert by_url["https://doi.org/10.1056/NEJMoa2022926"]["link_type"] == "paper"

    assert "https://arxiv.org/abs/2303.08774" in by_url
    assert by_url["https://arxiv.org/abs/2303.08774"]["link_type"] == "paper"

    assert "https://www.kaggle.com/datasets/paultimothymooney/chest-xray-pneumonia" in by_url
    assert by_url["https://www.kaggle.com/datasets/paultimothymooney/chest-xray-pneumonia"]["link_type"] == "dataset"

    assert "https://youtu.be/dQw4w9WgXcQ" in by_url
    assert by_url["https://youtu.be/dQw4w9WgXcQ"]["link_type"] == "video"


def test_llm_batch_enrichment_and_video_id_filter_endpoint(monkeypatch):
    import backend.database as db_mod
    import backend.llm_router as lr

    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._mentioned_links_memory_cache.clear()
    monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda name: "ML 101")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(
        lr.llm_router,
        "invoke_chat",
        lambda **kwargs: (
            '[{"idx": 0, "name": "PyTorch Medical Imaging Repo", "link_type": "repo", '
            '"description": "Official MONAI-based PyTorch examples referenced on Slide 4."}]'
            if kwargs.get("caller") == "mentioned_links_enrichment"
            else "[]"
        ),
    )

    decks = [{
        "title": "Lecture 2 Slides",
        "filename": "lec2.pdf",
        "video_id": "v_lec2",
        "slides": [{
            "slide_number": 4,
            "title": "Implementation",
            "text": "See https://github.com/Project-MONAI/tutorials",
            "notes": "",
            "links": [],
        }],
    }]

    enriched = mle.extract_mentioned_links("ML 101", lectures=[], slide_decks=decks)
    assert len(enriched) == 1
    assert enriched[0]["name"] == "PyTorch Medical Imaging Repo"
    assert enriched[0]["link_type"] == "repo"
    assert "MONAI" in enriched[0]["description"]

    # Save links for two different lectures and verify ?video_id filtering
    main_mod.db_manager.save_course_mentioned_link("ML 101", enriched[0])
    main_mod.db_manager.save_course_mentioned_link(
        "ML 101",
        {
            "name": "Kaggle Dataset",
            "url": "https://www.kaggle.com/datasets/example/data",
            "link_type": "dataset",
            "source_video_id": "v_lec9",
            "source_lecture_title": "Lecture 9 Slides",
            "source_timestamp": "Slide 2",
            "source_type": "slide_pdf",
        },
    )

    filtered = main_mod.get_course_mentioned_links_endpoint("ML 101", video_id="v_lec2")
    assert filtered["count"] == 1
    assert filtered["links"][0]["source_video_id"] == "v_lec2"
    all_links = main_mod.get_course_mentioned_links_endpoint("ML 101", video_id=None)
    assert all_links["count"] == 2


def test_slide_notebook_extraction_and_classification(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    decks = [{
        "title": "Week 3 - Live Demo Slides",
        "filename": "week3_demo.pptx",
        "video_id": "vid_w3",
        "slides": [{
            "slide_number": 7,
            "title": "Hands-On Demo Notebooks",
            "text": (
                "Run in Colab: colab.research.google.com/github/ml-course/labs/blob/main/lab3_cnn.ipynb\n"
                "GitHub notebook: https://github.com/ml-course/labs/blob/main/gradcam_demo.ipynb\n"
                "Kaggle starter: https://www.kaggle.com/code/alex/xray-baseline\n"
                "Viewer: nbviewer.org/github/ml-course/labs/blob/main/eda.ipynb\n"
            ),
            "notes": "",
            "links": [
                {"url": "https://colab.research.google.com/drive/1AbCdEfGhIjKlMnOp", "anchor_text": "Live Attention Walkthrough Notebook"}
            ],
        }],
    }]

    results = mle.extract_mentioned_links("Deep Learning", lectures=[], slide_decks=decks)
    by_url = {r["url"]: r for r in results}

    expected_notebooks = [
        "https://colab.research.google.com/drive/1AbCdEfGhIjKlMnOp",
        "https://colab.research.google.com/github/ml-course/labs/blob/main/lab3_cnn.ipynb",
        "https://github.com/ml-course/labs/blob/main/gradcam_demo.ipynb",
        "https://www.kaggle.com/code/alex/xray-baseline",
        "https://nbviewer.org/github/ml-course/labs/blob/main/eda.ipynb",
    ]
    for url in expected_notebooks:
        assert url in by_url, f"Missing extracted notebook URL: {url}"
        assert by_url[url]["link_type"] == "notebook", f"Expected 'notebook' for {url}, got {by_url[url]['link_type']}"
        assert by_url[url]["source_video_id"] == "vid_w3"
        assert by_url[url]["source_timestamp"] == "Slide 7"

    assert by_url["https://colab.research.google.com/drive/1AbCdEfGhIjKlMnOp"]["name"] == "Live Attention Walkthrough Notebook"
    assert by_url["https://github.com/ml-course/labs/blob/main/gradcam_demo.ipynb"]["name"] == "gradcam_demo.ipynb (github.com)"


def test_normalize_explore_url_preserves_balanced_parentheses():
    wiki_url = "https://en.wikipedia.org/wiki/Lisp_(programming_language)"
    assert mle.normalize_explore_url(wiki_url) == wiki_url
    assert mle.normalize_explore_url(f"{wiki_url}).") == wiki_url
    extracted = mle._extract_text_urls_and_identifiers(f"See ({wiki_url}).")
    assert [u for u, _, _ in extracted] == [wiki_url]



