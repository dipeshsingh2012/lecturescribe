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
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from backend.assignment_auth import sanitize_notebook_html
from backend.gcs_storage import gcs_storage_service
from backend.database import to_course_slug

logger = logging.getLogger("lecturescribe.colab_kernel")

COLAB_WORK_ROOT = os.path.join("/tmp", "lecturescribe_colab")
COLAB_PIP_CACHE_DIR = os.path.join(COLAB_WORK_ROOT, "_pip_cache")
DEFAULT_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_DEFAULT_CELL_TIMEOUT_SEC", "180"))
PIP_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_PIP_CELL_TIMEOUT_SEC", "420"))
TRAIN_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_TRAIN_CELL_TIMEOUT_SEC", "600"))
MAX_CELL_TIMEOUT_SEC = int(os.getenv("COLAB_MAX_CELL_TIMEOUT_SEC", "600"))
EXEC_HEARTBEAT_LOG_SEC = 15.0
KERNEL_IDLE_TTL_SEC = 15 * 60  # 15 minutes
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_ACTIVE_KERNELS = int(os.getenv("COLAB_MAX_ACTIVE_KERNELS", "32"))
KERNEL_REAPER_INTERVAL_SEC = 60
KERNEL_MAX_MEMORY_BYTES = int(os.getenv("COLAB_KERNEL_MAX_MEM_MB", "8192")) * 1024 * 1024
KERNEL_MAX_FILE_BYTES = int(os.getenv("COLAB_KERNEL_MAX_FILE_MB", "2048")) * 1024 * 1024

