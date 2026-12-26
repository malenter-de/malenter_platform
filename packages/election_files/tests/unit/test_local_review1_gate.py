"""Regression tests for review_1 findings M6 (safe intake gate) and H1 (option-set comparison)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_project_checks() -> Any:
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location(
        "project_checks_for_test", REPO_ROOT / "scripts" / "project_checks.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_m6_safe_intake_blocks_direct_extract_pdf_geometry_and_declares_html_parsers(
    tmp_path: Path,
) -> None:
    """M6: calling extract_pdf_geometry outside a reader module must fail safe-intake gate."""
    pc = _load_project_checks()
    assert (
        "packages/election_files/src/election_files/html_grid.py" in pc.SAFE_INTAKE_READER_MODULES
    )
    assert (
        "packages/election_files/src/election_files/pcwahl_extract.py"
        in pc.SAFE_INTAKE_READER_MODULES
    )
    assert "extract_pdf_geometry" in pc.SAFE_INTAKE_READER_FUNCTIONS.get(
        "election_files.pdf_extract", frozenset()
    )

    fake_pkg = tmp_path / "packages" / "demo_app" / "src" / "demo_app"
    fake_pkg.mkdir(parents=True)
    (fake_pkg / "bypass.py").write_text(
        "from pathlib import Path\n"
        "from election_files.pdf_extract import extract_pdf_geometry\n"
        "def run(p: Path):\n"
        "    return extract_pdf_geometry(p)\n",
        encoding="utf-8",
    )
    violations = pc.find_safe_intake_violations(tmp_path)
    assert any("extract_pdf_geometry" in v for v in violations), (
        f"Expected violation for direct extract_pdf_geometry call, got: {violations}"
    )
