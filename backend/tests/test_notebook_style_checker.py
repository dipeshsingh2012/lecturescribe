import json
import os
import sys
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from backend.main import app
from backend.database import db_manager
from backend.auth_dependencies import create_session_token
from backend.notebook_style_checker_service import (
    analyze_notebook_ai_style,
    naturalize_notebook_cell,
    quick_clean_notebook_cells,
)

client = TestClient(app)


def _auth_header_for(email: str, role: str, monkeypatch) -> dict:
    clean = email.strip().lower()
    token = create_session_token(clean)
    profiles = getattr(monkeypatch, "_test_profiles", {})
    profiles[clean] = {"email": clean, "name": clean.split("@")[0].title(), "role": role, "system_role": role}
    monkeypatch._test_profiles = profiles
    monkeypatch.setattr(db_manager, "get_user_profile", lambda e: profiles.get((e or "").strip().lower()))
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


def test_static_ai_style_scoring_distinguishes_ai_tells_from_clean_student_work():
    ai_cells = [
        {
            "id": "cell_ai_code",
            "cell_type": "code",
            "source": (
                "# Step 1: Import necessary libraries\n"
                "import pandas as pd\n"
                "# Step 2: Load the dataset\n"
                "df = pd.read_csv('data.csv')\n"
                "print('====================')\n"
                "x = y = df['A'].mean()\n"
            ),
        },
        {
            "id": "cell_ai_md",
            "cell_type": "markdown",
            "source": (
                "**Interpretation:**\n"
                "It is worth noting that this comprehensive analysis underscores a pivotal and crucial shift. "
                "Furthermore, leveraging robust statistical methods yields a nuanced conclusion."
            ),
        },
    ]
    clean_cells = [
        {"id": "cell_clean_code", "cell_type": "code", "source": "import pandas as pd\ndf = pd.read_csv('data.csv')\nprint(df['A'].mean())\n"},
        {"id": "cell_clean_md", "cell_type": "markdown", "source": "Mean of A is 51.2, so we fail to reject H0 at alpha=0.05."},
    ]

    ai_res = analyze_notebook_ai_style("s1", "Stats 101", ai_cells, include_course_critic=False)
    clean_res = analyze_notebook_ai_style("s1", "Stats 101", clean_cells, include_course_critic=False)

    assert ai_res["overall_ai_score"] > clean_res["overall_ai_score"] + 25
    assert ai_res["breakdown"]["code_score"] >= 40
    assert ai_res["breakdown"]["prose_score"] >= 35
    assert any(f["cell_id"] == "cell_ai_code" and f["auto_cleanable"] for f in ai_res["findings"])


def test_course_critic_blends_score_and_fails_open_on_llm_error(monkeypatch):
    import backend.assignment_studio_service as studio_svc

    cells = [{"id": "cell_z1", "cell_type": "code", "source": "from statsmodels.stats.weightstats import ztest\nztest(df['A'], value=50)\n"}]
    monkeypatch.setattr(studio_svc, "_get_cached_notebook_course_context", lambda c, q: "Lecture 5: compute Z manually with numpy and scipy.stats.norm.")
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "course_alignment_ai_score": 80,
            "summary": "Uses statsmodels.ztest which was not taught in Lecture 5.",
            "findings": [{
                "cell_index": 0,
                "cell_id": "cell_z1",
                "category": "course_alignment",
                "severity": "high",
                "signal": "out_of_syllabus_import",
                "message": "Lecture 5 used numpy + scipy.stats.norm instead of statsmodels.ztest.",
            }],
        }),
    )

    res = analyze_notebook_ai_style("s2", "Stats 101", cells, include_course_critic=True)
    assert res["course_context_used"] is True
    assert res["breakdown"]["course_alignment_score"] == 80
    assert any(f["signal"] == "out_of_syllabus_import" and f["cell_id"] == "cell_z1" for f in res["findings"])

    # Fail-open when LLM throws
    monkeypatch.setattr(studio_svc, "_call_studio_llm", lambda **kw: (_ for _ in ()).throw(RuntimeError("upstream 503")))
    res_fallback = analyze_notebook_ai_style("s2", "Stats 101", cells, include_course_critic=True)
    assert res_fallback["status"] == "success"
    assert res_fallback["breakdown"]["course_alignment_score"] is None


def test_quick_clean_and_naturalize_cell(monkeypatch):
    import backend.assignment_studio_service as studio_svc

    cells = [
        {
            "id": "cell_c0",
            "cell_type": "code",
            "source": "# Step 1: Load the dataset\nprint('==========')\ndf = pd.read_csv('data.csv')\n",
        }
    ]
    cleaned = quick_clean_notebook_cells(cells)
    assert cleaned["changes_count"] == 2
    assert cleaned["updated_cells"][0]["source"] == "df = pd.read_csv('data.csv')"

    monkeypatch.setattr(studio_svc, "_get_cached_notebook_course_context", lambda c, q: "Use scipy.stats.norm")
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({"updated_source": "df = pd.read_csv('data.csv')\nprint(df.head())", "explanation": "Simplified cell."}),
    )
    nat = naturalize_notebook_cell("s3", "Stats 101", cells, cell_index=0, findings=[])
    assert nat["cell_id"] == "cell_c0"
    assert "df = pd.read_csv('data.csv')" in nat["updated_source"]


