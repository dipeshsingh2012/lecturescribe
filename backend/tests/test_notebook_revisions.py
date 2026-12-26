import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend import notebook_agent_service as agent_svc
from backend.database import RelationalDBManager
from backend.main import (
    CreateNotebookRevisionRequest,
    RestoreNotebookRevisionRequest,
    notebook_revisions_list_endpoint,
    notebook_revisions_restore_endpoint,
)


def test_compact_revision_cells_strips_large_png_blobs():
    big_png = "A" * 5000
    cells = [
        {
            "id": "c1",
            "cell_type": "code",
            "source": ["plt.plot([1,2])"],
            "outputs": [{"output_type": "display_data", "data": {"image/png": big_png, "text/plain": "<Figure>"}}],
        }
    ]
    compacted = RelationalDBManager._compact_revision_cells(cells)
    assert compacted[0]["outputs"][0]["data"]["image/png"] == "<omitted_in_revision_snapshot>"
    assert compacted[0]["outputs"][0]["data"]["text/plain"] == "<Figure>"

    # Recent revision window preserves plots up to _REVISION_RECENT_MAX_IMAGE_CHARS
    recent_kept = RelationalDBManager._compact_revision_cells(
        cells, max_image_bytes=RelationalDBManager._REVISION_RECENT_MAX_IMAGE_CHARS
    )
    assert recent_kept[0]["outputs"][0]["data"]["image/png"] == big_png


def test_rehydrate_omitted_outputs_carries_over_matching_live_plots():
    live_png = "iVBORw0KGgoAAAANSUhEUgAAAAE="
    restored = [
        {
            "id": "c1",
            "cell_type": "code",
            "source": ["plt.plot([1, 2])"],
            "outputs": [{"output_type": "display_data", "data": {"image/png": "<omitted_in_revision_snapshot>"}}],
        },
        {
            "id": "c2",
            "cell_type": "code",
            "source": ["plt.plot([3, 4])"],
            "outputs": [{"output_type": "display_data", "data": {"image/png": "<omitted_in_revision_snapshot>"}}],
        },
    ]
    current = [
        {
            "id": "c1_now",
            "cell_type": "code",
            "source": ["plt.plot([1, 2])"],
            "outputs": [{"output_type": "display_data", "data": {"image/png": live_png}}],
        }
    ]
    hydrated = agent_svc._rehydrate_omitted_outputs(restored, current)
    assert hydrated[0]["outputs"][0]["data"]["image/png"] == live_png
    assert hydrated[1]["outputs"][0]["data"]["image/png"] == "<omitted_in_revision_snapshot>"


def test_restore_notebook_revision_saves_pre_restore_checkpoint_and_persists(monkeypatch):
    stored = [
        {
            "version": 1,
            "revision_id": "rev_v1",
            "label": "Working Task 1 & 2",
            "source": "manual",
            "cell_count": 2,
            "created_at": "2026-12-23T17:00:00Z",
            "cells": [
                {"id": "c1", "cell_type": "markdown", "source": ["## Task 1"]},
                {"id": "c2", "cell_type": "code", "source": ["print('task1')"]},
            ],
        }
    ]

    monkeypatch.setattr(agent_svc.db_manager, "get_notebook_revisions", lambda sid: list(stored))

    def _fake_append(assignment_id, cells, label="Checkpoint", source="manual", max_revisions=25):
        rev = {
            "version": len(stored) + 1,
            "revision_id": f"rev_v{len(stored) + 1}",
            "label": label,
            "source": source,
            "cell_count": len(cells),
            "created_at": "2026-12-23T17:05:00Z",
            "cells": cells,
        }
        stored.append(rev)
        return rev, list(stored)

    monkeypatch.setattr(agent_svc.db_manager, "append_notebook_revision", _fake_append)
    persisted = []
    monkeypatch.setattr(
        agent_svc,
        "_persist_live_notebook",
        lambda sid, cells: (persisted.append(cells) or {"cells": cells}, "# md"),
    )

    res = agent_svc.restore_notebook_revision(
        session_id="sess_rev",
        revision_id="rev_v1",
        current_cells=[{"id": "c_bad", "cell_type": "code", "source": ["broken()"]}],
    )
    assert res["restored_revision"]["revision_id"] == "rev_v1"
    assert len(persisted) == 1
    assert len(persisted[0]) == 2
    assert len(stored) == 2
    assert stored[-1]["source"] == "pre_restore"
    assert "Before Restore to v1" in stored[-1]["label"]

    with pytest.raises(KeyError):
        agent_svc.restore_notebook_revision("sess_rev", "rev_missing")


def test_notebook_revisions_validation_and_rbac(monkeypatch):
    with pytest.raises(ValidationError):
        CreateNotebookRevisionRequest(cells=[], extra_bad_field=123)
    with pytest.raises(ValidationError):
        RestoreNotebookRevisionRequest(extra_bad_field=123)

    import backend.main as main_mod
    monkeypatch.setattr(main_mod.db_manager, "resolve_course_canonical_name", lambda c: c)

    def _deny(course, sid, user):
        raise HTTPException(status_code=403, detail="Forbidden")

    monkeypatch.setattr(main_mod, "_require_studio_session_access", _deny)
    with pytest.raises(HTTPException) as exc1:
        notebook_revisions_list_endpoint("DS", "sess_other", current_user={"user_id": "u2"})
    assert exc1.value.status_code == 403

    with pytest.raises(HTTPException) as exc2:
        notebook_revisions_restore_endpoint(
            "DS", "sess_other", "rev_1",
            payload=RestoreNotebookRevisionRequest(),
            current_user={"user_id": "u2"},
        )
    assert exc2.value.status_code == 403
