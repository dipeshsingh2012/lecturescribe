"""
Security, RBAC, IDOR, Sandboxing, SSRF & Reliability Regression Tests
for the Academic Assignment Copilot subsystem.
"""
import os
import sys
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from backend.main import app
from backend.database import db_manager
from backend.auth_dependencies import create_session_token
from backend.assignment_auth import (
    safe_weasyprint_url_fetcher,
    sanitize_notebook_html,
    sanitize_safe_filename,
    validate_base64_image,
)
from backend.colab_kernel_service import (
    colab_kernel_manager,
    get_session_file_bytes,
    get_session_work_dir,
    list_session_files,
    upload_session_file,
)


client = TestClient(app)


def _auth_header_for(email: str, role: str, monkeypatch) -> dict:
    """Mint a real signed Bearer token and mock DB profile lookup for deterministic offline tests."""
    clean = email.strip().lower()
    token = create_session_token(clean)
    profiles = getattr(monkeypatch, "_test_profiles", {})
    profiles[clean] = {
        "email": clean,
        "name": clean.split("@")[0].title(),
        "role": role,
        "system_role": role,
    }
    monkeypatch._test_profiles = profiles
    monkeypatch.setattr(
        db_manager,
        "get_user_profile",
        lambda e: profiles.get((e or "").strip().lower()),
    )
    monkeypatch.setattr(
        db_manager,
        "get_user_role_info",
        lambda e, course_identifier=None: {
            "email": (e or "").strip().lower(),
            "effective_role": (profiles.get((e or "").strip().lower()) or {}).get("role", "student"),
            "is_tutor": (profiles.get((e or "").strip().lower()) or {}).get("role") in ("tutor", "teacher", "admin"),
        },
    )
    return {"Authorization": f"Bearer {token}"}


def test_unauthenticated_requests_rejected_with_401():
    """All protected assignment/studio/notebook/grading/role routes reject missing Bearer tokens."""
    course = "Data-Science-101"
    assert client.post(f"/api/course/{course}/assignments/studio/start", json={"prompt": "test"}).status_code == 401
    assert client.post(f"/api/course/{course}/assignments/studio/start-with-files", data={"prompt": "test"}).status_code == 401
    assert client.post(f"/api/course/{course}/assignments/studio/s1/compile-ipynb", json={"draft_markdown": "```python\nprint(1)\n```"}).status_code == 401
    assert client.post(f"/api/course/{course}/assignments/studio/s1/notebook/execute-cell", json={"code": "print(1)"}).status_code == 401
    assert client.patch("/api/auth/role", json={"role": "tutor", "update_system_role": True}).status_code == 401
    assert client.post(f"/api/course/{course}/members", json={"user_email": "x@y.com", "course_role": "tutor"}).status_code == 401
    assert client.patch(f"/api/course/{course}/assignments/a1/publish", json={"max_marks": 100}).status_code == 401
    assert client.patch(f"/api/course/{course}/assignments/a1/submissions/sub1/grade", json={"score": 100}).status_code == 401
    assert client.post(f"/api/course/{course}/assignments/a1/submissions/sub1/ai-grade").status_code == 401


def test_student_cannot_self_promote_or_call_tutor_routes(monkeypatch):
    """Students receive 403 on role self-promotion, member assignment, publishing, grading, and model refresh."""
    student_hdrs = _auth_header_for("alice.student@iiitdwd.ac.in", "student", monkeypatch)
    course = "Data-Science-101"

    assert client.patch("/api/auth/role", json={"role": "tutor", "update_system_role": True}, headers=student_hdrs).status_code == 403
    assert client.post(f"/api/course/{course}/members", json={"user_email": "alice.student@iiitdwd.ac.in", "course_role": "tutor"}, headers=student_hdrs).status_code == 403
    assert client.patch(f"/api/course/{course}/assignments/a1/publish", json={"max_marks": 100}, headers=student_hdrs).status_code == 403
    assert client.patch(f"/api/course/{course}/assignments/a1/submissions/sub1/grade", json={"score": 100}, headers=student_hdrs).status_code == 403
    assert client.post(f"/api/course/{course}/assignments/a1/submissions/sub1/ai-grade", headers=student_hdrs).status_code == 403
    assert client.get("/api/llm/available-models?refresh=true", headers=student_hdrs).status_code == 403


