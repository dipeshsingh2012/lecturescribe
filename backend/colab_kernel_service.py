"""
Persistent Sandboxed Per-Session Python Kernel & Workspace File Service
for LectureScribe Colab (Assignment Studio Interactive Notebook).

Provides:
- Persistent subprocess Python kernel per session (variables/imports persist across cells)
- Per-cell execution timeout, SIGINT interrupt, kernel restart, and idle TTL cleanup
- Rich Jupyter nbformat v4 outputs: stdout/stderr streams, Pandas HTML tables,
  Matplotlib/Seaborn PNG figures, last-expression execute_result, and formatted tracebacks
- Per-session workspace file storage (upload, list with CSV schema preview, download, delete)
  backed by local session work_dir and optional GCS persistence
"""
from __future__ import annotations

import base64
import csv
import datetime
import io
import json
import logging
import os
import re
import resource
import selectors
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from backend.assignment_auth import sanitize_notebook_html
from backend.gcs_storage import gcs_storage_service
from backend.database import to_course_slug

logger = logging.getLogger("lecturescribe.colab_kernel")

COLAB_WORK_ROOT = os.path.join("/tmp", "lecturescribe_colab")
DEFAULT_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_DEFAULT_CELL_TIMEOUT_SEC", "180"))
MAX_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_MAX_CELL_TIMEOUT_SEC", "600"))
KERNEL_IDLE_TTL_SEC = 15 * 60  # 15 minutes
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_ACTIVE_KERNELS = int(os.getenv("COLAB_MAX_ACTIVE_KERNELS", "32"))
KERNEL_REAPER_INTERVAL_SEC = 60
KERNEL_MAX_MEMORY_BYTES = int(os.getenv("COLAB_KERNEL_MAX_MEM_MB", "8192")) * 1024 * 1024
KERNEL_MAX_FILE_BYTES = int(os.getenv("COLAB_KERNEL_MAX_FILE_MB", "100")) * 1024 * 1024

