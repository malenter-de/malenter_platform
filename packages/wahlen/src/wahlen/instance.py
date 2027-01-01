"""Instance configuration readers for ``instances/<name>/elections/``.

Reads ``sources.toml``, ``places.toml``, ``gaps.toml`` and optional
``parties.toml``, ``checks.toml``, ``coming.toml``, ``council.toml`` and
``votes.toml`` beside an instance's ``instance.toml``. Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

from election_files import (
    ContestKind,
    ElectionKind,
    get_format,
    registered_format_names,
)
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
    validate_url,
)
from malenter.intake import IntakeException
from wahlen.checks import AcceptedCheck, AcceptedDifference
from wahlen.council import CouncilConfig, load_council_config
from wahlen.model import (
    BilingualText,
    GapDef,
    GapMissing,
    SourceChannel,
    SourceMeta,
    SourceRole,
)
from wahlen.parties import PartyRegistry, load_party_registry
from wahlen.places import PlacesConfig, load_places_config
from wahlen.records import ComingConfig, load_coming_config
from wahlen.votes import DirectVotesConfig, load_votes_config

SourceFormat = str
_SOURCE_CHANNELS = frozenset({"official", "archived", "mirror", "transcribed"})
_SOURCE_ROLES = frozenset({"primary", "second_source", "reference"})
_GAP_MISSING = frozenset({"everything", "votes", "districts", "places"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_LICENCE = "CC-BY-4.0"


def known_source_formats() -> frozenset[str]:
    """Return every source format currently registered in ``election_files``."""
    return registered_format_names()


@dataclass(frozen=True)
class ElectionSourceDecl:
    """One declared file for an election in ``sources.toml``."""

    meta: SourceMeta
    format: SourceFormat
    file: str
    archive: str | None = None
    companion: str | None = None
    companion_sha256: str | None = None
    state_prefix: str | None = None
    area_name: str | None = None
    transcription: str | None = None
    member: str | None = None
    area_key: str | None = None
    encoding: str | None = None


@dataclass(frozen=True)
class ElectionDecl:
    """One election declared in ``sources.toml``."""

    slug: str
    kind: ElectionKind
    election_date: date
    round: int
    title: BilingualText
    sources: tuple[ElectionSourceDecl, ...]
    note: BilingualText | None = None
    votes_per_voter: int | None = None
    votes_per_voter_source: str | None = None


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


def _parse_iso_date(raw: Any, path: Path, field: str) -> date:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise field_error(path, field, f"must be YYYY-MM-DD, got {raw!r}") from exc
    raise field_error(path, field, f"must be a date, got {type(raw).__name__}")


def _parse_text(raw: Any, path: Path, field: str) -> BilingualText:
    if not isinstance(raw, Mapping):
        raise field_error(path, field, "must be a table with 'de' and 'en'")
    return BilingualText(
        de=require_non_empty_str(raw, "de", path, f"{field}.de"),
        en=require_non_empty_str(raw, "en", path, f"{field}.en"),
    )


def _parse_sources_toml(path: Path) -> tuple[ElectionDecl, ...]:
    raw = read_toml(path)
    raw_elections = raw.get("election", [])
    if not isinstance(raw_elections, list) or not raw_elections:
        raise field_error(path, "election", "must be a non-empty list of tables")

    declarations: list[ElectionDecl] = []
    seen_slugs: set[str] = set()
    seen_source_ids: set[str] = set()

    for idx, e_raw in enumerate(raw_elections):
        prefix = f"election[{idx}]"
        if not isinstance(e_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        slug = require_non_empty_str(e_raw, "slug", path, f"{prefix}.slug")
        if slug in seen_slugs:
            raise field_error(path, f"{prefix}.slug", f"duplicate election slug {slug!r}")
        seen_slugs.add(slug)

        kind_raw = require_non_empty_str(e_raw, "kind", path, f"{prefix}.kind")
        if kind_raw not in ELECTION_KINDS:
            raise field_error(
                path,
                f"{prefix}.kind",
                f"must be one of {sorted(ELECTION_KINDS)}, got {kind_raw!r}",
            )
        el_date = _parse_iso_date(e_raw.get("date"), path, f"{prefix}.date")
        round_raw = e_raw.get("round", 1)
        if isinstance(round_raw, bool) or not isinstance(round_raw, int) or round_raw not in (1, 2):
            raise field_error(path, f"{prefix}.round", f"must be 1 or 2, got {round_raw!r}")
        title = _parse_text(e_raw.get("title"), path, f"{prefix}.title")
        note = (
            _parse_text(e_raw["note"], path, f"{prefix}.note")
            if "note" in e_raw and e_raw["note"] is not None
            else None
        )
        vpv_raw = e_raw.get("votes_per_voter")
        votes_per_voter: int | None = None
        if vpv_raw is not None:
            if isinstance(vpv_raw, bool) or not isinstance(vpv_raw, int) or vpv_raw < 1:
                raise field_error(
                    path, f"{prefix}.votes_per_voter", f"must be an integer >= 1, got {vpv_raw!r}"
                )
            votes_per_voter = vpv_raw
        vpv_source = optional_non_empty_str(
            e_raw, "votes_per_voter_source", path, f"{prefix}.votes_per_voter_source"
        )
        if votes_per_voter is not None and vpv_source is None and note is None:
            raise field_error(
                path,
                f"{prefix}.votes_per_voter",
                "requires 'votes_per_voter_source' or 'note' citing the statutory basis",
            )

        raw_sources = e_raw.get("source")
        if not isinstance(raw_sources, list) or not raw_sources:
            raise field_error(path, f"{prefix}.source", "must be a non-empty list of tables")

        parsed_sources: list[ElectionSourceDecl] = []
        primary_count = 0
        for s_idx, s_raw in enumerate(raw_sources):
            sp = f"{prefix}.source[{s_idx}]"
            if not isinstance(s_raw, Mapping):
                raise field_error(path, sp, "must be a table")
            sid = require_non_empty_str(s_raw, "id", path, f"{sp}.id")
            if sid in seen_source_ids:
                raise field_error(path, f"{sp}.id", f"duplicate source id {sid!r}")
            seen_source_ids.add(sid)

            fmt_raw = require_non_empty_str(s_raw, "format", path, f"{sp}.format")
            allowed_formats = known_source_formats()
            if fmt_raw not in allowed_formats:
                raise field_error(
                    path,
                    f"{sp}.format",
                    f"must be one of {sorted(allowed_formats)}, got {fmt_raw!r}",
                )
            fmt_spec = get_format(fmt_raw)
            archive_name = optional_non_empty_str(s_raw, "archive", path, f"{sp}.archive")
            rel_file = require_non_empty_str(s_raw, "file", path, f"{sp}.file")
            companion = optional_non_empty_str(s_raw, "companion", path, f"{sp}.companion")
            companion_sha256 = optional_non_empty_str(
                s_raw, "companion_sha256", path, f"{sp}.companion_sha256"
            )
            if fmt_spec.needs_companion and companion is None:
                raise field_error(path, f"{sp}.companion", f"is required for format {fmt_raw!r}")
            if not fmt_spec.needs_companion and companion is not None:
                raise field_error(path, f"{sp}.companion", f"is not used by format {fmt_raw!r}")
            if companion is not None and companion_sha256 is None:
                raise field_error(
                    path, f"{sp}.companion_sha256", "is required whenever 'companion' is set"
                )
            if companion is None and companion_sha256 is not None:
                raise field_error(
                    path, f"{sp}.companion", "must be set when 'companion_sha256' is provided"
                )
            if companion_sha256 is not None and not _SHA256_RE.fullmatch(companion_sha256):
                raise field_error(
                    path,
                    f"{sp}.companion_sha256",
                    f"must be 64 lowercase hex digits, got {companion_sha256!r}",
                )
            state_prefix = optional_non_empty_str(s_raw, "state_prefix", path, f"{sp}.state_prefix")
            area_name = optional_non_empty_str(s_raw, "area_name", path, f"{sp}.area_name")
            transcription = optional_non_empty_str(
                s_raw, "transcription", path, f"{sp}.transcription"
            )
            if fmt_spec.needs_transcription and transcription is None:
                raise field_error(
                    path, f"{sp}.transcription", f"is required for format {fmt_raw!r}"
                )
            if not fmt_spec.needs_transcription and transcription is not None:
                raise field_error(
                    path,
                    f"{sp}.transcription",
                    f"is not used by format {fmt_raw!r}",
                )
            member = optional_non_empty_str(s_raw, "member", path, f"{sp}.member")
            if fmt_spec.needs_member and member is None:
                raise field_error(path, f"{sp}.member", f"is required for format {fmt_raw!r}")
            if not fmt_spec.needs_member and member is not None:
                raise field_error(path, f"{sp}.member", f"is not used by format {fmt_raw!r}")
            area_key = optional_non_empty_str(s_raw, "area_key", path, f"{sp}.area_key")
            if area_key is not None and "area_key" not in (
                fmt_spec.options | fmt_spec.totals_options
            ):
                raise field_error(path, f"{sp}.area_key", f"is not used by format {fmt_raw!r}")
            encoding = optional_non_empty_str(s_raw, "encoding", path, f"{sp}.encoding")
            if encoding is not None and "encoding" not in (
                fmt_spec.options | fmt_spec.totals_options
            ):
                raise field_error(path, f"{sp}.encoding", f"is not used by format {fmt_raw!r}")
            publisher = require_non_empty_str(s_raw, "publisher", path, f"{sp}.publisher")
            s_title = require_non_empty_str(s_raw, "title", path, f"{sp}.title")
            official_url = validate_url(s_raw.get("official_url"), path, f"{sp}.official_url")
            digest = require_non_empty_str(s_raw, "sha256", path, f"{sp}.sha256")
            if not _SHA256_RE.fullmatch(digest):
                raise field_error(
                    path, f"{sp}.sha256", f"must be 64 lowercase hex digits, got {digest!r}"
                )
            retrieved = _parse_iso_date(s_raw.get("retrieved_on"), path, f"{sp}.retrieved_on")
            licence = optional_non_empty_str(s_raw, "licence", path, f"{sp}.licence")
            channel_raw = require_non_empty_str(s_raw, "channel", path, f"{sp}.channel")
            if channel_raw not in _SOURCE_CHANNELS:
                raise field_error(
                    path,
                    f"{sp}.channel",
                    f"must be one of {sorted(_SOURCE_CHANNELS)}, got {channel_raw!r}",
                )
            role_raw = require_non_empty_str(s_raw, "role", path, f"{sp}.role")
            if role_raw not in _SOURCE_ROLES:
                raise field_error(
                    path,
                    f"{sp}.role",
                    f"must be one of {sorted(_SOURCE_ROLES)}, got {role_raw!r}",
                )
            if role_raw == "primary":
                primary_count += 1
            if role_raw == "reference" and not fmt_spec.can_total_area:
                raise field_error(
                    path,
                    f"{sp}.role",
                    f"role 'reference' requires a format that produces area totals, "
                    f"got {fmt_raw!r}",
                )
            s_note = (
                _parse_text(s_raw["note"], path, f"{sp}.note")
                if "note" in s_raw and s_raw["note"] is not None
                else None
            )

            parsed_sources.append(
                ElectionSourceDecl(
                    meta=SourceMeta(
                        id=sid,
                        publisher=publisher,
                        title=s_title,
                        official_url=official_url,
                        sha256=digest,
                        retrieved_on=retrieved,
                        licence=licence,
                        channel=cast("SourceChannel", channel_raw),
                        role=cast("SourceRole", role_raw),
                        note=s_note,
                    ),
                    format=fmt_raw,
                    file=rel_file,
                    archive=archive_name,
                    companion=companion,
                    companion_sha256=companion_sha256,
                    state_prefix=state_prefix,
                    area_name=area_name,
                    transcription=transcription,
                    member=member,
                    area_key=area_key,
                    encoding=encoding,
                )
            )

        if primary_count != 1:
            raise field_error(
                path,
                f"{prefix}.source",
                f"must declare exactly 1 primary source, got {primary_count}",
            )
        declarations.append(
            ElectionDecl(
                slug=slug,
                kind=cast("ElectionKind", kind_raw),
                election_date=el_date,
                round=round_raw,
                title=title,
                sources=tuple(parsed_sources),
                note=note,
                votes_per_voter=votes_per_voter,
                votes_per_voter_source=vpv_source,
            )
        )

    return tuple(declarations)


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
        from_d = _parse_iso_date(g_raw.get("from"), path, f"{prefix}.from")
        to_d = _parse_iso_date(g_raw.get("to"), path, f"{prefix}.to")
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
        note = _parse_text(g_raw.get("note"), path, f"{prefix}.note")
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


def _parse_diff_value(raw: Any, path: Path, field: str) -> int | str:
    if isinstance(raw, bool):
        raise field_error(path, field, "must be an integer or non-empty string")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    raise field_error(path, field, "must be an integer or non-empty string")


def _parse_checks_toml(path: Path) -> tuple[AcceptedCheck, ...]:
    if not path.is_file():
        return ()
    raw = read_toml(path)
    raw_accepted = raw.get("accepted", [])
    if not isinstance(raw_accepted, list):
        raise field_error(path, "accepted", "must be a list of tables")
    accepted: list[AcceptedCheck] = []
    for idx, item in enumerate(raw_accepted):
        prefix = f"accepted[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix, "must be a table")
        raw_diffs = item.get("difference", item.get("differences", []))
        if not isinstance(raw_diffs, list):
            raise field_error(path, f"{prefix}.difference", "must be a list of tables")
        parsed_diffs: list[AcceptedDifference] = []
        for d_idx, d_raw in enumerate(raw_diffs):
            dp = f"{prefix}.difference[{d_idx}]"
            if not isinstance(d_raw, Mapping):
                raise field_error(path, dp, "must be a table")
            p_val = _parse_diff_value(d_raw.get("primary"), path, f"{dp}.primary")
            s_val = _parse_diff_value(d_raw.get("second"), path, f"{dp}.second")
            parsed_diffs.append(
                AcceptedDifference(
                    unit=require_non_empty_str(d_raw, "unit", path, f"{dp}.unit"),
                    contest=require_non_empty_str(d_raw, "contest", path, f"{dp}.contest"),
                    field=require_non_empty_str(d_raw, "field", path, f"{dp}.field"),
                    primary=p_val,
                    second=s_val,
                    source=optional_non_empty_str(d_raw, "source", path, f"{dp}.source"),
                    reason=optional_non_empty_str(d_raw, "reason", path, f"{dp}.reason"),
                )
            )
        accepted.append(
            AcceptedCheck(
                election=require_non_empty_str(item, "election", path, f"{prefix}.election"),
                check=require_non_empty_str(item, "check", path, f"{prefix}.check"),
                reason=_parse_text(item.get("reason"), path, f"{prefix}.reason"),
                differences=tuple(parsed_diffs),
            )
        )
    return tuple(accepted)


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


def load_elections_instance(instance_dir: Path) -> ElectionsInstanceConfig:
    """Load and validate ``instance.toml`` and ``elections/*.toml`` for ``instance_dir``."""
    inst = load_instance(instance_dir)
    elections_dir = instance_dir / "elections"
    if not elections_dir.is_dir():
        raise InstanceConfigError(f"Elections configuration directory not found: {elections_dir}")

    wahlen_ds = next((d for d in inst.datasets if d.id == "wahlen"), None)
    licence = wahlen_ds.licence if wahlen_ds is not None else DEFAULT_LICENCE

    elections = _parse_sources_toml(elections_dir / "sources.toml")
    _require_key_on_every_election_day(inst.area, elections, elections_dir / "sources.toml")
    places = load_places_config(elections_dir / "places.toml")
    parties_path = elections_dir / "parties.toml"
    parties = load_party_registry(parties_path if parties_path.is_file() else None)
    gaps = _parse_gaps_toml(elections_dir / "gaps.toml")
    accepted_checks = _parse_checks_toml(elections_dir / "checks.toml")
    coming = load_coming_config(elections_dir / "coming.toml")
    council = load_council_config(elections_dir / "council.toml", party_registry=parties)
    votes = load_votes_config(elections_dir / "votes.toml")

    return ElectionsInstanceConfig(
        root=instance_dir,
        area=inst.area,
        licence=licence,
        elections=elections,
        places=places,
        parties=parties,
        gaps=gaps,
        accepted_checks=accepted_checks,
        coming=coming,
        council=council,
        intake_exceptions=inst.intake_exceptions,
        votes=votes,
    )
