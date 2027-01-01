"""Shared TOML parser for election declarations, source files and accepted checks.

Used by both the shipped catalogue (``packages/wahlen/src/wahlen/data/catalogue/``)
and instance ``elections/sources.toml`` / ``elections/checks.toml`` so both share
one validator and one error format naming file and field.
Knows no municipality, state, party or year.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

from election_files import ElectionKind, get_format, registered_format_names
from election_files.reading import ELECTION_KINDS
from malenter.instance import (
    field_error,
    optional_non_empty_str,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
    validate_url,
)
from wahlen.checks import AcceptedCheck, AcceptedDifference
from wahlen.model import (
    ELECTION_NOTE_KINDS,
    BilingualText,
    ElectionNote,
    ElectionNoteKind,
    SourceChannel,
    SourceMeta,
    SourceRole,
)

SourceFormat = str
SOURCE_CHANNELS = frozenset({"official", "archived", "mirror", "transcribed"})
SOURCE_ROLES = frozenset({"primary", "second_source", "reference"})
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

SOURCE_ROLE_ORDER: Mapping[SourceRole, int] = {
    "primary": 0,
    "second_source": 1,
    "reference": 2,
}

ELECTION_KEYS = frozenset(
    {
        "slug",
        "kind",
        "date",
        "round",
        "title",
        "note",
        "votes_per_voter",
        "votes_per_voter_source",
        "source",
    }
)
SOURCE_KEYS = frozenset(
    {
        "id",
        "archive",
        "format",
        "file",
        "companion",
        "companion_sha256",
        "state_prefix",
        "area_name",
        "transcription",
        "member",
        "area_key",
        "encoding",
        "publisher",
        "title",
        "official_url",
        "sha256",
        "retrieved_on",
        "licence",
        "channel",
        "role",
        "note",
    }
)
_CATALOGUE_TOP_KEYS = frozenset({"election"})
_CHECKS_TOP_KEYS = frozenset({"accepted", "without"})
_CHECKS_WITHOUT_KEYS = frozenset({"election", "check", "reason"})


def known_source_formats() -> frozenset[str]:
    """Return every source format currently registered in ``election_files``."""
    return registered_format_names()


@dataclass(frozen=True)
class ElectionSourceDecl:
    """One declared file for an election in a catalogue or ``sources.toml``."""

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
    declared_in: Path | None = None


@dataclass(frozen=True)
class ElectionDecl:
    """One election declared in a catalogue or ``sources.toml``."""

    slug: str
    kind: ElectionKind
    election_date: date
    round: int
    title: BilingualText
    sources: tuple[ElectionSourceDecl, ...]
    note: ElectionNote | None = None
    votes_per_voter: int | None = None
    votes_per_voter_source: str | None = None
    declared_in: Path | None = None


def format_declaration_source(
    declared_in: Path | None,
    instance_root: Path,
    *,
    fallback: str = "elections/sources.toml",
) -> str:
    """Format the file path that declared an election or source for error messages."""
    if declared_in is None:
        return fallback
    try:
        return declared_in.resolve().relative_to(instance_root.resolve()).as_posix()
    except ValueError:
        parts = declared_in.parts
        if "catalogue" in parts:
            idx = parts.index("catalogue")
            return Path(*parts[idx:]).as_posix()
        return str(declared_in)


@dataclass(frozen=True)
class CheckExclusion:
    """One ``[[without]]`` entry in ``elections/checks.toml`` omitting a catalogue acceptance."""

    path: Path
    prefix: str
    election: str
    check: str
    reason: BilingualText


def election_sort_key(decl: ElectionDecl) -> tuple[date, int, str]:
    """Return the canonical sort key ``(date, round, slug)`` for an election."""
    return (decl.election_date, decl.round, decl.slug)


def source_sort_key(src: ElectionSourceDecl) -> tuple[int, str]:
    """Return the canonical sort key ``(role_rank, id)`` for sources within an election."""
    return (SOURCE_ROLE_ORDER[src.meta.role], src.meta.id)


def parse_iso_date(raw: Any, path: Path, field: str) -> date:
    """Parse a TOML date or ISO ``YYYY-MM-DD`` string."""
    if isinstance(raw, (bool, datetime)):
        raise field_error(path, field, f"must be a calendar date, got {raw!r}")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise field_error(path, field, f"must be YYYY-MM-DD, got {raw!r}") from exc
    raise field_error(path, field, f"must be a date, got {type(raw).__name__}")


def parse_bilingual_text(raw: Any, path: Path, field: str) -> BilingualText:
    """Parse a required ``{ de = '...', en = '...' }`` bilingual table."""
    if not isinstance(raw, Mapping):
        raise field_error(path, field, "must be a table with 'de' and 'en'")
    return BilingualText(
        de=require_non_empty_str(raw, "de", path, f"{field}.de"),
        en=require_non_empty_str(raw, "en", path, f"{field}.en"),
    )


_NOTE_KEYS = frozenset({"de", "en", "kind"})


def parse_election_note(
    raw: Any,
    path: Path,
    field: str,
    *,
    default_kind: ElectionNoteKind = "reading",
) -> ElectionNote:
    """Parse ``{ de = '...', en = '...', kind = '...' }`` with optional ``kind`` and validation."""
    if not isinstance(raw, Mapping):
        raise field_error(path, field, "must be a table with 'de' and 'en'")
    reject_unknown_keys(raw, _NOTE_KEYS, path, field)
    de = require_non_empty_str(raw, "de", path, f"{field}.de")
    en = require_non_empty_str(raw, "en", path, f"{field}.en")
    kind_raw = raw.get("kind")
    if kind_raw is None:
        kind: ElectionNoteKind = default_kind
    elif isinstance(kind_raw, str) and kind_raw in ELECTION_NOTE_KINDS:
        kind = cast("ElectionNoteKind", kind_raw)
    else:
        raise field_error(
            path,
            f"{field}.kind",
            f"must be one of {list(ELECTION_NOTE_KINDS)}, got {kind_raw!r}",
        )
    return ElectionNote(de=de, en=en, kind=kind)


def parse_votes_per_voter(
    mapping: Mapping[str, Any],
    path: Path,
    prefix: str,
    *,
    note: ElectionNote | BilingualText | None,
) -> tuple[int | None, str | None]:
    """Validate optional ``votes_per_voter`` and ``votes_per_voter_source`` fields."""
    vpv_raw = mapping.get("votes_per_voter")
    votes_per_voter: int | None = None
    if vpv_raw is not None:
        if isinstance(vpv_raw, bool) or not isinstance(vpv_raw, int) or vpv_raw < 1:
            raise field_error(
                path, f"{prefix}.votes_per_voter", f"must be an integer >= 1, got {vpv_raw!r}"
            )
        votes_per_voter = vpv_raw
    vpv_source = optional_non_empty_str(
        mapping, "votes_per_voter_source", path, f"{prefix}.votes_per_voter_source"
    )
    if votes_per_voter is not None and vpv_source is None and note is None:
        raise field_error(
            path,
            f"{prefix}.votes_per_voter",
            "requires 'votes_per_voter_source' or 'note' citing the statutory basis",
        )
    return votes_per_voter, vpv_source


def parse_source_table(
    s_raw: Mapping[str, Any],
    path: Path,
    sp: str,
    *,
    seen_source_ids: set[str],
    in_catalogue: bool,
) -> ElectionSourceDecl:
    """Validate and construct one :class:`ElectionSourceDecl` from a TOML table."""
    reject_unknown_keys(s_raw, SOURCE_KEYS, path, sp)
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
        raise field_error(path, f"{sp}.companion_sha256", "is required whenever 'companion' is set")
    if companion is None and companion_sha256 is not None:
        raise field_error(
            path, f"{sp}.companion", "must be set when 'companion_sha256' is provided"
        )
    if companion_sha256 is not None and not SHA256_RE.fullmatch(companion_sha256):
        raise field_error(
            path,
            f"{sp}.companion_sha256",
            f"must be 64 lowercase hex digits, got {companion_sha256!r}",
        )
    state_prefix = optional_non_empty_str(s_raw, "state_prefix", path, f"{sp}.state_prefix")
    area_name = optional_non_empty_str(s_raw, "area_name", path, f"{sp}.area_name")
    transcription = optional_non_empty_str(s_raw, "transcription", path, f"{sp}.transcription")
    if in_catalogue:
        if transcription is not None:
            raise field_error(
                path,
                f"{sp}.transcription",
                "belongs in an instance's sources.toml (a transcription holds one municipality's rows)",
            )
    else:
        if fmt_spec.needs_transcription and transcription is None:
            raise field_error(path, f"{sp}.transcription", f"is required for format {fmt_raw!r}")
        if not fmt_spec.needs_transcription and transcription is not None:
            raise field_error(path, f"{sp}.transcription", f"is not used by format {fmt_raw!r}")

    member = optional_non_empty_str(s_raw, "member", path, f"{sp}.member")
    if fmt_spec.needs_member and member is None:
        raise field_error(path, f"{sp}.member", f"is required for format {fmt_raw!r}")
    if not fmt_spec.needs_member and member is not None:
        raise field_error(path, f"{sp}.member", f"is not used by format {fmt_raw!r}")
    area_key = optional_non_empty_str(s_raw, "area_key", path, f"{sp}.area_key")
    if area_key is not None and "area_key" not in (fmt_spec.options | fmt_spec.totals_options):
        raise field_error(path, f"{sp}.area_key", f"is not used by format {fmt_raw!r}")
    encoding = optional_non_empty_str(s_raw, "encoding", path, f"{sp}.encoding")
    if encoding is not None and "encoding" not in (fmt_spec.options | fmt_spec.totals_options):
        raise field_error(path, f"{sp}.encoding", f"is not used by format {fmt_raw!r}")

    publisher = require_non_empty_str(s_raw, "publisher", path, f"{sp}.publisher")
    s_title = require_non_empty_str(s_raw, "title", path, f"{sp}.title")
    official_url = validate_url(s_raw.get("official_url"), path, f"{sp}.official_url")
    digest = require_non_empty_str(s_raw, "sha256", path, f"{sp}.sha256")
    if not SHA256_RE.fullmatch(digest):
        raise field_error(path, f"{sp}.sha256", f"must be 64 lowercase hex digits, got {digest!r}")
    retrieved = parse_iso_date(s_raw.get("retrieved_on"), path, f"{sp}.retrieved_on")
    licence = optional_non_empty_str(s_raw, "licence", path, f"{sp}.licence")
    channel_raw = require_non_empty_str(s_raw, "channel", path, f"{sp}.channel")
    if channel_raw not in SOURCE_CHANNELS:
        raise field_error(
            path, f"{sp}.channel", f"must be one of {sorted(SOURCE_CHANNELS)}, got {channel_raw!r}"
        )
    role_raw = require_non_empty_str(s_raw, "role", path, f"{sp}.role")
    if role_raw not in SOURCE_ROLES:
        raise field_error(
            path, f"{sp}.role", f"must be one of {sorted(SOURCE_ROLES)}, got {role_raw!r}"
        )
    if role_raw == "reference" and not fmt_spec.can_total_area:
        msg = f"role 'reference' requires a format that produces area totals, got {fmt_raw!r}"
        raise field_error(path, f"{sp}.role", msg)
    s_note = (
        parse_election_note(s_raw["note"], path, f"{sp}.note", default_kind="provenance")
        if s_raw.get("note") is not None
        else None
    )

    return ElectionSourceDecl(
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
        declared_in=path,
    )


def parse_election_table(
    e_raw: Mapping[str, Any],
    path: Path,
    prefix: str,
    *,
    seen_slugs: set[str],
    seen_source_ids: set[str],
    in_catalogue: bool,
) -> ElectionDecl:
    """Validate and construct one :class:`ElectionDecl` from a TOML table."""
    reject_unknown_keys(e_raw, ELECTION_KEYS, path, prefix)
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
    el_date = parse_iso_date(e_raw.get("date"), path, f"{prefix}.date")
    round_raw = e_raw.get("round", 1)
    if isinstance(round_raw, bool) or not isinstance(round_raw, int) or round_raw not in (1, 2):
        raise field_error(path, f"{prefix}.round", f"must be 1 or 2, got {round_raw!r}")
    title = parse_bilingual_text(e_raw.get("title"), path, f"{prefix}.title")
    note = (
        parse_election_note(e_raw["note"], path, f"{prefix}.note", default_kind="reading")
        if "note" in e_raw and e_raw["note"] is not None
        else None
    )
    votes_per_voter, vpv_source = parse_votes_per_voter(e_raw, path, prefix, note=note)

    raw_sources = e_raw.get("source")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise field_error(path, f"{prefix}.source", "must be a non-empty list of tables")

    parsed_sources: list[ElectionSourceDecl] = []
    primary_count = 0
    for s_idx, s_raw in enumerate(raw_sources):
        sp = f"{prefix}.source[{s_idx}]"
        if not isinstance(s_raw, Mapping):
            raise field_error(path, sp, "must be a table")
        src = parse_source_table(
            s_raw,
            path,
            sp,
            seen_source_ids=seen_source_ids,
            in_catalogue=in_catalogue,
        )
        if src.meta.role == "primary":
            primary_count += 1
        parsed_sources.append(src)

    if in_catalogue:
        if primary_count > 1:
            raise field_error(
                path,
                f"{prefix}.source",
                f"election {slug!r} declares {primary_count} primary sources (at most 1 allowed)",
            )
    elif primary_count != 1:
        raise field_error(
            path,
            f"{prefix}.source",
            f"election {slug!r} must declare exactly 1 primary source, got {primary_count}",
        )

    return ElectionDecl(
        slug=slug,
        kind=cast("ElectionKind", kind_raw),
        election_date=el_date,
        round=round_raw,
        title=title,
        sources=tuple(sorted(parsed_sources, key=source_sort_key)),
        note=note,
        votes_per_voter=votes_per_voter,
        votes_per_voter_source=vpv_source,
        declared_in=path,
    )


def parse_catalogue_elections_file(path: Path) -> tuple[ElectionDecl, ...]:
    """Parse one catalogue ``elections*.toml`` file."""
    raw = read_toml(path)
    reject_unknown_keys(raw, _CATALOGUE_TOP_KEYS, path)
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
        declarations.append(
            parse_election_table(
                e_raw,
                path,
                prefix,
                seen_slugs=seen_slugs,
                seen_source_ids=seen_source_ids,
                in_catalogue=True,
            )
        )
    return tuple(declarations)


def _parse_diff_value(raw: Any, path: Path, field: str) -> int | str:
    if isinstance(raw, bool):
        raise field_error(path, field, "must be an integer or non-empty string")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    raise field_error(path, field, "must be an integer or non-empty string")


def parse_checks_file(
    path: Path,
    *,
    allow_without: bool = True,
) -> tuple[tuple[AcceptedCheck, ...], tuple[CheckExclusion, ...]]:
    """Parse a ``checks.toml`` file (catalogue or instance) into acceptances and exclusions."""
    if not path.is_file():
        return (), ()
    raw = read_toml(path)
    allowed_top = _CHECKS_TOP_KEYS if allow_without else frozenset({"accepted"})
    reject_unknown_keys(raw, allowed_top, path)

    raw_accepted = raw.get("accepted", [])
    if not isinstance(raw_accepted, list):
        raise field_error(path, "accepted", "must be a list of tables")
    accepted: list[AcceptedCheck] = []
    seen_pairs: set[tuple[str, str]] = set()
    for idx, item in enumerate(raw_accepted):
        prefix = f"accepted[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix, "must be a table")
        election_slug = require_non_empty_str(item, "election", path, f"{prefix}.election")
        check_name = require_non_empty_str(item, "check", path, f"{prefix}.check")
        pair = (election_slug, check_name)
        if pair in seen_pairs:
            raise field_error(
                path,
                f"{prefix}.check",
                f"duplicate acceptance for election {election_slug!r} check {check_name!r}",
            )
        seen_pairs.add(pair)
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
                election=election_slug,
                check=check_name,
                reason=parse_bilingual_text(item.get("reason"), path, f"{prefix}.reason"),
                differences=tuple(parsed_diffs),
            )
        )

    exclusions: list[CheckExclusion] = []
    if allow_without:
        raw_without = raw.get("without", [])
        if not isinstance(raw_without, list):
            raise field_error(path, "without", "must be a list of tables")
        seen_excl: set[tuple[str, str]] = set()
        for idx, w_raw in enumerate(raw_without):
            prefix = f"without[{idx}]"
            if not isinstance(w_raw, Mapping):
                raise field_error(path, prefix, "must be a table")
            reject_unknown_keys(w_raw, _CHECKS_WITHOUT_KEYS, path, prefix)
            e_slug = require_non_empty_str(w_raw, "election", path, f"{prefix}.election")
            c_name = require_non_empty_str(w_raw, "check", path, f"{prefix}.check")
            if (e_slug, c_name) in seen_excl:
                raise field_error(
                    path,
                    f"{prefix}.check",
                    f"duplicate [[without]] for election {e_slug!r} check {c_name!r}",
                )
            seen_excl.add((e_slug, c_name))
            exclusions.append(
                CheckExclusion(
                    path=path,
                    prefix=prefix,
                    election=e_slug,
                    check=c_name,
                    reason=parse_bilingual_text(w_raw.get("reason"), path, f"{prefix}.reason"),
                )
            )

    return tuple(accepted), tuple(exclusions)
