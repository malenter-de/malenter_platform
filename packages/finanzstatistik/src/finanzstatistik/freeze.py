"""Freeze every ``x-frozen: true`` read-API answer of a finance-statistics release to JSON files.

Delegates validation and JSON export to :mod:`malenter.freeze`. Knows no
municipality.
"""

from __future__ import annotations

from pathlib import Path

from finanzstatistik.answers import (
    PublishedFinanceStatsRelease,
    get_finance_stats,
    list_finance_stats_areas,
    load_release,
)
from malenter.freeze import (
    AreaFreezeSpec,
    ContractValidationError,
    ContractValidator,
)

DEFAULT_SPEC_PATH = Path("spec/api/finanzstatistik.openapi.yaml")

_FREEZE_SPEC: AreaFreezeSpec[PublishedFinanceStatsRelease] = AreaFreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("v1/finance-stats"),
    list_operation_id="listFinanceStatsAreas",
    list_address="/v1/finance-stats",
    area_operation_id="getFinanceStats",
    area_address_template="/v1/finance-stats/{ars}",
    release_type=PublishedFinanceStatsRelease,
    load_release=load_release,
    list_areas=list_finance_stats_areas,
    get_area=get_finance_stats,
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
