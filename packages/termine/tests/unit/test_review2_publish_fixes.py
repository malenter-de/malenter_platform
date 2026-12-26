"""Regression tests reproducing findings from review_2.md."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from malenter.instance import load_instance
from malenter.register import load_instance_datasets
from termine.catalog import load_optional_categories, validate_source_categories
from termine.feeds import load_feeds, validate_feeds_against_instance
from termine.sources import load_all_calendar_sources

pytestmark = pytest.mark.unit

TERMINE_TESTS_ROOT = Path(__file__).resolve().parents[1]
SYSTEM_TESTS_DIR = TERMINE_TESTS_ROOT / "system"


def test_termine_system_tests_collect_cleanly_and_publish_fixture_validates(
    tmp_path: Path,
) -> None:
    """H1: every system test in packages/termine/tests/system must import and collect cleanly."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(SYSTEM_TESTS_DIR)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"System test collection failed:\n{proc.stdout}\n{proc.stderr}"

    # Also verify the synthetic instance created by test_termine_publish_db passes full validation.
    mod_path = SYSTEM_TESTS_DIR / "test_termine_publish_db.py"
    spec = importlib.util.spec_from_file_location("_termine_publish_db_check", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    inst_dir = mod._write_neubach_instance(tmp_path)
    instance = load_instance(inst_dir)
    datasets = load_instance_datasets(inst_dir)
    assert any(ds.id == "termine" for ds in datasets)
    sources = load_all_calendar_sources(inst_dir)
    categories = load_optional_categories(inst_dir)
    validate_source_categories(sources, categories)
    feeds = load_feeds(inst_dir)
    validate_feeds_against_instance(
        feeds, instance=instance, categories=categories, sources=sources
    )
