from types import SimpleNamespace
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import colab_kernel_service as ks
from backend import main as main_module


def test_detect_kernel_hardware_supports_wsl2_dxg_and_cuda(monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(ks.os.path, "exists", lambda p: p == "/dev/dxg")
    monkeypatch.setattr(
        ks,
        "_probe_nvidia_smi",
        lambda: {
            "name": "NVIDIA GeForce RTX 4050 Laptop GPU",
            "short_name": "RTX 4050",
            "vram_used_mb": 200.0,
            "vram_total_mb": 6141.0,
            "vram_percent": 3.3,
            "util_percent": 5.0,
            "temperature_c": 45,
        },
    )
    monkeypatch.setattr(
        ks,
        "_probe_torch_cuda",
        lambda force_refresh=False: {"torch_version": "2.16.0+cu128", "cuda_version": "12.8", "cuda_ready": True},
    )

    has_gpu, rule = ks._detect_kernel_hardware()
    assert has_gpu is True
    assert "RTX 4050" in rule
    assert "CUDA available" in rule


def test_detect_kernel_hardware_reports_cpu_when_torch_is_cpu_only(monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(ks.os.path, "exists", lambda p: p == "/dev/dxg")
    monkeypatch.setattr(
        ks,
        "_probe_nvidia_smi",
        lambda: {
            "name": "NVIDIA GeForce RTX 4050 Laptop GPU",
            "short_name": "RTX 4050",
            "vram_used_mb": 160.0,
            "vram_total_mb": 6141.0,
            "vram_percent": 2.6,
            "util_percent": 0.0,
            "temperature_c": 44,
        },
    )
    monkeypatch.setattr(
        ks,
        "_probe_torch_cuda",
        lambda force_refresh=False: {"torch_version": "2.16.0+cpu", "cuda_version": None, "cuda_ready": False},
    )

    has_gpu, rule = ks._detect_kernel_hardware()
    assert has_gpu is False
    assert "CPU-only" in rule


def test_probe_nvidia_smi_parses_csv_output(monkeypatch):
    monkeypatch.setattr(
        ks.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout="NVIDIA GeForce RTX 4050 Laptop GPU, 512, 6144, 18, 52\n",
        ),
    )
    parsed = ks._probe_nvidia_smi()
    assert parsed is not None
    assert parsed["short_name"] == "RTX 4050"
    assert parsed["vram_used_mb"] == 512.0
    assert parsed["vram_total_mb"] == 6144.0
    assert parsed["util_percent"] == 18.0
    assert parsed["temperature_c"] == 52


def test_kernel_status_endpoint_returns_resources_and_enforces_rbac(monkeypatch):
    client = TestClient(main_module.app)
    monkeypatch.setattr(main_module.db_manager, "resolve_course_canonical_name", lambda c: c)
    monkeypatch.setattr(main_module, "_require_studio_session_access", lambda *a, **kw: {"assignment_id": "nb1"})
    monkeypatch.setattr(
        ks,
        "get_runtime_resources_snapshot",
        lambda session_id=None, force_refresh=False: {
            "scope": "notebook" if session_id else "host",
            "python_version": "3.14.4",
            "accelerator_label": "RTX 4050 · CUDA",
            "cpu": {"percent": 12.5, "host_percent": 30.0, "cores_logical": 16, "cores_physical": 8},
            "ram": {"used_gb": 0.42, "used_mb": 430.0, "total_gb": 16.0, "percent": 2.6, "host_used_gb": 6.2, "host_percent": 38.8},
            "disk": {"used_gb": 0.01, "used_mb": 10.2, "free_gb": 160.0, "total_gb": 200.0, "percent": 0.01},
            "gpu": {"available": True, "cuda_ready": True, "name": "RTX 4050", "short_name": "RTX 4050", "vram_used_mb": 256, "host_vram_used_mb": 400, "vram_total_mb": 6144, "vram_percent": 4.2, "util_percent": 3.0, "temperature_c": 46},
        },
    )

    main_module.app.dependency_overrides[main_module._get_current_user] = lambda: {"email": "student@example.com", "role": "student"}
    try:
        res = client.get("/api/course/DS101/assignments/studio/nb1/notebook/kernel/status")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "success"
        assert body["resources"]["accelerator_label"] == "RTX 4050 · CUDA"
        assert body["resources"]["gpu"]["cuda_ready"] is True

        monkeypatch.setattr(
            main_module,
            "_require_studio_session_access",
            lambda *a, **kw: (_ for _ in ()).throw(HTTPException(status_code=403, detail="Forbidden")),
        )
        res_403 = client.get("/api/course/DS101/assignments/studio/other_nb/notebook/kernel/status")
        assert res_403.status_code == 403
    finally:
        main_module.app.dependency_overrides.pop(main_module._get_current_user, None)


def test_stdlib_xlsx_table_preview_works_without_openpyxl(tmp_path):
    import zipfile

    xlsx_path = tmp_path / "sample.xlsx"
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<si><t>Feature</t></si><si><t>Score</t></si><si><t>Age</t></si>'
        '</sst>'
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>0.94</v></c></row>'
        '</sheetData></worksheet>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets>'
        '<sheet name="Features" sheetId="1" r:id="rId1"/>'
        '<sheet name="Summary" sheetId="2" r:id="rId2"/>'
        '</sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Target="worksheets/sheet2.xml"/>'
        '</Relationships>'
    )
    sheet2_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Metric</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>AUC</t></is></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(xlsx_path, "w") as zf:
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)

    tbl = ks._preview_table_file_for_viewer(str(xlsx_path), max_rows=50)
    assert tbl["columns"] == ["Feature", "Score"]
    assert tbl["rows"] == [["Age", "0.94"]]
    assert tbl["total_rows"] == 1
    assert tbl["truncated"] is False
    assert [s["name"] for s in tbl["sheets"]] == ["Features", "Summary"]
    assert tbl["sheets"][1]["columns"] == ["Metric"]
    assert tbl["sheets"][1]["rows"] == [["AUC"]]

    # Verify get_dataset_schema_context surfaces all sheet names & columns to the AI Co-Pilot
    ks._DATASET_CTX_CACHE.clear()
    monkeypatch_dir = tmp_path
    orig_get_dir = ks.get_session_work_dir
    ks.get_session_work_dir = lambda sid: str(monkeypatch_dir)
    try:
        ctx = ks.get_dataset_schema_context("sid_xlsx_ctx")
    finally:
        ks.get_session_work_dir = orig_get_dir
    assert "Excel Workbook (2 sheet(s)" in ctx
    assert "Sheet `Features` (1 rows): Columns: Feature, Score" in ctx
    assert "Sheet `Summary` (1 rows): Columns: Metric" in ctx
    assert "sheet_name=None" in ctx

