from unittest.mock import MagicMock

import backend.main as main_mod
import backend.transcription_jobs as jobs_mod


def test_async_post_import_indexing_runs_all_tasks_concurrently(monkeypatch):
    calls = []

    monkeypatch.setattr(main_mod.algolia_service, "ingest_cues", lambda *a, **kw: calls.append("algolia"))
    monkeypatch.setattr(main_mod.pinecone_rag_engine, "ingest_transcript", lambda *a, **kw: calls.append("pinecone"))
    monkeypatch.setattr(main_mod, "generate_summary_sections", lambda *a, **kw: [{"title": "Intro", "points": ["[00:00] Hi"]}])
    monkeypatch.setattr(main_mod.db_manager, "update_summary_sections", lambda *a, **kw: calls.append("sections"))
    monkeypatch.setattr(main_mod, "predict_and_store_quizzes", lambda *a, **kw: calls.append("quizzes"))
    monkeypatch.setattr(main_mod.db_manager, "get_lecture_summary", lambda *a, **kw: None)
    monkeypatch.setattr(
        main_mod,
        "generate_and_store_comprehensive_summary",
        lambda *a, **kw: (calls.append("comprehensive"), {"markdownText": "## Notes", "submissionText": "Prose"})[1],
    )
    monkeypatch.setattr(main_mod, "trigger_background_podcast_generation", lambda *a, **kw: calls.append(f"podcast:{kw.get('mode')}"))

    main_mod._async_post_import_indexing(
        "vid_parallel_1",
        "CS101 Lecture 1",
        [{"time": "00:00", "text": "Hello world"}],
        user_email="student@example.com",
        course_name="CS101",
    )

    assert set(["algolia", "pinecone", "sections", "quizzes", "comprehensive"]).issubset(set(calls))
    assert "podcast:study" in calls
    assert "podcast:submission" in calls


def test_get_lecture_summaries_endpoint_reports_generating_flag(monkeypatch):
    monkeypatch.setattr(main_mod.db_manager, "get_lecture_summaries", lambda vid, user_email=None: {})
    lock = main_mod._get_summary_lock("vid_lock_test", "user@example.com")

    res_idle = main_mod.get_lecture_summaries_endpoint("vid_lock_test", "user@example.com")
    assert res_idle["generating"] is False

    assert lock.acquire(blocking=False)
    try:
        res_busy = main_mod.get_lecture_summaries_endpoint("vid_lock_test", "user@example.com")
        assert res_busy["generating"] is True
    finally:
        lock.release()


def test_process_transcription_job_generates_sections_and_comprehensive_summary(monkeypatch):
    job = {
        "job_id": "job-1",
        "video_id": "999888",
        "status": "queued",
        "requested_by": "student@example.com",
    }
    video = {
        "videoId": "999888",
        "title": "ML Lecture 2",
        "duration": "45m",
        "sourceUrl": "https://video.lecturescribe.local/999888",
        "cues": [{"time": "00:00", "text": "Gradient descent minimizes loss."}],
        "summarySections": [],
        "course_name": "ML",
    }
    stages = []
    updated_sections = []
    comp_calls = []

    monkeypatch.setattr(jobs_mod.db_manager, "get_transcription_job", lambda jid: job)
    monkeypatch.setattr(jobs_mod.db_manager, "claim_transcription_job", lambda jid: True)
    monkeypatch.setattr(jobs_mod.db_manager, "get_saved_video", lambda vid: video)
    monkeypatch.setattr(
        jobs_mod.db_manager,
        "update_transcription_job",
        lambda jid, status, stage, **kw: stages.append((status, stage)),
    )
    monkeypatch.setattr(jobs_mod.algolia_service, "ingest_cues", lambda *a, **kw: None)
    monkeypatch.setattr(jobs_mod.pinecone_rag_engine, "ingest_transcript", lambda *a, **kw: None)
    monkeypatch.setattr(jobs_mod.db_manager, "update_summary_sections", lambda vid, secs: updated_sections.append((vid, secs)))
    monkeypatch.setattr(jobs_mod.db_manager, "get_lecture_summary", lambda *a, **kw: None)
    monkeypatch.setattr(jobs_mod, "redis_cache", None)

    import backend.summary_generator as sg_mod
    monkeypatch.setattr(sg_mod, "generate_summary_sections", lambda cues, title: [{"title": "GD", "points": ["[00:00] GD"]}])
    monkeypatch.setattr(
        main_mod,
        "generate_and_store_comprehensive_summary",
        lambda vid, title, cues, user_email=None: comp_calls.append((vid, title, user_email)),
    )

    jobs_mod.process_transcription_job("job-1")

    assert ("processing", "summarizing") in stages
    assert ("completed", "completed") in stages
    assert len(updated_sections) == 1
    assert updated_sections[0][0] == "999888"
    assert comp_calls == [("999888", "ML Lecture 2", "student@example.com")]


def test_cached_lecture_import_triggers_missing_summary_check(monkeypatch):
    saved_video = {
        "videoId": "123456",
        "title": "Algorithms Lecture 1",
        "duration": "50m",
        "sourceUrl": "https://video.lecturescribe.local/123456",
        "captionLabel": "English",
        "cues": [{"time": "00:00", "text": "Dynamic programming"}],
        "summarySections": [],
        "course_name": "Algorithms",
    }
    triggered = []

    monkeypatch.setattr(main_mod.db_manager, "get_saved_video", lambda vid: dict(saved_video))
    monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(main_mod.db_manager, "get_drive_folder_url", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.db_manager, "get_lecture_progress", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.db_manager, "record_user_lecture", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.gcs_storage_service, "find_lecture_video", lambda **kw: {"view_url": "https://gcs/v.mp4", "blob_name": "v.mp4"})
    monkeypatch.setattr(main_mod, "redis_cache", None)

    import threading as _threading

    done = _threading.Event()

    def _fake_summaries(*args, **kwargs):
        triggered.append((args, kwargs))
        done.set()

    monkeypatch.setattr(main_mod, "_async_post_import_summaries", _fake_summaries)

    res = main_mod.process_lecture_import("123456", email="student@example.com", course_name="Algorithms")
    assert res["cached"] is True
    assert done.wait(timeout=2.0)
    assert len(triggered) == 1
    assert triggered[0][0][0] == "123456"
    assert triggered[0][0][5] is True  # check_existing_sections=True
