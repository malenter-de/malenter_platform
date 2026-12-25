"""Unit tests for the sandbox JSON codec, ``bwrap`` argv builder and runner guards."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

import pytest

from malenter import sandbox
from malenter._sandbox_codec import CodecError, dumps_typed, loads_typed
from malenter.intake import IntakeError
from malenter.sandbox import (
    SandboxError,
    SandboxLimits,
    SandboxUnavailableError,
    build_bwrap_command,
    run_command_in_sandbox,
    run_reader_in_sandbox,
)

pytestmark = pytest.mark.unit


@dataclass(frozen=True)
class _Alpha:
    code: str
    count: int


@dataclass(frozen=True)
class _Beta:
    number: int
    amount: Decimal | None
    tags: set[int]


@dataclass(frozen=True)
class _SamplePayload:
    kind: Literal["plan", "accounts"]
    ref_date: date
    items: tuple[_Alpha, ...]
    by_row: dict[int, _Beta]
    last: _Alpha | _Beta | None = None


def test_typed_json_codec_round_trips_nested_dataclasses_and_rejects_bad_data() -> None:
    sample = _SamplePayload(
        kind="plan",
        ref_date=date(2025, 12, 31),
        items=(_Alpha(code="1.1.1", count=3),),
        by_row={
            10: _Beta(number=10, amount=Decimal("1234.50"), tags={1, 2}),
            20: _Beta(number=20, amount=None, tags=set()),
        },
        last=_Beta(number=20, amount=Decimal("-0.01"), tags={4}),
    )
    encoded = dumps_typed(sample)
    # Plain JSON only — never pickle/marshal.
    parsed = json.loads(encoded)
    assert parsed["by_row"]["10"]["amount"] == "1234.50"
    assert loads_typed(encoded, _SamplePayload) == sample

    # Reject unknown field
    bad_extra = json.loads(encoded)
    bad_extra["injected"] = True
    with pytest.raises(CodecError, match="unexpected field"):
        loads_typed(json.dumps(bad_extra), _SamplePayload)

    # Reject invalid Literal
    bad_lit = json.loads(encoded)
    bad_lit["kind"] = "bogus"
    with pytest.raises(CodecError, match="Literal"):
        loads_typed(json.dumps(bad_lit), _SamplePayload)

    # Reject bool masquerading as int
    bad_bool = json.loads(encoded)
    bad_bool["items"][0]["count"] = True
    with pytest.raises(CodecError, match="expected int"):
        loads_typed(json.dumps(bad_bool), _SamplePayload)

    # Reject non-finite Decimal
    bad_dec = json.loads(encoded)
    bad_dec["by_row"]["10"]["amount"] = "NaN"
    with pytest.raises(CodecError, match="finite"):
        loads_typed(json.dumps(bad_dec), _SamplePayload)

    # Reject malformed JSON
    with pytest.raises(CodecError, match="Invalid JSON"):
        loads_typed("{not json", _SamplePayload)

    # F9: huge integer (>4,300 digits) and deeply nested JSON raise CodecError, never bare ValueError/RecursionError.
    with pytest.raises(CodecError, match="Invalid JSON"):
        loads_typed("9" * 5000, int)
    with pytest.raises(CodecError, match="Invalid JSON"):
        loads_typed("[" * 200000, list[int])


def test_build_bwrap_command_isolates_network_env_home_tmp_and_single_input(tmp_path: Path) -> None:
    secret_sibling = tmp_path / "other_secret.txt"
    secret_sibling.write_text("do not mount", encoding="utf-8")
    target = tmp_path / "sample.csv"
    target.write_text("a;b\n1;2\n", encoding="utf-8")

    cmd, sandbox_input = build_bwrap_command(
        target,
        [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
        bwrap_path="/usr/bin/bwrap",
    )

    assert sandbox_input == "/input/sample.csv"
    assert cmd[0] == "/usr/bin/bwrap"
    for required_flag in (
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-pid",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
    ):
        assert required_flag in cmd

    # Check read-only mounts and tmpfs mounts
    ro_pairs = [(cmd[i + 1], cmd[i + 2]) for i in range(len(cmd) - 2) if cmd[i] == "--ro-bind"]
    tmpfs_targets = [cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i] == "--tmpfs"]
    assert ("/usr", "/usr") in ro_pairs
    assert (str(target.resolve()), "/input/sample.csv") in ro_pairs
    assert "/tmp" in tmpfs_targets
    assert "/sandbox-home" in tmpfs_targets
    # Neither the input's parent directory nor the user's real HOME is bound.
    assert all(src != str(tmp_path.resolve()) for src, _dst in ro_pairs)
    assert all(src != str(Path.home().resolve()) for src, _dst in ro_pairs)
    # Database URL never appears in argv.
    assert not any("MALENTER_DATABASE_URL" in part for part in cmd)


def test_build_bwrap_command_bounds_tmpfs_size(tmp_path: Path) -> None:
    target = tmp_path / "sample.csv"
    target.write_text("a;b\n1;2\n", encoding="utf-8")

    cmd, _sandbox_input = build_bwrap_command(
        target,
        [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
        bwrap_path="/usr/bin/bwrap",
    )

    tmpfs_indices = [i for i, token in enumerate(cmd) if token == "--tmpfs"]
    assert len(tmpfs_indices) >= 2
    for idx in tmpfs_indices:
        assert idx >= 2 and cmd[idx - 2] == "--size", (
            f"--tmpfs {cmd[idx + 1]} must be preceded immediately by --size <bytes>"
        )
        assert int(cmd[idx - 1]) > 0


def test_n3_build_bwrap_command_bounds_dev_shm_and_remounts_dev_and_root_ro(tmp_path: Path) -> None:
    """N3: /dev/shm is capped at 1 MiB, /dev is remounted read-only, and / is remounted read-only last."""
    target = tmp_path / "sample.csv"
    target.write_text("a;b\n1;2\n", encoding="utf-8")

    cmd, _sandbox_input = build_bwrap_command(
        target,
        [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
        bwrap_path="/usr/bin/bwrap",
    )

    dev_idx = cmd.index("--dev")
    assert cmd[dev_idx : dev_idx + 8] == [
        "--dev",
        "/dev",
        "--size",
        "1048576",
        "--tmpfs",
        "/dev/shm",
        "--remount-ro",
        "/dev",
    ]
    sep_idx = cmd.index("--")
    assert cmd[sep_idx - 2 : sep_idx] == ["--remount-ro", "/"]
    last_ro_bind_idx = max(i for i, token in enumerate(cmd) if token == "--ro-bind")
    assert sep_idx - 2 > last_ro_bind_idx


def test_build_bwrap_command_never_binds_home_when_on_sys_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "sample.csv"
    target.write_text("a;b\n1;2\n", encoding="utf-8")
    home_resolved = Path.home().resolve()
    monkeypatch.setattr(sys, "path", [str(Path.home()), str(home_resolved.parent), *sys.path])

    cmd, _sandbox_input = build_bwrap_command(
        target,
        [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
        bwrap_path="/usr/bin/bwrap",
    )

    ro_pairs = [(cmd[i + 1], cmd[i + 2]) for i in range(len(cmd) - 2) if cmd[i] == "--ro-bind"]
    for src, _dst in ro_pairs:
        src_path = Path(src).resolve()
        assert src_path != home_resolved
        assert not home_resolved.is_relative_to(src_path)


def test_l5_build_bwrap_command_never_binds_home_or_dot_local_via_pyvenv_cfg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L5: pyvenv.cfg ``home = ~/bin`` or ``home = ~/.local/bin`` must never bind $HOME or ~/.local."""
    fake_home = tmp_path / "home"
    (fake_home / ".ssh").mkdir(parents=True)
    (fake_home / "bin").mkdir()
    (fake_home / ".local" / "bin").mkdir(parents=True)
    dot_local_resolved = (fake_home / ".local").resolve()
    home_resolved = fake_home.resolve()

    target = tmp_path / "sample.csv"
    target.write_text("a;b\n1;2\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: fake_home))

    for label, home_bin in (
        ("home_bin", fake_home / "bin"),
        ("dot_local_bin", fake_home / ".local" / "bin"),
    ):
        venv = tmp_path / f"venv_{label}"
        venv.mkdir()
        (venv / "pyvenv.cfg").write_text(f"home = {home_bin}\n", encoding="utf-8")
        monkeypatch.setattr(sys, "prefix", str(venv))

        cmd, _sandbox_input = build_bwrap_command(
            target,
            [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
            bwrap_path="/usr/bin/bwrap",
        )
        ro_pairs = [(cmd[i + 1], cmd[i + 2]) for i in range(len(cmd) - 2) if cmd[i] == "--ro-bind"]
        for src, _dst in ro_pairs:
            src_path = Path(src).resolve()
            assert src_path != home_resolved, f"{label} bound $HOME: {ro_pairs}"
            assert not home_resolved.is_relative_to(src_path), f"{label} bound ancestor of $HOME"
            assert src_path != dot_local_resolved, f"{label} bound ~/.local: {ro_pairs}"


def test_sandbox_prints_exception_reason_to_stderr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import hashlib

    from malenter.intake import IntakeException

    bad_pdf = tmp_path / "excepted.pdf"
    content = b"%PDF-1.7\n1 0 obj << /JavaScript (alert(1)) >> endobj\n%%EOF\n"
    bad_pdf.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    exc = IntakeException(sha256=digest, reason="Reviewed municipal form")

    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: "/usr/bin/bwrap")
    monkeypatch.setattr(sandbox, "_run_bounded", lambda *_a, **_kw: (0, b'"ok"', b""))

    assert run_reader_in_sandbox(bad_pdf, "builtins:str", str, kind="pdf", exceptions=[exc]) == "ok"
    err = capsys.readouterr().err
    assert "excepted.pdf" in err
    assert "Reviewed municipal form" in err

    assert (
        run_command_in_sandbox(
            bad_pdf, ["cat", sandbox.SANDBOX_INPUT_PLACEHOLDER], kind="pdf", exceptions=[exc]
        )
        == b'"ok"'
    )
    err2 = capsys.readouterr().err
    assert "excepted.pdf" in err2
    assert "Reviewed municipal form" in err2


def test_no_silent_fallback_when_bwrap_missing_or_cannot_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    csv_file = tmp_path / "data.csv"
    csv_file.write_text("a;b\n1;2\n", encoding="utf-8")

    # Missing bwrap binary -> SandboxUnavailableError with install instructions naming the file.
    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: None)
    with pytest.raises(SandboxUnavailableError, match=r"data\.csv.*bubblewrap"):
        run_reader_in_sandbox(csv_file, "builtins:str", str, kind="csv")

    with pytest.raises(SandboxUnavailableError, match=r"data\.csv.*bubblewrap"):
        run_command_in_sandbox(csv_file, ["cat", sandbox.SANDBOX_INPUT_PLACEHOLDER], kind="csv")

    # Present bwrap that cannot start a namespace -> SandboxUnavailableError, never silent fallback.
    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: "/usr/bin/bwrap")
    monkeypatch.setattr(
        sandbox,
        "_run_bounded",
        lambda *_a, **_kw: (
            1,
            b"",
            b"bwrap: Creating new namespace failed: Function not implemented\n",
        ),
    )
    with pytest.raises(SandboxUnavailableError, match=r"data\.csv.*Creating new namespace failed"):
        run_reader_in_sandbox(csv_file, "builtins:str", str, kind="csv")


