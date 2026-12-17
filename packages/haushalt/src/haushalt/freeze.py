"""Freeze every ``x-frozen: true`` read-API answer of a budget release to JSON files.

Usage::

    python -m haushalt.freeze --release <label or "latest"> --out <dir> [--spec <path>]

Reads ``MALENTER_DATABASE_URL`` through :mod:`malenter.config` (never
``os.environ`` directly), queries ``published.*`` via :mod:`haushalt.answers`,
validates every generated answer against the OpenAPI 3.1 contract before
writing, and writes deterministic UTF-8 JSON with sorted keys.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import jsonschema
import psycopg
import yaml
from jsonschema.protocols import Validator

from haushalt.answers import (
    ProblemError,
    PublishedRelease,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
    load_product_areas,
    load_release,
)
from malenter import config, db

DEFAULT_SPEC_PATH = Path("spec/api/haushalt.openapi.yaml")
JSON_SCHEMA_2020_12 = "https://json-schema.org/draft/2020-12/schema"


class ContractValidationError(ValueError):
    """Raised when a generated answer does not match the OpenAPI contract."""

    def __init__(self, *, address: str, fault: str) -> None:
        self.address = address
        self.fault = fault
        super().__init__(f"{address}: {fault}")


def _build_format_checker() -> jsonschema.FormatChecker:
    checker = jsonschema.FormatChecker()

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
        if not value or any(ch.isspace() for ch in value):
            return False
        parts = urlsplit(value)
        return bool(parts.scheme) and bool(parts.netloc or parts.path)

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
            operation_id: OpenAPI ``operationId`` (for example ``"getPlan"``).
            address: Logical API path (for example ``"/v1/budget/999990000000/plans/2026"``).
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


def load_contract_validator(spec_path: Path = DEFAULT_SPEC_PATH) -> ContractValidator:
    """Parse an OpenAPI 3.1 YAML contract and build JSON Schema validators.

    Args:
        spec_path: Path to the OpenAPI YAML document.

    Returns:
        A :class:`ContractValidator` ready to validate every frozen operation.

    Raises:
        FileNotFoundError: If ``spec_path`` does not exist.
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
        if not isinstance(get_op, dict) or get_op.get("x-frozen") is not True:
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


def build_frozen_answers(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen operation answer for ``data``.

    Args:
        data: In-memory release snapshot read from ``published.*``.
        product_areas: Optional product-area digit-to-name table; defaults to
            ``haushalt/frameworks/product_areas.toml``.

    Returns:
        Ordered list of ``(operation_id, address, payload)`` tuples.
    """
    areas_table = load_product_areas() if product_areas is None else product_areas
    answers: list[tuple[str, str, dict[str, Any]]] = []

    budgets_payload = list_budgets(data)
    answers.append(("listBudgets", "/v1/budget", budgets_payload))

    units_by_year: dict[int, list[str]] = {}
    for unit in data.units:
        units_by_year.setdefault(unit.plan_year, []).append(unit.slug)
    for slugs in units_by_year.values():
        slugs.sort()

    for entry in budgets_payload["budgets"]:
        ars = str(entry["area"]["ars"])
        answers.append(("getBudget", f"/v1/budget/{ars}", get_budget(data, ars)))
        answers.append(("listDocuments", f"/v1/budget/{ars}/documents", list_documents(data, ars)))

        for plan_year in entry["plan_years"]:
            year = int(plan_year)
            plan_payload = get_plan(data, ars, year)
            answers.append(("getPlan", f"/v1/budget/{ars}/plans/{year}", plan_payload))

            for lens in plan_payload["lenses"]:
                lens_id = str(lens)
                answers.append(
                    (
                        "getLens",
                        f"/v1/budget/{ars}/plans/{year}/lenses/{lens_id}",
                        get_lens(data, ars, year, lens_id, product_areas=areas_table),
                    )
                )

            for slug in units_by_year.get(year, ()):
                answers.append(
                    (
                        "getUnit",
                        f"/v1/budget/{ars}/plans/{year}/units/{slug}",
                        get_unit(data, ars, year, slug, product_areas=areas_table),
                    )
                )

    return answers


def freeze_release(
    source: PublishedRelease | psycopg.Connection[Any],
    out_dir: Path,
    *,
    release: str = "latest",
    spec_path: Path = DEFAULT_SPEC_PATH,
    product_areas: Mapping[str, str] | None = None,
) -> list[Path]:
    """Validate and write every frozen answer of a release to ``out_dir``.

    Every answer is validated against ``spec_path`` before any file is written.
    If any answer fails validation, :class:`ContractValidationError` is raised
    naming the address and fault and nothing is written.

    Args:
        source: Either an in-memory :class:`PublishedRelease` or an open
            ``psycopg`` connection.
        out_dir: Output root directory (files land at ``<out_dir>/<address>.json``).
        release: Release label or ``"latest"`` (used when ``source`` is a connection).
        spec_path: Path to the OpenAPI 3.1 contract YAML file.
        product_areas: Optional product-area digit-to-name mapping.

    Returns:
        List of written JSON file paths in deterministic order.
    """
    validator = load_contract_validator(spec_path)
    data = source if isinstance(source, PublishedRelease) else load_release(source, release=release)
    answers = build_frozen_answers(data, product_areas=product_areas)

    # Validate every answer against the contract before writing any file.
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

    # Prune only stale frozen JSON answers under <out_dir>/v1/budget/ and empty
    # subdirectories within it, leaving all unrelated files in out_dir untouched.
    budget_root = out_dir / "v1" / "budget"
    if budget_root.is_dir():
        for existing in list(budget_root.rglob("*.json")):
            if existing.is_file() and existing.resolve() not in written_resolved:
                existing.unlink()
        dirs = sorted(
            (path for path in budget_root.rglob("*") if path.is_dir()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in dirs:
            if not any(directory.iterdir()):
                directory.rmdir()

    return written


def _resolve_default_spec(spec_arg: Path | None) -> Path:
    if spec_arg is not None:
        return spec_arg
    if DEFAULT_SPEC_PATH.is_file():
        return DEFAULT_SPEC_PATH
    repo_fallback = Path(__file__).resolve().parents[4] / DEFAULT_SPEC_PATH
    if repo_fallback.is_file():
        return repo_fallback
    return DEFAULT_SPEC_PATH


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt.freeze",
        description="Write frozen budget read-API answers as validated UTF-8 JSON files.",
    )
    parser.add_argument(
        "--release",
        required=True,
        help='Release label (for example "2026-12-17.1") or "latest".',
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output directory for the frozen JSON files.",
    )
    parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help=f"Path to the OpenAPI contract (default: {DEFAULT_SPEC_PATH}).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.freeze`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any configuration, database or validation error.
    """
    args = _build_parser().parse_args(argv)
    try:
        spec_path = _resolve_default_spec(args.spec)
        # Validate the spec path early before opening a database connection.
        load_contract_validator(spec_path)

        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            written = freeze_release(
                conn,
                args.out,
                release=args.release,
                spec_path=spec_path,
            )
    except (
        config.ConfigError,
        ProblemError,
        ContractValidationError,
        psycopg.Error,
        OSError,
        ValueError,
        yaml.YAMLError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {len(written)} files to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