# Embedded persistent Python kernel worker script communicating over JSON-lines stdin/stdout
_KERNEL_WORKER_SCRIPT = r"""
import ast
import base64
import importlib
import importlib.metadata as _importlib_metadata
import io
import json
import os
import re
import shlex
import subprocess
import sys
import threading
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

# Isolate JSON-lines protocol onto a private non-inheritable FD so child processes
# (subprocess.check_call, os.system) and C extensions writing to OS fd 1 (stdout)
# can never corrupt the protocol pipe.
_PROTO_IN = sys.stdin
_PROTO_FD = os.dup(1)
try:
    os.dup2(2, 1)
    os.set_inheritable(_PROTO_FD, False)
except Exception:
    pass
_PROTO_OUT = os.fdopen(_PROTO_FD, "w", buffering=1, encoding="utf-8", closefd=True)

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


_SAFE_PIP_FLAGS = frozenset({
    "-q", "--quiet", "-U", "--upgrade", "--no-deps", "--no-cache-dir",
    "--prefer-binary", "--only-binary=:all:",
})
_SHELL_META_CHARS = frozenset("\n\r;&|`$(){}")
_SAFE_PIP_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9._,-]+\])?"
    r"((==|!=|<=|>=|<|>|~=)[A-Za-z0-9._*+-]+(,(==|!=|<=|>=|<|>|~=)[A-Za-z0-9._*+-]+)*)?$"
)


def _parse_safe_pip_install(cmd_str: str):
    # Validate a safe %pip install / !pip install command; return argv list or None.
    if any(ch in _SHELL_META_CHARS for ch in cmd_str):
        return None
    try:
        tokens = shlex.split(cmd_str)
    except ValueError:
        return None
    if len(tokens) < 3 or tokens[0] not in ("pip", "pip3") or tokens[1] != "install":
        return None
    safe_args = []
    pkg_count = 0
    for tok in tokens[2:]:
        if tok in _SAFE_PIP_FLAGS:
            safe_args.append(tok)
            continue
        if tok.startswith("-") or "/" in tok or "\\" in tok or "://" in tok or tok.startswith("~"):
            return None
        if not _SAFE_PIP_SPEC_RE.match(tok):
            return None
        safe_args.append(tok)
        pkg_count += 1
    return safe_args if pkg_count > 0 else None


def _is_pip_spec_satisfied(spec: str) -> bool:
    try:
        from packaging.requirements import Requirement
        req = Requirement(spec)
        dist = _importlib_metadata.distribution(req.name)
        return not req.specifier or req.specifier.contains(dist.version, prereleases=True)
    except Exception:
        pkg_name = re.split(r"[<>=!~;\[]", spec, maxsplit=1)[0].strip()
        if not pkg_name or any(op in spec for op in ("==", "!=", "<=", ">=", "<", ">", "~=")):
            return False
        try:
            _importlib_metadata.distribution(pkg_name)
            return True
        except Exception:
            return False


def _filter_missing_pip_specs(safe_args):
    if "-U" in safe_args or "--upgrade" in safe_args:
        return list(safe_args), [], [a for a in safe_args if not a.startswith("-")]
    flags, missing, satisfied = [], [], []
    for tok in safe_args:
        if tok.startswith("-"):
            flags.append(tok)
        elif _is_pip_spec_satisfied(tok):
            satisfied.append(tok)
        else:
            missing.append(tok)
    return flags + missing, satisfied, missing


def _run_streaming_subprocess(cmd_or_argv, cmd_label: str, *, shell: bool = False):
    proc = subprocess.Popen(
        cmd_or_argv,
        shell=shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    out_tail, err_tail = [], []

    def _pump(pipe, dest, tail):
        if pipe is None:
            return
        try:
            for line in iter(pipe.readline, ""):
                dest.write(line)
                dest.flush()
                stripped = line.strip()
                if stripped:
                    tail.append(stripped)
                    if len(tail) > 10:
                        del tail[:-10]
        finally:
            try:
                pipe.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_pump, args=(proc.stdout, sys.stdout, out_tail), daemon=True)
    t_err = threading.Thread(target=_pump, args=(proc.stderr, sys.stderr, err_tail), daemon=True)
    t_out.start()
    t_err.start()
    try:
        returncode = proc.wait()
    except KeyboardInterrupt:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        raise
    finally:
        t_out.join(timeout=2)
        t_err.join(timeout=2)

    if returncode != 0:
        detail_lines = err_tail or out_tail
        detail = " | ".join(detail_lines[-3:]) if detail_lines else ""
        suffix = f" — {detail}" if detail else ""
        raise RuntimeError(f"Shell command exited with status {returncode}: {cmd_label}{suffix}")


def _run_shell_magic(cmd: str):
    # Execute safe `%pip`/`!pip install` into session site-packages (shell=False), or full shell magics when enabled.
    cmd_str = (cmd or "").strip()
    if not cmd_str:
        return
    allow_shell = os.environ.get("LS_ALLOW_SHELL_MAGICS", "false").strip().lower() == "true"
    allow_pip = os.environ.get("LS_ALLOW_PIP_INSTALL", "true").strip().lower() == "true"
    site_dir = os.environ.get("LS_SESSION_SITE_PACKAGES", "").strip()

    if not allow_shell:
        if allow_pip:
            safe_args = _parse_safe_pip_install(cmd_str)
            if safe_args is not None:
                filtered_args, satisfied, missing = _filter_missing_pip_specs(safe_args)
                if satisfied:
                    sys.stdout.write(f"[pip] Already satisfied in runtime: {', '.join(satisfied)}\n")
                    sys.stdout.flush()
                if not missing:
                    return
                argv = [sys.executable, "-m", "pip", "install", "--progress-bar=off"]
                if "--prefer-binary" not in filtered_args:
                    argv.append("--prefer-binary")
                argv.extend(filtered_args)
                if site_dir:
                    os.makedirs(site_dir, exist_ok=True)
                    argv.extend(["--target", site_dir])
                sys.stdout.write(f"[pip] Installing {', '.join(missing)}...\n")
                sys.stdout.flush()
                _run_streaming_subprocess(argv, cmd_str, shell=False)
                if site_dir and site_dir not in sys.path:
                    sys.path.insert(0, site_dir)
                importlib.invalidate_caches()
                sys.stdout.write(f"[pip] Installed {', '.join(missing)} successfully.\n")
                sys.stdout.flush()
                return
            first_tok = (cmd_str.split(None, 1)[0] if cmd_str.split(None, 1) else "").lower()
            if first_tok in ("pip", "pip3"):
                raise PermissionError(
                    "Disallowed pip arguments or syntax by sandbox policy. "
                    "Only standard PyPI package specs (e.g. `%pip install -q torch`) are permitted."
                )
        raise PermissionError(
            "Shell magics (!cmd, %%bash) are disabled by sandbox policy. "
            "Only safe `%pip install <package>` / `!pip install <package>` commands are permitted."
        )

    # Full shell magics mode (explicitly enabled via COLAB_ALLOW_SHELL_MAGICS=true)
    tokens = cmd_str.split(None, 1)
    if tokens and tokens[0] in ("pip", "pip3"):
        rest = tokens[1] if len(tokens) > 1 else ""
        if rest.startswith("install") and site_dir and "--target" not in rest and " -t " not in f" {rest} ":
            os.makedirs(site_dir, exist_ok=True)
            rest = f"{rest} --target {shlex.quote(site_dir)}"
        cmd_str = f"{shlex.quote(sys.executable)} -m pip {rest}".strip()
    _run_streaming_subprocess(cmd_str, cmd.strip(), shell=True)
    if site_dir and site_dir not in sys.path:
        sys.path.insert(0, site_dir)
    importlib.invalidate_caches()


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


def _classify_plot_metadata(fig):
    titles, xlabels, ylabels = [], [], []
    try:
        sup = getattr(fig, "_suptitle", None)
        if sup is not None:
            st = str(sup.get_text() or "").strip()
            if st:
                titles.append(st)
        for ax in fig.get_axes():
            t = str(ax.get_title() or "").strip()
            if t:
                titles.append(t)
            xl = str(ax.get_xlabel() or "").strip()
            if xl and xl not in xlabels:
                xlabels.append(xl)
            yl = str(ax.get_ylabel() or "").strip()
            if yl and yl not in ylabels:
                ylabels.append(yl)
    except Exception:
        pass
    joined = " | ".join(titles + xlabels + ylabels).lower()
    if "confusion" in joined:
        plot_type = "confusion_matrix"
    elif "grad-cam" in joined or "gradcam" in joined or "saliency" in joined or "shap" in joined:
        plot_type = "gradcam_grid"
    elif "roc" in joined or "auc" in joined or "true positive rate" in joined:
        plot_type = "roc_curve"
    elif "epoch" in joined and ("loss" in joined or "acc" in joined):
        plot_type = "learning_curve"
    elif "distribution" in joined or "imbalance" in joined or "class count" in joined:
        plot_type = "class_distribution"
    elif "sample" in joined or "representative" in joined:
        plot_type = "sample_grid"
    elif "comparison" in joined or "benchmark" in joined:
        plot_type = "metric_comparison"
    else:
        plot_type = "figure"

    model_name = ""
    for cand in ("ResNet18", "ResNet50", "Custom CNN", "CustomCNN", "VGG16", "DenseNet", "EfficientNet", "MobileNet"):
        if cand.lower() in joined:
            model_name = "Custom CNN" if cand == "CustomCNN" else cand
            break
    facts_parts = []
    if titles:
        facts_parts.append(f"Title: {titles[0][:120]}")
    if xlabels:
        facts_parts.append(f"X: {xlabels[0][:60]}")
    if ylabels:
        facts_parts.append(f"Y: {ylabels[0][:60]}")
    caption_facts = " | ".join(facts_parts) if facts_parts else f"Plot type: {plot_type}"
    return plot_type, model_name, caption_facts


def _record_artifact_manifest(png_bytes, plot_type, model_name, caption_facts, exec_count):
    art_dir = os.path.join(os.getcwd(), ".ls_artifacts")
    manifest_path = os.path.join(os.getcwd(), "artifacts.json")
    width, height = 0, 0
    if len(png_bytes) >= 24 and png_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        width = int.from_bytes(png_bytes[16:20], "big")
        height = int.from_bytes(png_bytes[20:24], "big")
    try:
        os.makedirs(art_dir, exist_ok=True)
        existing = []
        if os.path.exists(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as mf:
                loaded = json.load(mf)
                if isinstance(loaded, list):
                    existing = loaded
        fig_id = f"fig_{len(existing) + 1}"
        rel_path = os.path.join(".ls_artifacts", f"{fig_id}.png")
        with open(os.path.join(os.getcwd(), rel_path), "wb") as pf:
            pf.write(png_bytes)
        entry = {
            "id": fig_id,
            "file_path": rel_path,
            "execution_count": exec_count,
            "plot_type": plot_type,
            "model_name": model_name,
            "caption_facts": caption_facts,
            "dimensions": {"width": width, "height": height},
        }
        existing.append(entry)
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(existing[-32:], mf, indent=2)
        return entry
    except Exception:
        return {
            "id": "",
            "plot_type": plot_type,
            "model_name": model_name,
            "caption_facts": caption_facts,
            "dimensions": {"width": width, "height": height},
        }


def _collect_matplotlib_figures(exec_count=None):
    outputs = []
    try:
        import matplotlib.pyplot as plt
        fig_nums = list(plt.get_fignums())
        for num in fig_nums:
            fig = plt.figure(num)
            plot_type, model_name, caption_facts = _classify_plot_metadata(fig)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", bbox_inches="tight", dpi=110)
            png_bytes = buf.getvalue()
            b64 = base64.b64encode(png_bytes).decode("ascii")
            art_entry = _record_artifact_manifest(png_bytes, plot_type, model_name, caption_facts, exec_count)
            outputs.append({
                "output_type": "display_data",
                "data": {
                    "image/png": b64,
                    "text/plain": ["<Figure>"]
                },
                "metadata": {"ls_artifact": art_entry}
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


_PROTO_LOCK = threading.Lock()


def _write_proto(payload_dict):
    line = json.dumps(payload_dict) + "\n"
    with _PROTO_LOCK:
        _PROTO_OUT.write(line)
        _PROTO_OUT.flush()


class _StreamEmitter:
    def __init__(self, stream_name: str, req_id, backing_buf: io.StringIO, stream_events: bool):
        self._name = stream_name
        self._req_id = req_id
        self._buf = backing_buf
        self._stream_events = stream_events
        self._buf_lock = threading.Lock()

    def write(self, text):
        if not text:
            return 0
        s = str(text)
        with self._buf_lock:
            self._buf.write(s)
        if self._stream_events:
            try:
                _write_proto({
                    "id": self._req_id,
                    "event": "stream",
                    "name": self._name,
                    "text": s,
                })
            except Exception:
                pass
        return len(s)

    def flush(self):
        pass


def _collapse_carriage_returns(text: str) -> str:
    if not text or "\r" not in text:
        return text
    normalized = text.replace("\r\n", "\n")
    collapsed_lines = []
    for line in normalized.split("\n"):
        if "\r" in line:
            parts = [p for p in line.split("\r") if p]
            collapsed_lines.append(parts[-1] if parts else "")
        else:
            collapsed_lines.append(line)
    return "\n".join(collapsed_lines)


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

    out_text = _collapse_carriage_returns(stdout_buf.getvalue())
    err_text = _collapse_carriage_returns(stderr_buf.getvalue())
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

    fig_outputs = _collect_matplotlib_figures(exec_count=exec_count)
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
    _write_proto(resp)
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
    os.makedirs(COLAB_PIP_CACHE_DIR, exist_ok=True)
    env["PIP_CACHE_DIR"] = COLAB_PIP_CACHE_DIR
    env["PYTHONUNBUFFERED"] = "1"
    env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = os.path.join(work_dir, ".mplconfig")
    os.makedirs(env["MPLCONFIGDIR"], exist_ok=True)
    site_dir = os.path.join(work_dir, ".ls_site_packages")
    os.makedirs(site_dir, exist_ok=True)
    env["LS_SESSION_SITE_PACKAGES"] = site_dir
    env["PYTHONPATH"] = site_dir
    cpu_threads = str(min(4, max(2, os.cpu_count() or 2)))
    env.setdefault("OPENBLAS_NUM_THREADS", cpu_threads)
    env.setdefault("OMP_NUM_THREADS", cpu_threads)
    env.setdefault("MKL_NUM_THREADS", cpu_threads)
    allow_shell = os.getenv("COLAB_ALLOW_SHELL_MAGICS", "false").strip().lower() in ("1", "true", "yes")
    allow_pip = os.getenv("COLAB_ALLOW_PIP_INSTALL", "true").strip().lower() in ("1", "true", "yes")
    env["LS_ALLOW_SHELL_MAGICS"] = "true" if allow_shell else "false"
    env["LS_ALLOW_PIP_INSTALL"] = "true" if allow_pip else "false"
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


_PIP_INSTALL_LINE_RE = re.compile(r"^\s*[%!]pip3?\s+install\b", re.MULTILINE)
_TRAIN_CELL_RE = re.compile(
    r"(?:\.backward\s*\(|optimizer\.step\s*\(|\btrain_model\s*\(|\btrainer\.train\s*\(|\.(?:fit|fit_generator)\s*\()"
)


def _code_has_pip_install(code: str) -> bool:
    """Return True when cell code invokes a %pip or !pip install magic."""
    return bool(_PIP_INSTALL_LINE_RE.search(code or ""))


def _code_has_training_loop(code: str) -> bool:
    """Return True when cell code invokes a deep-learning or ML model training loop."""
    return bool(_TRAIN_CELL_RE.search(code or ""))


def _resolve_cell_timeout(code: str, timeout_sec: int) -> int:
    """Extend the default timeout automatically for pip install and ML training cells."""
    if int(timeout_sec) != DEFAULT_CELL_TIMEOUT_SEC:
        return int(timeout_sec)
    if _code_has_training_loop(code):
        return min(MAX_CELL_TIMEOUT_SEC, max(int(timeout_sec), TRAIN_CELL_TIMEOUT_SEC))
    if _code_has_pip_install(code):
        return min(MAX_CELL_TIMEOUT_SEC, max(int(timeout_sec), PIP_CELL_TIMEOUT_SEC))
    return int(timeout_sec)


def _code_preview(code: str, max_len: int = 120) -> str:
    """Return a compact single-line preview of cell source for logs."""
    first = " ".join((code or "").strip().splitlines()[:2])
    return first[:max_len] + ("..." if len(first) > max_len else "")


def _summarize_error_outputs(outputs: List[Dict[str, Any]]) -> str:
    """Extract a short ename: evalue summary from kernel error outputs."""
    for out in outputs or []:
        if isinstance(out, dict) and out.get("output_type") == "error":
            ename = str(out.get("ename") or "Error")
            evalue = str(out.get("evalue") or "")[:200]
            return f"{ename}: {evalue}" if evalue else ename
    return ""


def _build_kernel_error_payload(
    status: str,
    exec_num: int,
    elapsed_ms: int,
    ename: str,
    evalue: str,
    traceback_line: str,
    *,
    stream_done: bool = False,
) -> Dict[str, Any]:
    """Build a uniform error/timeout result dict for execute and execute_stream."""
    payload: Dict[str, Any] = {
        "status": status,
        "execution_count": exec_num,
        "elapsed_ms": elapsed_ms,
        "outputs": [{
            "output_type": "error",
            "ename": ename,
            "evalue": evalue,
            "traceback": [traceback_line],
        }],
    }
    if stream_done:
        payload["type"] = "done"
    return payload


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
        t0 = time.perf_counter()
        os.makedirs(self.work_dir, exist_ok=True)
        env = _build_kernel_env(self.work_dir)
        self._rx_buf.clear()
        logger.info(
            "[ColabKernel] state=starting session_id=%s work_dir=%s pip_cache=%s",
            self.session_id,
            self.work_dir,
            env.get("PIP_CACHE_DIR", ""),
        )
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
        ready_line = self._readline_with_timeout(10.0)
        elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
        if not ready_line:
            logger.error(
                "[ColabKernel] state=start_failed session_id=%s elapsed_ms=%s reason=handshake_timeout",
                self.session_id,
                elapsed_ms,
            )
            self._kill_locked()
            raise RuntimeError("Python kernel failed to initialize.")
        self.state = "idle"
        self.last_used = time.time()
        logger.info(
            "[ColabKernel] state=started session_id=%s pid=%s elapsed_ms=%s",
            self.session_id,
            self._proc.pid,
            elapsed_ms,
        )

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
            pid = self._proc.pid
            prev_state = self.state
            logger.info(
                "[ColabKernel] state=killing session_id=%s pid=%s prev_state=%s exec_count=%s",
                self.session_id,
                pid,
                prev_state,
                self.execution_count,
            )
            try:
                pgid = os.getpgid(pid)
                os.killpg(pgid, signal.SIGKILL)
            except Exception as exc:
                logger.warning(
                    "[ColabKernel] state=killpg_notice session_id=%s pid=%s error=%s",
                    self.session_id,
                    pid,
                    exc,
                )
            try:
                self._proc.kill()
                self._proc.wait(timeout=3)
            except Exception as exc:
                logger.warning(
                    "[ColabKernel] state=kill_wait_notice session_id=%s pid=%s error=%s",
                    self.session_id,
                    pid,
                    exc,
                )
            self._proc = None
        self.state = "stopped"

    def _begin_request_locked(self, code: str, timeout_sec: int, *, stream: bool) -> tuple:
        self._start_locked()
        self.execution_count += 1
        exec_num = self.execution_count
        self._req_counter += 1
        req_id = self._req_counter
        self.state = "running"
        self.last_used = time.time()
        effective_timeout = _resolve_cell_timeout(code, timeout_sec)
        has_pip = _code_has_pip_install(code)
        logger.info(
            "[ColabKernel] state=exec_start mode=%s session_id=%s exec_count=%s req_id=%s timeout_sec=%s has_pip=%s code_len=%s preview=%r",
            "stream" if stream else "sync",
            self.session_id,
            exec_num,
            req_id,
            effective_timeout,
            has_pip,
            len(code or ""),
            _code_preview(code),
        )
        req_obj: Dict[str, Any] = {
            "id": req_id,
            "code": code or "",
            "execution_count": exec_num,
        }
        if stream:
            req_obj["stream"] = True
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write((json.dumps(req_obj) + "\n").encode("utf-8"))
        self._proc.stdin.flush()
        return exec_num, req_id, effective_timeout

    def _log_exec_done(
        self,
        mode: str,
        exec_num: int,
        status: str,
        elapsed_ms: int,
        outputs: List[Dict[str, Any]],
        stream_chunks: int = 0,
    ) -> None:
        err_summary = _summarize_error_outputs(outputs)
        if status != "ok":
            logger.warning(
                "[ColabKernel] state=exec_done mode=%s session_id=%s exec_count=%s status=%s elapsed_ms=%s outputs=%s stream_chunks=%s error=%s",
                mode,
                self.session_id,
                exec_num,
                status,
                elapsed_ms,
                len(outputs),
                stream_chunks,
                err_summary or "none",
            )
            return
        logger.info(
            "[ColabKernel] state=exec_done mode=%s session_id=%s exec_count=%s status=%s elapsed_ms=%s outputs=%s stream_chunks=%s",
            mode,
            self.session_id,
            exec_num,
            status,
            elapsed_ms,
            len(outputs),
            stream_chunks,
        )

    def _recover_after_timeout_locked(self, req_id: int, grace_sec: float = 3.0) -> bool:
        """Attempt graceful SIGINT before SIGKILL so prior kernel variables survive a timeout."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
                grace_deadline = time.monotonic() + grace_sec
                while time.monotonic() < grace_deadline:
                    remaining = grace_deadline - time.monotonic()
                    line = self._readline_with_timeout(remaining)
                    if not line:
                        break
                    try:
                        msg = json.loads(line)
                    except Exception:
                        break
                    if msg.get("id") == req_id and msg.get("event") != "stream":
                        self.state = "idle"
                        logger.info(
                            "[ColabKernel] state=exec_timeout_graceful_interrupt session_id=%s req_id=%s",
                            self.session_id,
                            req_id,
                        )
                        return True
            except Exception as exc:
                logger.warning(
                    "[ColabKernel] state=graceful_interrupt_failed session_id=%s req_id=%s error=%s",
                    self.session_id,
                    req_id,
                    exc,
                )
        self._kill_locked()
        return False

    def execute(self, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC) -> Dict[str, Any]:
        with self._lock:
            t0 = time.perf_counter()
            try:
                exec_num, req_id, effective_timeout = self._begin_request_locked(code, timeout_sec, stream=False)
            except Exception as write_err:
                elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                logger.exception(
                    "[ColabKernel] state=exec_write_error mode=sync session_id=%s exec_count=%s elapsed_ms=%s error=%s",
                    self.session_id,
                    self.execution_count,
                    elapsed_ms,
                    write_err,
                )
                self._kill_locked()
                return _build_kernel_error_payload(
                    "error", self.execution_count, elapsed_ms,
                    "KernelWriteError", str(write_err), f"KernelWriteError: {write_err}",
                )

            resp_line = self._readline_with_timeout(float(effective_timeout))
            elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
            self.last_used = time.time()
            if not resp_line:
                logger.error(
                    "[ColabKernel] state=exec_timeout mode=sync session_id=%s exec_count=%s timeout_sec=%s elapsed_ms=%s",
                    self.session_id,
                    exec_num,
                    effective_timeout,
                    elapsed_ms,
                )
                preserved = self._recover_after_timeout_locked(req_id)
                suffix = (
                    "Execution was interrupted cleanly; kernel variables were preserved."
                    if preserved
                    else "Kernel was restarted."
                )
                return _build_kernel_error_payload(
                    "timeout", exec_num, elapsed_ms, "TimeoutError",
                    f"Cell execution timed out after {effective_timeout}s. {suffix}",
                    f"TimeoutError: Cell execution exceeded {effective_timeout}s limit.",
                )

            self.state = "idle"
            try:
                resp = json.loads(resp_line)
                status = resp.get("status", "ok")
                outputs = _sanitize_kernel_outputs(resp.get("outputs", []))
                self._log_exec_done("sync", exec_num, status, elapsed_ms, outputs)
                return {
                    "status": status,
                    "execution_count": resp.get("execution_count", exec_num),
                    "elapsed_ms": elapsed_ms,
                    "outputs": outputs,
                }
            except Exception as parse_err:
                logger.warning(
                    "[ColabKernel] state=protocol_error session_id=%s exec_count=%s elapsed_ms=%s error=%s",
                    self.session_id,
                    exec_num,
                    elapsed_ms,
                    parse_err,
                )
                self._kill_locked()
                return _build_kernel_error_payload(
                    "error", exec_num, elapsed_ms,
                    "KernelProtocolError", str(parse_err), f"KernelProtocolError: {parse_err}",
                )

    def _read_stream_line_with_heartbeat(
        self, deadline: float, exec_num: int, t0: float, stream_chunks: int, last_line: str
    ) -> Optional[str]:
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            wait_slice = min(remaining, EXEC_HEARTBEAT_LOG_SEC)
            resp_line = self._readline_with_timeout(wait_slice)
            if resp_line is not None:
                return resp_line
            if self._proc is None or self._proc.poll() is not None:
                return None
            if deadline - time.time() <= 0:
                return None
            logger.info(
                "[ColabKernel] state=exec_heartbeat session_id=%s exec_count=%s elapsed_ms=%s remaining_s=%s stream_chunks=%s last_line=%r",
                self.session_id,
                exec_num,
                max(1, int((time.perf_counter() - t0) * 1000)),
                int(max(0, deadline - time.time())),
                stream_chunks,
                last_line[:120],
            )

    def execute_stream(self, code: str, timeout_sec: int = DEFAULT_CELL_TIMEOUT_SEC):
        """Execute code and yield live stream events followed by a final 'done' payload."""
        with self._lock:
            t0 = time.perf_counter()
            try:
                exec_num, req_id, effective_timeout = self._begin_request_locked(code, timeout_sec, stream=True)
            except Exception as write_err:
                elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                logger.exception(
                    "[ColabKernel] state=exec_write_error mode=stream session_id=%s exec_count=%s elapsed_ms=%s error=%s",
                    self.session_id,
                    self.execution_count,
                    elapsed_ms,
                    write_err,
                )
                self._kill_locked()
                yield _build_kernel_error_payload(
                    "error", self.execution_count, elapsed_ms,
                    "KernelWriteError", str(write_err), f"KernelWriteError: {write_err}", stream_done=True,
                )
                return

            deadline = time.time() + float(effective_timeout)
            stream_chunks = 0
            last_line = ""
            while True:
                resp_line = self._read_stream_line_with_heartbeat(deadline, exec_num, t0, stream_chunks, last_line)
                elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self.last_used = time.time()
                if not resp_line:
                    logger.error(
                        "[ColabKernel] state=exec_timeout mode=stream session_id=%s exec_count=%s timeout_sec=%s elapsed_ms=%s stream_chunks=%s last_line=%r",
                        self.session_id,
                        exec_num,
                        effective_timeout,
                        elapsed_ms,
                        stream_chunks,
                        last_line[:120],
                    )
                    preserved = self._recover_after_timeout_locked(req_id)
                    suffix = (
                        "Execution was interrupted cleanly; kernel variables were preserved."
                        if preserved
                        else "Kernel was restarted."
                    )
                    yield _build_kernel_error_payload(
                        "timeout", exec_num, elapsed_ms, "TimeoutError",
                        f"Cell execution timed out after {effective_timeout}s. {suffix}",
                        f"TimeoutError: Cell execution exceeded {effective_timeout}s limit.", stream_done=True,
                    )
                    return

                try:
                    msg = json.loads(resp_line)
                except Exception as parse_err:
                    logger.warning(
                        "[ColabKernel] state=stream_protocol_error session_id=%s exec_count=%s elapsed_ms=%s error=%s",
                        self.session_id,
                        exec_num,
                        elapsed_ms,
                        parse_err,
                    )
                    self._kill_locked()
                    yield _build_kernel_error_payload(
                        "error", exec_num, elapsed_ms,
                        "KernelProtocolError", str(parse_err), f"KernelProtocolError: {parse_err}", stream_done=True,
                    )
                    return

                if msg.get("id") is not None and msg.get("id") != req_id:
                    continue
                if msg.get("event") == "stream":
                    text = msg.get("text", "")
                    stream_chunks += 1
                    stripped = text.strip()
                    if stripped:
                        last_line = stripped.splitlines()[-1]
                    yield {
                        "type": "stream",
                        "name": msg.get("name", "stdout"),
                        "text": text,
                        "execution_count": exec_num,
                    }
                    continue

                self.state = "idle"
                status = msg.get("status", "ok")
                outputs = _sanitize_kernel_outputs(msg.get("outputs", []))
                self._log_exec_done("stream", exec_num, status, elapsed_ms, outputs, stream_chunks=stream_chunks)
                yield {
                    "type": "done",
                    "status": status,
                    "execution_count": msg.get("execution_count", exec_num),
                    "elapsed_ms": elapsed_ms,
                    "outputs": outputs,
                }
                return

    def interrupt(self) -> bool:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                logger.info(
                    "[ColabKernel] state=interrupting session_id=%s pid=%s exec_count=%s",
                    self.session_id,
                    proc.pid,
                    self.execution_count,
                )
                proc.send_signal(signal.SIGINT)
                return True
            except Exception as exc:
                logger.warning(
                    "[ColabKernel] state=interrupt_failed session_id=%s pid=%s error=%s",
                    self.session_id,
                    proc.pid,
                    exc,
                )
                return False
        logger.info("[ColabKernel] state=interrupt_noop session_id=%s reason=not_running", self.session_id)
        return False

    def restart(self) -> Dict[str, Any]:
        with self._lock:
            logger.info(
                "[ColabKernel] state=restarting session_id=%s prev_exec_count=%s",
                self.session_id,
                self.execution_count,
            )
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
                logger.warning("[ColabKernel] state=reaper_error error=%s", err)

    def _cleanup_idle_locked(self) -> None:
        now = time.time()
        expired = [
            sid for sid, ks in self._sessions.items()
            if ks.state != "running" and (now - ks.last_used) > KERNEL_IDLE_TTL_SEC
        ]
        for sid in expired:
            ks = self._sessions.pop(sid, None)
            if ks:
                logger.info(
                    "[ColabKernel] state=reaping_idle session_id=%s idle_sec=%s",
                    sid,
                    int(now - ks.last_used),
                )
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
                        logger.error(
                            "[ColabKernel] state=capacity_exceeded session_id=%s max_active=%s",
                            session_id,
                            MAX_ACTIVE_KERNELS,
                        )
                        raise RuntimeError("Maximum concurrent notebook kernels reached. Please retry shortly.")
                    evict_sid, evict_ks = idle_candidates[0]
                    logger.info(
                        "[ColabKernel] state=evicting_lru evicted_session_id=%s requested_session_id=%s",
                        evict_sid,
                        session_id,
                    )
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

    def get_session_process_info(self, session_id: str) -> Tuple[Optional[int], str]:
        """Return (alive_kernel_pid, work_dir) for per-notebook resource accounting."""
        with self._guard:
            ks = self._sessions.get(session_id)
        if ks is not None:
            proc = ks._proc
            pid = proc.pid if (proc is not None and proc.poll() is None) else None
            return pid, ks.work_dir
        return None, get_session_work_dir(session_id)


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
    try:
        has_local_files = any(
            n not in _IGNORED_WORKSPACE_ENTRIES
            and not n.startswith(".")
            and os.path.isfile(os.path.join(work_dir, n))
            for n in os.listdir(work_dir)
        )
        if has_local_files:
            return 0
    except Exception:
        pass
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
MAX_WORKSPACE_DOC_PREVIEW_CHARS = 12000
MAX_TOTAL_WORKSPACE_CONTEXT_CHARS = 24000
MAX_VIEWER_TEXT_CHARS = 100000
MAX_DOC_PREVIEW_CACHE_ENTRIES = 128
_PREVIEWABLE_TEXT_EXTENSIONS = frozenset({".py", ".txt", ".md", ".json", ".yaml", ".yml"})
_PREVIEWABLE_DOC_EXTENSIONS = frozenset({".pdf", ".pptx", ".docx"})
_PREVIEWABLE_TABLE_EXTENSIONS = frozenset({".csv", ".tsv", ".xlsx", ".xls"})
_PREVIEWABLE_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
_SCANNED_DOC_NOTICE = (
    "[No selectable text could be extracted from this document — "
    "it may be scanned/image-only or encrypted.]"
)
_DOC_PREVIEW_CACHE: Dict[Tuple[str, int, int, int], Tuple[str, int, bool]] = {}
_DOC_PREVIEW_CACHE_LOCK = threading.Lock()


