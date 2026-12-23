# Design Doc: WSL2/CUDA GPU Support & Colab-Style Runtime Resource Monitor

## 1. Goals & Non-Goals

### Goals
- Upgrade `.venv` PyTorch (`torch` / `torchvision`) from CPU-only (`+cpu`) to a CUDA build so the local notebook kernel runs deep-learning workloads on the host NVIDIA GPU (RTX 4050 Laptop GPU on WSL2).
- Fix `_detect_kernel_hardware()` in `backend/colab_kernel_service.py` so it accurately detects NVIDIA GPUs on both native Linux (`/dev/nvidia0`) and WSL2 (`/dev/dxg`), and verifies actual PyTorch CUDA readiness (`torch.cuda.is_available()`).
- Expose live runtime telemetry (**CPU %, System RAM, GPU VRAM / compute % / temp, Disk, Python & PyTorch CUDA version**) by reviving and enriching the existing `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/kernel/status` endpoint.
- Render a Google Colab-style **Runtime & Resource Monitor** in Row 2 of `LectureScribeNotebook.jsx` (compact toolbar RAM/GPU/Disk bars + clickable dark popover with full metrics and kernel actions).

### Non-Goals
- No database DDL migration or new Postgres tables.
- No new Python dependencies (`psutil 7.2.2` is already installed in `.venv`; GPU telemetry uses `nvidia-smi` stdlib `subprocess` with a short timeout and 2s cache).
- No changes to multi-tenant RBAC rules.

---

## 2. Layer Boundaries & Reuse

| Layer | File | Responsibility | Reuse |
|---|---|---|---|
| **Backend Telemetry** | `backend/colab_kernel_service.py` | Fix `_detect_kernel_hardware()` (WSL2 `/dev/dxg` + CUDA check); add `get_runtime_resources_snapshot()` with 2s TTL cache using `psutil` + `nvidia-smi` | Reuses `colab_kernel_manager.get_status()`, existing `psutil` |
| **Backend Route** | `backend/main.py` | Revive `GET .../notebook/kernel/status`, remove `@deprecated-unused` warning, attach `resources` dict alongside `kernel` | Reuses `_get_current_user` + `_require_studio_session_access` |
| **Frontend Hook** | `frontend/src/hooks/useKernelResources.js` *(new)* | Visibility-aware polling (5s when visible, paused when hidden) + manual `refresh()` | Reuses `API_BASE`, `getAuthHeaders` |
| **Frontend UI** | `frontend/src/components/course/ColabResourceMonitor.jsx` *(new, ≤ 185 lines)* | Colab-style compact toolbar meter (accelerator badge + RAM / GPU / Disk mini-bars) + MUI v7 `<Popover>` (`slotProps.paper`) with detailed gauges and Refresh/Restart controls | Replaces static `Python 3 • Connected` chip in `LectureScribeNotebook.jsx` |

---

## 3. Data Flow

```mermaid
sequenceDiagram
    autonumber
    participant UI as ColabResourceMonitor
    participant Hook as useKernelResources
    participant API as GET .../notebook/kernel/status
    participant Svc as colab_kernel_service
    participant OS as psutil + nvidia-smi

    UI->>Hook: Mount (visible tab) / Click Popover
    Hook->>API: GET /notebook/kernel/status (Authorization)
    API->>API: _get_current_user & _require_studio_session_access
    API->>Svc: get_status(sid) + get_runtime_resources_snapshot()
    Svc->>OS: psutil (CPU/RAM/Disk) + cached nvidia-smi (GPU)
    OS-->>Svc: Live metrics
    Svc-->>API: {kernel, resources}
    API-->>Hook: 200 JSON
    Hook-->>UI: Update toolbar mini-bars & popover gauges
```

---

## 4. API Contract

### `GET /api/course/{course_name}/assignments/studio/{session_id}/notebook/kernel/status`
- **Auth/RBAC**: `_get_current_user` + `_require_studio_session_access(clean_course, session_id.strip(), current_user, allow_missing=True)`.
- **Response (`200 OK`)**:
```json
{
  "status": "success",
  "kernel": {
    "session_id": "asgn_studio_nb_123",
    "state": "idle",
    "execution_count": 4,
    "idle_seconds": 12
  },
  "resources": {
    "python_version": "3.14.4",
    "accelerator_label": "RTX 4050 · CUDA",
    "cpu": { "percent": 14.2, "cores_logical": 16, "cores_physical": 8 },
    "ram": { "used_gb": 5.4, "total_gb": 15.6, "percent": 34.6 },
    "disk": { "used_gb": 48.2, "total_gb": 250.9, "percent": 19.2 },
    "gpu": {
      "available": true,
      "cuda_ready": true,
      "name": "NVIDIA GeForce RTX 4050 Laptop GPU",
      "short_name": "RTX 4050",
      "vram_used_mb": 210,
      "vram_total_mb": 6141,
      "vram_percent": 3.4,
      "util_percent": 4,
      "temperature_c": 46,
      "torch_version": "2.16.0+cu128",
      "cuda_version": "12.8"
    }
  }
}
```
- When no GPU is present, `gpu.available` is `false` and `accelerator_label` is `"CPU"`.
- When GPU hardware is present (`nvidia-smi` succeeds) but PyTorch is CPU-only, `gpu.available` is `true`, `gpu.cuda_ready` is `false`, and `accelerator_label` is `"RTX 4050 (CPU torch)"` so the popover surfaces a clear status note.

---

## 5. Observability, Security & Edge Cases
- Structured `[KernelResources]` logging at `debug`/`info`/`warning` (never fails the endpoint if `nvidia-smi` is missing, times out, or `psutil` raises — degrades gracefully to partial metrics).
- `nvidia-smi` runs with `timeout=1.5`, `shell=False`, and a 2-second in-memory TTL cache to prevent subprocess storms under polling.
- RBAC negative test (`403`) on `/notebook/kernel/status`.
- Frontend Vitest coverage for `ColabResourceMonitor` (GPU + CPU states, popover open/close, Restart trigger) and `useKernelResources` (initial fetch + visibility pause).

---

## 6. Verification Plan
- **CUDA PyTorch**: `.venv/bin/python -c "import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))"`
- **Backend**: `py_compile` + `.venv/bin/pytest backend/tests/test_colab_kernel_resources.py backend/tests/test_colab_notebook_chat.py -q`
- **Frontend**: `cd frontend && npx vitest run src/components/course/__tests__/ColabResourceMonitor.test.jsx src/hooks/__tests__/useKernelResources.test.js src/components/course/__tests__/ColabNotebookEditor.test.jsx`
