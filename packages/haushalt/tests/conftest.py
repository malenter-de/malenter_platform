"""Shared fixtures for ``haushalt`` unit, integration and system tests.

Reuses the database fixture from ``packages/malenter/tests/conftest.py`` and the
synthetic budget PDF builders from ``packages/budget_pdf/tests/conftest.py``
directly without copying their implementations.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

PACKAGES_DIR = Path(__file__).resolve().parents[2]
MUSTERSTADT_DIR = Path(__file__).resolve().parent / "fixtures" / "musterstadt"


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
_budget_pdf_conftest = _load_sibling_conftest("budget_pdf")

# Re-export the shared PostgreSQL database fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env

# Re-export the synthetic PDF builder fixtures and helpers from packages/budget_pdf/tests/conftest.py.
Sheet = _budget_pdf_conftest.Sheet
complete = _budget_pdf_conftest.complete
sheet_pdf = _budget_pdf_conftest.sheet_pdf
sheet = _budget_pdf_conftest.sheet
table_rows = _budget_pdf_conftest.table_rows
plan_pdf = _budget_pdf_conftest.plan_pdf


@pytest.fixture
def musterstadt_dir() -> Path:
    """Return the synthetic Musterstadt test instance directory."""
    assert MUSTERSTADT_DIR.is_dir(), f"Missing Musterstadt fixture at {MUSTERSTADT_DIR}"
    return MUSTERSTADT_DIR
