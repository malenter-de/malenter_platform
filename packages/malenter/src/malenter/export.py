"""Export release artefacts (CSV, Parquet and Frictionless Data Package) from table specs.

Reads the published table declarations under ``spec/tables/`` directly so no
column description, unit or code list is copied into package code.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import polars as pl
import yaml

DEFAULT_SPEC_TABLES_DIR = Path("spec/tables")
DEFAULT_SPEC_SENTINEL = "published.release.yaml"
PARQUET_COMPRESSION_LEVEL = 3
_CHAR_TYPE_RE = re.compile(r"^char\((\d+)\)$")
_NUMERIC_TYPE_RE = re.compile(r"^numeric\((\d+)\s*,\s*(\d+)\)$")


@dataclass(frozen=True)
class ColumnSpec:
    """One column declaration read from ``spec/tables/published.*.yaml``."""

    name: str
    pg_type: str
    description: str
    nullable: bool = False
    unit: str | None = None
    codes: tuple[str, ...] = ()
    title: str | None = None


@dataclass(frozen=True)
class TableSpec:
    """One published table declaration read from ``spec/tables/published.*.yaml``."""

    table: str
    description: str
    primary_key: tuple[str, ...]
    columns: tuple[ColumnSpec, ...]


def resolve_spec_tables_dir(
    spec_tables_dir: Path | None = None,
    *,
    sentinel: str = DEFAULT_SPEC_SENTINEL,
) -> Path:
    """Locate the ``spec/tables`` directory containing the published table declarations.

    Args:
        spec_tables_dir: Optional explicit path; when omitted, checks
            ``spec/tables`` relative to the working directory and then relative
            to the repository root containing this package.
        sentinel: Filename expected inside ``spec/tables`` to confirm the directory.

    Returns:
        Path to the directory containing the published table declarations.

    Raises:
        FileNotFoundError: If no table specification directory can be found.
    """
    if spec_tables_dir is not None:
        if not spec_tables_dir.is_dir():
            msg = f"Table specification directory not found: {spec_tables_dir}"
            raise FileNotFoundError(msg)
        return spec_tables_dir

    if (DEFAULT_SPEC_TABLES_DIR / sentinel).is_file():
        return DEFAULT_SPEC_TABLES_DIR

    repo_fallback = Path(__file__).resolve().parents[4] / DEFAULT_SPEC_TABLES_DIR
    if (repo_fallback / sentinel).is_file():
        return repo_fallback

    msg = f"Table specification directory not found: {DEFAULT_SPEC_TABLES_DIR}"
    raise FileNotFoundError(msg)


def load_table_spec(
    path: Path,
    *,
    exclude_columns: frozenset[str] = frozenset({"release_id"}),
) -> TableSpec:
    """Read and validate one ``spec/tables/*.yaml`` declaration.

    Args:
        path: Path to the YAML table declaration.
        exclude_columns: Column names omitted from the release export
            (defaults to ``{"release_id"}``).

    Returns:
        The parsed :class:`TableSpec` with excluded columns removed from both
        ``columns`` and ``primary_key``.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        ValueError: If the YAML document is malformed or missing required keys.
    """
    if not path.is_file():
        msg = f"Table specification file not found: {path}"
        raise FileNotFoundError(msg)

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        msg = f"{path}: failed to parse YAML: {exc}"
        raise ValueError(msg) from exc

    if not isinstance(raw, Mapping):
        msg = f"{path}: expected a YAML mapping at top level"
        raise ValueError(msg)

    table_name = raw.get("table")
    table_desc = raw.get("description")
    raw_pk = raw.get("primary_key")
    if raw_pk is None:
        raw_unique = raw.get("unique")
        if (
            isinstance(raw_unique, list)
            and raw_unique
            and isinstance(raw_unique[0], list)
            and all(isinstance(col, str) for col in raw_unique[0])
        ):
            # Tables identified by UNIQUE NULLS NOT DISTINCT over nullable columns have no
            # non-null primary key; omitting primaryKey keeps datapackage.json Table Schema valid.
            raw_pk = []
    raw_columns = raw.get("columns")

    if not isinstance(table_name, str) or not table_name.strip():
        msg = f"{path}: 'table' must be a non-empty string"
        raise ValueError(msg)
    if not isinstance(table_desc, str) or not table_desc.strip():
        msg = f"{path}: 'description' must be a non-empty string"
        raise ValueError(msg)
    if not isinstance(raw_pk, list) or not all(isinstance(col, str) for col in raw_pk):
        msg = f"{path}: 'primary_key' must be a list of column names"
        raise ValueError(msg)
    if not isinstance(raw_columns, list) or not raw_columns:
        msg = f"{path}: 'columns' must be a non-empty list"
        raise ValueError(msg)

    columns: list[ColumnSpec] = []
    for index, entry in enumerate(raw_columns):
        if not isinstance(entry, Mapping):
            msg = f"{path}: column #{index} must be a mapping"
            raise ValueError(msg)
        name = entry.get("name")
        pg_type = entry.get("type")
        description = entry.get("description")
        if not isinstance(name, str) or not name.strip():
            msg = f"{path}: column #{index} has invalid 'name'"
            raise ValueError(msg)
        if name in exclude_columns:
            continue
        if not isinstance(pg_type, str) or not pg_type.strip():
            msg = f"{path}.{name}: 'type' must be a non-empty string"
            raise ValueError(msg)
        if not isinstance(description, str) or not description.strip():
            msg = f"{path}.{name}: 'description' must be a non-empty string"
            raise ValueError(msg)

        nullable = entry.get("nullable", False)
        if not isinstance(nullable, bool):
            msg = f"{path}.{name}: 'nullable' must be a boolean"
            raise ValueError(msg)

        unit_raw = entry.get("unit")
        if unit_raw is not None and (not isinstance(unit_raw, str) or not unit_raw.strip()):
            msg = f"{path}.{name}: 'unit' must be a non-empty string when present"
            raise ValueError(msg)

        codes_raw = entry.get("codes")
        codes: tuple[str, ...] = ()
        if codes_raw is not None:
            if not isinstance(codes_raw, list) or not all(
                isinstance(code, str) and code for code in codes_raw
            ):
                msg = f"{path}.{name}: 'codes' must be a list of non-empty strings"
                raise ValueError(msg)
            codes = tuple(codes_raw)

        title_raw = entry.get("title")
        if title_raw is not None and (not isinstance(title_raw, str) or not title_raw.strip()):
            msg = f"{path}.{name}: 'title' must be a non-empty string when present"
            raise ValueError(msg)

        columns.append(
            ColumnSpec(
                name=name.strip(),
                pg_type=pg_type.strip(),
                description=description.strip(),
                nullable=nullable,
                unit=None if unit_raw is None else unit_raw.strip(),
                codes=codes,
                title=None if title_raw is None else title_raw.strip(),
            )
        )

    primary_key = tuple(col for col in raw_pk if col not in exclude_columns)
    return TableSpec(
        table=table_name.strip(),
        description=table_desc.strip(),
        primary_key=primary_key,
        columns=tuple(columns),
    )


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_csv_cell(value: Any, *, pg_type: str | None = None) -> str:
    """Format one value according to the platform CSV release convention.

    Columns declared ``json`` or ``jsonb`` in their table spec are serialized
    as UTF-8 JSON text with stable key ordering, whether the database driver
    returns Python objects (``list``/``dict`` from psycopg's ``jsonb`` loader)
    or pre-serialized JSON strings. Text and integer arrays keep the
    space-separated format.
    """
    if value is None:
        return ""
    if pg_type is not None and pg_type.strip().lower() in ("json", "jsonb"):
        parsed = json.loads(value) if isinstance(value, str) else value
        return json.dumps(parsed, ensure_ascii=False, sort_keys=True)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            msg = f"Cannot format non-finite Decimal for CSV: {value!r}"
            raise ValueError(msg)
        return format(value, "f")
    if isinstance(value, datetime):
        return _ensure_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def write_csv(
    path: Path,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    spec: TableSpec | None = None,
) -> None:
    """Write a UTF-8, LF-terminated, comma-separated CSV file with a header line."""
    col_types: tuple[str | None, ...]
    if spec is not None:
        by_name = {col.name: col.pg_type for col in spec.columns}
        col_types = tuple(by_name.get(name) for name in columns)
    else:
        col_types = (None,) * len(columns)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow(
                [
                    format_csv_cell(value, pg_type=col_types[idx] if idx < len(col_types) else None)
                    for idx, value in enumerate(row)
                ]
            )


def file_digest_and_size(path: Path) -> tuple[int, str]:
    """Return ``(byte_size, sha256_hex)`` for a file on disk."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _parse_numeric_type(pg_type: str) -> tuple[int, int] | None:
    match = _NUMERIC_TYPE_RE.fullmatch(pg_type.strip().lower())
    if match is None:
        return None
    precision = int(match.group(1))
    scale = int(match.group(2))
    if precision < 1 or scale > precision:
        msg = f"Invalid numeric precision/scale in PostgreSQL type: {pg_type!r}"
        raise ValueError(msg)
    return precision, scale


def polars_dtype_for_pg_type(pg_type: str) -> pl.DataType:
    """Map a PostgreSQL type string from ``spec/tables/`` to its Polars data type."""
    normalized = pg_type.strip().lower()
    if normalized == "text" or _CHAR_TYPE_RE.fullmatch(normalized):
        return pl.String()
    if normalized == "smallint":
        return pl.Int16()
    if normalized == "integer":
        return pl.Int32()
    if normalized == "bigint":
        return pl.Int64()
    if normalized == "boolean":
        return pl.Boolean()
    if normalized == "text[]":
        return pl.List(pl.String())
    if normalized == "integer[]":
        return pl.List(pl.Int32())
    if normalized == "jsonb":
        return pl.String()
    if normalized == "date":
        return pl.Date()
    if normalized == "timestamptz":
        return pl.Datetime("us", "UTC")
    numeric_spec = _parse_numeric_type(normalized)
    if numeric_spec is not None:
        precision, scale = numeric_spec
        return pl.Decimal(precision=precision, scale=scale)
    msg = f"Unsupported PostgreSQL column type for Parquet export: {pg_type!r}"
    raise ValueError(msg)


def _coerce_parquet_column(col: ColumnSpec, values: Sequence[Any]) -> list[Any]:
    normalized = col.pg_type.strip().lower()
    if normalized == "text[]":
        out: list[Any] = []
        for value in values:
            if value is None:
                out.append(None)
            elif isinstance(value, (list, tuple)):
                out.append([str(item) for item in value])
            else:
                msg = (
                    f"Column {col.name!r} expects a sequence of strings, got {type(value).__name__}"
                )
                raise ValueError(msg)
        return out
    if normalized in {"smallint", "integer", "bigint"}:
        out_int: list[int | None] = []
        for value in values:
            if value is None:
                out_int.append(None)
            elif isinstance(value, bool) or not isinstance(value, int):
                msg = f"Column {col.name!r} expects an integer, got {value!r}"
                raise ValueError(msg)
            else:
                out_int.append(value)
        return out_int
    if normalized == "boolean":
        out_bool: list[bool | None] = []
        for value in values:
            if value is None:
                out_bool.append(None)
            elif not isinstance(value, bool):
                msg = f"Column {col.name!r} expects a boolean, got {value!r}"
                raise ValueError(msg)
            else:
                out_bool.append(value)
        return out_bool
    if normalized == "date":
        out_date: list[date | None] = []
        for value in values:
            if value is None:
                out_date.append(None)
            elif isinstance(value, datetime) or not isinstance(value, date):
                msg = f"Column {col.name!r} expects a date, got {value!r}"
                raise ValueError(msg)
            else:
                out_date.append(value)
        return out_date
    numeric_spec = _parse_numeric_type(normalized)
    if numeric_spec is not None:
        precision, scale = numeric_spec
        quant = Decimal(1).scaleb(-scale)
        limit = Decimal(10) ** (precision - scale)
        out_dec: list[Decimal | None] = []
        for value in values:
            if value is None:
                out_dec.append(None)
                continue
            if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
                msg = (
                    f"Column {col.name!r} expects a Decimal or int for {col.pg_type}, got {value!r}"
                )
                raise ValueError(msg)
            dec_val = Decimal(value) if isinstance(value, int) else value
            if not dec_val.is_finite():
                msg = f"Column {col.name!r} requires a finite Decimal, got {value!r}"
                raise ValueError(msg)
            try:
                quantized = dec_val.quantize(quant)
            except InvalidOperation as exc:
                msg = f"Column {col.name!r} cannot quantize {value!r} to {col.pg_type}"
                raise ValueError(msg) from exc
            if quantized != dec_val:
                msg = (
                    f"Column {col.name!r} value {value!r} exceeds declared scale {scale} "
                    f"of {col.pg_type}"
                )
                raise ValueError(msg)
            if abs(quantized) >= limit:
                msg = f"Column {col.name!r} value {value!r} overflows {col.pg_type}"
                raise ValueError(msg)
            out_dec.append(quantized)
        return out_dec
    if normalized == "text" or _CHAR_TYPE_RE.fullmatch(normalized):
        return [None if value is None else str(value) for value in values]
    return list(values)


def write_parquet(
    path: Path,
    table_spec: TableSpec,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
) -> None:
    """Write a Parquet file with declared types, zstd compression and deterministic bytes.

    Args:
        path: Output Parquet file path.
        table_spec: Parsed table declaration without excluded columns (such as ``release_id``).
        columns: Ordered column names corresponding to ``rows``.
        rows: Ordered rows in the same order as the companion CSV file.

    Raises:
        ValueError: If ``columns`` or any row length disagrees with ``table_spec``.
    """
    spec_names = tuple(col.name for col in table_spec.columns)
    if tuple(columns) != spec_names:
        msg = (
            f"Export columns for {table_spec.table} do not match spec: "
            f"expected {spec_names}, got {tuple(columns)}"
        )
        raise ValueError(msg)

    expected_width = len(table_spec.columns)
    for row_index, row in enumerate(rows):
        if len(row) != expected_width:
            msg = (
                f"Row {row_index} for {table_spec.table} has {len(row)} values, "
                f"expected {expected_width}"
            )
            raise ValueError(msg)

    schema: dict[str, pl.DataType] = {
        col.name: polars_dtype_for_pg_type(col.pg_type) for col in table_spec.columns
    }
    column_data: dict[str, list[Any]] = {
        col.name: _coerce_parquet_column(col, [row[col_index] for row in rows])
        for col_index, col in enumerate(table_spec.columns)
    }

    frame = pl.DataFrame(column_data, schema=schema)
    frame.write_parquet(
        path,
        compression="zstd",
        compression_level=PARQUET_COMPRESSION_LEVEL,
    )


def _derive_field_title(col: ColumnSpec) -> str:
    if col.title is not None:
        return col.title
    return col.name.replace("_", " ").capitalize()


def frictionless_field_from_column(col: ColumnSpec) -> dict[str, Any]:
    """Build one Frictionless Table Schema v1 field descriptor from a YAML column spec."""
    normalized = col.pg_type.strip().lower()
    char_match = _CHAR_TYPE_RE.fullmatch(normalized)

    field: dict[str, Any] = {
        "name": col.name,
        "type": "",
        "title": _derive_field_title(col),
        "description": col.description,
    }

    if normalized in {"smallint", "integer", "bigint"}:
        field["type"] = "integer"
    elif normalized == "boolean":
        field["type"] = "boolean"
        field["trueValues"] = ["true"]
        field["falseValues"] = ["false"]
    elif normalized == "date":
        field["type"] = "date"
    elif normalized == "timestamptz":
        field["type"] = "datetime"
        field["format"] = "any"
    elif _parse_numeric_type(normalized) is not None:
        field["type"] = "number"
    elif normalized in {"text", "text[]", "integer[]", "jsonb"} or char_match is not None:
        field["type"] = "string"
    else:
        msg = f"Unsupported PostgreSQL column type for Frictionless Table Schema: {col.pg_type!r}"
        raise ValueError(msg)

    if col.unit is not None:
        field["unit"] = col.unit

    constraints: dict[str, Any] = {}
    # Empty array values serialize as "" in CSV, which matches missingValues=[""],
    # so array columns are not marked required in the CSV Table Schema.
    if not col.nullable and normalized not in {"text[]", "integer[]"}:
        constraints["required"] = True
    if char_match is not None:
        length = int(char_match.group(1))
        constraints["minLength"] = length
        constraints["maxLength"] = length
    if col.codes:
        constraints["enum"] = list(col.codes)
    if constraints:
        field["constraints"] = constraints

    return field


def build_datapackage(
    *,
    dataset_name: str,
    version: str,
    released_at: datetime,
    licence_id: str,
    licence_title: str,
    licence_url: str | None,
    resources: Sequence[tuple[str, str, TableSpec, int, str]],
) -> dict[str, Any]:
    """Build a Frictionless Tabular Data Package v1 descriptor for the release CSVs.

    Args:
        dataset_name: Frictionless package ``name`` (lowercase identifier).
        version: Release label (for example ``"2026-12-17.1"``).
        released_at: UTC release timestamp.
        licence_id: SPDX licence identifier (for example ``"CC-BY-4.0"``).
        licence_title: Human-readable licence title matching ``LICENSE.txt``.
        licence_url: Optional canonical licence URL matching ``LICENSE.txt``.
        resources: Ordered sequence of
            ``(resource_name, csv_filename, table_spec, byte_size, sha256_hex)``.

    Returns:
        JSON-serialisable Frictionless Data Package v1 dictionary.
    """
    license_entry: dict[str, str] = {"name": licence_id, "title": licence_title}
    if licence_url is not None:
        license_entry["path"] = licence_url

    resource_entries: list[dict[str, Any]] = []
    for resource_name, csv_filename, table_spec, byte_size, sha256_hex in resources:
        schema: dict[str, Any] = {
            "fields": [frictionless_field_from_column(col) for col in table_spec.columns],
            "missingValues": [""],
        }
        if table_spec.primary_key:
            schema["primaryKey"] = list(table_spec.primary_key)

        resource_entries.append(
            {
                "profile": "tabular-data-resource",
                "name": resource_name,
                "description": table_spec.description,
                "path": csv_filename,
                "format": "csv",
                "mediatype": "text/csv",
                "encoding": "utf-8",
                "bytes": byte_size,
                "hash": f"sha256:{sha256_hex}",
                "dialect": {
                    "delimiter": ",",
                    "lineTerminator": "\n",
                    "quoteChar": '"',
                    "doubleQuote": True,
                    "header": True,
                },
                "schema": schema,
            }
        )

    return {
        "profile": "tabular-data-package",
        "name": dataset_name,
        "version": version,
        "created": released_at.isoformat(),
        "licenses": [license_entry],
        "resources": resource_entries,
    }


def write_datapackage(path: Path, datapackage: Mapping[str, Any]) -> None:
    """Write ``datapackage.json`` with deterministic UTF-8 LF-terminated JSON."""
    path.write_text(
        json.dumps(datapackage, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
