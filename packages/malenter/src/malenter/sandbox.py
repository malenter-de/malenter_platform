"""Run downloaded-file checks and readers inside a ``bwrap`` (bubblewrap) sandbox.

Every call runs :func:`malenter.intake.preflight_file` in the parent (size,
leading bytes, SHA-256 and reviewed exceptions — no unpacking or parsing), then
starts a single Bubblewrap sandbox with:

- no network (``--unshare-net``), plus isolated PID/IPC/UTS namespaces and
  ``--die-with-parent`` / ``--new-session``;
- an empty environment (``--clearenv``; the database URL never enters);
- an empty home directory (``--size``-bounded ``--tmpfs /sandbox-home``);
- ``/usr``, the Python interpreter, and installed packages read-only;
- **only** the one input file bound read-only at ``/input/<filename>``;
- ``--size``-bounded memory-backed tmpfs mounts (``/tmp``, ``/sandbox-home``,
  ``/dev/shm``) with ``--remount-ro /dev`` and ``--remount-ro /``;
- explicit limits for memory (``RLIMIT_AS``), process count (``RLIMIT_NPROC=0``,
  applied after importing the reader module and before touching the input), CPU
  time (``RLIMIT_CPU``), wall-clock timeout, per-file writes (``RLIMIT_FSIZE``)
  and stdout output size.

Inside the worker, :func:`malenter.intake.check_file_contents` validates the
file's structure before the reader or ``pdftotext`` opens it. Results come back
as UTF-8 JSON and are validated strictly against the reader's declared Python
type via :mod:`malenter._sandbox_codec` (never ``pickle``, ``marshal`` or
``eval``). There is no silent fallback: if ``bwrap`` is missing or cannot
create a sandbox namespace, :class:`SandboxUnavailableError` is raised with
installation instructions.
"""

from __future__ import annotations

import json
import os
import selectors
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from malenter._sandbox_codec import CodecError, loads_typed
from malenter._sandbox_worker import READER_ERROR_EXIT_CODE
from malenter.intake import IntakeError, IntakeException, IntakeResult, preflight_file

SANDBOX_INPUT_PLACEHOLDER = "__MALENTER_SANDBOX_INPUT__"
_SANDBOX_HOME = "/sandbox-home"
_MAX_STDERR_BYTES = 256 * 1024
_SYSTEM_DIRS = ("/lib", "/lib64", "/bin", "/sbin")


class SandboxError(RuntimeError):
    """Raised when a sandboxed reader times out, is killed, or returns invalid output."""


class SandboxUnavailableError(SandboxError):
    """Raised when ``bwrap`` is missing or cannot start a sandbox namespace."""


@dataclass(frozen=True)
class SandboxLimits:
    """Resource limits enforced on every sandboxed reader invocation."""

    memory_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB virtual address space (single process)
    cpu_seconds: int = 900  # 15 min processor time (full 700+ page budget plans need ~6 min)
    timeout_seconds: float = 900.0  # 15 min wall-clock timeout
    max_output_bytes: int = 128 * 1024 * 1024  # 128 MiB stdout JSON/text cap
    max_fsize_bytes: int = 64 * 1024 * 1024  # 64 MiB per-file write cap (RLIMIT_FSIZE)
    max_tmpfs_bytes: int = 64 * 1024 * 1024  # 64 MiB total tmpfs cap for /tmp (--size)
    max_home_tmpfs_bytes: int = 4 * 1024 * 1024  # 4 MiB total tmpfs cap for /sandbox-home (--size)
    max_shm_bytes: int = 1 * 1024 * 1024  # 1 MiB total tmpfs cap for /dev/shm (--size)
    max_procs: int = 0  # RLIMIT_NPROC (0, 0): forbid child processes and extra threads


DEFAULT_LIMITS = SandboxLimits()


def _install_hint() -> str:
    return (
        "Install bubblewrap with 'sudo dnf install bubblewrap' (Fedora) or "
        "'sudo apt install bubblewrap' (Debian/Ubuntu) and ensure unprivileged "
        "user namespaces are enabled."
    )


def _safe_input_name(path: Path) -> str:
    name = path.name.replace("/", "_").replace("\x00", "")
    if not name or name in (".", ".."):
        return "input"
    return name