def _extract_docx_text(raw_bytes: bytes) -> str:
    """Extract paragraph text from a .docx archive using Python stdlib XML parsing."""
    if not raw_bytes:
        return ""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            root = ET.fromstring(zf.read("word/document.xml"))
    except Exception as exc:
        logger.warning("[NotebookContext] state=docx_parse_failed error=%s", exc)
        return ""

    paragraphs: List[str] = []
    for elem in root.iter():
        if elem.tag.endswith("}p") or elem.tag == "p":
            runs = [
                node.text for node in elem.iter()
                if (node.tag.endswith("}t") or node.tag == "t") and node.text
            ]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def _extract_workspace_doc_details(
    filepath: str,
    max_chars: int = MAX_WORKSPACE_DOC_PREVIEW_CHARS,
) -> Optional[Tuple[str, int, bool]]:
    """Extract (text, page_count, has_text_layer) for .pdf/.pptx/.docx with mtime+size caching."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in _PREVIEWABLE_DOC_EXTENSIONS:
        return None
    try:
        stat = os.stat(filepath)
        cache_key = (filepath, stat.st_mtime_ns, stat.st_size, max_chars)
        with _DOC_PREVIEW_CACHE_LOCK:
            cached = _DOC_PREVIEW_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if stat.st_size > MAX_UPLOAD_BYTES:
            return ("", 0, False)
        with open(filepath, "rb") as fh:
            raw_bytes = fh.read(MAX_UPLOAD_BYTES + 1)
    except Exception as exc:
        logger.warning("[NotebookContext] state=doc_read_failed path=%s error=%s", filepath, exc)
        return None

    fname = os.path.basename(filepath)
    page_count = 0
    extracted = ""
    if ext in (".pdf", ".pptx"):
        from backend.slide_parser import format_slides_for_llm, parse_slide_document
        slides = parse_slide_document(raw_bytes, filename=fname)
        page_count = len(slides)
        extracted = format_slides_for_llm(slides, max_chars=max_chars).strip()
    elif ext == ".docx":
        raw_docx = _extract_docx_text(raw_bytes)
        page_count = 1 if raw_docx else 0
        extracted = (
            raw_docx[:max_chars] + "\n... [document truncated]"
            if len(raw_docx) > max_chars
            else raw_docx
        )

    has_text = bool(extracted)
    result = (extracted, page_count, has_text)
    with _DOC_PREVIEW_CACHE_LOCK:
        if len(_DOC_PREVIEW_CACHE) >= MAX_DOC_PREVIEW_CACHE_ENTRIES:
            _DOC_PREVIEW_CACHE.pop(next(iter(_DOC_PREVIEW_CACHE)))
        _DOC_PREVIEW_CACHE[cache_key] = result
    logger.info(
        "[NotebookContext] state=doc_extracted filename=%s pages=%s chars=%s has_text=%s",
        fname, page_count, len(extracted), has_text,
    )
    return result


def _preview_workspace_document_file(
    filepath: str,
    max_chars: int = MAX_WORKSPACE_DOC_PREVIEW_CHARS,
) -> Optional[str]:
    """Return extracted text for .pdf/.pptx/.docx workspace files, or an explicit scanned-doc notice."""
    details = _extract_workspace_doc_details(filepath, max_chars=max_chars)
    if details is None:
        return None
    text, _, has_text = details
    return text if has_text else _SCANNED_DOC_NOTICE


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


def _col_ref_to_index(cell_ref: str) -> int:
    """Convert an Excel cell reference like 'C5' or 'AA2' to a 0-based column index."""
    idx = 0
    for ch in cell_ref:
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
        elif "a" <= ch <= "z":
            idx = idx * 26 + (ord(ch) - ord("a") + 1)
        else:
            break
    return max(0, idx - 1)


def _resolve_xlsx_sheets(zf) -> List[Tuple[str, str]]:
    """Return ordered list of (sheet_name, archive_path) from xl/workbook.xml + rels."""
    import xml.etree.ElementTree as ET

    names_in_zip = set(zf.namelist())
    rel_map: Dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names_in_zip:
        try:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.iter():
                if rel.tag.endswith("}Relationship") or rel.tag == "Relationship":
                    rid = rel.attrib.get("Id", "")
                    target = rel.attrib.get("Target", "").lstrip("/")
                    if rid and target:
                        full_target = target if target.startswith("xl/") else f"xl/{target}"
                        rel_map[rid] = full_target
        except Exception:
            pass

    ordered: List[Tuple[str, str]] = []
    if "xl/workbook.xml" in names_in_zip:
        try:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for idx, sh in enumerate(wb_root.iter()):
                if not (sh.tag.endswith("}sheet") or sh.tag == "sheet"):
                    continue
                sname = sh.attrib.get("name") or f"Sheet {idx + 1}"
                rid = next((v for k, v in sh.attrib.items() if k.endswith("}id") or k == "r:id"), "")
                target = rel_map.get(rid, "")
                if target in names_in_zip:
                    ordered.append((sname, target))
        except Exception:
            pass

    if ordered:
        return ordered
    fallback_paths = sorted(
        n for n in names_in_zip
        if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
    )
    return [(f"Sheet {i + 1}", p) for i, p in enumerate(fallback_paths)]


def _parse_xlsx_sheet_xml(sheet_bytes: bytes, shared_strings: List[str], max_rows: int) -> Dict[str, Any]:
    """Parse one worksheet XML into {columns, rows, total_rows, truncated}."""
    import xml.etree.ElementTree as ET

    sheet_root = ET.fromstring(sheet_bytes)
    raw_rows: List[List[str]] = []
    for row_el in sheet_root.iter():
        if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
            continue
        row_vals: Dict[int, str] = {}
        max_col = -1
        for c_el in row_el:
            if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                continue
            ref = c_el.attrib.get("r", "")
            col_i = _col_ref_to_index(ref) if ref else (max_col + 1)
            max_col = max(max_col, col_i)
            ctype = c_el.attrib.get("t", "")
            val_txt = ""
            if ctype == "inlineStr":
                val_txt = "".join(el.text or "" for el in c_el.iter() if el.tag.endswith("}t") or el.tag == "t")
            else:
                v_el = next((el for el in c_el if el.tag.endswith("}v") or el.tag == "v"), None)
                if v_el is not None and v_el.text is not None:
                    if ctype == "s":
                        try:
                            val_txt = shared_strings[int(v_el.text)]
                        except (ValueError, IndexError):
                            val_txt = v_el.text
                    else:
                        val_txt = v_el.text
            if col_i < 40:
                row_vals[col_i] = val_txt
        if max_col >= 0:
            width = min(max_col + 1, 40)
            raw_rows.append([row_vals.get(i, "") for i in range(width)])

    if not raw_rows:
        return {"columns": [], "rows": [], "total_rows": 0, "truncated": False}
    headers = [str(h or f"Column {i + 1}") for i, h in enumerate(raw_rows[0][:40])]
    data_rows = raw_rows[1:]
    total_rows = len(data_rows)
    padded = [r[:len(headers)] + [""] * max(0, len(headers) - len(r)) for r in data_rows[:max_rows]]
    return {"columns": headers, "rows": padded, "total_rows": total_rows, "truncated": total_rows > len(padded)}


def _read_xlsx_stdlib(filepath: str, max_rows: int = 100) -> Dict[str, Any]:
    """Zero-dependency stdlib .xlsx multi-sheet reader (zipfile + ElementTree) for inline dataset preview."""
    import xml.etree.ElementTree as ET
    import zipfile

    with zipfile.ZipFile(filepath, "r") as zf:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [el.text or "" for el in si.iter() if el.tag.endswith("}t") or el.tag == "t"]
                    shared_strings.append("".join(parts))

        sheet_entries = _resolve_xlsx_sheets(zf)
        if not sheet_entries:
            return {"columns": [], "rows": [], "total_rows": 0, "truncated": False, "sheets": []}

        sheets: List[Dict[str, Any]] = []
        for sname, spath in sheet_entries[:20]:
            parsed = _parse_xlsx_sheet_xml(zf.read(spath), shared_strings, max_rows=max_rows)
            sheets.append({"name": sname, **parsed})

    first = sheets[0]
    return {
        "columns": first["columns"],
        "rows": first["rows"],
        "total_rows": first["total_rows"],
        "truncated": first["truncated"],
        "sheets": sheets,
    }


def _preview_table_file_for_viewer(filepath: str, max_rows: int = 100) -> Dict[str, Any]:
    """Read tabular preview (columns, bounded rows, total_rows) for CSV/TSV/Excel workspace files."""
    ext = os.path.splitext(filepath)[1].lower()
    cap_rows = max(1, min(int(max_rows or 100), 200))
    if ext in (".csv", ".tsv"):
        delimiter = "\t" if ext == ".tsv" else ","
        with open(filepath, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter=delimiter)
            headers = [str(h) for h in next(reader, [])][:40]
            rows: List[List[str]] = []
            total_rows = 0
            for row in reader:
                total_rows += 1
                if len(rows) < cap_rows:
                    rows.append([str(c) for c in row[:40]])
        return {"columns": headers, "rows": rows, "total_rows": total_rows, "truncated": total_rows > len(rows)}

    if ext == ".xlsx":
        try:
            return _read_xlsx_stdlib(filepath, max_rows=cap_rows)
        except Exception as std_err:
            logger.debug("[NotebookContext] state=stdlib_xlsx_fallback error=%s", std_err)

    import pandas as pd
    df = pd.read_excel(filepath)
    total_rows = int(len(df))
    cols = [str(c) for c in list(df.columns)[:40]]
    sliced = df.iloc[:cap_rows, :40].fillna("")
    rows = [[str(v) for v in rec] for rec in sliced.values.tolist()]
    return {"columns": cols, "rows": rows, "total_rows": total_rows, "truncated": total_rows > len(rows)}


def get_workspace_file_preview(
    session_id: str,
    course_name: str,
    filename: str,
    max_rows: int = 100,
) -> Optional[Dict[str, Any]]:
    """Build a structured preview payload for an uploaded workspace file (PDF, doc, note, dataset, image)."""
    work_dir = get_session_work_dir(session_id)
    safe_name, full_path = _resolve_contained_workspace_path(work_dir, filename)
    if not os.path.isfile(full_path):
        restored = get_session_file_bytes(session_id, course_name, safe_name)
        if restored is None or not os.path.isfile(full_path):
            return None

    ext = os.path.splitext(safe_name)[1].lower()
    size_bytes = os.stat(full_path).st_size
    base: Dict[str, Any] = {
        "status": "success",
        "filename": safe_name,
        "extension": ext,
        "size_bytes": size_bytes,
    }
    if ext == ".pdf":
        details = _extract_workspace_doc_details(full_path, max_chars=MAX_VIEWER_TEXT_CHARS)
        text, pages, has_text = details if details is not None else ("", 0, False)
        return {**base, "kind": "pdf", "page_count": pages, "has_text_layer": has_text, "content": text if has_text else _SCANNED_DOC_NOTICE}
    if ext in (".pptx", ".docx"):
        details = _extract_workspace_doc_details(full_path, max_chars=MAX_VIEWER_TEXT_CHARS)
        text, pages, has_text = details if details is not None else ("", 0, False)
        return {**base, "kind": "document", "page_count": pages, "has_text_layer": has_text, "content": text if has_text else _SCANNED_DOC_NOTICE}
    if ext in _PREVIEWABLE_TABLE_EXTENSIONS:
        try:
            tbl = _preview_table_file_for_viewer(full_path, max_rows=max_rows)
            return {**base, "kind": "table", **tbl}
        except Exception as exc:
            logger.warning("[NotebookContext] state=table_preview_failed filename=%s error=%s", safe_name, exc)
            return {**base, "kind": "binary", "content": ""}
    if ext in _PREVIEWABLE_TEXT_EXTENSIONS:
        raw_text = _preview_workspace_text_file(full_path, max_chars=MAX_VIEWER_TEXT_CHARS) or ""
        kind = "markdown" if ext == ".md" else "text"
        return {**base, "kind": kind, "content": raw_text, "truncated": size_bytes > MAX_VIEWER_TEXT_CHARS}
    if ext in _PREVIEWABLE_IMAGE_EXTENSIONS:
        return {**base, "kind": "image"}
    return {**base, "kind": "binary"}


_DATASET_CTX_CACHE_LOCK = threading.Lock()
_DATASET_CTX_CACHE: Dict[str, Tuple[Tuple[Any, ...], str]] = {}


def _workspace_files_fingerprint(work_dir: str, files: List[Dict[str, Any]]) -> Tuple[Any, ...]:
    """Build a fast mtime+size fingerprint for workspace files to safely cache parsed context."""
    fp: List[Tuple[str, int, int]] = []
    for f in files:
        fname = str(f.get("filename") or "")
        size_b = int(f.get("size_bytes") or 0)
        mtime_ns = 0
        try:
            _, full_path = _resolve_contained_workspace_path(work_dir, fname)
            mtime_ns = int(os.stat(full_path).st_mtime_ns)
        except OSError:
            pass
        fp.append((fname, size_b, mtime_ns))
    fp.sort()
    return tuple(fp)


def warm_session_context_async(session_id: str, course_name: str = "") -> None:
    """Pre-warm GCS workspace rehydration and parsed PDF/DOCX/CSV schema context on session open."""
    clean_sid = (session_id or "").strip()
    clean_course = (course_name or "").strip()
    if not clean_sid:
        return

    def _worker() -> None:
        try:
            if clean_course:
                rehydrate_session_files_from_gcs(clean_sid, clean_course)
            get_dataset_schema_context(clean_sid)
            logger.info("[NotebookContext] state=session_warmed session_id=%s course_name=%s", clean_sid, clean_course)
        except Exception as exc:
            logger.debug("[NotebookContext] state=warm_skipped session_id=%s error=%s", clean_sid, exc)

    threading.Thread(target=_worker, daemon=True, name=f"warm-ctx-{clean_sid[:12]}").start()


def get_dataset_schema_context(session_id: str) -> str:
    """Format uploaded workspace files, CSV schemas, helper code, and PDF/DOCX/PPTX documents for Co-Pilot grounding."""
    files = list_session_files(session_id)
    if not files:
        with _DATASET_CTX_CACHE_LOCK:
            _DATASET_CTX_CACHE.pop(session_id, None)
        return ""
    work_dir = get_session_work_dir(session_id)
    fingerprint = _workspace_files_fingerprint(work_dir, files)
    with _DATASET_CTX_CACHE_LOCK:
        cached = _DATASET_CTX_CACHE.get(session_id)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]

    lines = ["Workspace Files, Datasets & Documents Available in Current Working Directory (load/import directly by filename):"]
    content_blocks: List[str] = []
    used_preview_chars = 0
    for f in files:
        fname = f["filename"]
        ext = os.path.splitext(fname)[1].lower()
        desc = f"- `{fname}` ({f['size_bytes']} bytes)"
        if f.get("columns"):
            desc += f" | Columns: {', '.join(f['columns'])}"
        lines.append(desc)
        remaining = MAX_TOTAL_WORKSPACE_CONTEXT_CHARS - used_preview_chars
        if remaining < 200:
            continue
        try:
            _, full_path = _resolve_contained_workspace_path(work_dir, fname)
            if ext == ".xlsx":
                xlsx_info = _read_xlsx_stdlib(full_path, max_rows=3)
                sheets = xlsx_info.get("sheets") or []
                if sheets:
                    sheet_lines = [
                        f"  - Sheet `{sh['name']}` ({sh['total_rows']} rows): Columns: {', '.join(sh['columns'])}"
                        for sh in sheets
                    ]
                    lines.append(
                        f"  Excel Workbook ({len(sheets)} sheet(s) — load all with `pd.read_excel({fname!r}, sheet_name=None)`):\n"
                        + "\n".join(sheet_lines)
                    )
            elif ext in _PREVIEWABLE_DOC_EXTENSIONS:
                doc_text = _preview_workspace_document_file(
                    full_path, max_chars=min(MAX_WORKSPACE_DOC_PREVIEW_CHARS, remaining)
                )
                if doc_text:
                    content_blocks.append(f"#### Workspace Document Content: `{fname}`\n{doc_text}")
                    used_preview_chars += len(doc_text)
            else:
                preview = _preview_workspace_text_file(
                    full_path, max_chars=min(MAX_WORKSPACE_FILE_PREVIEW_CHARS, remaining)
                )
                if preview:
                    lang = "python" if ext == ".py" else ""
                    content_blocks.append(f"#### Helper File Content: `{fname}`\n```{lang}\n{preview}\n```")
                    used_preview_chars += len(preview)
        except Exception as exc:
            logger.warning("[NotebookContext] state=preview_skip session_id=%s filename=%s error=%s", session_id, fname, exc)
            continue
    if content_blocks:
        logger.info(
            "[NotebookContext] state=assembled session_id=%s blocks=%s chars=%s",
            session_id, len(content_blocks), used_preview_chars,
        )
        lines.append("\n" + "\n\n".join(content_blocks))
    assembled = "\n".join(lines)
    with _DATASET_CTX_CACHE_LOCK:
        if len(_DATASET_CTX_CACHE) > 200:
            _DATASET_CTX_CACHE.clear()
        _DATASET_CTX_CACHE[session_id] = (fingerprint, assembled)
    return assembled


_PROBE_KERNEL_MODULES = (
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("scipy", "scipy"),
    ("sklearn", "scikit-learn"),
    ("matplotlib", "matplotlib"),
    ("seaborn", "seaborn"),
    ("plotly", "plotly"),
    ("PIL", "pillow"),
    ("statsmodels", "statsmodels"),
    ("torch", "torch"),
    ("torchvision", "torchvision"),
    ("medmnist", "medmnist"),
    ("torchsummary", "torchsummary"),
    ("skimage", "scikit-image"),
    ("tensorflow", "tensorflow"),
    ("keras", "keras"),
    ("xgboost", "xgboost"),
    ("lightgbm", "lightgbm"),
    ("sympy", "sympy"),
    ("networkx", "networkx"),
    ("cv2", "opencv-python"),
    ("nltk", "nltk"),
)


_RESOURCE_CACHE_LOCK = threading.Lock()
_RESOURCE_CACHE_BY_KEY: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_RESOURCE_CACHE_TTL_SEC = 2.0
_TORCH_CUDA_PROBE_CACHE: Optional[Dict[str, Any]] = None
_PROC_CPU_CACHE: Dict[Tuple[int, float], Any] = {}


def _shorten_gpu_name(raw_name: str) -> str:
    """Shorten verbose NVIDIA GPU names for compact toolbar badges (e.g. 'RTX 4050')."""
    cleaned = re.sub(r"\b(?:NVIDIA|GeForce|Laptop\s+GPU|GPU)\b", "", raw_name or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:24] or "GPU"


def _probe_nvidia_smi() -> Optional[Dict[str, Any]]:
    """Query live NVIDIA GPU stats via nvidia-smi with a short timeout (works on Linux & WSL2)."""
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return None
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 5:
            return None
        name = parts[0]
        vram_used = float(parts[1])
        vram_total = max(1.0, float(parts[2]))
        util_pct = float(parts[3]) if parts[3].replace(".", "", 1).isdigit() else 0.0
        temp_c = float(parts[4]) if parts[4].replace(".", "", 1).isdigit() else None
        return {
            "name": name,
            "short_name": _shorten_gpu_name(name),
            "vram_used_mb": round(vram_used, 1),
            "vram_total_mb": round(vram_total, 1),
            "vram_percent": round((vram_used / vram_total) * 100.0, 1),
            "util_percent": round(util_pct, 1),
            "temperature_c": int(round(temp_c)) if temp_c is not None else None,
        }
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError, OSError) as exc:
        logger.debug("[KernelResources] state=nvidia_smi_unavailable error=%s", exc)
        return None


def _probe_nvidia_pid_vram(target_pids: set[int]) -> Optional[float]:
    """Return total GPU VRAM (MB) consumed by target_pids via nvidia-smi compute apps."""
    if not target_pids:
        return 0.0
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0:
            return None
        total_mb = 0.0
        for line in (proc.stdout or "").splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            try:
                pid = int(parts[0])
                mem_mb = float(parts[1])
            except ValueError:
                continue
            if pid in target_pids:
                total_mb += mem_mb
        return round(total_mb, 1)
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError, OSError):
        return None


def _measure_dir_bytes(path: str, max_entries: int = 5000) -> int:
    """Safely sum file sizes inside a notebook's workspace directory."""
    if not path or not os.path.isdir(path):
        return 0
    total = 0
    seen = 0
    stack = [path]
    while stack and seen < max_entries:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    seen += 1
                    if seen >= max_entries:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _measure_kernel_process_usage(pid: Optional[int], logical_cores: int) -> Tuple[float, float, set[int]]:
    """Return (notebook_cpu_pct, notebook_ram_bytes, process_tree_pids) for a kernel PID."""
    if not pid:
        return 0.0, 0.0, set()
    try:
        import psutil
        root = psutil.Process(pid)
        key = (root.pid, root.create_time())
        cached_root = _PROC_CPU_CACHE.get(key)
        if cached_root is None:
            root.cpu_percent(interval=None)
            _PROC_CPU_CACHE[key] = root
            cached_root = root
        procs = [cached_root]
        try:
            procs.extend(cached_root.children(recursive=True))
        except psutil.Error:
            pass
        pids: set[int] = set()
        rss_bytes = 0
        raw_cpu = 0.0
        for p in procs:
            try:
                pids.add(p.pid)
                rss_bytes += int(p.memory_info().rss)
                raw_cpu += float(p.cpu_percent(interval=None))
            except psutil.Error:
                continue
        norm_cpu = round(min(100.0, raw_cpu / max(1, logical_cores)), 1)
        return norm_cpu, float(rss_bytes), pids
    except Exception as exc:
        logger.debug("[KernelResources] state=proc_probe_failed pid=%s error=%s", pid, exc)
        return 0.0, 0.0, set()


