"""Freeze every ``x-frozen: true`` read-API answer of a population release to JSON files.

Delegates validation and JSON export to :mod:`malenter.freeze`. Knows no
municipality.
"""

from __future__ import annotations

from pathlib import Path

from bevoelkerung.answers import (
    PublishedPopulationRelease,
    get_population,
    list_population_areas,
    load_release,
)
from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    FreezeSpec,
    FrozenOperation,
)

DEFAULT_SPEC_PATH = Path("spec/api/bevoelkerung.openapi.yaml")

_FREEZE_SPEC: FreezeSpec[PublishedPopulationRelease] = FreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("v1/population"),
    release_type=PublishedPopulationRelease,
    load_release=load_release,
    operations={
        "listPopulationAreas": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_population_areas(data),
        ),
        "getPopulation": FrozenOperation(
            list_params=lambda data: (
                {"ars": str(entry["ars"])} for entry in list_population_areas(data)["areas"]
            ),
            build_answer=lambda data, params: get_population(data, str(params["ars"])),
        ),
    },
)

load_contract_validator = _FREEZE_SPEC.load_contract_validator
resolve_spec_path = _FREEZE_SPEC.resolve_spec_path
build_frozen_answers = _FREEZE_SPEC.build_frozen_answers
freeze_release = _FREEZE_SPEC.freeze_release

__all__ = [
    "DEFAULT_SPEC_PATH",
    "ContractValidationError",
    "ContractValidator",
    "build_frozen_answers",
    "freeze_release",
    "load_contract_validator",
    "resolve_spec_path",
]