def test_extra_forbid_rejects_privileged_client_fields(monkeypatch):
    """Pydantic v2 ConfigDict(extra='forbid') rejects legacy spoofed actor_email/role/student_email fields."""
    tutor_hdrs = _auth_header_for("prof@iiitdwd.ac.in", "teacher", monkeypatch)
    course = "Data-Science-101"

    r1 = client.post(
        f"/api/course/{course}/assignments/studio/start",
        json={"prompt": "Write report", "role": "tutor"},
        headers=tutor_hdrs,
    )
    assert r1.status_code == 422

    r2 = client.patch(
        f"/api/course/{course}/assignments/a1/publish",
        json={"max_marks": 100, "actor_email": "spoof@iiitdwd.ac.in"},
        headers=tutor_hdrs,
    )
    assert r2.status_code == 422

    r3 = client.post(
        f"/api/course/{course}/assignments/a1/submit",
        json={"student_email": "victim@iiitdwd.ac.in", "submission_text": "hello"},
        headers=tutor_hdrs,
    )
    assert r3.status_code == 422


def test_cross_student_idor_blocked_on_studio_and_notebook(monkeypatch):
    """Student B cannot read, chat, execute code, or list files in Student A's studio session."""
    student_a_hdrs = _auth_header_for("alice@iiitdwd.ac.in", "student", monkeypatch)
    student_b_hdrs = _auth_header_for("bob@iiitdwd.ac.in", "student", monkeypatch)
    course = "Data-Science-101"

    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda aid: {
            "assignment_id": "studio_alice_1",
            "course_name": course,
            "user_email": "alice@iiitdwd.ac.in",
            "title": "Alice Private Draft",
            "status": "drafting",
            "draft_markdown": "# Secret",
        } if aid == "studio_alice_1" else None,
    )

    assert client.get(f"/api/course/{course}/assignments/studio/studio_alice_1", headers=student_a_hdrs).status_code == 200
    assert client.get(f"/api/course/{course}/assignments/studio/studio_alice_1", headers=student_b_hdrs).status_code == 403
    assert client.post(f"/api/course/{course}/assignments/studio/studio_alice_1/notebook/execute-cell", json={"code": "print(1)"}, headers=student_b_hdrs).status_code == 403
    assert client.get(f"/api/course/{course}/assignments/studio/studio_alice_1/notebook/files", headers=student_b_hdrs).status_code == 403


def test_path_traversal_and_symlink_escape_blocked():
    """Path traversal filenames and workspace symlinks are rejected."""
    with pytest.raises(Exception):
        sanitize_safe_filename("../../etc/passwd")

    sid = "sec_symlink_test"
    work_dir = get_session_work_dir(sid)
    link_path = os.path.join(work_dir, "escape.txt")
    if os.path.lexists(link_path):
        os.unlink(link_path)
    os.symlink("/etc/hosts", link_path)
    try:
        listed = [f["filename"] for f in list_session_files(sid)]
        assert "escape.txt" not in listed
        with pytest.raises(ValueError):
            get_session_file_bytes(sid, "DS-101", "escape.txt")
        with pytest.raises(ValueError):
            upload_session_file(sid, "DS-101", "escape.txt", b"pwned")
    finally:
        if os.path.lexists(link_path):
            os.unlink(link_path)


def test_shell_magics_disabled_by_default_in_kernel(monkeypatch):
    """Shell magics (!cmd / %%bash) raise PermissionError unless COLAB_ALLOW_SHELL_MAGICS=true."""
    monkeypatch.delenv("COLAB_ALLOW_SHELL_MAGICS", raising=False)
    sid = "sec_shell_disabled"
    colab_kernel_manager.restart_kernel(sid)
    res = colab_kernel_manager.execute_cell(sid, "!echo should_not_run")
    assert res["status"] == "error"
    err_out = [o for o in res["outputs"] if o.get("output_type") == "error"]
    assert err_out and err_out[0]["ename"] == "PermissionError"


def test_weasyprint_ssrf_and_html_sanitizer():
    """WeasyPrint url_fetcher blocks file:// and http:// SSRF; HTML sanitizer strips dangerous tags/attrs."""
    with pytest.raises(ValueError):
        safe_weasyprint_url_fetcher("file:///etc/passwd")
    with pytest.raises(ValueError):
        safe_weasyprint_url_fetcher("http://169.254.169.254/latest/meta-data/")

    dirty = '<script>alert(1)</script><style>body{display:none}</style><img src="http://evil/x" onerror="alert(2)"><table><tr><td>Safe</td></tr></table>'
    cleaned = sanitize_notebook_html(dirty)
    assert "<script" not in cleaned.lower()
    assert "<style" not in cleaned.lower()
    assert "onerror" not in cleaned.lower()
    assert "http://evil" not in cleaned.lower()
    assert "<table><tr><td>Safe</td></tr></table>" in cleaned

    assert validate_base64_image('iVBORw0KGgo=" onerror="alert(1)') is None


