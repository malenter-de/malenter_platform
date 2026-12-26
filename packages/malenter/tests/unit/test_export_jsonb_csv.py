"""Regression tests for review_2 M1: jsonb CSV export formatting in malenter.export."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from psycopg.adapt import Transformer
from psycopg.pq import Format

from malenter.export import ColumnSpec, TableSpec, format_csv_cell, write_csv

pytestmark = pytest.mark.unit


def _docs_spec() -> TableSpec:
    return TableSpec(
        table="published.haushalt_document",
        description="Test documents table",
        primary_key=("sha256",),
        columns=(
            ColumnSpec("sha256", "char(64)", "hash"),
            ColumnSpec("tax_overview_unreadable", "jsonb", "JSON array"),
            ColumnSpec("skipped_pages", "jsonb", "JSON array"),
            ColumnSpec("outlined_pages", "integer[]", "int array"),
            ColumnSpec("tags", "text[]", "text array"),
            ColumnSpec("meta", "jsonb", "JSON object", nullable=True),
        ),
    )


def test_m1_write_csv_formats_psycopg_jsonb_values_as_json(tmp_path: Path) -> None:
    """M1: jsonb values loaded by psycopg (lists/dicts) serialize as valid JSON in CSV."""
    oid = Transformer().adapters.types["jsonb"].oid
    raw = json.dumps([{"reason": "Überschrift ohne Text", "page": 15}]).encode("utf-8")
    py_list = Transformer().get_loader(oid, Format.TEXT).load(raw)
    assert isinstance(py_list, list)

    csv_path = tmp_path / "documents.csv"
    spec = _docs_spec()
    cols = ("sha256", "tax_overview_unreadable", "skipped_pages", "outlined_pages", "tags", "meta")
    rows = [
        ("a" * 64, py_list, [], [584, 585], ["40", "41"], {"b": 2, "a": 1}),
        (
            "b" * 64,
            json.dumps([{"reason": "z", "page": 3}]),
            "[]",
            [],
            [],
            None,
        ),
    ]
    write_csv(csv_path, cols, rows, spec=spec)  # ty: ignore[unknown-argument]

    with csv_path.open(encoding="utf-8", newline="") as fh:
        parsed_rows = list(csv.DictReader(fh))

    # Row 0: psycopg Python list/dict -> canonical JSON with ensure_ascii=False and sorted keys
    assert parsed_rows[0]["tax_overview_unreadable"] == (
        '[{"page": 15, "reason": "Überschrift ohne Text"}]'
    )
    assert json.loads(parsed_rows[0]["tax_overview_unreadable"]) == [
        {"page": 15, "reason": "Überschrift ohne Text"}
    ]
    assert parsed_rows[0]["skipped_pages"] == "[]"
    assert json.loads(parsed_rows[0]["skipped_pages"]) == []
    assert parsed_rows[0]["meta"] == '{"a": 1, "b": 2}'
    # Non-jsonb array columns keep today's space-separated format!
    assert parsed_rows[0]["outlined_pages"] == "584 585"
    assert parsed_rows[0]["tags"] == "40 41"

    # Row 1: JSON string input -> canonical sorted JSON; empty arrays stay blank; NULL jsonb -> ""
    assert parsed_rows[1]["tax_overview_unreadable"] == '[{"page": 3, "reason": "z"}]'
    assert parsed_rows[1]["skipped_pages"] == "[]"
    assert parsed_rows[1]["outlined_pages"] == ""
    assert parsed_rows[1]["tags"] == ""
    assert parsed_rows[1]["meta"] == ""

    # Direct format_csv_cell with pg_type="jsonb" also handles list, dict, and JSON text.
    assert json.loads(format_csv_cell(py_list, pg_type="jsonb")) == [  # ty: ignore[unknown-argument]
        {"page": 15, "reason": "Überschrift ohne Text"}
    ]
    assert json.loads(format_csv_cell([], pg_type="jsonb")) == []  # ty: ignore[unknown-argument]