def _probe_torch_cuda(force_refresh: bool = False) -> Dict[str, Any]:
    """Return cached PyTorch version and CUDA availability without failing if torch is absent."""
    global _TORCH_CUDA_PROBE_CACHE
    if _TORCH_CUDA_PROBE_CACHE is not None and not force_refresh:
        return dict(_TORCH_CUDA_PROBE_CACHE)
    info: Dict[str, Any] = {"torch_version": None, "cuda_version": None, "cuda_ready": False}
    try:
        import importlib.util
        if importlib.util.find_spec("torch") is not None:
            import torch
            info["torch_version"] = str(getattr(torch, "__version__", "") or "")
            info["cuda_version"] = str(getattr(getattr(torch, "version", None), "cuda", "") or "") or None
            info["cuda_ready"] = bool(torch.cuda.is_available())
    except Exception as exc:
        logger.warning("[KernelResources] state=torch_probe_failed error=%s", exc)
    _TORCH_CUDA_PROBE_CACHE = dict(info)
    return info


def _detect_kernel_hardware() -> tuple[bool, str]:
    """Detect NVIDIA GPU & CUDA availability across native Linux (/dev/nvidia0) and WSL2 (/dev/dxg)."""
    cuda_vis = os.getenv("CUDA_VISIBLE_DEVICES", "").strip().lower()
    if cuda_vis in ("-1", "none"):
        return False, (
            "Hardware: CPU-only (CUDA disabled via CUDA_VISIBLE_DEVICES). Write device-adaptive deep-learning code "
            "using `device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')`."
        )

    has_dev_node = os.path.exists("/dev/nvidia0") or os.path.exists("/dev/dxg")
    smi = _probe_nvidia_smi() if has_dev_node else None
    torch_info = _probe_torch_cuda() if (has_dev_node or smi) else {"torch_version": None, "cuda_ready": False}

    if torch_info.get("cuda_ready"):
        gpu_suffix = f" ({smi['name']}, {round(smi['vram_total_mb'] / 1024.0, 1)} GB VRAM — CUDA available)" if smi else " (CUDA available)"
        return True, (
            f"Hardware: NVIDIA GPU detected{gpu_suffix}. "
            "Use `device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')`."
        )

    if smi and torch_info.get("torch_version"):
        return False, (
            f"Hardware: {smi['name']} present, but PyTorch ({torch_info['torch_version']}) is CPU-only. "
            "Write device-adaptive deep-learning code so notebooks run cleanly on CPU and scale up when CUDA is enabled: "
            "use `device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')`, "
            "scale epochs cleanly (`epochs = 10 if torch.cuda.is_available() else 5`), and freeze early pretrained CNN layers on CPU."
        )

    return False, (
        "Hardware: CPU-only (no NVIDIA GPU detected). Write device-adaptive deep-learning code so notebooks run fast "
        "both here (CPU) and on GPU (e.g. Google Colab T4): use `device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')`, "
        "scale epochs cleanly (`epochs = 10 if torch.cuda.is_available() else 5`), and for pretrained CNN backbones (e.g. ResNet18) "
        "freeze early layers on CPU (fine-tune final block + classifier head) and avoid removing stride/maxpool downsampling on CPU."
    )