def _collect_python_ro_binds(
    extra_ro_binds: Sequence[Path] = (),
) -> list[tuple[Path, Path]]:
    """Collect deduplicated ``(host_src, sandbox_dst)`` read-only mounts for Python & packages.

    Mounts only the interpreter, the active virtual environment and package
    source directories — never ``$HOME``, the repository root, ``instances/``
    or directories holding input files.
    """
    binds: list[tuple[Path, Path]] = []
    seen_dsts: set[str] = set()

    def add_bind(src: Path, dst: Path | None = None) -> None:
        resolved_src = src.resolve()
        if not resolved_src.exists():
            return
        target_dst = dst if dst is not None else src
        if not target_dst.is_absolute():
            target_dst = resolved_src
        dst_str = str(target_dst)
        # Skip paths already inside /usr (bound read-only wholesale).
        if dst_str == "/usr" or dst_str.startswith("/usr/"):
            return
        if dst_str in seen_dsts:
            return
        seen_dsts.add(dst_str)
        binds.append((resolved_src, target_dst))

    base_prefix = Path(sys.base_prefix)
    resolved_base = base_prefix.resolve()
    add_bind(resolved_base, resolved_base)
    if str(base_prefix) != str(resolved_base):
        add_bind(resolved_base, base_prefix)

    # Handle uv/venv symlinked interpreter prefixes (e.g. /home -> /var/home or minor-version links).
    exe_path = Path(sys.executable)
    if exe_path.is_symlink():
        raw_link = exe_path.readlink()
        if not raw_link.is_absolute():
            raw_link = exe_path.parent / raw_link
        link_prefix = raw_link.parent.parent
        if link_prefix.resolve() == resolved_base:
            add_bind(resolved_base, link_prefix)
        # Walk one more symlink level if the prefix directory itself is a symlink.
        if link_prefix.is_symlink():
            nested = link_prefix.readlink()
            if not nested.is_absolute():
                nested = link_prefix.parent / nested
            if nested.resolve() == resolved_base:
                add_bind(resolved_base, nested)

    prefix = Path(sys.prefix)
    resolved_prefix = prefix.resolve()
    add_bind(resolved_prefix, resolved_prefix)
    if str(prefix) != str(resolved_prefix):
        add_bind(resolved_prefix, prefix)

    # Parse pyvenv.cfg `home = ...` so Python finds its stdlib at startup,
    # while never mounting $HOME, an ancestor of $HOME, or ~/.local.
    try:
        home_resolved: Path | None = Path.home().resolve()
    except RuntimeError:
        home_resolved = None
    dot_local_resolved: Path | None = (
        (home_resolved / ".local").resolve() if home_resolved is not None else None
    )

    def _is_unsafe_mount_root(resolved: Path) -> bool:
        if resolved in (Path("/"), Path("/tmp"), Path("/var/tmp")):
            return True
        if home_resolved is not None and (
            resolved == home_resolved or home_resolved.is_relative_to(resolved)
        ):
            return True
        return dot_local_resolved is not None and resolved == dot_local_resolved

    pyvenv_cfg = resolved_prefix / "pyvenv.cfg"
    if pyvenv_cfg.is_file():
        for line in pyvenv_cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == "home":
                home_bin = Path(val.strip())
                home_root = home_bin.parent
                if home_root.exists():
                    resolved_root = home_root.resolve()
                    if not _is_unsafe_mount_root(resolved_root):
                        add_bind(resolved_root, home_root)
                break

    # Mount editable package source directories referenced on sys.path (skip cwd, /tmp, $HOME, ~/.local).
    cwd_resolved = Path.cwd().resolve()
    for raw_entry in sys.path:
        if not raw_entry:
            continue
        entry = Path(raw_entry)
        if not entry.is_dir():
            continue
        resolved = entry.resolve()
        if resolved == cwd_resolved or _is_unsafe_mount_root(resolved):
            continue
        if resolved in (resolved_prefix, resolved_base):
            continue
        # Already covered by prefix or base_prefix mount.
        if resolved.is_relative_to(resolved_prefix) or resolved.is_relative_to(resolved_base):
            continue
        add_bind(resolved, entry if entry.is_absolute() else resolved)

    for extra in extra_ro_binds:
        if extra.exists():
            resolved = extra.resolve()
            add_bind(resolved, resolved)

    return binds


