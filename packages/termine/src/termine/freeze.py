"""Freeze every ``x-frozen: true`` read-API answer of a calendar release via :mod:`malenter.freeze`.

Validates ``/api/v1/dates.json``, ``/api/v1/feeds.json`` and
``/api/v1/sources.json`` against ``spec/api/termine.openapi.yaml``. Knows no
municipality.
"""

from __future__ import annotations

from pathlib import Path

from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    FreezeSpec,
    FrozenOperation,
)
from termine.answers import (
    PublishedTermineRelease,
    list_dates,
    list_feeds,
    list_sources,
    load_release,
)

DEFAULT_SPEC_PATH = Path("spec/api/termine.openapi.yaml")

_FREEZE_SPEC: FreezeSpec[PublishedTermineRelease] = FreezeSpec(
    default_spec_path=DEFAULT_SPEC_PATH,
    prune_subdir=Path("api/v1"),
    release_type=PublishedTermineRelease,
    load_release=load_release,
    operations={
        "listDates": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_dates(data),
        ),
        "listFeeds": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_feeds(data),
        ),
        "listSources": FrozenOperation(
            list_params=lambda _data: ({},),
            build_answer=lambda data, _params: list_sources(data),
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
