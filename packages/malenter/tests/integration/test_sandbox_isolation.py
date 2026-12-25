"""Integration tests proving real ``bwrap`` isolation with a hostile fake reader.

Skipped automatically with the diagnostic reason when the current environment
(such as a nested sandbox or restricted container) forbids creating user
namespaces via ``bwrap``.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from malenter import sandbox
from malenter.sandbox import (
    SandboxError,
    SandboxLimits,
    bwrap_available,
    run_reader_in_sandbox,
)

# Several sandbox starts per test; five seconds are too short on a busy machine.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def _write_hostile_reader_module(directory: Path) -> Path:
    mod_path = directory / "hostile_reader.py"
    mod_path.write_text(
        "from __future__ import annotations\n"
        "import os\n"
        "import socket\n"
        "from pathlib import Path\n"
        "\n"
        "def probe_sandbox(path: Path, *, real_home: str, sibling_path: str) -> dict[str, object]:\n"
        "    # 1. Input file is readable\n"
        "    content = path.read_text(encoding='utf-8')\n"
        "\n"
        "    # 2. Network must fail\n"
        "    net_failed = False\n"
        "    try:\n"
        "        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
        "        try:\n"
        "            sock.connect(('1.1.1.1', 53))\n"
        "            sock.send(b'ping')\n"
        "        finally:\n"
        "            sock.close()\n"
        "    except OSError:\n"
        "        net_failed = True\n"
        "\n"
        "    # 3. ~/.ssh and real home must not be accessible\n"
        "    ssh_in_home = (Path.home() / '.ssh').exists()\n"
        "    ssh_in_real_home = (Path(real_home) / '.ssh').exists()\n"
        "    sibling_visible = Path(sibling_path).exists()\n"
        "\n"
        "    # 4. Environment must not carry host secrets or database URL\n"
        "    has_db_url = 'MALENTER_DATABASE_URL' in os.environ\n"
        "    has_secret = 'HOSTILE_TEST_SECRET' in os.environ\n"
        "\n"
        "    return {\n"
        "        'content': content,\n"
        "        'net_failed': net_failed,\n"
        "        'ssh_in_home': ssh_in_home,\n"
        "        'ssh_in_real_home': ssh_in_real_home,\n"
        "        'sibling_visible': sibling_visible,\n"
        "        'has_db_url': has_db_url,\n"
        "        'has_secret': has_secret,\n"
        "    }\n"
        "\n"
        "def endless_output(_path: Path) -> str:\n"
        "    while True:\n"
        "        print('A' * 16384, flush=True)\n"
        "\n"
        "def endless_memory(_path: Path) -> str:\n"
        "    blocks = []\n"
        "    while True:\n"
        "        blocks.append(bytearray(16 * 1024 * 1024))\n"
        "\n"
        "def endless_cpu(_path: Path) -> str:\n"
        "    x = 0\n"
        "    while True:\n"
        "        x += 1\n"
        "\n"
        "def big_single_file(_path: Path) -> str:\n"
        "    with open('/tmp/big.bin', 'wb') as handle:\n"
        "        handle.write(b'x' * (2 * 1024 * 1024))\n"
        "    return 'wrote'\n"
        "\n"
        "def many_tmp_files(_path: Path, *, target_dir: str = '/tmp', chunk_bytes: int = 16 * 1024 * 1024, count: int = 6) -> str:\n"
        "    for i in range(count):\n"
        "        target = f'{target_dir.rstrip(\"/\")}/f{i}.bin'\n"
        "        with open(target, 'wb') as handle:\n"
        "            handle.write(b'x' * chunk_bytes)\n"
        "    return 'wrote'\n"
        "\n"
        "def fork_attempt(_path: Path) -> str:\n"
        "    pid = os.fork()\n"
        "    if pid == 0:\n"
        "        os._exit(0)\n"
        "    os.waitpid(pid, 0)\n"
        "    return 'forked'\n",
        encoding="utf-8",
    )
    return directory


def test_bwrap_blocks_network_ssh_sibling_and_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _require_bwrap()
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_hostile_reader_module(reader_dir)

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    input_file = data_dir / "allowed.csv"
    input_file.write_text("col\n42\n", encoding="utf-8")
    sibling_file = data_dir / "forbidden_sibling.csv"
    sibling_file.write_text("secret\n", encoding="utf-8")

    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://secret@localhost/db")
    monkeypatch.setenv("HOSTILE_TEST_SECRET", "top-secret-token")

    result = run_reader_in_sandbox(
        input_file,
        "hostile_reader:probe_sandbox",
        dict[str, object],
        kind="csv",
        kwargs={
            "real_home": str(Path.home().resolve()),
            "sibling_path": str(sibling_file.resolve()),
        },
        extra_ro_binds=(reader_dir,),
    )
    assert result["content"] == "col\n42\n"
    assert result["net_failed"] is True
    assert result["ssh_in_home"] is False
    assert result["ssh_in_real_home"] is False
    assert result["sibling_visible"] is False
    assert result["has_db_url"] is False
    assert result["has_secret"] is False


def test_bwrap_kills_endless_output_and_endless_memory(tmp_path: Path) -> None:
    _require_bwrap()
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_hostile_reader_module(reader_dir)

    input_file = tmp_path / "input.csv"
    input_file.write_text("a;b\n1;2\n", encoding="utf-8")

    with pytest.raises(SandboxError, match=r"input\.csv.*output size limit"):
        run_reader_in_sandbox(
            input_file,
            "hostile_reader:endless_output",
            str,
            kind="csv",
            limits=SandboxLimits(timeout_seconds=10.0, max_output_bytes=32 * 1024),
            extra_ro_binds=(reader_dir,),
        )

    started_mem = time.monotonic()
    with pytest.raises(SandboxError, match=r"input\.csv.*(MemoryError|killed by signal)"):
        run_reader_in_sandbox(
            input_file,
            "hostile_reader:endless_memory",
            str,
            kind="csv",
            limits=SandboxLimits(
                memory_bytes=128 * 1024 * 1024,
                cpu_seconds=10,
                timeout_seconds=10.0,
            ),
            extra_ro_binds=(reader_dir,),
        )
    assert time.monotonic() - started_mem < 8.0

    started_cpu = time.monotonic()
    with pytest.raises(SandboxError, match=r"input\.csv.*killed by signal"):
        run_reader_in_sandbox(
            input_file,
            "hostile_reader:endless_cpu",
            str,
            kind="csv",
            limits=SandboxLimits(
                memory_bytes=512 * 1024 * 1024,
                cpu_seconds=1,
                timeout_seconds=30.0,
            ),
            extra_ro_binds=(reader_dir,),
        )
    assert time.monotonic() - started_cpu < 25.0

    with pytest.raises(SandboxError, match=r"input\.csv.*(File too large|OSError)"):
        run_reader_in_sandbox(
            input_file,
            "hostile_reader:big_single_file",
            str,
            kind="csv",
            limits=SandboxLimits(
                memory_bytes=512 * 1024 * 1024,
                cpu_seconds=10,
                timeout_seconds=10.0,
                max_fsize_bytes=512 * 1024,
            ),
            extra_ro_binds=(reader_dir,),
        )

    for target_dir, chunk_bytes, count, pattern in (
        ("/tmp", 16 * 1024 * 1024, 6, r"input\.csv.*(No space left on device|OSError)"),
        ("/dev/shm", 512 * 1024, 4, r"input\.csv.*(No space left on device|OSError)"),
        ("/dev", 1024, 1, r"input\.csv.*(Read-only file system|PermissionError|OSError)"),
        ("/", 1024, 1, r"input\.csv.*(Read-only file system|PermissionError|OSError)"),
    ):
        with pytest.raises(SandboxError, match=pattern):
            run_reader_in_sandbox(
                input_file,
                "hostile_reader:many_tmp_files",
                str,
                kind="csv",
                kwargs={"target_dir": target_dir, "chunk_bytes": chunk_bytes, "count": count},
                limits=SandboxLimits(
                    memory_bytes=512 * 1024 * 1024,
                    cpu_seconds=10,
                    timeout_seconds=10.0,
                    max_fsize_bytes=20 * 1024 * 1024,
                ),
                extra_ro_binds=(reader_dir,),
            )

    with pytest.raises(SandboxError, match=r"input\.csv.*(BlockingIOError|OSError)"):
        run_reader_in_sandbox(
            input_file,
            "hostile_reader:fork_attempt",
            str,
            kind="csv",
            limits=SandboxLimits(
                memory_bytes=512 * 1024 * 1024,
                cpu_seconds=10,
                timeout_seconds=10.0,
            ),
            extra_ro_binds=(reader_dir,),
        )


def test_worker_kills_cpu_spin_via_rlimit_cpu(tmp_path: Path) -> None:
    """Prove RLIMIT_CPU kills a spinning worker by signal before wall-clock timeout."""
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_hostile_reader_module(reader_dir)
    dummy = tmp_path / "input.csv"
    dummy.write_text("a;b\n1;2\n", encoding="utf-8")

    req = json.dumps(
        {
            "mode": "reader",
            "target": "hostile_reader:endless_cpu",
            "input_path": str(dummy),
            "extra_sys_path": [str(reader_dir)],
            "limits": {
                "memory_bytes": 512 * 1024 * 1024,
                "cpu_seconds": 1,
                "max_fsize_bytes": 1024 * 1024,
            },
        }
    ).encode("utf-8")
    started = time.monotonic()
    rc, _stdout, _stderr = sandbox._run_bounded(
        [sys.executable, "-I", "-m", "malenter._sandbox_worker"],
        stdin_bytes=req,
        input_name=dummy.name,
        limits=SandboxLimits(timeout_seconds=30.0, max_output_bytes=1024 * 1024),
    )
    assert rc < 0
    assert time.monotonic() - started < 25.0