def build_bwrap_command(
    input_path: Path,
    inner_command: Sequence[str],
    *,
    bwrap_path: str = "bwrap",
    extra_ro_binds: Sequence[Path] = (),
    limits: SandboxLimits = DEFAULT_LIMITS,
) -> tuple[list[str], str]:
    """Construct the ``bwrap`` command line and sandbox input path for one file."""
    resolved_input = input_path.resolve()
    sandbox_input = f"/input/{_safe_input_name(input_path)}"

    cmd: list[str] = [
        bwrap_path,
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-pid",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--setenv",
        "HOME",
        _SANDBOX_HOME,
        "--setenv",
        "TMPDIR",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "LC_ALL",
        "C.UTF-8",
        "--setenv",
        "PYTHONNOUSERSITE",
        "1",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--ro-bind",
        "/usr",
        "/usr",
    ]

    for sys_dir in _SYSTEM_DIRS:
        p = Path(sys_dir)
        if p.is_symlink():
            cmd.extend(["--symlink", str(p.readlink()), sys_dir])
        elif p.is_dir():
            cmd.extend(["--ro-bind", sys_dir, sys_dir])

    ld_cache = Path("/etc/ld.so.cache")
    if ld_cache.is_file():
        cmd.extend(["--ro-bind", str(ld_cache), str(ld_cache)])

    cmd.extend(
        [
            "--dev",
            "/dev",
            "--size",
            str(limits.max_shm_bytes),
            "--tmpfs",
            "/dev/shm",
            "--remount-ro",
            "/dev",
            "--proc",
            "/proc",
            "--size",
            str(limits.max_tmpfs_bytes),
            "--tmpfs",
            "/tmp",
            "--size",
            str(limits.max_home_tmpfs_bytes),
            "--tmpfs",
            _SANDBOX_HOME,
            "--chdir",
            "/tmp",
        ]
    )

    for src, dst in _collect_python_ro_binds(extra_ro_binds=extra_ro_binds):
        cmd.extend(["--ro-bind", str(src), str(dst)])

    cmd.extend(["--ro-bind", str(resolved_input), sandbox_input, "--remount-ro", "/"])
    cmd.append("--")
    cmd.extend(inner_command)
    return cmd, sandbox_input


def _find_bwrap() -> str | None:
    return shutil.which("bwrap") or shutil.which("bwrap", path="/usr/bin:/bin")


@cache
def bwrap_available() -> tuple[bool, str]:
    """Probe whether ``bwrap`` is installed and allowed to create namespaces here."""
    bwrap = _find_bwrap()
    if bwrap is None:
        return False, "bwrap executable not found on PATH"
    probe_cmd = [bwrap, "--unshare-net", "--ro-bind", "/usr", "/usr"]
    for sys_dir in _SYSTEM_DIRS:
        p = Path(sys_dir)
        if p.is_symlink():
            probe_cmd.extend(["--symlink", str(p.readlink()), sys_dir])
        elif p.is_dir():
            probe_cmd.extend(["--ro-bind", sys_dir, sys_dir])
    probe_cmd.extend(["--", "/bin/true"])
    try:
        proc = subprocess.run(
            probe_cmd,
            env={},
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except OSError as exc:
        return False, str(exc)
    except subprocess.TimeoutExpired:
        return False, "bwrap probe timed out"
    if proc.returncode == 0:
        return True, ""
    detail = proc.stderr.strip() or f"exit code {proc.returncode}"
    return False, detail


def _require_bwrap(input_name: str) -> str:
    bwrap = _find_bwrap()
    if bwrap is None:
        msg = (
            f"{input_name}: cannot run sandboxed reader because 'bwrap' (bubblewrap) "
            f"is not installed. {_install_hint()}"
        )
        raise SandboxUnavailableError(msg)
    return bwrap


def _run_bounded(
    argv: Sequence[str],
    *,
    stdin_bytes: bytes,
    input_name: str,
    limits: SandboxLimits,
) -> tuple[int, bytes, bytes]:
    """Run ``argv`` with an empty host environment, wall-clock deadline and output cap."""
    try:
        proc = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={},
        )
    except FileNotFoundError as exc:
        msg = f"{input_name}: cannot start 'bwrap' (bubblewrap is not installed). {_install_hint()}"
        raise SandboxUnavailableError(msg) from exc
    except OSError as exc:
        msg = f"{input_name}: failed to start sandboxed reader: {exc}"
        raise SandboxError(msg) from exc

    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    deadline = time.monotonic() + limits.timeout_seconds

    selector = selectors.DefaultSelector()
    try:
        os.set_blocking(proc.stdin.fileno(), False)
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)

        stdin_view = memoryview(stdin_bytes)
        stdin_offset = 0
        if stdin_bytes:
            selector.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
        else:
            proc.stdin.close()

        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")

        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                proc.wait()
                msg = f"{input_name}: sandboxed reader timed out after {limits.timeout_seconds:g}s"
                raise SandboxError(msg)

            events = selector.select(timeout=min(remaining, 0.25))
            for key, _mask in events:
                tag = key.data
                if tag == "stdin":
                    try:
                        written = os.write(proc.stdin.fileno(), stdin_view[stdin_offset:])
                        stdin_offset += written
                    except BrokenPipeError:
                        selector.unregister(proc.stdin)
                        proc.stdin.close()
                        continue
                    except BlockingIOError:
                        continue
                    if stdin_offset >= len(stdin_bytes):
                        selector.unregister(proc.stdin)
                        proc.stdin.close()
                elif tag == "stdout":
                    try:
                        chunk = os.read(proc.stdout.fileno(), 65536)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(proc.stdout)
                        proc.stdout.close()
                    else:
                        stdout_buf.extend(chunk)
                        if len(stdout_buf) > limits.max_output_bytes:
                            proc.kill()
                            proc.wait()
                            msg = (
                                f"{input_name}: sandboxed reader exceeded output size limit "
                                f"({limits.max_output_bytes} bytes)"
                            )
                            raise SandboxError(msg)
                elif tag == "stderr":
                    try:
                        chunk = os.read(proc.stderr.fileno(), 65536)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(proc.stderr)
                        proc.stderr.close()
                    elif len(stderr_buf) < _MAX_STDERR_BYTES:
                        room = _MAX_STDERR_BYTES - len(stderr_buf)
                        stderr_buf.extend(chunk[:room])

        remaining = max(0.0, deadline - time.monotonic())
        try:
            returncode = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            msg = f"{input_name}: sandboxed reader timed out after {limits.timeout_seconds:g}s"
            raise SandboxError(msg) from exc
    finally:
        selector.close()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if not stream.closed:
                stream.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    return returncode, bytes(stdout_buf), bytes(stderr_buf)


