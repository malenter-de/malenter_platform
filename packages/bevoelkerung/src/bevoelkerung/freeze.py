"""Freeze every ``x-frozen: true`` read-API answer of a population release to JSON files.

Validates every generated answer against ``spec/api/bevoelkerung.openapi.yaml``
before writing deterministic sorted UTF-8 JSON files under the paths of their
addresses. Knows no municipality.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg

from bevoelkerung.answers import (
    PublishedPopulationRelease,
    get_population,
    list_population_areas,
    load_release,
)
from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    resolve_default_spec,
    write_frozen_answers,
)
from malenter.freeze import (
    load_contract_validator as _load_contract_validator,
)

DEFAULT_SPEC_PATH = Path("spec/api/bevoelkerung.openapi.yaml")

__all__ = [
    "DEFAULT_SPEC_PATH",
    "ContractValidationError",
    "ContractValidator",
    "build_frozen_answers",
    "freeze_release",
    "load_contract_validator",
    "resolve_spec_path",
]


def load_contract_validator(spec_path: Path = DEFAULT_SPEC_PATH) -> ContractValidator:
    """Parse ``spec/api/bevoelkerung.openapi.yaml`` and build JSON Schema validators."""
    return _load_contract_validator(spec_path)


def resolve_spec_path(spec_arg: Path | None = None) -> Path:
    """Resolve the population OpenAPI spec path from an argument, CWD, or repository root."""
    return resolve_default_spec(spec_arg, DEFAULT_SPEC_PATH)


def build_frozen_answers(
    data: PublishedPopulationRelease,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen operation answer for ``data``.

    Returns:
        Ordered list of ``(operation_id, address, payload)`` tuples.
    """
    answers: list[tuple[str, str, dict[str, Any]]] = []
    area_list = list_population_areas(data)
    answers.append(("listPopulationAreas", "/v1/population", area_list))

    for entry in area_list["areas"]:
        ars = str(entry["ars"])
        answers.append(("getPopulation", f"/v1/population/{ars}", get_population(data, ars)))

    return answers


def freeze_release(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    out_dir: Path,
    *,
    release: str = "latest",
    spec_path: Path = DEFAULT_SPEC_PATH,
) -> list[Path]:
    """Validate and write every frozen population read-API answer to ``out_dir``.

    Every answer is validated against ``spec_path`` before any file is written.
    Database reads touch only ``published.*``, so this works under ``malenter_api``.

    Args:
        source_data: Either an in-memory :class:`PublishedPopulationRelease` or
            an open ``psycopg`` connection (with at least ``malenter_api`` rights).
        out_dir: Output root directory (files land at ``<out_dir>/<address>.json``).
        release: Release label or ``"latest"`` (used when ``source_data`` is a connection).
        spec_path: Path to the OpenAPI 3.1 contract YAML file.

    Returns:
        List of written JSON file paths in deterministic order.
    """
    validator = load_contract_validator(spec_path)
    data = (
        source_data
        if isinstance(source_data, PublishedPopulationRelease)
        else load_release(source_data, release=release)
    )
    answers = build_frozen_answers(data)
    return write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=Path("v1/population"),
    )