def test_llm_offline_fallback_preserves_existing_draft(monkeypatch):
    """When all LLM providers fail during refinement, the student's existing draft is preserved."""
    import backend.assignment_studio_service as studio_svc
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kwargs: "__STUDIO_OFFLINE_FALLBACK__: offline",
    )
    original = "# Original Paper\n\nImportant student work."
    updated, explanation = studio_svc.refine_existing_draft(
        course_name="AI-101",
        current_draft=original,
        user_feedback="Polish section 1",
        chat_history=[],
        course_context="",
    )
    assert updated == original
    assert "preserved" in explanation.lower()


def test_verifier_blocks_doi_spoofing(monkeypatch):
    """A valid Crossref DOI belonging to an unrelated paper must not verify a fabricated citation."""
    import backend.studio_verification_service as verify_svc

    class _FakeResp:
        status_code = 200
        def json(self):
            return {
                "message": {
                    "title": ["Completely Unrelated Quantum Mechanics Paper"],
                    "author": [{"given": "Jane", "family": "Doe"}],
                    "issued": {"date-parts": [[2021]]},
                }
            }

    monkeypatch.setattr(verify_svc.requests, "get", lambda *a, **k: _FakeResp())
    entry = {
        "raw": "1. Smith, J. (2024). Fabricated Sepsis Study. doi:10.1000/real-unrelated",
        "doi": "10.1000/real-unrelated",
        "title_hint": "Fabricated Sepsis Study",
        "author_hint": "Smith",
        "year": "2024",
    }
    result = verify_svc.verify_reference_entry(entry)
    assert result["status"] != "verified"


def test_list_assignments_scoping_for_guest_student_and_tutor(monkeypatch):
    """GET /assignments shows published non-studio to guests, own studio to students, and all to tutors."""
    course = "1.3 Introduction to Speech and Natural Language Processing"
    alice_hdrs = _auth_header_for("alice@iiitdwd.ac.in", "student", monkeypatch)
    tutor_hdrs = _auth_header_for("prof@iiitdwd.ac.in", "tutor", monkeypatch)

    fake_rows = [
        {"assignment_id": "pub_hw", "course_name": course, "user_email": "prof@iiitdwd.ac.in", "assignment_type": "notebook", "is_published": True, "title": "HW1"},
        {"assignment_id": "draft_hw", "course_name": course, "user_email": "prof@iiitdwd.ac.in", "assignment_type": "notebook", "is_published": False, "title": "Draft HW"},
        {"assignment_id": "alice_nb", "course_name": course, "user_email": "alice@iiitdwd.ac.in", "assignment_type": "studio", "is_published": True, "title": "Alice Studio"},
        {"assignment_id": "bob_nb", "course_name": course, "user_email": "bob@iiitdwd.ac.in", "assignment_type": "studio", "is_published": True, "title": "Bob Studio"},
    ]
    monkeypatch.setattr(db_manager, "get_course_assignments", lambda c, u=None: fake_rows)

    guest_ids = {a["assignment_id"] for a in client.get(f"/api/course/{course}/assignments").json()["assignments"]}
    assert guest_ids == {"pub_hw"}

    alice_ids = {a["assignment_id"] for a in client.get(f"/api/course/{course}/assignments", headers=alice_hdrs).json()["assignments"]}
    assert alice_ids == {"pub_hw", "alice_nb"}

    tutor_ids = {a["assignment_id"] for a in client.get(f"/api/course/{course}/assignments", headers=tutor_hdrs).json()["assignments"]}
    assert tutor_ids == {"pub_hw", "draft_hw", "alice_nb", "bob_nb"}


