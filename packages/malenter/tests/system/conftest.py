"""System-test archive fixtures for ``malenter`` intake checks."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def _archive_dir_or_skip(env_var: str) -> Path:
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        pytest.skip(f"{env_var} is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"{env_var} does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def kreis_oh_archive() -> Path:
    """Return the folder named by ``ELECTION_FILES_KREIS_OH_ARCHIVE``, or skip when unset."""
    return _archive_dir_or_skip("ELECTION_FILES_KREIS_OH_ARCHIVE")


@pytest.fixture(scope="session")
def kreis_ploen_archive() -> Path:
    """Return the folder named by ``ELECTION_FILES_KREIS_PLOEN_ARCHIVE``, or skip when unset."""
    return _archive_dir_or_skip("ELECTION_FILES_KREIS_PLOEN_ARCHIVE")
