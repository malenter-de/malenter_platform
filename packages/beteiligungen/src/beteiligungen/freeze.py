"""Freeze every ``x-frozen: true`` read-API answer of a ``beteiligungen`` release to JSON.

Delegates OpenAPI 3.1 validation and deterministic JSON writing to
:mod:`malenter.freeze`. Knows no municipality and no organisation.
"""

from __future__ import annotations

from pathlib import Path

from beteiligungen.answers import (
    PublishedHoldingsRelease,
    get_organisation,
    list_organisation_areas,
    list_organisations,
    load_release,
)
from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    FreezeSpec,
    FrozenOperation,
)

DEFAULT_SPEC_PATH = Path("spec/api/beteiligungen.openapi.yaml")


def _iter_org_params(data: PublishedHoldingsRelease) -> tuple[dict[str, str], ...]:
    params: list[dict[str, str]] = []
    for area_entry in list_organisation_areas(data)["areas"]:
        ars = str(area_entry["ars"])
        org_list = list_organisations(data, ars)
        for org_entry in org_list["organisations"]:
            params.append({"ars": ars, "key": str(org_entry["key"])})
    return tuple(params)


_FREEZE_SPEC: FreezeSpec[PublishedHoldingsRelease] = FreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("v1/organisations"),
    release_type=PublishedHoldingsRelease,
    load_release=load_release,
    operations={
        "listOrganisationAreas": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_organisation_areas(data),
        ),
        "listOrganisations": FrozenOperation(
            list_params=lambda data: (
                {"ars": str(entry["ars"])} for entry in list_organisation_areas(data)["areas"]
            ),
            build_answer=lambda data, params: list_organisations(data, str(params["ars"])),
        ),
        "getOrganisation": FrozenOperation(
            list_params=_iter_org_params,
            build_answer=lambda data, params: get_organisation(
                data, str(params["ars"]), str(params["key"])
            ),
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
