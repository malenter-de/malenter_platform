"""The system tests are collected by pytest itself, although no database is here to run them."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SYSTEM_TESTS_DIR = Path(__file__).resolve().parents[1] / "system"


def test_termine_system_tests_collect_without_an_error() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(SYSTEM_TESTS_DIR)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "test_termine_publish_db.py" in proc.stdout
    assert "test_termine_round_db.py" in proc.stdout