# Embedded persistent Python kernel worker script communicating over JSON-lines stdin/stdout
_KERNEL_WORKER_SCRIPT = r"""
import ast
import base64
import io
import json
import os
import shlex
import subprocess
import sys
import traceback
import warnings

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
try:
    os.makedirs("/tmp/matplotlib", exist_ok=True)
except Exception:
    pass

try:
    import matplotlib
    matplotlib.use("Agg")
except Exception:
    pass

# Keep real stdio handles for JSON-lines protocol
_PROTO_IN = sys.stdin
_PROTO_OUT = sys.stdout

_NAMESPACE = {"__name__": "__main__"}
_ACTIVE_DISPLAY_OUTPUTS = []


def _kernel_display(*objs, **kwargs):
    for obj in objs:
        if obj is None:
            continue
        data = {}
        try:
            if hasattr(obj, "_repr_html_") and callable(obj._repr_html_):
                html_str = obj._repr_html_()
                if isinstance(html_str, str) and html_str.strip():
                    data["text/html"] = html_str
            elif hasattr(obj, "to_html") and callable(obj.to_html):
                html_str = obj.to_html()
                if isinstance(html_str, str) and html_str.strip():
                    data["text/html"] = html_str
        except Exception:
            pass
        try:
            plain = repr(obj)
            if len(plain) > 8000:
                plain = plain[:8000] + "\n... (truncated)"
            data["text/plain"] = plain
        except Exception:
            data["text/plain"] = str(obj)
        _ACTIVE_DISPLAY_OUTPUTS.append({
            "output_type": "display_data",
            "data": data,
            "metadata": {}
        })


class _HTMLDisplay:
    def __init__(self, data=""):
        self.data = str(data or "")
    def _repr_html_(self):
        return self.data
    def __repr__(self):
        return self.data


class _MarkdownDisplay:
    def __init__(self, data=""):
        self.data = str(data or "")
    def __repr__(self):
        return self.data


_NAMESPACE["display"] = _kernel_display
try:
    import types as _types
    _ip_mod = sys.modules.get("IPython") or _types.ModuleType("IPython")
    if not hasattr(_ip_mod, "version_info"):
        _ip_mod.version_info = (8, 25, 0, "")
    if not hasattr(_ip_mod, "get_ipython"):
        _ip_mod.get_ipython = lambda: None
    _ip_disp = _types.ModuleType("IPython.display")
    _ip_disp.display = _kernel_display
    _ip_disp.HTML = _HTMLDisplay
    _ip_disp.Markdown = _MarkdownDisplay
    _ip_mod.display = _ip_disp
    sys.modules["IPython"] = _ip_mod
    sys.modules["IPython.display"] = _ip_disp
except Exception:
    pass


def _run_shell_magic(cmd: str):
    # Execute a Jupyter/Colab !shell or %pip command only when explicitly enabled.
    if os.environ.get("LS_ALLOW_SHELL_MAGICS", "false").strip().lower() != "true":
        raise PermissionError(
            "Shell magics (!cmd, %%bash, %pip) are disabled by sandbox policy."
        )
    cmd_str = (cmd or "").strip()
    if not cmd_str:
        return
    # Route pip/pip3 through the active kernel's exact Python interpreter into session site-packages
    tokens = cmd_str.split(None, 1)
    if tokens and tokens[0] in ("pip", "pip3"):
        rest = tokens[1] if len(tokens) > 1 else ""
        site_dir = os.environ.get("LS_SESSION_SITE_PACKAGES", "").strip()
        if rest.startswith("install") and site_dir and "--target" not in rest and " -t " not in f" {rest} ":
            os.makedirs(site_dir, exist_ok=True)
            rest = f"{rest} --target {shlex.quote(site_dir)}"
        cmd_str = f"{shlex.quote(sys.executable)} -m pip {rest}".strip()
    proc = subprocess.run(cmd_str, shell=True, capture_output=True, text=True)
    if proc.stdout:
        sys.stdout.write(proc.stdout)
        if not proc.stdout.endswith("\n"):
            sys.stdout.write("\n")
    if proc.stderr:
        sys.stderr.write(proc.stderr)
        if not proc.stderr.endswith("\n"):
            sys.stderr.write("\n")
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = " | ".join(err_tail[-3:]) if err_tail else ""
        suffix = f" — {detail}" if detail else ""
        raise RuntimeError(f"Shell command exited with status {proc.returncode}: {cmd.strip()}{suffix}")


def _write_cell_file(filename: str, content: str, append: bool = False):
    clean_name = os.path.basename((filename or "").strip())
    if not clean_name or clean_name in (".", ".."):
        raise ValueError(f"Invalid %%writefile target: {filename!r}")
    mode = "a" if append else "w"
    with open(clean_name, mode, encoding="utf-8") as fh:
        fh.write(content)
    action = "Appending to" if append else "Writing"
    print(f"{action} {clean_name}")


_NAMESPACE["__ls_shell__"] = _run_shell_magic
_NAMESPACE["__ls_writefile__"] = _write_cell_file
_NAMESPACE["__ls_time__"] = __import__("time")


def _preprocess_ipython_magics(code: str) -> str:
    # Translate Jupyter/Colab %%cell magics, !shell, %line magics, and ?help into valid Python.
    raw_lines = (code or "").splitlines()
    if raw_lines:
        first = raw_lines[0].strip()
        body = "\n".join(raw_lines[1:])
        if first in ("%%bash", "%%sh"):
            return f"__ls_shell__({body!r})"
        if first.startswith("%%writefile "):
            args = first[len("%%writefile "):].strip().split()
            append = "-a" in args
            fname = next((a for a in args if not a.startswith("-")), "")
            body_nl = body + ("\n" if body and not body.endswith("\n") else "")
            return f"__ls_writefile__({fname!r}, {body_nl!r}, append={append!r})"
        if first == "%%time":
            inner_py = _preprocess_ipython_magics(body)
            indented = "\n".join(("    " + ln if ln.strip() else "") for ln in inner_py.splitlines()) or "    pass"
            return (
                "__ls_t0__ = __ls_time__.perf_counter()\n"
                "try:\n"
                f"{indented}\n"
                "finally:\n"
                "    print(f'Wall time: {(__ls_time__.perf_counter() - __ls_t0__) * 1000:.2f} ms')"
            )

    out_lines = []
    for line in raw_lines:
        stripped = line.lstrip()
        indent = line[:len(line) - len(stripped)]
        if stripped.startswith("!"):
            shell_cmd = stripped[1:].strip()
            out_lines.append(f"{indent}__ls_shell__({shell_cmd!r})")
        elif stripped.startswith("%pip ") or stripped == "%pip":
            pip_args = stripped[4:].strip()
            out_lines.append(f"{indent}__ls_shell__({('pip ' + pip_args).strip()!r})")
        elif stripped.startswith("%cd "):
            target_dir = stripped[4:].strip()
            out_lines.append(f"{indent}__import__('os').chdir({target_dir!r})")
        elif stripped == "%pwd":
            out_lines.append(f"{indent}print(__import__('os').getcwd())")
        elif stripped.startswith("%ls"):
            rest = stripped[3:].strip()
            out_lines.append(f"{indent}__ls_shell__({('ls ' + rest).strip()!r})")
        elif stripped.startswith("%matplotlib") or stripped.startswith("%config") or stripped.startswith("%load_ext") or stripped.startswith("%autoreload"):
            out_lines.append(f"{indent}pass  # {stripped}")
        elif len(stripped) > 1 and (stripped.startswith("?") or stripped.endswith("?")) and " " not in stripped:
            target = stripped.strip("?")
            if target:
                out_lines.append(f"{indent}help({target})")
            else:
                out_lines.append(line)
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _collect_matplotlib_figures():
    outputs = []
    try:
        import matplotlib.pyplot as plt
        fig_nums = list(plt.get_fignums())
        for num in fig_nums:
            fig = plt.figure(num)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", bbox_inches="tight", dpi=110)
            buf.seek(0)
            b64 = base64.b64encode(buf.read()).decode("ascii")
            outputs.append({
                "output_type": "display_data",
                "data": {
                    "image/png": b64,
                    "text/plain": ["<Figure>"]
                },
                "metadata": {}
            })
            plt.close(fig)
    except Exception:
        pass
    return outputs


def _format_execute_result(val, exec_count):
    if val is None:
        return None
    data = {}
    try:
        if hasattr(val, "_repr_html_") and callable(val._repr_html_):
            html_str = val._repr_html_()
            if isinstance(html_str, str) and html_str.strip():
                data["text/html"] = html_str
    except Exception:
        pass
    try:
        plain = repr(val)
        if len(plain) > 8000:
            plain = plain[:8000] + "\n... (truncated)"
        data["text/plain"] = plain
    except Exception:
        data["text/plain"] = str(type(val))
    return {
        "output_type": "execute_result",
        "execution_count": exec_count,
        "data": data,
        "metadata": {}
    }


class _StreamEmitter:
    def __init__(self, stream_name: str, req_id, backing_buf: io.StringIO, stream_events: bool):
        self._name = stream_name
        self._req_id = req_id
        self._buf = backing_buf
        self._stream_events = stream_events

    def write(self, text):
        if not text:
            return 0
        s = str(text)
        self._buf.write(s)
        if self._stream_events:
            try:
                _PROTO_OUT.write(json.dumps({
                    "id": self._req_id,
                    "event": "stream",
                    "name": self._name,
                    "text": s,
                }) + "\n")
                _PROTO_OUT.flush()
            except Exception:
                pass
        return len(s)

    def flush(self):
        pass


def _run_code(code: str, exec_count: int, req_id=None, stream_events: bool = False):
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    outputs = []
    _ACTIVE_DISPLAY_OUTPUTS.clear()
    status = "ok"

    old_stdout, old_stderr = sys.stdout, sys.stderr
    old_showwarning = warnings.showwarning
    sys.stdout = _StreamEmitter("stdout", req_id, stdout_buf, stream_events)
    sys.stderr = _StreamEmitter("stderr", req_id, stderr_buf, stream_events)
    _seen_warning_counts = {}

    def _dedup_showwarning(message, category, filename, lineno, file=None, line=None):
        key = (getattr(category, "__name__", str(category)), str(filename), int(lineno or 0))
        cnt = _seen_warning_counts.get(key, 0) + 1
        _seen_warning_counts[key] = cnt
        if cnt == 1:
            old_showwarning(message, category, filename, lineno, file=file, line=line)

    warnings.showwarning = _dedup_showwarning
    last_val = None
    try:
        processed_code = _preprocess_ipython_magics(code)
        tree = ast.parse(processed_code, mode="exec")
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last_expr = ast.Expression(tree.body.pop().value)
            if tree.body:
                exec(compile(tree, f"<cell-{exec_count}>", "exec"), _NAMESPACE)
            last_val = eval(compile(last_expr, f"<cell-{exec_count}>", "eval"), _NAMESPACE)
        else:
            exec(compile(tree, f"<cell-{exec_count}>", "exec"), _NAMESPACE)
    except KeyboardInterrupt:
        status = "interrupted"
        outputs.append({
            "output_type": "error",
            "ename": "KeyboardInterrupt",
            "evalue": "Execution interrupted by user.",
            "traceback": ["KeyboardInterrupt: Execution interrupted by user."]
        })
    except Exception as exc:
        status = "error"
        tb_lines = traceback.format_exc().splitlines()
        outputs.append({
            "output_type": "error",
            "ename": type(exc).__name__,
            "evalue": str(exc),
            "traceback": tb_lines
        })
    finally:
        suppressed = sum(max(0, c - 1) for c in _seen_warning_counts.values())
        if suppressed > 0:
            try:
                sys.stderr.write(f"[Note: {suppressed} repeated warning(s) from the same source line suppressed]\n")
            except Exception:
                pass
        warnings.showwarning = old_showwarning
        sys.stdout, sys.stderr = old_stdout, old_stderr

    out_text = stdout_buf.getvalue()
    err_text = stderr_buf.getvalue()
    stream_outputs = []
    if out_text:
        if len(out_text) > 32000:
            out_text = out_text[:32000] + "\n... (stdout truncated)"
        stream_outputs.append({
            "output_type": "stream",
            "name": "stdout",
            "text": out_text.splitlines(keepends=True)
        })
    if err_text:
        if len(err_text) > 16000:
            err_text = err_text[:16000] + "\n... (stderr truncated)"
        stream_outputs.append({
            "output_type": "stream",
            "name": "stderr",
            "text": err_text.splitlines(keepends=True)
        })

    fig_outputs = _collect_matplotlib_figures()
    disp_outputs = list(_ACTIVE_DISPLAY_OUTPUTS)
    _ACTIVE_DISPLAY_OUTPUTS.clear()
    res_output = _format_execute_result(last_val, exec_count) if status == "ok" else None
    all_outputs = stream_outputs + disp_outputs + fig_outputs + ([res_output] if res_output else []) + outputs
    return status, all_outputs


# Signal ready
_PROTO_OUT.write(json.dumps({"ready": True}) + "\n")
_PROTO_OUT.flush()

for raw_line in _PROTO_IN:
    line = raw_line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    req_id = req.get("id")
    code = req.get("code", "")
    exec_count = int(req.get("execution_count", 1))
    stream_mode = bool(req.get("stream", False))
    status, outputs = _run_code(code, exec_count, req_id=req_id, stream_events=stream_mode)
    resp = {
        "id": req_id,
        "status": status,
        "execution_count": exec_count,
        "outputs": outputs
    }
    if stream_mode:
        resp["event"] = "done"
    _PROTO_OUT.write(json.dumps(resp) + "\n")
    _PROTO_OUT.flush()
"""


