"""Signature guard for database archive round-trip tests that cannot run without Postgres."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from wahlen.load import load_election_files

pytestmark = pytest.mark.unit


def test_load_archive_db_calls_match_load_election_files_signature() -> None:
    """Every call to load_election_files in test_load_archive_db.py binds cleanly to its signature."""
    test_file = Path(__file__).resolve().parents[1] / "system" / "test_load_archive_db.py"
    tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
    sig = inspect.signature(load_election_files)
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "load_election_files"
    ]
    assert len(calls) >= 2
    for call in calls:
        pos = [object() for _ in call.args]
        kw = {k.arg: object() for k in call.keywords if k.arg is not None}
        sig.bind(*pos, **kw)
