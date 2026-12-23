"""Shared read-API primitives, OpenAPI 3.1 contract validation and frozen JSON export.

Used by dataset application packages so
``published.release`` loading, RFC 9457 :class:`ProblemError` errors, OpenAPI
validation and deterministic JSON writing live in one place.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import jsonschema
import psycopg
import yaml
from jsonschema.protocols import Validator

from malenter.instance import is_valid_uri
from malenter.release import SourceRow

JSON_SCHEMA_2020_12 = "https://json-schema.org/draft/2020-12/schema"
YAML_ERROR: type[Exception] = yaml.YAMLError


class ProblemError(LookupError):
    """Error matching the contract's RFC 9457 ``Problem`` schema.

    Attributes:
        code: Stable problem identifier (for example ``"unknown_plan_year"``).
        title: Short human-readable summary.
        detail: Explanation of what was wrong and what exists instead.
        allowed: Tuple of allowed values in string form.
        status: HTTP status code (``404`` for unknown path parameters).
        type: Problem type URI reference (default ``"about:blank"``).
    """

    def __init__(
        self,
        *,
        code: str,
        title: str,
        detail: str,
        allowed: Sequence[str] = (),
        status: int = 404,
        problem_type: str = "about:blank",
    ) -> None:
        self.code = code
        self.title = title
        self.detail = detail
        self.allowed = tuple(allowed)
        self.status = status
        self.type = problem_type
        allowed_text = ", ".join(self.allowed) if self.allowed else "(none)"
        super().__init__(f"{code}: {detail} (allowed: {allowed_text})")

    def to_dict(self) -> dict[str, Any]:
        """Serialise this error as an RFC 9457 ``Problem`` object."""
        return {
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "allowed": list(self.allowed),
        }


@dataclass(frozen=True)
class ReleaseRow:
    """One row of ``published.release``."""

    release_id: int
    dataset_id: str
    label: str
    released_at: datetime | str
    licence: str
    ars: str
    area_name: str
    note: str | None = None


def format_iso_utc(value: datetime | str) -> str:
    """Format a timestamp as UTC ISO 8601 with trailing ``Z``."""
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def release_dict(rel: ReleaseRow) -> dict[str, Any]:
    """Serialise ``rel`` to the OpenAPI ``Release`` object."""
    return {
        "label": rel.label,
        "released_at": format_iso_utc(rel.released_at),
        "licence": rel.licence,
    }


def area_dict(ars: str, name: str) -> dict[str, Any]:
    """Serialise an area key and official name to the OpenAPI ``Area`` object."""
    return {
        "ars": ars,
        "name": name,
    }


def load_published_release_row(
    cur: psycopg.Cursor[Any],
    dataset_id: str,
    release: str = "latest",
) -> ReleaseRow:
    """Read one release row from ``published.release`` using only ``malenter_api`` rights.

    Args:
        cur: Open ``psycopg`` cursor.
        dataset_id: Dataset identifier in ``published.release``.
        release: Release label (for example ``"2026-12-17.1"``) or ``"latest"``.

    Returns:
        The matching :class:`ReleaseRow` with space-padded ``CHAR`` keys stripped.

    Raises:
        ProblemError: With code ``"unknown_release"`` and all available labels
            when no matching release exists.
    """
    if release == "latest":
        rel_row = cur.execute(
            """
            SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note
            FROM published.release
            WHERE dataset_id = %s
            ORDER BY released_at DESC, release_id DESC
            LIMIT 1
            """,
            (dataset_id,),
        ).fetchone()
    else:
        rel_row = cur.execute(
            """
            SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note
            FROM published.release
            WHERE dataset_id = %s AND label = %s
            """,
            (dataset_id, release),
        ).fetchone()

    if rel_row is None:
        available_rows = cur.execute(
            """
            SELECT label
            FROM published.release
            WHERE dataset_id = %s
            ORDER BY released_at DESC, release_id DESC
            """,
            (dataset_id,),
        ).fetchall()
        allowed = tuple(str(row[0]) for row in available_rows)
        detail = (
            f"No release is available for dataset {dataset_id!r}."
            if release == "latest"
            else f"No release {release!r} exists for dataset {dataset_id!r}."
        )
        raise ProblemError(
            code="unknown_release",
            title="Unknown release",
            detail=detail,
            allowed=allowed,
        )

    return ReleaseRow(
        release_id=int(rel_row[0]),
        dataset_id=str(rel_row[1]),
        label=str(rel_row[2]),
        released_at=rel_row[3],
        licence=str(rel_row[4]),
        ars=str(rel_row[5]).strip(),
        area_name=str(rel_row[6]),
        note=None if rel_row[7] is None else str(rel_row[7]),
    )


def load_published_release_sources(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[SourceRow, ...]:
    """Read every source row for ``release_id`` from ``published.source``, ordered by ``source_id``."""
    raw_rows = cur.execute(
        """
        SELECT source_id, title, publisher, address, licence
        FROM published.source
        WHERE release_id = %s
        ORDER BY source_id ASC
        """,
        (release_id,),
    ).fetchall()
    return tuple(
        SourceRow(
            source_id=str(row[0]).strip(),
            title=str(row[1]).strip(),
            publisher=str(row[2]).strip(),
            address=str(row[3]).strip(),
            licence=None if row[4] is None else str(row[4]).strip(),
        )
        for row in raw_rows
    )


class ContractValidationError(ValueError):
    """Raised when a generated answer does not match the OpenAPI contract."""

    def __init__(self, *, address: str, fault: str) -> None:
        self.address = address
        self.fault = fault
        super().__init__(f"{address}: {fault}")


def _build_format_checker() -> jsonschema.FormatChecker:
    checker = jsonschema.FormatChecker()

    @checker.checks("date")
    def _check_date(value: object) -> bool:
        if not isinstance(value, str):
            return True
        if len(value) != 10 or value[4] != "-" or value[7] != "-":
            return False
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
        return True

    @checker.checks("date-time")
    def _check_datetime(value: object) -> bool:
        if not isinstance(value, str):
            return True
        if "T" not in value and "t" not in value:
            return False
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return False
        return parsed.tzinfo is not None

    @checker.checks("uri")
    def _check_uri(value: object) -> bool:
        if not isinstance(value, str):
            return True
        return is_valid_uri(value)

    @checker.checks("uri-reference")
    def _check_uri_reference(value: object) -> bool:
        if not isinstance(value, str):
            return True
        return not any(ch.isspace() for ch in value)

    return checker


def _format_json_path(path_parts: Sequence[str | int]) -> str:
    if not path_parts:
        return "$"
    out = "$"
    for part in path_parts:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}"
    return out


class ContractValidator:
    """Validate operation answers and problem payloads against an OpenAPI 3.1 file."""

    def __init__(
        self,
        *,
        operation_validators: Mapping[str, Validator],
        component_validators: Mapping[str, Validator],
        spec_path: Path,
    ) -> None:
        self._operation_validators = dict(operation_validators)
        self._component_validators = dict(component_validators)
        self.spec_path = spec_path

    @property
    def frozen_operations(self) -> tuple[str, ...]:
        """Return the ``operationId`` values marked ``x-frozen: true`` in the contract."""
        return tuple(self._operation_validators)

    def validate(self, operation_id: str, address: str, payload: Mapping[str, Any]) -> None:
        """Validate ``payload`` against the 200 JSON schema of ``operation_id``.

        Args:
            operation_id: OpenAPI ``operationId`` (for example ``"getItem"``).
            address: Logical API path (for example ``"/v1/items/999990000000"``).
            payload: Plain JSON-compatible mapping to validate.

        Raises:
            ContractValidationError: If ``operation_id`` is not in the contract
                or ``payload`` violates the schema.
        """
        validator = self._operation_validators.get(operation_id)
        if validator is None:
            raise ContractValidationError(
                address=address,
                fault=f"operation {operation_id!r} is not declared as x-frozen in {self.spec_path}",
            )
        self._run_validator(validator, address, payload)

    def validate_component(
        self,
        schema_name: str,
        address: str,
        payload: Mapping[str, Any],
    ) -> None:
        """Validate ``payload`` against a named schema under ``components.schemas``."""
        validator = self._component_validators.get(schema_name)
        if validator is None:
            raise ContractValidationError(
                address=address,
                fault=f"schema {schema_name!r} is not declared in {self.spec_path}",
            )
        self._run_validator(validator, address, payload)

    @staticmethod
    def _run_validator(
        validator: Validator,
        address: str,
        payload: Mapping[str, Any],
    ) -> None:
        errors = sorted(
            validator.iter_errors(payload),
            key=lambda err: (list(err.absolute_path), err.message),
        )
        if errors:
            first = errors[0]
            location = _format_json_path(list(first.absolute_path))
            raise ContractValidationError(address=address, fault=f"{location}: {first.message}")


def load_contract_validator(spec_path: Path) -> ContractValidator:
    """Parse an OpenAPI 3.1 YAML contract and build JSON Schema validators.

    Args:
        spec_path: Path to the OpenAPI YAML document.

    Returns:
        A :class:`ContractValidator` ready to validate every frozen operation.

    Raises:
        FileNotFoundError: If ``spec_path`` does not exist.
        yaml.YAMLError: If the YAML document cannot be parsed.
        ValueError: If the contract structure is missing required OpenAPI fields.
    """
    if not spec_path.is_file():
        msg = f"OpenAPI contract file not found: {spec_path}"
        raise FileNotFoundError(msg)

    raw = yaml.safe_load(spec_path.read_text(encoding="utf-8"))

    if not isinstance(raw, dict):
        msg = f"{spec_path}: expected a YAML mapping at top level"
        raise ValueError(msg)

    components = raw.get("components")
    paths = raw.get("paths")
    if not isinstance(components, dict) or not isinstance(paths, dict):
        msg = f"{spec_path}: missing 'paths' or 'components' mapping"
        raise ValueError(msg)

    format_checker = _build_format_checker()
    operation_validators: dict[str, Validator] = {}

    for path_key, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        get_op = path_item.get("get")
        if not isinstance(get_op, dict) or get_op.get("x-frozen") not in (
            True,
            "when-supplemented",
        ):
            continue
        operation_id = get_op.get("operationId")
        if not isinstance(operation_id, str) or not operation_id:
            msg = f"{spec_path}: frozen GET operation at {path_key!r} is missing 'operationId'"
            raise ValueError(msg)
        try:
            response_schema = get_op["responses"]["200"]["content"]["application/json"]["schema"]
        except (KeyError, TypeError) as exc:
            msg = (
                f"{spec_path}: frozen operation {operation_id!r} at {path_key!r} is missing "
                "responses.200.content['application/json'].schema"
            )
            raise ValueError(msg) from exc
        if not isinstance(response_schema, dict):
            msg = f"{spec_path}: schema for {operation_id!r} must be a mapping"
            raise ValueError(msg)

        root_schema = {
            "$schema": JSON_SCHEMA_2020_12,
            "components": components,
            **response_schema,
        }
        operation_validators[operation_id] = jsonschema.Draft202012Validator(
            root_schema,
            format_checker=format_checker,
        )

    component_validators: dict[str, Validator] = {}
    schemas_section = components.get("schemas")
    if isinstance(schemas_section, dict):
        for schema_name in schemas_section:
            if not isinstance(schema_name, str):
                continue
            component_root = {
                "$schema": JSON_SCHEMA_2020_12,
                "components": components,
                "$ref": f"#/components/schemas/{schema_name}",
            }
            component_validators[schema_name] = jsonschema.Draft202012Validator(
                component_root,
                format_checker=format_checker,
            )

    return ContractValidator(
        operation_validators=operation_validators,
        component_validators=component_validators,
        spec_path=spec_path,
    )


def resolve_default_spec(spec_arg: Path | None, default_spec_path: Path) -> Path:
    """Resolve an OpenAPI spec path from an explicit argument, CWD, or repository root."""
    if spec_arg is not None:
        return spec_arg
    if default_spec_path.is_file():
        return default_spec_path
    repo_fallback = Path(__file__).resolve().parents[4] / default_spec_path
    if repo_fallback.is_file():
        return repo_fallback
    return default_spec_path


def write_frozen_answers(
    answers: Sequence[tuple[str, str, Mapping[str, Any]]],
    out_dir: Path,
    *,
    validator: ContractValidator,
    prune_subdir: Path | None = None,
) -> list[Path]:
    """Validate every answer against ``validator`` and write sorted UTF-8 JSON files.

    If any answer fails validation, raises :class:`ContractValidationError`
    before writing or deleting any file.

    Args:
        answers: Sequence of ``(operation_id, address, payload)`` tuples.
        out_dir: Output root directory (files land at ``<out_dir>/<address>.json``).
        validator: Loaded :class:`ContractValidator`.
        prune_subdir: Optional subdirectory under ``out_dir`` (for example
            ``Path("v1/items")``) from which stale ``*.json`` files and empty
            subdirectories are removed after writing.

    Returns:
        List of written JSON file paths in the order of ``answers``.
    """
    for operation_id, address, payload in answers:
        validator.validate(operation_id, address, payload)

    written: list[Path] = []
    written_resolved: set[Path] = set()
    for _operation_id, address, payload in answers:
        relative = address.lstrip("/") + ".json"
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        target.write_text(encoded, encoding="utf-8")
        written.append(target)
        written_resolved.add(target.resolve())

    if prune_subdir is not None:
        prune_root = out_dir / prune_subdir
        if prune_root.is_dir():
            for existing in list(prune_root.rglob("*.json")):
                if existing.is_file() and existing.resolve() not in written_resolved:
                    existing.unlink()
            dirs = sorted(
                (path for path in prune_root.rglob("*") if path.is_dir()),
                key=lambda path: len(path.parts),
                reverse=True,
            )
            for directory in dirs:
                if not any(directory.iterdir()):
                    directory.rmdir()

    return written


def load_validated_published_sources(
    cur: psycopg.Cursor[Any],
    release_obj: ReleaseRow,
    referenced_source_ids: Iterable[str],
) -> tuple[SourceRow, ...]:
    """Read and validate ``published.source`` rows for ``release_obj``.

    Ensures at least one source row exists, every row carries a non-empty
    licence, and every identifier in ``referenced_source_ids`` is present.
    """
    raw_sources = load_published_release_sources(cur, release_obj.release_id)
    if not raw_sources:
        msg = (
            f"Release {release_obj.label!r} (id {release_obj.release_id}) has "
            "no rows in published.source; expected at least 1."
        )
        raise ValueError(msg)

    for src in raw_sources:
        if not src.licence:
            msg = (
                f"Release {release_obj.label!r} source {src.source_id!r} in published.source "
                "has no licence."
            )
            raise ValueError(msg)

    known_ids = {src.source_id for src in raw_sources}
    missing_ids = sorted({sid for sid in referenced_source_ids if sid not in known_ids})
    if missing_ids:
        msg = (
            f"Release {release_obj.label!r} references source(s) {missing_ids} missing from "
            "published.source."
        )
        raise ValueError(msg)

    return raw_sources


def resolve_published_release[TRelease](
    source_data: TRelease | psycopg.Connection[Any],
    release_type: type[TRelease],
    loader: Callable[[psycopg.Connection[Any], str], TRelease],
    release: str,
) -> TRelease:
    """Return ``source_data`` directly if already loaded, or load ``release`` from the DB."""
    if isinstance(source_data, release_type):
        return source_data
    return loader(cast("psycopg.Connection[Any]", source_data), release)


def group_rows_by_area[TRow](
    rows: Sequence[TRow],
    *,
    get_ars: Callable[[TRow], str],
    sort_key: Callable[[TRow], Any],
) -> dict[str, list[TRow]]:
    """Group ``rows`` by regional key and sort each area's rows by ``sort_key``."""
    grouped: dict[str, list[TRow]] = defaultdict(list)
    for row in rows:
        grouped[get_ars(row)].append(row)
    for area_rows in grouped.values():
        area_rows.sort(key=sort_key)
    return dict(grouped)


