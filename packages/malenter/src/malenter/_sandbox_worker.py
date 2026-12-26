"""Worker entry point executed inside the ``bwrap`` sandbox.

Invoked as ``python -I -m malenter._sandbox_worker``. Reads one JSON request
from ``stdin``, applies OS memory, CPU and file-size resource limits via
:mod:`resource` before importing any reader, forbids new processes and threads
before the input file is touched, and then either runs the requested Python
reader (emitting typed JSON on ``stdout``) or ``exec``s an external
read-only tool such as ``pdftotext``.
"""

from __future__ import annotations

import gc
import importlib
import json
import os
import resource
import sys
from pathlib import Path
from typing import Any

from malenter._sandbox_codec import dumps_typed
from malenter.intake import check_file_contents

READER_ERROR_EXIT_CODE = 42


def _set_limit(res: int, limit_value: int, *, allow_zero: bool = False) -> None:
    if limit_value < 0 or (limit_value == 0 and not allow_zero):
        return
    _soft, hard = resource.getrlimit(res)
    capped = limit_value if hard == resource.RLIM_INFINITY else min(limit_value, hard)
    resource.setrlimit(res, (capped, capped))


def _apply_limits(limits: dict[str, Any]) -> None:
    memory_bytes = int(limits.get("memory_bytes", 0))
    cpu_seconds = int(limits.get("cpu_seconds", 0))
    max_fsize_bytes = int(limits.get("max_fsize_bytes", 0))
    if memory_bytes > 0:
        _set_limit(resource.RLIMIT_AS, memory_bytes)
    if cpu_seconds > 0:
        _set_limit(resource.RLIMIT_CPU, cpu_seconds)
    if max_fsize_bytes > 0:
        _set_limit(resource.RLIMIT_FSIZE, max_fsize_bytes)


def _forbid_new_processes(limits: dict[str, Any]) -> None:
    """Allow no further process or thread, so the memory limit binds the whole sandbox.

    Called after the reader's own package is imported, because a library such as
    Polars starts its threads at import, and before a byte of the input is read.
    """
    max_procs = limits.get("max_procs")
    _set_limit(
        resource.RLIMIT_NPROC,
        int(max_procs) if max_procs is not None else 0,
        allow_zero=True,
    )


def _resolve_target(target: str) -> Any:
    module_name, sep, attr_name = target.partition(":")
    if not sep or not module_name or not attr_name:
        msg = f"Invalid reader target {target!r}; expected 'module:callable'"
        raise ValueError(msg)
    module = importlib.import_module(module_name)
    obj: Any = module
    for part in attr_name.split("."):
        obj = getattr(obj, part)
    return obj


def _emit_error(exc: BaseException) -> int:
    message = str(exc)
    if isinstance(exc, MemoryError) and not message:
        message = "sandbox memory limit exceeded"
    envelope = {
        "error_class": f"{type(exc).__module__}:{type(exc).__qualname__}",
        "message": message,
    }
    sys.stderr.write(json.dumps(envelope))
    sys.stderr.flush()
    return READER_ERROR_EXIT_CODE


def _run_intake_if_requested(request: dict[str, Any], input_path: Path) -> None:
    if request.get("skip_intake"):
        return
    intake_kind = request.get("intake_kind")
    if isinstance(intake_kind, str) and intake_kind:
        intake_name = request.get("intake_name")
        check_file_contents(
            input_path,
            kind=intake_kind,
            display_name=str(intake_name) if intake_name else input_path.name,
        )


def main() -> int:
    """Execute one sandboxed intake check, reader, or command request from ``stdin``."""
    raw_request = sys.stdin.read()
    request = json.loads(raw_request)
    mode = request.get("mode")
    limits = request.get("limits") or {}

    extra_paths = request.get("extra_sys_path") or []
    for entry in extra_paths:
        if isinstance(entry, str) and entry not in sys.path:
            sys.path.insert(0, entry)

    _apply_limits(limits)

    if mode == "check":
        input_path = Path(str(request["input_path"]))
        _forbid_new_processes(limits)
        try:
            _run_intake_if_requested(request, input_path)
        except Exception as exc:
            return _emit_error(exc)
        return 0

    if mode == "exec":
        argv = request.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            sys.stderr.write("error: exec mode requires non-empty string argv\n")
            return 2
        _forbid_new_processes(limits)
        raw_input = request.get("input_path")
        if isinstance(raw_input, str) and raw_input:
            try:
                _run_intake_if_requested(request, Path(raw_input))
            except Exception as exc:
                return _emit_error(exc)
        os.execvp(argv[0], argv)

    if mode != "reader":
        sys.stderr.write(f"error: unknown sandbox worker mode {mode!r}\n")
        return 2

    target = str(request["target"])
    input_path = Path(str(request["input_path"]))
    kwargs = request.get("kwargs") or {}

    result: Any = None
    try:
        reader_fn = _resolve_target(target)
        _forbid_new_processes(limits)
        _run_intake_if_requested(request, input_path)
        result = reader_fn(input_path, **kwargs)
        encoded = dumps_typed(result)
        result = None
    except Exception as exc:
        result = None
        if isinstance(exc, MemoryError):
            gc.collect()
        return _emit_error(exc)

    sys.stdout.write(encoded)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
