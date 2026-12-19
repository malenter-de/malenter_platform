"""Shared fixtures for ``haushalt`` archive-gated integration tests."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def instance_with_corrections() -> Path:
    """Return the single instance directory under ``instances/`` carrying ``corrections.toml``."""
    instances_root = REPO_ROOT / "instances"
    matches = [
        inst_dir
        for inst_dir in sorted(instances_root.iterdir())
        if (inst_dir / "instance.toml").is_file() and (inst_dir / "corrections.toml").is_file()
    ]
    assert len(matches) == 1, f"Expected 1 instance with corrections.toml, got {matches}"
    return matches[0]