@dataclass(frozen=True)
class AreaFreezeSpec[TRelease]:
    """Declarative freeze description for a dataset with list-areas and per-area endpoints."""

    default_spec_path: Path
    prune_subdir: Path
    list_operation_id: str
    list_address: str
    area_operation_id: str
    area_address_template: str
    release_type: type[TRelease]
    load_release: Callable[[psycopg.Connection[Any], str], TRelease]
    list_areas: Callable[[TRelease], dict[str, Any]]
    get_area: Callable[[TRelease, str], dict[str, Any]]

    def load_contract_validator(self, spec_path: Path | None = None) -> ContractValidator:
        """Load the OpenAPI contract validator, defaulting to ``self.default_spec_path``."""
        return load_contract_validator(self.default_spec_path if spec_path is None else spec_path)

    def resolve_spec_path(self, spec_arg: Path | None = None) -> Path:
        """Resolve an explicit or default OpenAPI contract path for this dataset."""
        return resolve_default_spec(spec_arg, self.default_spec_path)

    def build_frozen_answers(self, data: TRelease) -> list[tuple[str, str, dict[str, Any]]]:
        """Build every frozen operation answer for ``data``."""
        return build_area_frozen_answers(data, self)

    def freeze_release(
        self,
        source_data: TRelease | psycopg.Connection[Any],
        out_dir: Path,
        *,
        release: str = "latest",
        spec_path: Path | None = None,
    ) -> list[Path]:
        """Validate every frozen read-API answer against the OpenAPI contract and write JSON files.

        Database reads touch only ``published.*`` (compatible with
        ``malenter_api``). Fails without writing if any answer violates the
        contract, and prunes stale JSON files under ``prune_subdir``.
        """
        return freeze_dataset_release(
            source_data,
            out_dir,
            self,
            release=release,
            spec_path=spec_path,
        )


def build_area_frozen_answers[TRelease](
    data: TRelease,
    spec: AreaFreezeSpec[TRelease],
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build the list-areas and per-area frozen read-API answers described by ``spec``."""
    answers: list[tuple[str, str, dict[str, Any]]] = []
    area_list = spec.list_areas(data)
    answers.append((spec.list_operation_id, spec.list_address, area_list))

    for entry in area_list["areas"]:
        ars = str(entry["ars"])
        answers.append(
            (
                spec.area_operation_id,
                spec.area_address_template.format(ars=ars),
                spec.get_area(data, ars),
            )
        )

    return answers


def freeze_dataset_release[TRelease](
    source_data: TRelease | psycopg.Connection[Any],
    out_dir: Path,
    spec: AreaFreezeSpec[TRelease],
    *,
    release: str = "latest",
    spec_path: Path | None = None,
) -> list[Path]:
    """Validate and write every frozen read-API answer described by ``spec`` to ``out_dir``."""
    effective_spec = spec.default_spec_path if spec_path is None else spec_path
    validator = load_contract_validator(effective_spec)
    data = resolve_published_release(source_data, spec.release_type, spec.load_release, release)
    answers = build_area_frozen_answers(data, spec)
    return write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=spec.prune_subdir,
    )
