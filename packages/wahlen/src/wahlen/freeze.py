"""Freeze all ``wahlen`` read-API views to validated, deterministic JSON files.

Reads official files strictly through :mod:`wahlen.verified_sources` after
verifying every file's SHA-256 against the instance's ``sources.toml``, checks
every rule, validates every answer against ``spec/api/wahlen.openapi.yaml``,
and writes deterministic UTF-8 JSON via :mod:`malenter.freeze`. Also freezes
``coming.json``, ``council.json`` and ``direct-votes.json`` when
``coming.toml`` / ``council.toml`` / ``votes.toml`` are present in the
instance.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from malenter.freeze import (
    ContractValidationError as ContractValidationError,
)
from malenter.freeze import (
    ContractValidator as ContractValidator,
)
from malenter.freeze import format_iso_utc
from wahlen._freeze_output import freeze_prepared_data as freeze_prepared_data
from wahlen.answers import (
    DEFAULT_SPEC_PATH as DEFAULT_SPEC_PATH,
)
from wahlen.answers import (
    PRUNE_SUBDIR as PRUNE_SUBDIR,
)
from wahlen.answers import (
    build_frozen_answers as build_frozen_answers,
)
from wahlen.answers import prepare_wahlen_data
from wahlen.instance import ElectionsInstanceConfig, load_elections_instance
from wahlen.model import ReleaseMeta
from wahlen.verified_sources import (
    MAX_CONCURRENT_READS as MAX_CONCURRENT_READS,
)
from wahlen.verified_sources import (
    SourceHashMismatchError as SourceHashMismatchError,
)
from wahlen.verified_sources import (
    _read_verified_source as _read_verified_source,
)
from wahlen.verified_sources import (
    load_election_inputs_from_archive as load_election_inputs_from_archive,
)
from wahlen.verified_sources import (
    read_verified_election_source as read_verified_election_source,
)


def default_release_meta(
    cfg: ElectionsInstanceConfig,
    *,
    release_label: str | None = None,
    released_at: str | None = None,
) -> ReleaseMeta:
    """Build deterministic ``ReleaseMeta`` derived from source retrieval dates."""
    latest_date = max(src.meta.retrieved_on for decl in cfg.elections for src in decl.sources)
    label = release_label if release_label is not None else f"{latest_date.isoformat()}.1"
    timestamp = (
        format_iso_utc(released_at)
        if released_at is not None
        else f"{latest_date.isoformat()}T00:00:00Z"
    )
    return ReleaseMeta(label=label, released_at=timestamp, licence=cfg.licence)


def freeze_instance(
    instance_dir: Path,
    archive_dir: Path | Mapping[str, Path],
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    release_label: str | None = None,
    released_at: str | None = None,
    catalogue_dir: Path | None = None,
) -> list[Path]:
    """Read, check, validate and freeze all election answers for an instance."""
    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    inputs = load_election_inputs_from_archive(cfg, archive_dir)
    release = default_release_meta(
        cfg,
        release_label=release_label,
        released_at=released_at,
    )
    data = prepare_wahlen_data(
        release=release,
        area=cfg.area,
        elections=inputs,
        places_config=cfg.places,
        party_registry=cfg.parties,
        gaps=cfg.gaps,
        accepted_checks=cfg.accepted_checks,
        coming=cfg.coming,
        council=cfg.council,
        contest_continuations=cfg.contest_continuations,
    )
    return freeze_prepared_data(data, out_dir, spec_path=spec_path, votes=cfg.votes)


__all__ = [
    "DEFAULT_SPEC_PATH",
    "ContractValidationError",
    "ContractValidator",
    "SourceHashMismatchError",
    "build_frozen_answers",
    "default_release_meta",
    "freeze_instance",
    "freeze_prepared_data",
    "load_election_inputs_from_archive",
    "read_verified_election_source",
]