def get_runtime_resources_snapshot(
    session_id: Optional[str] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Return a Colab-style live snapshot of per-notebook CPU, RAM, Disk, and GPU telemetry (cached 2s)."""
    cache_key = (session_id or "__host__").strip() or "__host__"
    now = time.monotonic()
    with _RESOURCE_CACHE_LOCK:
        cached_entry = _RESOURCE_CACHE_BY_KEY.get(cache_key)
        if not force_refresh and cached_entry is not None and (now - cached_entry[0]) < _RESOURCE_CACHE_TTL_SEC:
            return dict(cached_entry[1])

    kernel_pid: Optional[int] = None
    work_dir: Optional[str] = None
    if session_id:
        kernel_pid, work_dir = colab_kernel_manager.get_session_process_info(session_id)

    logical_cores = os.cpu_count() or 1
    physical_cores = None
    host_cpu_pct = 0.0
    host_ram_used_gb = 0.0
    host_ram_total_gb = 0.0
    host_ram_pct = 0.0
    host_disk_free_gb = 0.0
    host_disk_total_gb = 0.0
    host_disk_used_gb = 0.0
    host_disk_pct = 0.0

    try:
        import psutil
        host_cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
        logical_cores = int(psutil.cpu_count(logical=True) or logical_cores)
        physical_cores = psutil.cpu_count(logical=False)
        vm = psutil.virtual_memory()
        host_ram_used_gb = round(vm.used / (1024 ** 3), 2)
        host_ram_total_gb = round(vm.total / (1024 ** 3), 2)
        host_ram_pct = round(float(vm.percent), 1)
        disk_target = work_dir if (work_dir and os.path.exists(work_dir)) else os.getcwd()
        du = psutil.disk_usage(disk_target)
        host_disk_used_gb = round(du.used / (1024 ** 3), 1)
        host_disk_free_gb = round(du.free / (1024 ** 3), 1)
        host_disk_total_gb = round(du.total / (1024 ** 3), 1)
        host_disk_pct = round(float(du.percent), 1)
    except Exception as exc:
        logger.warning("[KernelResources] state=psutil_failed error=%s", exc)

    nb_cpu_pct, nb_ram_bytes, proc_pids = _measure_kernel_process_usage(kernel_pid, logical_cores)
    nb_ram_gb = round(nb_ram_bytes / (1024 ** 3), 2)
    nb_ram_mb = round(nb_ram_bytes / (1024 ** 2), 1)
    nb_ram_pct = round((nb_ram_gb / host_ram_total_gb) * 100.0, 1) if host_ram_total_gb > 0 else 0.0

    nb_disk_bytes = _measure_dir_bytes(work_dir) if work_dir else 0
    nb_disk_mb = round(nb_disk_bytes / (1024 ** 2), 1)
    nb_disk_gb = round(nb_disk_bytes / (1024 ** 3), 3)
    nb_disk_pct = round((nb_disk_gb / host_disk_total_gb) * 100.0, 2) if host_disk_total_gb > 0 else 0.0

    is_notebook_scoped = bool(session_id)
    cpu_info: Dict[str, Any] = {
        "percent": nb_cpu_pct if is_notebook_scoped else host_cpu_pct,
        "host_percent": host_cpu_pct,
        "cores_logical": logical_cores,
        "cores_physical": physical_cores,
    }
    ram_info: Dict[str, Any] = {
        "used_gb": nb_ram_gb if is_notebook_scoped else host_ram_used_gb,
        "used_mb": nb_ram_mb if is_notebook_scoped else round(host_ram_used_gb * 1024, 1),
        "total_gb": host_ram_total_gb,
        "percent": nb_ram_pct if is_notebook_scoped else host_ram_pct,
        "host_used_gb": host_ram_used_gb,
        "host_percent": host_ram_pct,
    }
    disk_info: Dict[str, Any] = {
        "used_gb": nb_disk_gb if is_notebook_scoped else host_disk_used_gb,
        "used_mb": nb_disk_mb if is_notebook_scoped else round(host_disk_used_gb * 1024, 1),
        "free_gb": host_disk_free_gb,
        "total_gb": host_disk_total_gb,
        "percent": nb_disk_pct if is_notebook_scoped else host_disk_pct,
        "host_used_gb": host_disk_used_gb,
        "host_percent": host_disk_pct,
    }

    smi = _probe_nvidia_smi()
    torch_info = _probe_torch_cuda(force_refresh=force_refresh)
    gpu_available = smi is not None
    cuda_ready = bool(torch_info.get("cuda_ready"))
    nb_vram_mb = _probe_nvidia_pid_vram(proc_pids) if (gpu_available and is_notebook_scoped) else None
    effective_vram_mb = (nb_vram_mb if nb_vram_mb is not None else 0.0) if is_notebook_scoped else (smi["vram_used_mb"] if smi else 0.0)
    vram_total_mb = smi["vram_total_mb"] if smi else 0.0
    effective_vram_pct = round((effective_vram_mb / vram_total_mb) * 100.0, 1) if vram_total_mb > 0 else 0.0

    gpu_info: Dict[str, Any] = {
        "available": gpu_available,
        "cuda_ready": cuda_ready,
        "name": smi["name"] if smi else None,
        "short_name": smi["short_name"] if smi else None,
        "vram_used_mb": effective_vram_mb,
        "host_vram_used_mb": smi["vram_used_mb"] if smi else 0.0,
        "vram_total_mb": vram_total_mb,
        "vram_percent": effective_vram_pct,
        "util_percent": smi["util_percent"] if smi else 0.0,
        "temperature_c": smi["temperature_c"] if smi else None,
        "torch_version": torch_info.get("torch_version"),
        "cuda_version": torch_info.get("cuda_version"),
    }

    if gpu_available and cuda_ready:
        accel_label = f"{gpu_info['short_name']} · CUDA"
    elif gpu_available:
        accel_label = f"{gpu_info['short_name']} (CPU torch)"
    else:
        accel_label = "CPU"

    snapshot: Dict[str, Any] = {
        "scope": "notebook" if is_notebook_scoped else "host",
        "kernel_pid": kernel_pid,
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "accelerator_label": accel_label,
        "cpu": cpu_info,
        "ram": ram_info,
        "disk": disk_info,
        "gpu": gpu_info,
    }
    with _RESOURCE_CACHE_LOCK:
        _RESOURCE_CACHE_BY_KEY[cache_key] = (time.monotonic(), dict(snapshot))
    return snapshot


def get_kernel_environment_context() -> str:
    """Describe live Python kernel sandbox constraints, hardware, and installed scientific packages."""
    import importlib.util

    installed: List[str] = []
    missing: List[str] = []
    for mod_name, pkg_label in _PROBE_KERNEL_MODULES:
        try:
            spec = importlib.util.find_spec(mod_name)
        except Exception:
            spec = None
        if spec is not None:
            installed.append(pkg_label)
        else:
            missing.append(pkg_label)

    _, hardware_rule = _detect_kernel_hardware()
    allow_shell = os.getenv("COLAB_ALLOW_SHELL_MAGICS", "false").strip().lower() in ("1", "true", "yes")
    allow_pip = os.getenv("COLAB_ALLOW_PIP_INSTALL", "true").strip().lower() in ("1", "true", "yes")
    if allow_shell:
        shell_rule = "Shell magics (`!cmd`, `%pip`) are enabled."
        pkg_rule = (
            "Prefer already-installed packages when equivalent; if a task explicitly requires an uninstalled PyPI package "
            "(e.g. `torch`, `xgboost`), install it first with `%pip install -q <package>` before importing it."
        )
    elif allow_pip:
        shell_rule = (
            "Safe `%pip install <package>` / `!pip install <package>` is ENABLED (installed into the isolated session directory). "
            "Arbitrary shell commands (`!ls`, `!rm`, `%%bash`, etc.) are DISABLED by sandbox policy."
        )
        pkg_rule = (
            "Prefer already-installed packages when equivalent; if a task explicitly requires an uninstalled PyPI package "
            "(e.g. `torch`, `xgboost`), install it first with `%pip install -q <package>` before importing it."
        )
    else:
        shell_rule = "Shell magics (`!cmd`, `%%bash`, `%pip`, `!pip`) are DISABLED by sandbox policy and raise PermissionError—NEVER emit them."
        pkg_rule = (
            "If a task references an uninstalled ML framework (e.g. torch/tensorflow/keras/xgboost), "
            "implement the solution using installed packages (e.g. `scikit-learn`, `numpy`, `scipy`)."
        )
    return (
        "KERNEL SANDBOX & INSTALLED PACKAGES:\n"
        f"- {hardware_rule}\n"
        f"- {shell_rule}\n"
        f"- Installed scientific/ML packages: {', '.join(installed) if installed else 'Python stdlib only'}.\n"
        f"- NOT currently preinstalled: {', '.join(missing) if missing else 'none'}.\n"
        f"- {pkg_rule}"
    )