def test_style_check_and_fix_endpoints_enforce_rbac(monkeypatch):
    course = "STATS-STYLE-101"
    sid = "asgn_studio_nb_style_01"
    monkeypatch.setattr(db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda s: {"assignment_id": sid, "course_name": course, "user_email": "alice@example.com"} if s == sid else None,
    )

    alice_hdrs = _auth_header_for("alice@example.com", "student", monkeypatch)
    bob_hdrs = _auth_header_for("bob@example.com", "student", monkeypatch)

    payload = {"cells": [{"id": "cell_1", "cell_type": "code", "source": "x = 1\n"}], "include_course_critic": False}
    assert client.post(f"/api/course/{course}/assignments/studio/{sid}/notebook/style-check", json=payload, headers=bob_hdrs).status_code == 403
    assert client.post(f"/api/course/{course}/assignments/studio/{sid}/notebook/style-fix", json={"mode": "quick_clean", "cells": payload["cells"]}, headers=bob_hdrs).status_code == 403

    ok_res = client.post(f"/api/course/{course}/assignments/studio/{sid}/notebook/style-check", json=payload, headers=alice_hdrs)
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "success"


def test_naturalize_preserves_downstream_vars_and_rejects_broken_syntax(monkeypatch):
    import backend.assignment_studio_service as studio_svc

    prompts = []
    cells = [
        {"id": "cell_0", "cell_type": "code", "source": "df = pd.read_csv('data.csv')\nA_15 = df['A'].iloc[:15]\n"},
        {"id": "cell_1", "cell_type": "code", "source": "print(A_15.mean(), df.shape)\n"},
    ]
    monkeypatch.setattr(studio_svc, "_get_cached_notebook_course_context", lambda c, q: "")
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: prompts.append(kw["user_prompt"]) or json.dumps({"updated_source": "def broken(:\n  pass", "explanation": "bad"}),
    )

    res = naturalize_notebook_cell("s4", "Stats 101", cells, cell_index=0, findings=[])
    assert "A_15" in prompts[0] and "df" in prompts[0]
    assert res["syntax_valid"] is False
    assert res["reverted"] is True
    assert res["updated_source"] == cells[0]["source"]


def test_sync_markdown_cells_with_outputs_and_rbac(monkeypatch):
    import backend.assignment_studio_service as studio_svc
    from backend.notebook_style_checker_service import sync_markdown_cells_with_outputs

    # 1. Pure heading cells after code are skipped without calling LLM
    heading_only = [
        {"id": "c0", "cell_type": "code", "source": "print('p=0.031')", "outputs": [{"output_type": "stream", "text": ["p=0.031\n"]}]},
        {"id": "c1", "cell_type": "markdown", "source": "## Next Section"},
    ]
    res_skip = sync_markdown_cells_with_outputs("s_sync", "Stats 101", heading_only)
    assert res_skip["checked_count"] == 0
    assert res_skip["updates"] == []

    # 2. Stale prose cell after code gets updated to match live output
    stale_cells = [
        {"id": "c0", "cell_type": "code", "source": "print('p=0.031')", "outputs": [{"output_type": "stream", "text": ["p=0.031\n"]}]},
        {"id": "c1", "cell_type": "markdown", "source": "## Conclusion\nThe p-value was 0.099 so we fail to reject H0."},
    ]
    monkeypatch.setattr(
        studio_svc,
        "_call_studio_llm",
        lambda **kw: json.dumps({
            "updates": [{
                "cell_index": 1,
                "cell_id": "c1",
                "updated_source": "## Conclusion\nThe p-value was 0.031 so we reject H0 at alpha = 0.05.",
                "reason": "Synced p-value from 0.099 to 0.031.",
            }]
        }),
    )
    res_sync = sync_markdown_cells_with_outputs("s_sync", "Stats 101", stale_cells)
    assert res_sync["checked_count"] == 1
    assert res_sync["updated_count"] == 1
    assert "0.031" in res_sync["updates"][0]["updated_source"]

    # 3. RBAC enforcement on endpoint
    course = "STATS-SYNC-101"
    sid = "asgn_studio_nb_sync_01"
    monkeypatch.setattr(db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(
        db_manager,
        "get_assignment_by_id",
        lambda s: {"assignment_id": sid, "course_name": course, "user_email": "alice@example.com"} if s == sid else None,
    )
    bob_hdrs = _auth_header_for("bob@example.com", "student", monkeypatch)
    resp = client.post(
        f"/api/course/{course}/assignments/studio/{sid}/notebook/sync-markdown",
        json={"cells": stale_cells},
        headers=bob_hdrs,
    )
    assert resp.status_code == 403


