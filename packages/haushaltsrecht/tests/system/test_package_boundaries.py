"""System tests verifying haushaltsrecht stays free of PDF, database and municipality code."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.system

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PACKAGE_ROOT / "src" / "haushaltsrecht"


def test_haushaltsrecht_has_no_external_dependencies_and_no_forbidden_imports() -> None:
    pyproject = tomllib.loads((PACKAGE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []

    forbidden_roots = {
        "budget_pdf",
        "haushalt",
        "malenter",
        "bevoelkerung",
        "finanzstatistik",
        "pdfminer",
        "psycopg",
        "sqlalchemy",
        "alembic",
    }
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_roots
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_roots
