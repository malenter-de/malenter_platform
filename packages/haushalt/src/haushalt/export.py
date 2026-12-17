"""Budget-specific table list and re-exports of :mod:`malenter.export`.

Generic table-declaration parsing, Parquet writing and Frictionless Data Package
generation live in :mod:`malenter.export`; this module declares the budget's
three published tables and preserves the existing ``haushalt.export`` API.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from malenter.export import (
    DEFAULT_SPEC_TABLES_DIR,
    PARQUET_COMPRESSION_LEVEL,
    ColumnSpec,
    TableSpec,
    build_datapackage,
    frictionless_field_from_column,
    load_table_spec,
    polars_dtype_for_pg_type,
    write_datapackage,
    write_parquet,
)
from malenter.export import (
    resolve_spec_tables_dir as _resolve_spec_tables_dir,
)

PUBLISHED_TABLES: tuple[tuple[str, str, str], ...] = (
    ("amounts", "amounts.csv", "published.haushalt_amount.yaml"),
    ("units", "units.csv", "published.haushalt_unit.yaml"),
    ("documents", "documents.csv", "published.haushalt_document.yaml"),
)

__all__ = [
    "DEFAULT_SPEC_TABLES_DIR",
    "PARQUET_COMPRESSION_LEVEL",
    "PUBLISHED_TABLES",
    "ColumnSpec",
    "TableSpec",
    "build_datapackage",
    "frictionless_field_from_column",
    "load_table_spec",
    "polars_dtype_for_pg_type",
    "resolve_spec_tables_dir",
    "write_amounts_parquet",
    "write_datapackage",
]


def resolve_spec_tables_dir(spec_tables_dir: Path | None = None) -> Path:
    """Locate ``spec/tables`` containing ``published.haushalt_*.yaml``."""
    return _resolve_spec_tables_dir(spec_tables_dir, sentinel=PUBLISHED_TABLES[0][2])


def write_amounts_parquet(
    path: Path,
    table_spec: TableSpec,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
) -> None:
    """Write ``amounts.parquet`` using :func:`malenter.export.write_parquet`."""
    write_parquet(path, table_spec, columns, rows)
