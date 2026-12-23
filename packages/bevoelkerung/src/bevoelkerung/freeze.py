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
    AreaFreezeSpec,
    ContractValidationError,
    ContractValidator,
)

DEFAULT_SPEC_PATH = Path("spec/api/bevoelkerung.openapi.yaml")

_FREEZE_SPEC: AreaFreezeSpec[PublishedPopulationRelease] = AreaFreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("v1/population"),
    list_operation_id="listPopulationAreas",
    list_address="/v1/population",
    area_operation_id="getPopulation",
    area_address_template="/v1/population/{ars}",
    release_type=PublishedPopulationRelease,
    load_release=load_release,
    list_areas=list_population_areas,
    get_area=get_population,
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
