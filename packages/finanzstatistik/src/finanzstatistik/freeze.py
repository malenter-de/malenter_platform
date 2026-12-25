"""Freeze every ``x-frozen: true`` read-API answer of a finance-statistics release to JSON files.

Delegates validation and JSON export to :mod:`malenter.freeze`. Knows no
municipality.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from finanzstatistik.answers import (
    PublishedFinanceStatsRelease,
    get_finance_stats,
    list_finance_stats_areas,
    load_release,
)
from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    FreezeSpec,
    FrozenOperation,
)

DEFAULT_SPEC_PATH = Path("spec/api/finanzstatistik.openapi.yaml")


def _get_finance_stats_checked(
    data: PublishedFinanceStatsRelease,
    ars: str,
) -> dict[str, Any]:
    return get_finance_stats(data, ars, require_stored_checks=True)


_FREEZE_SPEC: FreezeSpec[PublishedFinanceStatsRelease] = FreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("v1/finance-stats"),
    release_type=PublishedFinanceStatsRelease,
    load_release=load_release,
    operations={
        "listFinanceStatsAreas": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_finance_stats_areas(data),
        ),
        "getFinanceStats": FrozenOperation(
            list_params=lambda data: (
                {"ars": str(entry["ars"])} for entry in list_finance_stats_areas(data)["areas"]
            ),
            build_answer=lambda data, params: _get_finance_stats_checked(data, str(params["ars"])),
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