def _safe_session_dir_name(session_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\-]", "_", (session_id or "default").strip())
    return clean[:96] or "default"


def _safe_filename(filename: str) -> str:
    base = os.path.basename((filename or "").strip())
    clean = re.sub(r"[^a-zA-Z0-9._\-]", "_", base)
    if not clean or clean in (".", ".."):
        raise ValueError("Invalid filename.")
    return clean


def get_session_work_dir(session_id: str) -> str:
    path = os.path.join(COLAB_WORK_ROOT, _safe_session_dir_name(session_id))
    os.makedirs(path, exist_ok=True)
    return path


_SENSITIVE_ENV_KEYS = frozenset({
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "DATABASE_URL",
    "REDIS_URL",
    "REDIS_PASSWORD",
    "PINECONE_API_KEY",
    "ALGOLIA_API_KEY",
    "ALGOLIA_ADMIN_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "JWT_SECRET",
    "SECRET_KEY",
})


_KERNEL_ALLOWED_ENV_KEYS = frozenset({
    "PATH",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TERM",
    "TZ",
    "VIRTUAL_ENV",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
})


def _build_kernel_env(work_dir: str) -> Dict[str, str]:
    """Build a strict allowlist-sanitized environment for the notebook kernel subprocess."""
    env = {k: v for k, v in os.environ.items() if k in _KERNEL_ALLOWED_ENV_KEYS}
    env["HOME"] = work_dir
    env["PYTHONUNBUFFERED"] = "1"
    env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = os.path.join(work_dir, ".mplconfig")
    os.makedirs(env["MPLCONFIGDIR"], exist_ok=True)
    site_dir = os.path.join(work_dir, ".ls_site_packages")
    os.makedirs(site_dir, exist_ok=True)
    env["LS_SESSION_SITE_PACKAGES"] = site_dir
    env["PYTHONPATH"] = site_dir
    env.setdefault("OPENBLAS_NUM_THREADS", "2")
    env.setdefault("OMP_NUM_THREADS", "2")
    env.setdefault("MKL_NUM_THREADS", "2")
    allow_shell = os.getenv("COLAB_ALLOW_SHELL_MAGICS", "false").strip().lower() in ("1", "true", "yes")
    env["LS_ALLOW_SHELL_MAGICS"] = "true" if allow_shell else "false"
    return env


