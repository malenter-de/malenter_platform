"""Shared read-API primitives, OpenAPI 3.1 contract validation and frozen JSON export.

Used by dataset application packages so
``published.release`` loading, RFC 9457 :class:`ProblemError` errors, OpenAPI
validation and deterministic JSON writing live in one place.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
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
SAFE_PARAM_RE = re.compile(r"[a-z0-9_-]+", re.ASCII)
_PATH_PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")


class FreezeError(ValueError):
    """Raised when frozen-answer generation or contract wiring fails."""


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

    @checker.checks("uuid")
    def _check_uuid(value: object) -> bool:
        if not isinstance(value, str):
            return True
        try:
            uuid.UUID(value)
        except ValueError:
            return False
        return True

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


@dataclass(frozen=True)
class PathParameterSpec:
    """One OpenAPI path parameter extracted from an ``x-frozen`` operation."""

    name: str
    validator: Validator


@dataclass(frozen=True)
class FrozenOperationContract:
    """Contract metadata for one ``x-frozen`` GET operation."""

    operation_id: str
    path_template: str
    parameters: tuple[PathParameterSpec, ...]
    x_frozen: bool | str


class ContractValidator:
    """Validate operation answers and problem payloads against an OpenAPI 3.1 file."""

    def __init__(
        self,
        *,
        operation_validators: Mapping[str, Validator],
        component_validators: Mapping[str, Validator],
        spec_path: Path,
        operation_contracts: Mapping[str, FrozenOperationContract] | None = None,
    ) -> None:
        self._operation_validators = dict(operation_validators)
        self._component_validators = dict(component_validators)
        self._operation_contracts = dict(operation_contracts or {})
        self.spec_path = spec_path

    @property
    def frozen_operations(self) -> tuple[str, ...]:
        """Return the ``operationId`` values marked ``x-frozen`` in the contract."""
        return tuple(self._operation_validators)

    @property
    def operation_contracts(self) -> Mapping[str, FrozenOperationContract]:
        """Return ``operationId`` -> :class:`FrozenOperationContract` for frozen operations."""
        return self._operation_contracts

    def get_operation_contract(self, operation_id: str) -> FrozenOperationContract:
        """Return the :class:`FrozenOperationContract` for ``operation_id``."""
        contract = self._operation_contracts.get(operation_id)
        if contract is None:
            msg = f"Operation {operation_id!r} is not declared as x-frozen in {self.spec_path}"
            raise FreezeError(msg)
        return contract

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


def _resolve_openapi_parameter(
    entry: Any,
    components: Mapping[str, Any],
    spec_path: Path,
    context: str,
) -> Mapping[str, Any]:
    if not isinstance(entry, Mapping):
        msg = f"{spec_path}: parameter in {context} must be a mapping"
        raise ValueError(msg)
    ref = entry.get("$ref")
    if ref is None:
        return entry
    if not isinstance(ref, str) or not ref.startswith("#/components/parameters/"):
        msg = f"{spec_path}: unsupported parameter $ref {ref!r} in {context}"
        raise ValueError(msg)
    ref_name = ref.removeprefix("#/components/parameters/")
    comp_params = components.get("parameters")
    if not isinstance(comp_params, Mapping) or ref_name not in comp_params:
        msg = f"{spec_path}: parameter $ref {ref!r} in {context} not found in components.parameters"
        raise ValueError(msg)
    resolved = comp_params[ref_name]
    if not isinstance(resolved, Mapping):
        msg = f"{spec_path}: components.parameters.{ref_name} must be a mapping"
        raise ValueError(msg)
    return resolved


def _extract_path_parameters(
    *,
    path_key: str,
    path_item: Mapping[str, Any],
    get_op: Mapping[str, Any],
    components: Mapping[str, Any],
    format_checker: jsonschema.FormatChecker,
    spec_path: Path,
    operation_id: str,
) -> tuple[PathParameterSpec, ...]:
    placeholders = _PATH_PLACEHOLDER_RE.findall(path_key)
    if len(set(placeholders)) != len(placeholders):
        msg = (
            f"{spec_path}: frozen operation {operation_id!r} path {path_key!r} repeats a parameter"
        )
        raise ValueError(msg)

    by_name: dict[str, Mapping[str, Any]] = {}
    for source_label, raw_list in (
        (f"path {path_key!r}", path_item.get("parameters")),
        (f"operation {operation_id!r}", get_op.get("parameters")),
    ):
        if raw_list is None:
            continue
        if not isinstance(raw_list, list):
            msg = f"{spec_path}: parameters in {source_label} must be a list"
            raise ValueError(msg)
        for item in raw_list:
            param = _resolve_openapi_parameter(item, components, spec_path, source_label)
            if param.get("in") != "path":
                continue
            name = param.get("name")
            if not isinstance(name, str) or not name:
                msg = f"{spec_path}: path parameter in {source_label} is missing 'name'"
                raise ValueError(msg)
            by_name[name] = param

    missing_decl = [name for name in placeholders if name not in by_name]
    if missing_decl:
        msg = (
            f"{spec_path}: frozen operation {operation_id!r} path {path_key!r} has "
            f"undeclared path parameter(s): {missing_decl}"
        )
        raise ValueError(msg)
    unused_decl = sorted(set(by_name) - set(placeholders))
    if unused_decl:
        msg = (
            f"{spec_path}: frozen operation {operation_id!r} declares path parameter(s) "
            f"{unused_decl} absent from path {path_key!r}"
        )
        raise ValueError(msg)

    specs: list[PathParameterSpec] = []
    for name in placeholders:
        param = by_name[name]
        param_schema = param.get("schema")
        if not isinstance(param_schema, Mapping):
            msg = (
                f"{spec_path}: path parameter {name!r} of operation {operation_id!r} "
                "is missing a schema mapping"
            )
            raise ValueError(msg)
        root_param_schema = {
            "$schema": JSON_SCHEMA_2020_12,
            "components": components,
            **param_schema,
        }
        specs.append(
            PathParameterSpec(
                name=name,
                validator=jsonschema.Draft202012Validator(
                    root_param_schema,
                    format_checker=format_checker,
                ),
            )
        )
    return tuple(specs)


def load_contract_validator(spec_path: Path) -> ContractValidator:
    """Parse an OpenAPI 3.1 YAML contract and build JSON Schema validators.

    Args:
        spec_path: Path to the OpenAPI YAML document.

    Returns:
        A :class:`ContractValidator` ready to validate every frozen operation
        and its path parameters.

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
    operation_contracts: dict[str, FrozenOperationContract] = {}

    for path_key, path_item in paths.items():
        if not isinstance(path_key, str) or not isinstance(path_item, dict):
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
        if operation_id in operation_validators:
            msg = f"{spec_path}: duplicate frozen operationId {operation_id!r}"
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

        param_specs = _extract_path_parameters(
            path_key=path_key,
            path_item=path_item,
            get_op=get_op,
            components=components,
            format_checker=format_checker,
            spec_path=spec_path,
            operation_id=operation_id,
        )

        root_schema = {
            "$schema": JSON_SCHEMA_2020_12,
            "components": components,
            **response_schema,
        }
        operation_validators[operation_id] = jsonschema.Draft202012Validator(
            root_schema,
            format_checker=format_checker,
        )
        operation_contracts[operation_id] = FrozenOperationContract(
            operation_id=operation_id,
            path_template=path_key,
            parameters=param_specs,
            x_frozen=get_op["x-frozen"],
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
        operation_contracts=operation_contracts,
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


def _leading_static_segments(path_template: str) -> tuple[str, ...]:
    segments: list[str] = []
    for seg in path_template.lstrip("/").split("/"):
        if not seg or "{" in seg or "}" in seg or seg.endswith(".json"):
            break
        segments.append(seg)
    return tuple(segments)


def _validate_prune_subdir_against_contracts(
    prune_subdir: Path,
    validator: ContractValidator,
) -> None:
    contracts = validator.operation_contracts
    if not contracts:
        msg = (
            f"Invalid prune_subdir {prune_subdir!r}: contract {validator.spec_path} "
            "declares no x-frozen operations to validate prune scope against"
        )
        raise FreezeError(msg)
    prune_parts = prune_subdir.parts
    static_prefixes: list[tuple[str, ...]] = []
    for contract in contracts.values():
        prefix = _leading_static_segments(contract.path_template)
        static_prefixes.append(prefix)
        if len(prefix) < len(prune_parts) or prefix[: len(prune_parts)] != prune_parts:
            msg = (
                f"Invalid prune_subdir {prune_subdir!r}: frozen operation "
                f"{contract.operation_id!r} ({contract.path_template!r}) does not lie "
                "under this dataset folder"
            )
            raise FreezeError(msg)

    common_len = min(len(p) for p in static_prefixes)
    common_prefix_list: list[str] = []
    for idx in range(common_len):
        candidate = static_prefixes[0][idx]
        if all(p[idx] == candidate for p in static_prefixes[1:]):
            common_prefix_list.append(candidate)
        else:
            break
    if len(prune_parts) < len(common_prefix_list):
        expected = "/".join(common_prefix_list)
        msg = (
            f"Invalid prune_subdir {prune_subdir!r}: broader than this dataset's "
            f"contract path prefix {expected!r}"
        )
        raise FreezeError(msg)


def _resolve_prune_root(
    out_dir: Path,
    prune_subdir: Path,
    validator: ContractValidator,
) -> Path:
    if (
        prune_subdir.is_absolute()
        or not prune_subdir.parts
        or any(part in {"", ".", ".."} for part in prune_subdir.parts)
    ):
        msg = (
            f"Invalid prune_subdir {prune_subdir!r}: must be a relative path "
            "strictly inside the freeze output directory"
        )
        raise FreezeError(msg)
    _validate_prune_subdir_against_contracts(prune_subdir, validator)
    out_resolved = out_dir.resolve()
    prune_root = (out_dir / prune_subdir).resolve()
    if prune_root == out_resolved or not prune_root.is_relative_to(out_resolved):
        msg = f"Invalid prune_subdir {prune_subdir!r}: resolves outside {out_dir}"
        raise FreezeError(msg)
    return prune_root


def _resolve_answer_target(out_dir: Path, address: str) -> Path:
    if not address.startswith("/") or len(address) < 2:
        msg = f"Invalid frozen answer address {address!r}: must start with '/'"
        raise FreezeError(msg)
    segments = address.lstrip("/").split("/")
    if any(seg in {"", ".", ".."} or "\\" in seg for seg in segments):
        msg = f"Unsafe frozen answer address {address!r}"
        raise FreezeError(msg)
    out_resolved = out_dir.resolve()
    rel_address = address.lstrip("/")
    filename = rel_address if rel_address.endswith(".json") else rel_address + ".json"
    target = out_dir / filename
    target_resolved = target.resolve()
    if target_resolved == out_resolved or not target_resolved.is_relative_to(out_resolved):
        msg = f"Frozen answer address {address!r} escapes output directory {out_dir}"
        raise FreezeError(msg)
    return target


def _write_text_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp-{secrets.token_hex(8)}"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_frozen_answers(
    answers: Sequence[tuple[str, str, Mapping[str, Any]]],
    out_dir: Path,
    *,
    validator: ContractValidator,
    prune_subdir: Path | None = None,
) -> list[Path]:
    """Validate every answer against ``validator`` and write sorted UTF-8 JSON files.

    Validates all addresses, checks for duplicate addresses, validates every
    payload against ``validator`` and serializes JSON before writing any file.
    Prunes stale ``*.json`` files strictly inside ``out_dir / prune_subdir``
    only after every new answer has been validated and written.

    Args:
        answers: Sequence of ``(operation_id, address, payload)`` tuples.
        out_dir: Output root directory (files land at ``<out_dir>/<address>.json``).
        validator: Loaded :class:`ContractValidator`.
        prune_subdir: Optional relative subdirectory strictly under ``out_dir``
            (for example ``Path("v1/items")``) from which stale ``*.json``
            files and empty subdirectories are removed after writing.

    Returns:
        List of written JSON file paths in the order of ``answers``.
    """
    prune_root = (
        _resolve_prune_root(out_dir, prune_subdir, validator) if prune_subdir is not None else None
    )

    seen_addresses: dict[str, str] = {}
    prepared: list[tuple[Path, str]] = []
    for operation_id, address, payload in answers:
        previous_op = seen_addresses.get(address)
        if previous_op is not None:
            msg = (
                f"Duplicate frozen answer address {address!r} "
                f"(produced by {previous_op!r} and {operation_id!r})"
            )
            raise FreezeError(msg)
        seen_addresses[address] = operation_id
        target = _resolve_answer_target(out_dir, address)
        if prune_subdir is not None:
            addr_parts = tuple(address.lstrip("/").split("/"))
            if (
                len(addr_parts) < len(prune_subdir.parts)
                or addr_parts[: len(prune_subdir.parts)] != prune_subdir.parts
            ):
                msg = (
                    f"Frozen answer address {address!r} lies outside dataset "
                    f"prune_subdir {prune_subdir!r}"
                )
                raise FreezeError(msg)
        validator.validate(operation_id, address, payload)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        prepared.append((target, encoded))

    written: list[Path] = []
    written_resolved: set[Path] = set()
    for target, encoded in prepared:
        _write_text_atomic(target, encoded)
        written.append(target)
        written_resolved.add(target.resolve())

    if prune_root is not None and prune_root.is_dir() and not prune_root.is_symlink():
        prune_root_resolved = prune_root.resolve()
        for existing in list(prune_root.rglob("*.json")):
            if existing.is_symlink() or not existing.is_file():
                continue
            existing_resolved = existing.resolve()
            if (
                existing_resolved.is_relative_to(prune_root_resolved)
                and existing_resolved not in written_resolved
            ):
                existing.unlink()
        dirs = sorted(
            (path for path in prune_root.rglob("*") if path.is_dir() and not path.is_symlink()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in dirs:
            if directory.resolve().is_relative_to(prune_root_resolved) and not any(
                directory.iterdir()
            ):
                directory.rmdir()

    return written


def load_validated_published_sources(
    cur: psycopg.Cursor[Any],
    release_obj: ReleaseRow,
    referenced_source_ids: Iterable[str],
    *,
    require_licence: bool = True,
) -> tuple[SourceRow, ...]:
    """Read and validate ``published.source`` rows for ``release_obj``.

    Ensures at least one source row exists, every row carries a non-empty
    licence when ``require_licence=True``, and every identifier in
    ``referenced_source_ids`` is present.
    """
    raw_sources = load_published_release_sources(cur, release_obj.release_id)
    if not raw_sources:
        msg = (
            f"Release {release_obj.label!r} (id {release_obj.release_id}) has "
            "no rows in published.source; expected at least 1."
        )
        raise ValueError(msg)

    if require_licence:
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
class FrozenOperation[TRelease]:
    """One ``x-frozen`` operation's parameter lister and answer builder."""

    list_params: Callable[[TRelease], Iterable[Mapping[str, Any]]]
    build_answer: Callable[[TRelease, Mapping[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class FreezeSpec[TRelease]:
    """Declarative freeze description for all ``x-frozen`` operations of a dataset."""

    default_spec_path: Path
    prune_subdir: Path
    release_type: type[TRelease]
    load_release: Callable[[psycopg.Connection[Any], str], TRelease]
    operations: Mapping[str, FrozenOperation[TRelease]]

    def load_contract_validator(self, spec_path: Path | None = None) -> ContractValidator:
        """Load the OpenAPI contract validator, defaulting to ``self.default_spec_path``."""
        return load_contract_validator(self.resolve_spec_path(spec_path))

    def resolve_spec_path(self, spec_arg: Path | None = None) -> Path:
        """Resolve an explicit or default OpenAPI contract path for this dataset."""
        return resolve_default_spec(spec_arg, self.default_spec_path)

    def build_frozen_answers(
        self,
        data: TRelease,
        *,
        spec_path: Path | None = None,
        validator: ContractValidator | None = None,
    ) -> list[tuple[str, str, dict[str, Any]]]:
        """Build every frozen operation answer for ``data`` from the contract paths."""
        effective_validator = (
            self.load_contract_validator(spec_path) if validator is None else validator
        )
        return build_frozen_answers(data, self, validator=effective_validator)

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
        ``malenter_api``). Fails without writing or pruning if any operation,
        parameter, address or payload violates the contract, and prunes stale
        JSON files strictly under ``prune_subdir`` only after writing succeeds.
        """
        return freeze_dataset_release(
            source_data,
            out_dir,
            self,
            release=release,
            spec_path=spec_path,
        )


def _format_and_validate_param(
    operation_id: str,
    param_spec: PathParameterSpec,
    raw_value: Any,
) -> str:
    if isinstance(raw_value, bool) or not isinstance(raw_value, (str, int)):
        msg = (
            f"Operation {operation_id!r} parameter {param_spec.name!r} has invalid value "
            f"{raw_value!r}: expected a string or integer"
        )
        raise FreezeError(msg)

    segment = raw_value if isinstance(raw_value, str) else str(raw_value)
    if SAFE_PARAM_RE.fullmatch(segment) is None:
        msg = (
            f"Operation {operation_id!r} parameter {param_spec.name!r} value {raw_value!r} "
            "is not a safe filename segment (must match [a-z0-9_-]+)"
        )
        raise FreezeError(msg)

    errors = sorted(
        param_spec.validator.iter_errors(raw_value),
        key=lambda err: (list(err.absolute_path), err.message),
    )
    if errors:
        msg = (
            f"Operation {operation_id!r} parameter {param_spec.name!r} value {raw_value!r} "
            f"violates the OpenAPI contract: {errors[0].message}"
        )
        raise FreezeError(msg)

    return segment


def _render_contract_address(
    contract: FrozenOperationContract,
    params: Mapping[str, Any],
) -> str:
    if not isinstance(params, Mapping):
        msg = (
            f"Operation {contract.operation_id!r} list_params yielded non-mapping "
            f"{type(params).__name__}"
        )
        raise FreezeError(msg)

    declared_names = {p.name for p in contract.parameters}
    given_names = set(params.keys())

    extra = sorted(given_names - declared_names)
    if extra:
        msg = (
            f"Operation {contract.operation_id!r} received parameter(s) not listed "
            f"in the contract: {', '.join(extra)}"
        )
        raise FreezeError(msg)

    missing = sorted(declared_names - given_names)
    if missing:
        msg = (
            f"Operation {contract.operation_id!r} is missing required contract "
            f"parameter(s): {', '.join(missing)}"
        )
        raise FreezeError(msg)

    rendered: dict[str, str] = {
        param_spec.name: _format_and_validate_param(
            contract.operation_id,
            param_spec,
            params[param_spec.name],
        )
        for param_spec in contract.parameters
    }
    return _PATH_PLACEHOLDER_RE.sub(lambda match: rendered[match.group(1)], contract.path_template)


def build_frozen_answers[TRelease](
    data: TRelease,
    spec: FreezeSpec[TRelease],
    *,
    validator: ContractValidator,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen read-API answer described by ``spec`` using ``validator``'s paths."""
    contract_ops = set(validator.frozen_operations)
    handler_ops = set(spec.operations.keys())

    missing_handlers = sorted(contract_ops - handler_ops)
    if missing_handlers:
        msg = (
            f"Contract {validator.spec_path} declares x-frozen operation(s) without "
            f"a freeze handler: {', '.join(missing_handlers)}"
        )
        raise FreezeError(msg)

    extra_handlers = sorted(handler_ops - contract_ops)
    if extra_handlers:
        msg = (
            f"Freeze specification declares handler(s) not marked x-frozen in "
            f"{validator.spec_path}: {', '.join(extra_handlers)}"
        )
        raise FreezeError(msg)

    answers: list[tuple[str, str, dict[str, Any]]] = []
    seen_addresses: dict[str, str] = {}
    for operation_id in validator.frozen_operations:
        contract = validator.get_operation_contract(operation_id)
        handler = spec.operations[operation_id]
        for params in handler.list_params(data):
            address = _render_contract_address(contract, params)
            previous_op = seen_addresses.get(address)
            if previous_op is not None:
                msg = (
                    f"Duplicate frozen answer address {address!r} "
                    f"(produced by {previous_op!r} and {operation_id!r})"
                )
                raise FreezeError(msg)
            seen_addresses[address] = operation_id
            answers.append((operation_id, address, handler.build_answer(data, dict(params))))

    return answers


def freeze_dataset_release[TRelease](
    source_data: TRelease | psycopg.Connection[Any],
    out_dir: Path,
    spec: FreezeSpec[TRelease],
    *,
    release: str = "latest",
    spec_path: Path | None = None,
) -> list[Path]:
    """Validate and write every frozen read-API answer described by ``spec`` to ``out_dir``."""
    validator = spec.load_contract_validator(spec_path)
    data = resolve_published_release(source_data, spec.release_type, spec.load_release, release)
    answers = build_frozen_answers(data, spec, validator=validator)
    return write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=spec.prune_subdir,
    )