def test_intake_check_runs_before_bwrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad_pdf = tmp_path / "not_a_pdf.pdf"
    bad_pdf.write_text("plain text, not pdf", encoding="utf-8")
    # Even if bwrap is absent, parent preflight refuses wrong leading bytes first.
    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: None)
    with pytest.raises(IntakeError, match=r"not_a_pdf\.pdf.*does not match \.pdf"):
        run_reader_in_sandbox(bad_pdf, "builtins:str", str, kind="pdf")


def test_n2_deep_intake_runs_inside_sandbox_worker_not_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N2: parent checks only size/magic/SHA-256; deep PDF/XLSX inspection runs inside the worker."""
    js_pdf = tmp_path / "has_js.pdf"
    js_pdf.write_bytes(
        b"%PDF-1.7\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (x) >> >> endobj\n"
        b"xref\n0 2\n0000000000 65535 f \n0000000009 00000 n \n"
        b"trailer << /Size 2 /Root 1 0 R >>\nstartxref\n90\n%%EOF\n"
    )
    # With bwrap absent, parent preflight accepts %PDF- and tries to start bwrap (never parses in parent).
    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: None)
    with pytest.raises(SandboxUnavailableError, match=r"has_js\.pdf.*bubblewrap"):
        run_reader_in_sandbox(js_pdf, "builtins:str", str, kind="pdf")

    # With the real worker running without bwrap, ONE sandbox start catches IntakeError cleanly.
    starts = 0
    real_run = sandbox._run_bounded

    def _counting_run(*args: object, **kwargs: object) -> tuple[int, bytes, bytes]:
        nonlocal starts
        starts += 1
        return real_run(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "bwrap")
    monkeypatch.setattr(
        sandbox,
        "build_bwrap_command",
        lambda path, inner, **_kw: (list(inner), str(path.resolve())),
    )
    monkeypatch.setattr(sandbox, "_run_bounded", _counting_run)

    with pytest.raises(IntakeError, match=r"has_js\.pdf.*JavaScript"):
        run_reader_in_sandbox(js_pdf, "builtins:str", str, kind="pdf")
    assert starts == 1

    starts = 0
    with pytest.raises(IntakeError, match=r"has_js\.pdf.*JavaScript"):
        run_command_in_sandbox(js_pdf, ["cat", sandbox.SANDBOX_INPUT_PLACEHOLDER], kind="pdf")
    assert starts == 1


def test_bounded_runner_enforces_output_limit_timeout_and_memory_limit(tmp_path: Path) -> None:
    fake_mod = tmp_path / "fake_limits_reader.py"
    fake_mod.write_text(
        "from pathlib import Path\n"
        "import time\n"
        "def endless_output(_path: Path) -> str:\n"
        "    while True:\n"
        "        print('X' * 10000, flush=True)\n"
        "def endless_sleep(_path: Path) -> str:\n"
        "    time.sleep(30)\n"
        "    return 'done'\n"
        "def endless_memory(_path: Path) -> str:\n"
        "    chunks = []\n"
        "    while True:\n"
        "        chunks.append(bytearray(16 * 1024 * 1024))\n",
        encoding="utf-8",
    )
    dummy = tmp_path / "input.csv"
    dummy.write_text("a;b\n1;2\n", encoding="utf-8")
    worker_argv = [sys.executable, "-I", "-m", "malenter._sandbox_worker"]

    # Output size limit
    req_out = json.dumps(
        {
            "mode": "reader",
            "target": "fake_limits_reader:endless_output",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 10,
                "max_fsize_bytes": 1024 * 1024,
            },
        }
    ).encode("utf-8")
    with pytest.raises(SandboxError, match=r"input\.csv.*output size limit"):
        sandbox._run_bounded(
            worker_argv,
            stdin_bytes=req_out,
            input_name=dummy.name,
            limits=SandboxLimits(timeout_seconds=5.0, max_output_bytes=32 * 1024),
        )

    # Wall-clock timeout
    req_time = json.dumps(
        {
            "mode": "reader",
            "target": "fake_limits_reader:endless_sleep",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 10,
                "max_fsize_bytes": 1024 * 1024,
            },
        }
    ).encode("utf-8")
    with pytest.raises(SandboxError, match=r"input\.csv.*timed out"):
        sandbox._run_bounded(
            worker_argv,
            stdin_bytes=req_time,
            input_name=dummy.name,
            limits=SandboxLimits(timeout_seconds=0.3, max_output_bytes=1024 * 1024),
        )

    # Memory limit via RLIMIT_AS
    req_mem = json.dumps(
        {
            "mode": "reader",
            "target": "fake_limits_reader:endless_memory",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 128 * 1024 * 1024,
                "cpu_seconds": 10,
                "max_fsize_bytes": 1024 * 1024,
            },
        }
    ).encode("utf-8")
    rc, _stdout, stderr = sandbox._run_bounded(
        worker_argv,
        stdin_bytes=req_mem,
        input_name=dummy.name,
        limits=SandboxLimits(timeout_seconds=5.0, max_output_bytes=1024 * 1024),
    )
    assert rc != 0
    if rc == sandbox.READER_ERROR_EXIT_CODE:
        assert "MemoryError" in stderr.decode("utf-8", errors="replace")


def test_bounded_runner_blocks_fork_and_enforces_cpu_and_fsize_limits(tmp_path: Path) -> None:
    fake_mod = tmp_path / "fake_rlimits_reader.py"
    fake_mod.write_text(
        "import os\n"
        "import resource\n"
        "from pathlib import Path\n"
        "def try_fork(_path: Path) -> str:\n"
        "    pid = os.fork()\n"
        "    if pid == 0:\n"
        "        os._exit(0)\n"
        "    os.waitpid(pid, 0)\n"
        "    return 'forked'\n"
        "def read_rlimits(_path: Path) -> dict[str, list[int]]:\n"
        "    return {\n"
        "        'cpu': list(resource.getrlimit(resource.RLIMIT_CPU)),\n"
        "        'fsize': list(resource.getrlimit(resource.RLIMIT_FSIZE)),\n"
        "        'nproc': list(resource.getrlimit(resource.RLIMIT_NPROC)),\n"
        "    }\n"
        "def big_file(path: Path) -> str:\n"
        "    out = path.parent / 'too_big.bin'\n"
        "    with out.open('wb') as handle:\n"
        "        handle.write(b'x' * (2 * 1024 * 1024))\n"
        "    return 'wrote'\n",
        encoding="utf-8",
    )
    dummy = tmp_path / "input.csv"
    dummy.write_text("a;b\n1;2\n", encoding="utf-8")
    worker_argv = [sys.executable, "-I", "-m", "malenter._sandbox_worker"]

    # F4: RLIMIT_NPROC=(0,0) blocks child process creation via fork.
    req_fork = json.dumps(
        {
            "mode": "reader",
            "target": "fake_rlimits_reader:try_fork",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 10,
                "max_fsize_bytes": 1024 * 1024,
            },
        }
    ).encode("utf-8")
    rc_fork, _stdout_fork, stderr_fork = sandbox._run_bounded(
        worker_argv,
        stdin_bytes=req_fork,
        input_name=dummy.name,
        limits=SandboxLimits(timeout_seconds=5.0, max_output_bytes=1024 * 1024),
    )
    assert rc_fork == sandbox.READER_ERROR_EXIT_CODE
    assert "BlockingIOError" in stderr_fork.decode("utf-8", errors="replace")

    # F4/F7: RLIMIT_CPU, RLIMIT_FSIZE and RLIMIT_NPROC are applied before the reader runs.
    req_check = json.dumps(
        {
            "mode": "reader",
            "target": "fake_rlimits_reader:read_rlimits",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 7,
                "max_fsize_bytes": 512 * 1024,
            },
        }
    ).encode("utf-8")
    rc_chk, stdout_chk, _stderr_chk = sandbox._run_bounded(
        worker_argv,
        stdin_bytes=req_check,
        input_name=dummy.name,
        limits=SandboxLimits(timeout_seconds=5.0, max_output_bytes=1024 * 1024),
    )
    assert rc_chk == 0
    applied = json.loads(stdout_chk)
    assert applied["cpu"] == [7, 7]
    assert applied["fsize"] == [512 * 1024, 512 * 1024]
    assert applied["nproc"] == [0, 0]

    # F7: RLIMIT_FSIZE refuses writes past max_fsize_bytes.
    req_fsize = json.dumps(
        {
            "mode": "reader",
            "target": "fake_rlimits_reader:big_file",
            "input_path": str(dummy),
            "extra_sys_path": [str(tmp_path)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 10,
                "max_fsize_bytes": 512 * 1024,
            },
        }
    ).encode("utf-8")
    rc_fsize, _stdout_fsize, stderr_fsize = sandbox._run_bounded(
        worker_argv,
        stdin_bytes=req_fsize,
        input_name=dummy.name,
        limits=SandboxLimits(timeout_seconds=5.0, max_output_bytes=1024 * 1024),
    )
    assert rc_fsize == sandbox.READER_ERROR_EXIT_CODE
    assert "OSError" in stderr_fsize.decode("utf-8", errors="replace")