def _apply_kernel_rlimits() -> None:
    """Apply defensive POSIX resource limits inside the child kernel process."""
    for lim_name, soft_cap in (
        ("RLIMIT_CORE", 0),
        ("RLIMIT_FSIZE", KERNEL_MAX_FILE_BYTES),
        ("RLIMIT_AS", KERNEL_MAX_MEMORY_BYTES),
    ):
        lim_const = getattr(resource, lim_name, None)
        if lim_const is None:
            continue
        try:
            cur_soft, cur_hard = resource.getrlimit(lim_const)
            new_soft = soft_cap if cur_hard == resource.RLIM_INFINITY else min(soft_cap, cur_hard)
            resource.setrlimit(lim_const, (new_soft, cur_hard))
        except (ValueError, OSError):
            pass


def _sanitize_kernel_outputs(outputs: Any) -> List[Dict[str, Any]]:
    """Sanitize any text/html display payloads emitted by the kernel subprocess."""
    if not isinstance(outputs, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    for out in outputs:
        if not isinstance(out, dict):
            continue
        item = dict(out)
        data = item.get("data")
        if isinstance(data, dict) and "text/html" in data:
            new_data = dict(data)
            new_data["text/html"] = sanitize_notebook_html(str(data.get("text/html") or ""))
            item["data"] = new_data
        cleaned.append(item)
    return cleaned


class ColabKernelSession:
    """Manages a single persistent Python subprocess kernel for a studio session."""

    def __init__(self, session_id: str, work_dir: str):
        self.session_id = session_id
        self.work_dir = work_dir
        self.execution_count = 0
        self.state = "stopped"  # 'stopped' | 'idle' | 'running'
        self.last_used = time.time()
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._req_counter = 0
        self._rx_buf = bytearray()

    def _start_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        os.makedirs(self.work_dir, exist_ok=True)
        env = _build_kernel_env(self.work_dir)
        self._rx_buf.clear()
        self._proc = subprocess.Popen(
            [sys.executable, "-u", "-c", _KERNEL_WORKER_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self.work_dir,
            env=env,
            bufsize=0,
            start_new_session=True,
            preexec_fn=_apply_kernel_rlimits,
        )
        # Wait for ready handshake
        ready_line = self._readline_with_timeout(10.0)
        if not ready_line:
            self._kill_locked()
            raise RuntimeError("Python kernel failed to initialize.")
        self.state = "idle"
        self.last_used = time.time()

    def _readline_with_timeout(self, timeout_sec: float) -> Optional[str]:
        if not self._proc or not self._proc.stdout:
            return None
        nl = self._rx_buf.find(b"\n")
        if nl != -1:
            line = bytes(self._rx_buf[: nl + 1])
            del self._rx_buf[: nl + 1]
            return line.decode("utf-8", errors="replace")

        fd = self._proc.stdout.fileno()
        deadline = time.monotonic() + max(0.0, float(timeout_sec))
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(fd, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    if not sel.select(timeout=remaining):
                        return None
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        if self._rx_buf:
                            line = bytes(self._rx_buf)
                            self._rx_buf.clear()
                            return line.decode("utf-8", errors="replace")
                        return None
                    self._rx_buf.extend(chunk)
                    nl = self._rx_buf.find(b"\n")
                    if nl != -1:
                        line = bytes(self._rx_buf[: nl + 1])
                        del self._rx_buf[: nl + 1]
                        return line.decode("utf-8", errors="replace")
        except Exception:
            return None

    def _kill_locked(self) -> None:
        if self._proc is not None:
            try:
                pgid = os.getpgid(self._proc.pid)
                os.killpg(pgid, signal.SIGKILL)
            except Exception:
                pass
            try:
                self._proc.kill()
                self._proc.wait(timeout=3)
            except Exception:
                pass
            self._proc = None
        self.state = "stopped"

    def execute(self, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC) -> Dict[str, Any]:
        with self._lock:
            self._start_locked()
            self.execution_count += 1
            exec_num = self.execution_count
            self._req_counter += 1
            req_id = self._req_counter
            self.state = "running"
            self.last_used = time.time()
            t0 = time.perf_counter()

            payload = json.dumps({
                "id": req_id,
                "code": code or "",
                "execution_count": exec_num
            }) + "\n"

            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(payload.encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as write_err:
                self._kill_locked()
                return {
                    "status": "error",
                    "execution_count": exec_num,
                    "elapsed_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                    "outputs": [{
                        "output_type": "error",
                        "ename": "KernelWriteError",
                        "evalue": str(write_err),
                        "traceback": [f"KernelWriteError: {write_err}"]
                    }]
                }

            resp_line = self._readline_with_timeout(float(timeout_sec))
            elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
            self.last_used = time.time()

            if not resp_line:
                # Timed out or kernel crashed -> recycle kernel cleanly
                self._kill_locked()
                return {
                    "status": "timeout",
                    "execution_count": exec_num,
                    "elapsed_ms": elapsed_ms,
                    "outputs": [{
                        "output_type": "error",
                        "ename": "TimeoutError",
                        "evalue": f"Cell execution timed out after {timeout_sec}s. Kernel was restarted.",
                        "traceback": [f"TimeoutError: Cell execution exceeded {timeout_sec}s limit."]
                    }]
                }

            self.state = "idle"
            try:
                resp = json.loads(resp_line)
                return {
                    "status": resp.get("status", "ok"),
                    "execution_count": resp.get("execution_count", exec_num),
                    "elapsed_ms": elapsed_ms,
                    "outputs": _sanitize_kernel_outputs(resp.get("outputs", []))
                }
            except Exception as parse_err:
                return {
                    "status": "error",
                    "execution_count": exec_num,
                    "elapsed_ms": elapsed_ms,
                    "outputs": [{
                        "output_type": "error",
                        "ename": "KernelProtocolError",
                        "evalue": str(parse_err),
                        "traceback": [f"KernelProtocolError: {parse_err}"]
                    }]
                }

    def execute_stream(self, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC):
        """Execute code and yield live stream events followed by a final 'done' payload."""
        with self._lock:
            self._start_locked()
            self.execution_count += 1
            exec_num = self.execution_count
            self._req_counter += 1
            req_id = self._req_counter
            self.state = "running"
            self.last_used = time.time()
            t0 = time.perf_counter()

            payload = json.dumps({
                "id": req_id,
                "code": code or "",
                "execution_count": exec_num,
                "stream": True,
            }) + "\n"

            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(payload.encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as write_err:
                self._kill_locked()
                yield {
                    "type": "done",
                    "status": "error",
                    "execution_count": exec_num,
                    "elapsed_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                    "outputs": [{
                        "output_type": "error",
                        "ename": "KernelWriteError",
                        "evalue": str(write_err),
                        "traceback": [f"KernelWriteError: {write_err}"],
                    }],
                }
                return

            deadline = time.time() + float(timeout_sec)
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    resp_line = None
                else:
                    resp_line = self._readline_with_timeout(remaining)

                elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self.last_used = time.time()

                if not resp_line:
                    self._kill_locked()
                    yield {
                        "type": "done",
                        "status": "timeout",
                        "execution_count": exec_num,
                        "elapsed_ms": elapsed_ms,
                        "outputs": [{
                            "output_type": "error",
                            "ename": "TimeoutError",
                            "evalue": f"Cell execution timed out after {timeout_sec}s. Kernel was restarted.",
                            "traceback": [f"TimeoutError: Cell execution exceeded {timeout_sec}s limit."],
                        }],
                    }
                    return

                try:
                    msg = json.loads(resp_line)
                except Exception as parse_err:
                    self.state = "idle"
                    yield {
                        "type": "done",
                        "status": "error",
                        "execution_count": exec_num,
                        "elapsed_ms": elapsed_ms,
                        "outputs": [{
                            "output_type": "error",
                            "ename": "KernelProtocolError",
                            "evalue": str(parse_err),
                            "traceback": [f"KernelProtocolError: {parse_err}"],
                        }],
                    }
                    return

                if msg.get("event") == "stream":
                    yield {
                        "type": "stream",
                        "name": msg.get("name", "stdout"),
                        "text": msg.get("text", ""),
                        "execution_count": exec_num,
                    }
                    continue

                self.state = "idle"
                yield {
                    "type": "done",
                    "status": msg.get("status", "ok"),
                    "execution_count": msg.get("execution_count", exec_num),
                    "elapsed_ms": elapsed_ms,
                    "outputs": _sanitize_kernel_outputs(msg.get("outputs", [])),
                }
                return

    def interrupt(self) -> bool:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
                return True
            except Exception:
                return False
        return False

    def restart(self) -> Dict[str, Any]:
        with self._lock:
            self._kill_locked()
            self.execution_count = 0
            self._start_locked()
            return self.status_dict()

    def shutdown(self) -> None:
        with self._lock:
            self._kill_locked()

    def status_dict(self) -> Dict[str, Any]:
        alive = self._proc is not None and self._proc.poll() is None
        return {
            "session_id": self.session_id,
            "state": self.state if alive else "stopped",
            "execution_count": self.execution_count,
            "idle_seconds": int(max(0, time.time() - self.last_used)),
        }


class ColabKernelManager:
    """Thread-safe registry of per-session persistent Python kernels with idle TTL cleanup."""

    def __init__(self):
        self._sessions: Dict[str, ColabKernelSession] = {}
        self._guard = threading.Lock()
        self._reaper = threading.Thread(target=self._reaper_loop, daemon=True, name="colab-kernel-reaper")
        self._reaper.start()

    def _reaper_loop(self) -> None:
        while True:
            time.sleep(KERNEL_REAPER_INTERVAL_SEC)
            try:
                with self._guard:
                    self._cleanup_idle_locked()
            except Exception as err:
                logger.debug(f"[ColabKernel] Idle reaper notice: {err}")

    def _cleanup_idle_locked(self) -> None:
        now = time.time()
        expired = [
            sid for sid, ks in self._sessions.items()
            if ks.state != "running" and (now - ks.last_used) > KERNEL_IDLE_TTL_SEC
        ]
        for sid in expired:
            ks = self._sessions.pop(sid, None)
            if ks:
                ks.shutdown()

    def get_or_create(self, session_id: str) -> ColabKernelSession:
        with self._guard:
            self._cleanup_idle_locked()
            ks = self._sessions.get(session_id)
            if ks is None:
                if len(self._sessions) >= MAX_ACTIVE_KERNELS:
                    idle_candidates = sorted(
                        ((s, k) for s, k in self._sessions.items() if k.state != "running"),
                        key=lambda pair: pair[1].last_used,
                    )
                    if not idle_candidates:
                        raise RuntimeError("Maximum concurrent notebook kernels reached. Please retry shortly.")
                    evict_sid, evict_ks = idle_candidates[0]
                    self._sessions.pop(evict_sid, None)
                    evict_ks.shutdown()
                work_dir = get_session_work_dir(session_id)
                ks = ColabKernelSession(session_id, work_dir)
                self._sessions[session_id] = ks
            return ks

    def execute_cell(self, session_id: str, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC) -> Dict[str, Any]:
        ks = self.get_or_create(session_id)
        return ks.execute(code, timeout_sec=timeout_sec)

    def execute_cell_stream(self, session_id: str, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC):
        ks = self.get_or_create(session_id)
        return ks.execute_stream(code, timeout_sec=timeout_sec)

    def restart_kernel(self, session_id: str) -> Dict[str, Any]:
        ks = self.get_or_create(session_id)
        return ks.restart()

    def interrupt_kernel(self, session_id: str) -> Dict[str, Any]:
        with self._guard:
            ks = self._sessions.get(session_id)
        if not ks:
            return {"status": "not_running", "interrupted": False}
        ok = ks.interrupt()
        return {"status": "interrupted" if ok else "idle", "interrupted": ok}

    def get_status(self, session_id: str) -> Dict[str, Any]:
        with self._guard:
            ks = self._sessions.get(session_id)
        if not ks:
            return {
                "session_id": session_id,
                "state": "stopped",
                "execution_count": 0,
                "idle_seconds": 0,
            }
        return ks.status_dict()


colab_kernel_manager = ColabKernelManager()


# =====================================================================
# WORKSPACE FILE MANAGEMENT (DATASETS & GENERATED ARTIFACTS)
# =====================================================================

def _preview_csv_file(filepath: str, max_rows: int = 5) -> Optional[Dict[str, Any]]:
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in (".csv", ".tsv"):
        return None
    delimiter = "\t" if ext == ".tsv" else ","
    try:
        with open(filepath, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter=delimiter)
            headers = next(reader, [])
            rows = []
            for _ in range(max_rows):
                row = next(reader, None)
                if row is None:
                    break
                rows.append(row)
        return {"columns": headers[:40], "sample_rows": rows}
    except Exception:
        return None


_REHYDRATED_SESSIONS: set = set()
_REHYDRATE_LOCK = threading.Lock()
_IGNORED_WORKSPACE_ENTRIES = frozenset({".ls_site_packages", ".ipynb_checkpoints", "__pycache__"})


def _session_files_blob_prefix(session_id: str, course_name: str) -> str:
    """Return the canonical GCS object prefix for a session's workspace files."""
    slug = to_course_slug(course_name or "course")
    # Pass a dummy filename because clean_filename strips directory segments.
    root = gcs_storage_service.get_assignment_blob_path(slug, session_id, "file").rsplit("/", 1)[0]
    return f"{root}/files/"


def rehydrate_session_files_from_gcs(session_id: str, course_name: str = "") -> int:
    """Restore backed-up session workspace files from GCS when local work_dir is empty after restart."""
    if not session_id or not course_name:
        return 0
    cache_key = f"{course_name}:{session_id}"
    with _REHYDRATE_LOCK:
        if cache_key in _REHYDRATED_SESSIONS:
            return 0
        _REHYDRATED_SESSIONS.add(cache_key)

    work_dir = get_session_work_dir(session_id)
    restored = 0
    try:
        bucket = gcs_storage_service._get_bucket()
        if not bucket:
            return 0
        prefix = _session_files_blob_prefix(session_id, course_name)
        blobs = list(bucket.list_blobs(prefix=prefix))
        for blob in blobs:
            rel = blob.name[len(prefix):] if blob.name.startswith(prefix) else os.path.basename(blob.name)
            if not rel or "/" in rel:
                continue
            try:
                safe_name = _safe_filename(rel)
            except ValueError:
                continue
            dest = os.path.join(work_dir, safe_name)
            if not os.path.exists(dest):
                data = blob.download_as_bytes()
                with open(dest, "wb") as f:
                    f.write(data)
                restored += 1
        if restored:
            logger.info(f"[Colab Files] Rehydrated {restored} workspace file(s) from GCS for session_id={session_id}")
    except Exception as exc:
        logger.debug(f"[Colab Files GCS Rehydrate Notice] ({session_id}): {exc}")
    return restored


def _resolve_contained_workspace_path(work_dir: str, filename: str) -> tuple[str, str]:
    """Return (safe_name, resolved_path) after rejecting symlinks and path escapes."""
    safe_name = _safe_filename(filename)
    real_root = os.path.realpath(work_dir)
    candidate = os.path.join(real_root, safe_name)
    if os.path.islink(candidate):
        raise ValueError("Symlink access in workspace is forbidden.")
    real_target = os.path.realpath(candidate)
    if os.path.commonpath([real_root, real_target]) != real_root:
        raise ValueError("Invalid workspace file path.")
    return safe_name, candidate


def list_session_files(session_id: str, course_name: str = "") -> List[Dict[str, Any]]:
    """List all uploaded and code-generated files in the session kernel workspace."""
    work_dir = get_session_work_dir(session_id)
    real_root = os.path.realpath(work_dir)
    try:
        user_entries = [
            n for n in os.listdir(work_dir)
            if n not in _IGNORED_WORKSPACE_ENTRIES
            and not os.path.islink(os.path.join(work_dir, n))
            and os.path.isfile(os.path.join(work_dir, n))
        ]
        if not user_entries and course_name:
            rehydrate_session_files_from_gcs(session_id, course_name)
    except Exception:
        pass

    files: List[Dict[str, Any]] = []
    try:
        for name in sorted(os.listdir(work_dir)):
            if name in _IGNORED_WORKSPACE_ENTRIES or name.startswith("."):
                continue
            full = os.path.join(work_dir, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            if os.path.commonpath([real_root, os.path.realpath(full)]) != real_root:
                continue
            stat = os.stat(full)
            entry: Dict[str, Any] = {
                "filename": name,
                "size_bytes": stat.st_size,
                "extension": os.path.splitext(name)[1].lower(),
                "modified_at": datetime.datetime.fromtimestamp(stat.st_mtime, tz=datetime.timezone.utc).isoformat(),
            }
            csv_info = _preview_csv_file(full)
            if csv_info:
                entry["columns"] = csv_info["columns"]
                entry["sample_rows"] = csv_info["sample_rows"]
            files.append(entry)
    except Exception as e:
        logger.warning(f"[Colab Files Notice] list error for {session_id}: {e}")
    return files


def upload_session_file(
    session_id: str,
    course_name: str,
    filename: str,
    content_bytes: bytes
) -> Dict[str, Any]:
    """Save an uploaded dataset/file into the session kernel workspace and back it up to GCS."""
    if len(content_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds maximum size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    work_dir = get_session_work_dir(session_id)
    safe_name, dest = _resolve_contained_workspace_path(work_dir, filename)
    with open(dest, "wb") as f:
        f.write(content_bytes)

    prefix = _session_files_blob_prefix(session_id, course_name or "course")
    blob_path = f"{prefix}{safe_name}"
    try:
        gcs_storage_service.upload_blob_bytes(blob_path, content_bytes)
    except Exception as gcs_err:
        logger.warning(f"[Colab Files GCS Notice]: {gcs_err}")

    info: Dict[str, Any] = {
        "filename": safe_name,
        "size_bytes": len(content_bytes),
        "extension": os.path.splitext(safe_name)[1].lower(),
        "blob_path": blob_path,
    }
    csv_info = _preview_csv_file(dest)
    if csv_info:
        info["columns"] = csv_info["columns"]
        info["sample_rows"] = csv_info["sample_rows"]
    return info


def get_session_file_bytes(session_id: str, course_name: str, filename: str) -> Optional[bytes]:
    """Read a workspace or generated file from local work_dir (falling back to GCS)."""
    work_dir = get_session_work_dir(session_id)
    safe_name, full = _resolve_contained_workspace_path(work_dir, filename)
    if os.path.isfile(full):
        with open(full, "rb") as f:
            return f.read()
    prefix = _session_files_blob_prefix(session_id, course_name or "course")
    blob_path = f"{prefix}{safe_name}"
    try:
        data = gcs_storage_service.get_blob_bytes(blob_path)
        if data:
            with open(full, "wb") as f:
                f.write(data)
            return data
    except Exception:
        pass
    return None


def delete_session_file(session_id: str, course_name: str, filename: str) -> bool:
    """Delete a file from the session workspace and its GCS backup."""
    work_dir = get_session_work_dir(session_id)
    safe_name, full = _resolve_contained_workspace_path(work_dir, filename)
    removed_local = False
    if os.path.isfile(full):
        os.remove(full)
        removed_local = True
    prefix = _session_files_blob_prefix(session_id, course_name or "course")
    blob_path = f"{prefix}{safe_name}"
    try:
        gcs_storage_service.delete_blob(blob_path)
    except Exception as gcs_err:
        logger.warning(f"[Colab Files GCS Delete Notice] Could not delete '{blob_path}': {gcs_err}")
    return removed_local


MAX_WORKSPACE_FILE_PREVIEW_CHARS = 6000
MAX_TOTAL_WORKSPACE_CONTEXT_CHARS = 16000
_PREVIEWABLE_TEXT_EXTENSIONS = frozenset({".py", ".txt", ".md", ".json", ".yaml", ".yml"})


def _preview_workspace_text_file(filepath: str, max_chars: int = MAX_WORKSPACE_FILE_PREVIEW_CHARS) -> Optional[str]:
    """Read a bounded UTF-8 source/text preview for helper modules (.py, .txt, .md, .json, .yaml), skipping binaries."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in _PREVIEWABLE_TEXT_EXTENSIONS:
        return None
    try:
        with open(filepath, "rb") as fh:
            raw_chunk = fh.read(max_chars * 2 + 256)
        if b"\x00" in raw_chunk:
            return None
        decoded = raw_chunk.decode("utf-8-sig", errors="replace").strip()
        if not decoded:
            return None
        if len(decoded) > max_chars:
            return decoded[:max_chars] + "\n# ... [truncated]"
        return decoded
    except Exception:
        return None


def get_dataset_schema_context(session_id: str) -> str:
    """Format uploaded workspace files, CSV schemas, and helper .py/text file contents for Co-Pilot grounding."""
    files = list_session_files(session_id)
    if not files:
        return ""
    work_dir = get_session_work_dir(session_id)
    lines = ["Workspace Dataset & Helper Files Available in Current Working Directory (load/import directly by filename):"]
    code_blocks: List[str] = []
    used_preview_chars = 0
    for f in files:
        fname = f["filename"]
        desc = f"- `{fname}` ({f['size_bytes']} bytes)"
        if f.get("columns"):
            desc += f" | Columns: {', '.join(f['columns'])}"
        lines.append(desc)
        remaining = MAX_TOTAL_WORKSPACE_CONTEXT_CHARS - used_preview_chars
        if remaining >= 200:
            try:
                _, full_path = _resolve_contained_workspace_path(work_dir, fname)
                preview = _preview_workspace_text_file(full_path, max_chars=min(MAX_WORKSPACE_FILE_PREVIEW_CHARS, remaining))
                if preview:
                    lang = "python" if fname.lower().endswith(".py") else ""
                    code_blocks.append(f"#### Helper File Content: `{fname}`\n```{lang}\n{preview}\n```")
                    used_preview_chars += len(preview)
            except Exception:
                continue
    if code_blocks:
        logger.info(
            f"[NotebookContext] Included {len(code_blocks)} helper file preview(s) "
            f"({used_preview_chars} chars) for session_id={session_id}"
        )
        lines.append("\n" + "\n\n".join(code_blocks))
    return "\n".join(lines)