def _check_bwrap_startup_failure(stderr_text: str, *, input_name: str) -> None:
    stripped = stderr_text.strip()
    if stripped.startswith("bwrap:") or "\nbwrap:" in stripped:
        msg = f"{input_name}: 'bwrap' could not start a sandbox ({stripped}). {_install_hint()}"
        raise SandboxUnavailableError(msg)


def _reraise_domain_error(
    stderr_bytes: bytes,
    *,
    input_name: str,
    error_types: Sequence[type[BaseException]],
) -> None:
    try:
        envelope = json.loads(stderr_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        envelope = None

    if isinstance(envelope, dict):
        err_class_name = str(envelope.get("error_class", ""))
        message = str(envelope.get("message", ""))
        for allowed_cls in error_types:
            expected_name = f"{allowed_cls.__module__}:{allowed_cls.__qualname__}"
            if err_class_name == expected_name:
                raise allowed_cls(message)
        # Match subclasses by qualname/module if the exact class is a subclass of an allowed type.
        for allowed_cls in error_types:
            for sub in allowed_cls.__subclasses__():
                sub_name = f"{sub.__module__}:{sub.__qualname__}"
                if err_class_name == sub_name:
                    raise sub(message)
        msg = f"{input_name}: sandboxed reader failed ({err_class_name}): {message}"
        raise SandboxError(msg)

    detail = stderr_bytes.decode("utf-8", errors="replace").strip()
    msg = f"{input_name}: sandboxed reader failed: {detail}"
    raise SandboxError(msg)


def _log_intake_exception(intake_result: IntakeResult) -> None:
    if intake_result.excepted_reason is not None:
        sys.stderr.write(
            f"note: intake exception applied for {intake_result.path.name} "
            f"({intake_result.sha256[:12]}): {intake_result.excepted_reason}\n"
        )


def _ending_signal(returncode: int) -> int | None:
    """The signal that ended the sandbox: its own, or its child's, which ``bwrap`` reports as 128 + n."""
    if returncode < 0:
        return -returncode
    return returncode - 128 if returncode > 128 else None


def check_file_in_sandbox(
    path: Path,
    *,
    kind: str | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
    limits: SandboxLimits = DEFAULT_LIMITS,
) -> IntakeResult:
    """Run parent preflight and execute the structural intake check inside ``bwrap``."""
    intake_result = preflight_file(path, kind=kind, exceptions=exceptions)
    _log_intake_exception(intake_result)
    if intake_result.excepted_reason is not None:
        return intake_result

    bwrap = _require_bwrap(path.name)
    inner_cmd = [sys.executable, "-I", "-m", "malenter._sandbox_worker"]
    bwrap_cmd, sandbox_input = build_bwrap_command(
        path,
        inner_cmd,
        bwrap_path=bwrap,
        limits=limits,
    )
    request = {
        "mode": "check",
        "input_path": sandbox_input,
        "intake_kind": intake_result.kind,
        "intake_name": path.name,
        "skip_intake": False,
        "limits": {
            "memory_bytes": limits.memory_bytes,
            "cpu_seconds": limits.cpu_seconds,
            "max_fsize_bytes": limits.max_fsize_bytes,
            "max_procs": limits.max_procs,
        },
    }
    stdin_bytes = json.dumps(request, separators=(",", ":")).encode("utf-8")
    returncode, _stdout_bytes, stderr_bytes = _run_bounded(
        bwrap_cmd,
        stdin_bytes=stdin_bytes,
        input_name=path.name,
        limits=limits,
    )

    if returncode == READER_ERROR_EXIT_CODE:
        _reraise_domain_error(stderr_bytes, input_name=path.name, error_types=(IntakeError,))

    if (ending_signal := _ending_signal(returncode)) is not None:
        msg = f"{path.name}: sandboxed intake check was killed by signal {ending_signal}"
        raise SandboxError(msg)

    if returncode != 0:
        stderr_text = stderr_bytes.decode("utf-8", errors="replace")
        _check_bwrap_startup_failure(stderr_text, input_name=path.name)
        detail = stderr_text.strip() or f"exit code {returncode}"
        msg = f"{path.name}: sandboxed intake check exited with code {returncode}: {detail}"
        raise SandboxError(msg)

    return intake_result


def run_reader_in_sandbox[T](
    path: Path,
    target: str,
    return_type: type[T] | Any,
    *,
    kind: str | None = None,
    kwargs: Mapping[str, Any] | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
    error_types: Sequence[type[BaseException]] = (),
    limits: SandboxLimits = DEFAULT_LIMITS,
    extra_ro_binds: Sequence[Path] = (),
) -> T:
    """Preflight ``path`` in the parent, then run intake and ``target`` inside ``bwrap``.

    The parent runs only :func:`malenter.intake.preflight_file` (size, leading
    magic bytes, SHA-256 exception lookup). The sandboxed worker then runs
    :func:`malenter.intake.check_file_contents` and ``target`` in one
    ``bwrap`` invocation.

    Args:
        path: Local path to the downloaded file to read.
        target: Dotted reader entry point ``"package.module:callable"``.
        return_type: Declared return type validated against the returned JSON.
        kind: Optional expected file kind passed to :func:`malenter.intake.preflight_file`
            and :func:`malenter.intake.check_file_contents`.
        kwargs: Optional JSON-serializable keyword arguments for ``target``.
        exceptions: Reviewed instance SHA-256 intake exceptions.
        error_types: Expected reader domain exception classes to re-raise cleanly
            if the reader rejects malformed file content.
        limits: Resource limits (memory, CPU, wall timeout, output size, tmp write cap).
        extra_ro_binds: Additional read-only directories for test-only fake readers.

    Returns:
        The validated object reconstructed from the sandboxed reader's JSON output.

    Raises:
        IntakeError: If ``path`` fails the pre-read structural intake check.
        SandboxUnavailableError: If ``bwrap`` is missing or cannot start.
        SandboxError: If the reader times out, is killed, exceeds output/memory limits,
            or emits invalid JSON.
    """
    intake_result = preflight_file(path, kind=kind, exceptions=exceptions)
    _log_intake_exception(intake_result)
    bwrap = _require_bwrap(path.name)

    inner_cmd = [sys.executable, "-I", "-m", "malenter._sandbox_worker"]
    bwrap_cmd, sandbox_input = build_bwrap_command(
        path,
        inner_cmd,
        bwrap_path=bwrap,
        extra_ro_binds=extra_ro_binds,
        limits=limits,
    )
    request = {
        "mode": "reader",
        "target": target,
        "input_path": sandbox_input,
        "intake_kind": intake_result.kind,
        "intake_name": path.name,
        "skip_intake": intake_result.excepted_reason is not None,
        "kwargs": dict(kwargs) if kwargs else {},
        "extra_sys_path": [str(p.resolve()) for p in extra_ro_binds if p.is_dir()],
        "limits": {
            "memory_bytes": limits.memory_bytes,
            "cpu_seconds": limits.cpu_seconds,
            "max_fsize_bytes": limits.max_fsize_bytes,
            "max_procs": limits.max_procs,
        },
    }
    stdin_bytes = json.dumps(request, separators=(",", ":")).encode("utf-8")

    returncode, stdout_bytes, stderr_bytes = _run_bounded(
        bwrap_cmd,
        stdin_bytes=stdin_bytes,
        input_name=path.name,
        limits=limits,
    )

    if returncode == READER_ERROR_EXIT_CODE:
        _reraise_domain_error(
            stderr_bytes, input_name=path.name, error_types=(IntakeError, *error_types)
        )

    if (ending_signal := _ending_signal(returncode)) is not None:
        msg = f"{path.name}: sandboxed reader was killed by signal {ending_signal}"
        raise SandboxError(msg)

    if returncode != 0:
        stderr_text = stderr_bytes.decode("utf-8", errors="replace")
        _check_bwrap_startup_failure(stderr_text, input_name=path.name)
        detail = stderr_text.strip() or f"exit code {returncode}"
        msg = f"{path.name}: sandboxed reader exited with code {returncode}: {detail}"
        raise SandboxError(msg)

    try:
        return loads_typed(stdout_bytes, return_type)
    except CodecError as exc:
        msg = f"{path.name}: sandboxed reader output failed type validation: {exc}"
        raise SandboxError(msg) from exc


def run_command_in_sandbox(
    path: Path,
    command_template: Sequence[str],
    *,
    kind: str | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
    limits: SandboxLimits = DEFAULT_LIMITS,
) -> bytes:
    """Preflight ``path`` in the parent, then run intake and an external tool inside ``bwrap``.

    The parent runs only :func:`malenter.intake.preflight_file`; the worker
    runs :func:`malenter.intake.check_file_contents` before executing the
    command. Every occurrence of :data:`SANDBOX_INPUT_PLACEHOLDER` in
    ``command_template`` is replaced by the read-only ``/input/<filename>``
    mount inside the sandbox. The tool executes under the same ``bwrap``
    isolation and ``RLIMIT_AS`` / ``RLIMIT_CPU`` / ``RLIMIT_FSIZE`` / output
    caps as Python readers.
    """
    intake_result = preflight_file(path, kind=kind, exceptions=exceptions)
    _log_intake_exception(intake_result)
    bwrap = _require_bwrap(path.name)

    inner_cmd = [sys.executable, "-I", "-m", "malenter._sandbox_worker"]
    bwrap_cmd, sandbox_input = build_bwrap_command(
        path,
        inner_cmd,
        bwrap_path=bwrap,
        limits=limits,
    )
    resolved_argv = [
        sandbox_input if token == SANDBOX_INPUT_PLACEHOLDER else token for token in command_template
    ]
    request = {
        "mode": "exec",
        "input_path": sandbox_input,
        "intake_kind": intake_result.kind,
        "intake_name": path.name,
        "skip_intake": intake_result.excepted_reason is not None,
        "argv": resolved_argv,
        "limits": {
            "memory_bytes": limits.memory_bytes,
            "cpu_seconds": limits.cpu_seconds,
            "max_fsize_bytes": limits.max_fsize_bytes,
            "max_procs": limits.max_procs,
        },
    }
    stdin_bytes = json.dumps(request, separators=(",", ":")).encode("utf-8")

    returncode, stdout_bytes, stderr_bytes = _run_bounded(
        bwrap_cmd,
        stdin_bytes=stdin_bytes,
        input_name=path.name,
        limits=limits,
    )

    if returncode == READER_ERROR_EXIT_CODE:
        _reraise_domain_error(stderr_bytes, input_name=path.name, error_types=(IntakeError,))

    if (ending_signal := _ending_signal(returncode)) is not None:
        msg = f"{path.name}: sandboxed command {resolved_argv[0]!r} was killed by signal {ending_signal}"
        raise SandboxError(msg)

    if returncode != 0:
        stderr_text = stderr_bytes.decode("utf-8", errors="replace")
        _check_bwrap_startup_failure(stderr_text, input_name=path.name)
        detail = stderr_text.strip() or f"exit code {returncode}"
        msg = f"{path.name}: sandboxed command {resolved_argv[0]!r} exited with code {returncode}: {detail}"
        raise SandboxError(msg)

    return stdout_bytes
