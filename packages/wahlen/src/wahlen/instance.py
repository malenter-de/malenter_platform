"""Instance configuration readers for ``instances/<name>/elections/``.

Reads ``sources.toml``, ``places.toml``, ``gaps.toml`` and optional
``parties.toml``, ``checks.toml``, ``coming.toml``, ``council.toml`` and
``votes.toml`` beside an instance's ``instance.toml``, merging the country and
election-day state entries from the shipped source catalogue. Knows no
municipality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import cast

from election_files import ContestKind, ElectionKind
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import (
    AreaConfig,
    InstanceConfigError,
    ars_on_date,
    field_error,
    load_instance,
    optional_non_empty_str,
    read_toml,
    require_non_empty_str,
)
from malenter.intake import IntakeException
from wahlen._catalogue_merge import (
    DormantCatalogueSource as DormantCatalogueSource,
)
from wahlen._catalogue_merge import (
    ExcludedCatalogueSource as ExcludedCatalogueSource,
)
from wahlen._catalogue_merge import (
    resolve_instance_elections_and_checks,
)
from wahlen._sources_parse import (
    ElectionDecl as ElectionDecl,
)
from wahlen._sources_parse import (
    ElectionSourceDecl as ElectionSourceDecl,
)
from wahlen._sources_parse import (
    SourceFormat as SourceFormat,
)
from wahlen._sources_parse import (
    election_sort_key,
    parse_bilingual_text,
    parse_checks_file,
    parse_iso_date,
)
from wahlen._sources_parse import (
    known_source_formats as known_source_formats,
)
from wahlen.checks import AcceptedCheck
from wahlen.contest_continuations import (
    ContestContinuationRegistry,
    load_contest_continuations,
)
from wahlen.council import CouncilConfig, load_council_config
from wahlen.model import GapDef, GapMissing
from wahlen.parties import PartyRegistry, load_party_registry
from wahlen.places import PlacesConfig, load_places_config
from wahlen.records import (
    DEFAULT_MAX_AGE_DAYS,
    ComingConfig,
    RecordFinding,
    find_stale_or_past_records,
    load_coming_config,
)
from wahlen.votes import DirectVotesConfig, load_votes_config

_GAP_MISSING = frozenset({"everything", "votes", "districts", "places"})
DEFAULT_LICENCE = "CC-BY-4.0"


@dataclass(frozen=True)
class ElectionsInstanceConfig:
    """Complete validated elections configuration for one municipality instance."""

    root: Path
    area: AreaConfig
    licence: str
    elections: tuple[ElectionDecl, ...]
    places: PlacesConfig
    parties: PartyRegistry
    gaps: tuple[GapDef, ...]
    accepted_checks: tuple[AcceptedCheck, ...]
    coming: ComingConfig | None = None
    council: CouncilConfig | None = None
    intake_exceptions: tuple[IntakeException, ...] = ()
    votes: DirectVotesConfig | None = None
    excluded_sources: tuple[ExcludedCatalogueSource, ...] = ()
    dormant_sources: tuple[DormantCatalogueSource, ...] = ()
    contest_continuations: ContestContinuationRegistry = field(
        default_factory=load_contest_continuations
    )


def _parse_sources_toml(path: Path) -> tuple[ElectionDecl, ...]:
    """Parse a standalone ``sources.toml`` file without merging a catalogue."""
    from wahlen._instance_sources_parse import parse_instance_sources_file

    parsed = parse_instance_sources_file(path)
    if not parsed.elections:
        raise field_error(path, "election", "must be a non-empty list of tables")
    return tuple(sorted(parsed.elections, key=election_sort_key))


def _parse_gaps_toml(path: Path) -> tuple[GapDef, ...]:
    if not path.is_file():
        return ()
    raw = read_toml(path)
    raw_gaps = raw.get("gap", [])
    if not isinstance(raw_gaps, list):
        raise field_error(path, "gap", "must be a list of tables")
    gaps: list[GapDef] = []
    for idx, g_raw in enumerate(raw_gaps):
        prefix = f"gap[{idx}]"
        if not isinstance(g_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        kind_raw = require_non_empty_str(g_raw, "kind", path, f"{prefix}.kind")
        if kind_raw not in ELECTION_KINDS:
            raise field_error(
                path,
                f"{prefix}.kind",
                f"must be one of {sorted(ELECTION_KINDS)}, got {kind_raw!r}",
            )
        from_d = parse_iso_date(g_raw.get("from"), path, f"{prefix}.from")
        to_d = parse_iso_date(g_raw.get("to"), path, f"{prefix}.to")
        if to_d < from_d:
            raise field_error(path, f"{prefix}.to", f"({to_d}) precedes from ({from_d})")
        missing_raw = require_non_empty_str(g_raw, "missing", path, f"{prefix}.missing")
        if missing_raw not in _GAP_MISSING:
            raise field_error(
                path,
                f"{prefix}.missing",
                f"must be one of {sorted(_GAP_MISSING)}, got {missing_raw!r}",
            )
        contest_raw = optional_non_empty_str(g_raw, "contest", path, f"{prefix}.contest")
        if contest_raw is not None and contest_raw not in CONTEST_KINDS:
            raise field_error(
                path,
                f"{prefix}.contest",
                f"must be one of {sorted(CONTEST_KINDS)}, got {contest_raw!r}",
            )
        note = parse_bilingual_text(g_raw.get("note"), path, f"{prefix}.note")
        gaps.append(
            GapDef(
                kind=cast("ElectionKind", kind_raw),
                from_date=from_d,
                to_date=to_d,
                missing=cast("GapMissing", missing_raw),
                note=note,
                contest=cast("ContestKind | None", contest_raw),
            )
        )
    return tuple(gaps)


def _parse_checks_toml(path: Path) -> tuple[AcceptedCheck, ...]:
    accepted, _ = parse_checks_file(path, allow_without=True)
    return accepted


def resolve_instance_dir(instance_arg: str | Path) -> Path:
    """Resolve ``instance_arg`` as a directory path or bare name under ``instances/``."""
    candidate = Path(instance_arg)
    if candidate.is_dir():
        return candidate
    under_cwd = Path("instances") / candidate
    if under_cwd.is_dir():
        return under_cwd
    repo_root = Path(__file__).resolve().parents[4]
    under_repo = repo_root / "instances" / candidate
    if under_repo.is_dir():
        return under_repo
    raise InstanceConfigError(f"Instance directory not found: {instance_arg!r}")


def _require_key_on_every_election_day(
    area: AreaConfig, elections: Sequence[ElectionDecl], path: Path
) -> None:
    for election in elections:
        try:
            ars_on_date(area, election.election_date)
        except ValueError as exc:
            files = ", ".join(repr(source.file) for source in election.sources)
            raise InstanceConfigError(
                f"{path}: election {election.slug!r} ({files or 'no file'}): {exc}"
            ) from exc


def load_elections_instance(
    instance_dir: Path,
    *,
    catalogue_dir: Path | None = None,
) -> ElectionsInstanceConfig:
    """Load and validate ``instance.toml``, the catalogue and ``elections/*.toml``."""
    inst = load_instance(instance_dir)
    elections_dir = instance_dir / "elections"
    if not elections_dir.is_dir():
        raise InstanceConfigError(f"Elections configuration directory not found: {elections_dir}")

    wahlen_ds = next((d for d in inst.datasets if d.id == "wahlen"), None)
    licence = wahlen_ds.licence if wahlen_ds is not None else DEFAULT_LICENCE

    resolved = resolve_instance_elections_and_checks(
        inst.area,
        instance_dir=instance_dir,
        catalogue_dir=catalogue_dir,
    )
    _require_key_on_every_election_day(
        inst.area, resolved.elections, elections_dir / "sources.toml"
    )
    places = load_places_config(elections_dir / "places.toml")
    own_states = frozenset({inst.area.ars[:2], *(fk.ars[:2] for fk in inst.area.former_keys)})
    parties_path = elections_dir / "parties.toml"
    parties = load_party_registry(
        parties_path if parties_path.is_file() else None,
        allowed_states=own_states,
    )
    election_kinds_path = elections_dir / "election_kinds.toml"
    contest_continuations = load_contest_continuations(
        election_kinds_path if election_kinds_path.is_file() else None,
        allowed_states=own_states,
    )
    gaps = _parse_gaps_toml(elections_dir / "gaps.toml")
    coming = load_coming_config(elections_dir / "coming.toml")
    election_dates = {e.slug: e.election_date for e in resolved.elections}
    council = load_council_config(
        elections_dir / "council.toml",
        party_registry=parties,
        area=inst.area,
        election_dates=election_dates,
    )
    votes = load_votes_config(elections_dir / "votes.toml")

    return ElectionsInstanceConfig(
        root=instance_dir,
        area=inst.area,
        licence=licence,
        elections=resolved.elections,
        places=places,
        parties=parties,
        gaps=gaps,
        accepted_checks=resolved.accepted_checks,
        coming=coming,
        council=council,
        intake_exceptions=inst.intake_exceptions,
        votes=votes,
        excluded_sources=resolved.excluded_sources,
        dormant_sources=resolved.dormant_sources,
        contest_continuations=contest_continuations,
    )


def check_records_freshness(
    instance_dir: Path,
    *,
    today: date,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    catalogue_dir: Path | None = None,
) -> tuple[RecordFinding, ...]:
    """Load an instance's ``coming.toml``, ``council.toml`` and ``votes.toml`` and check freshness."""
    elections_dir = instance_dir / "elections"
    council_path = elections_dir / "council.toml"
    area: AreaConfig | None = None
    own_states: frozenset[str] | None = None
    election_dates: dict[str, date] | None = None
    if (instance_dir / "instance.toml").is_file():
        area = load_instance(instance_dir).area
        own_states = frozenset({area.ars[:2], *(fk.ars[:2] for fk in area.former_keys)})
        if council_path.is_file():
            resolved = resolve_instance_elections_and_checks(
                area, instance_dir=instance_dir, catalogue_dir=catalogue_dir
            )
            election_dates = {e.slug: e.election_date for e in resolved.elections}
    parties_path = elections_dir / "parties.toml"
    party_registry = load_party_registry(
        parties_path if parties_path.is_file() else None,
        allowed_states=own_states,
    )
    from wahlen import council as council_mod

    coming = load_coming_config(elections_dir / "coming.toml")
    council = council_mod.load_council_config(
        council_path,
        party_registry=party_registry,
        area=area,
        election_dates=election_dates,
    )
    votes = load_votes_config(elections_dir / "votes.toml", check_future=False)
    return find_stale_or_past_records(
        coming, council, votes, today=today, max_age_days=max_age_days
    )