def test_delete_session_file_removes_gcs_backup(monkeypatch):
    """Deleting a workspace file also removes its GCS backup blob to prevent resurrection."""
    import backend.colab_kernel_service as ksvc

    deleted_blobs = []
    monkeypatch.setattr(ksvc.gcs_storage_service, "upload_blob_bytes", lambda path, data, **kw: path)
    monkeypatch.setattr(ksvc.gcs_storage_service, "delete_blob", lambda path: deleted_blobs.append(path))

    sid = "sec_del_gcs_test"
    upload_session_file(sid, "DS-101", "temp_data.csv", b"a,b\n1,2\n")
    removed = ksvc.delete_session_file(sid, "DS-101", "temp_data.csv")
    assert removed is True
    assert any(b.endswith("temp_data.csv") for b in deleted_blobs)


def test_compile_studio_pdf_prefers_explicit_draft_and_handles_gcs_failure(monkeypatch):
    """compile_studio_pdf renders explicit draft_markdown over stale notebook_json and fails cleanly on GCS errors."""
    import backend.assignment_studio_service as studio_svc

    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda sid: {
            "assignment_id": sid,
            "course_name": "AI-101",
            "title": "Report",
            "draft_markdown": "# Old Draft",
            "notebook_json": {"cells": [{"cell_type": "code", "source": ["print('stale')"]}]},
            "citations": [],
        },
    )
    rendered_inputs = []
    orig_render = studio_svc.render_academic_document_to_html
    monkeypatch.setattr(
        studio_svc,
        "render_academic_document_to_html",
        lambda **kw: rendered_inputs.append(kw["markdown_content"]) or orig_render(**kw),
    )
    monkeypatch.setattr(
        studio_svc.gcs_storage_service,
        "upload_blob_bytes",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("GCS outage")),
    )
    monkeypatch.setattr(db_manager, "update_studio_session", lambda **kw: kw)

    res = studio_svc.compile_studio_pdf(
        session_id="s_pdf_gcs_fail",
        course_name="AI-101",
        title="Fresh Report",
        draft_markdown="# Fresh Prose Draft\n\nNo code cells here.",
    )
    assert any("Fresh Prose Draft" in md for md in rendered_inputs)
    assert res["status"] == "error"
    assert res["pdf_blob_name"] is None


def test_workspace_file_preview_and_inline_enforce_owner_rbac(monkeypatch):
    """Another student cannot preview or inline-read a peer's workspace PDF (403)."""
    course = "SEC-PREVIEW-101"
    sid = "asgn_studio_nb_sec_prev_01"
    monkeypatch.setattr(db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda s: {
            "assignment_id": sid,
            "course_name": course,
            "owner_email": "alice@example.com",
            "title": "Alice Lab",
        } if s == sid else None,
    )
    upload_session_file(sid, course, "secret.pdf", b"%PDF-1.4 confidential")
    try:
        bob_hdrs = _auth_header_for("bob@example.com", "student", monkeypatch)
        prev_resp = client.get(
            f"/api/course/{course}/assignments/studio/{sid}/notebook/files/secret.pdf/preview",
            headers=bob_hdrs,
        )
        assert prev_resp.status_code == 403

        inline_resp = client.get(
            f"/api/course/{course}/assignments/studio/{sid}/notebook/files/secret.pdf?inline=true",
            headers=bob_hdrs,
        )
        assert inline_resp.status_code == 403
    finally:
        from backend.colab_kernel_service import delete_session_file
        delete_session_file(sid, course, "secret.pdf")


def test_run_constraint_verifier_flags_negative_constraint_violations():
    """run_constraint_verifier catches fenced code and display math violating cumulative user instructions."""
    from backend.studio_verification_service import run_constraint_verifier

    history = [
        {"role": "user", "content": "Please remove all python code and write without mathematical formulas."},
    ]
    draft = "# Overview\n\n```python\nprint(1)\n```\n\n$$E = mc^2$$\n"
    issues = run_constraint_verifier(draft, chat_history=history)
    messages = " ".join(i["message"].lower() for i in issues)
    assert "code" in messages
    assert "math" in messages


def test_delete_assignment_cascades_submissions():
    """delete_assignment removes child submissions from memory cache alongside the parent assignment."""
    aid = "asgn_cascade_del_99"
    db_manager._assignments_memory_cache.append({"assignment_id": aid, "course_name": "CS-101"})
    db_manager._assignment_submissions_memory.append({"submission_id": "sub_cascade_99", "assignment_id": aid})

    deleted = db_manager.delete_assignment(aid)
    assert deleted is True
    assert not any(a.get("assignment_id") == aid for a in db_manager._assignments_memory_cache)
    assert not any(s.get("assignment_id") == aid for s in db_manager._assignment_submissions_memory)

