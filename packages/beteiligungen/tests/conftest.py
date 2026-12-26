"""Shared fixtures for ``beteiligungen`` tests."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest

PACKAGES_DIR = Path(__file__).resolve().parents[2]
BUDGET_PDF_ARCHIVE_ENV = "BUDGET_PDF_ARCHIVE"


def _load_sibling_conftest(package: str) -> ModuleType:
    path = PACKAGES_DIR / package / "tests" / "conftest.py"
    name = f"_shared_{package}_conftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Could not load shared test module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_malenter_conftest = _load_sibling_conftest("malenter")

database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env
sandbox_worker_if_no_bwrap = _malenter_conftest.sandbox_worker_if_no_bwrap
sandbox_worker_without_bwrap = _malenter_conftest.sandbox_worker_without_bwrap


@pytest.fixture
def archive() -> Path:
    """Return the archived budget PDF directory from ``BUDGET_PDF_ARCHIVE`` or skip."""
    raw = os.environ.get(BUDGET_PDF_ARCHIVE_ENV, "").strip()
    if not raw:
        pytest.skip(f"{BUDGET_PDF_ARCHIVE_ENV} is not set")
    archive_dir = Path(raw).expanduser()
    assert archive_dir.is_dir(), f"{BUDGET_PDF_ARCHIVE_ENV} is not a directory: {archive_dir}"
    return archive_dir
