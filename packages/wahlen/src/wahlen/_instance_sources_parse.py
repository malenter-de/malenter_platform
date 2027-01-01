"""Instance ``elections/sources.toml`` parser (own elections, additions and exclusions).

Reuses :mod:`wahlen._sources_parse` for every election and source table so
catalogue and instance files share one validator and one error style.
Knows no municipality, state, party or year.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from malenter.instance import (
    field_error,
    optional_non_empty_str,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
)
from wahlen._sources_parse import (
    SOURCE_KEYS,
    SOURCE_ROLES,
    ElectionDecl,
    ElectionSourceDecl,
    parse_bilingual_text,
    parse_election_note,
    parse_election_table,
    parse_source_table,
    parse_votes_per_voter,
)
from wahlen.model import BilingualText, ElectionNote, SourceRole

_INSTANCE_TOP_KEYS = frozenset({"election", "addition", "source_addition", "without", "licence"})
_ADDITION_ALLOWED_KEYS = frozenset(
    {"slug", "title", "note", "votes_per_voter", "votes_per_voter_source", "source"}
)
_ADDITION_FORBIDDEN_SHARED_KEYS = frozenset({"kind", "date", "round"})
_SOURCE_ADDITION_ALLOWED_KEYS = frozenset(
    {"id", "transcription", "note", "role", "area_name", "area_key", "encoding"}
)
_SOURCE_ADDITION_FORBIDDEN_SHARED_KEYS = SOURCE_KEYS - _SOURCE_ADDITION_ALLOWED_KEYS
_WITHOUT_KEYS = frozenset({"slug", "id", "reason"})


@dataclass(frozen=True)
class ElectionAddition:
    """One ``[[addition]]`` entry augmenting a catalogue election in an instance."""

    slug: str
    path: Path
    prefix: str
    title: BilingualText | None = None
    note: ElectionNote | None = None
    votes_per_voter: int | None = None
    votes_per_voter_source: str | None = None
    sources: tuple[ElectionSourceDecl, ...] = ()


@dataclass(frozen=True)
class SourceAddition:
    """One ``[[source_addition]]`` entry adding instance fields to a catalogue file."""

    source_id: str
    path: Path
    prefix: str
    transcription: str | None = None
    note: ElectionNote | None = None
    role: SourceRole | None = None
    area_name: str | None = None
    area_key: str | None = None
    encoding: str | None = None
    forbidden_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceExclusion:
    """One ``[[without]]`` entry omitting a catalogue election or source with a reason."""

    path: Path
    prefix: str
    reason: BilingualText
    slug: str | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class ParsedInstanceSources:
    """Parsed tables of one instance's ``elections/sources.toml`` before catalogue merge."""

    path: Path
    elections: tuple[ElectionDecl, ...]
    additions: tuple[ElectionAddition, ...]
    source_additions: tuple[SourceAddition, ...]
    exclusions: tuple[SourceExclusion, ...]


def parse_instance_sources_file(path: Path) -> ParsedInstanceSources:
    """Parse an instance's ``elections/sources.toml`` (own elections, additions and exclusions)."""
    raw = read_toml(path)
    reject_unknown_keys(raw, _INSTANCE_TOP_KEYS, path)

    seen_slugs: set[str] = set()
    seen_source_ids: set[str] = set()

    raw_elections = raw.get("election", [])
    if not isinstance(raw_elections, list):
        raise field_error(path, "election", "must be a list of tables")
    elections: list[ElectionDecl] = []
    for idx, e_raw in enumerate(raw_elections):
        prefix = f"election[{idx}]"
        if not isinstance(e_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        elections.append(
            parse_election_table(
                e_raw,
                path,
                prefix,
                seen_slugs=seen_slugs,
                seen_source_ids=seen_source_ids,
                in_catalogue=False,
            )
        )

    raw_additions = raw.get("addition", [])
    if not isinstance(raw_additions, list):
        raise field_error(path, "addition", "must be a list of tables")
    additions: list[ElectionAddition] = []
    seen_addition_slugs: set[str] = set()
    for idx, a_raw in enumerate(raw_additions):
        prefix = f"addition[{idx}]"
        if not isinstance(a_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        slug = require_non_empty_str(a_raw, "slug", path, f"{prefix}.slug")
        for forbidden in sorted(_ADDITION_FORBIDDEN_SHARED_KEYS):
            if forbidden in a_raw:
                raise field_error(
                    path,
                    f"{prefix}.{forbidden}",
                    f"cannot change shared election {slug!r} field {forbidden!r}",
                )
        reject_unknown_keys(a_raw, _ADDITION_ALLOWED_KEYS, path, prefix)
        if slug in seen_addition_slugs:
            raise field_error(path, f"{prefix}.slug", f"duplicate addition for election {slug!r}")
        if slug in seen_slugs:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"election {slug!r} is declared both under [[election]] and [[addition]]",
            )
        seen_addition_slugs.add(slug)

        title = (
            parse_bilingual_text(a_raw["title"], path, f"{prefix}.title")
            if "title" in a_raw and a_raw["title"] is not None
            else None
        )
        note = (
            parse_election_note(a_raw["note"], path, f"{prefix}.note", default_kind="reading")
            if "note" in a_raw and a_raw["note"] is not None
            else None
        )
        votes_per_voter, vpv_source = parse_votes_per_voter(a_raw, path, prefix, note=note)
        extra_sources: list[ElectionSourceDecl] = []
        if "source" in a_raw:
            raw_extra = a_raw["source"]
            if not isinstance(raw_extra, list) or not raw_extra:
                raise field_error(path, f"{prefix}.source", "must be a non-empty list of tables")
            for s_idx, s_raw in enumerate(raw_extra):
                sp = f"{prefix}.source[{s_idx}]"
                if not isinstance(s_raw, Mapping):
                    raise field_error(path, sp, "must be a table")
                extra_sources.append(
                    parse_source_table(
                        s_raw,
                        path,
                        sp,
                        seen_source_ids=seen_source_ids,
                        in_catalogue=False,
                    )
                )
        if (
            title is None
            and note is None
            and votes_per_voter is None
            and vpv_source is None
            and not extra_sources
        ):
            raise field_error(
                path,
                prefix,
                f"addition for election {slug!r} must add at least one field or source",
            )
        additions.append(
            ElectionAddition(
                slug=slug,
                path=path,
                prefix=prefix,
                title=title,
                note=note,
                votes_per_voter=votes_per_voter,
                votes_per_voter_source=vpv_source,
                sources=tuple(extra_sources),
            )
        )

    raw_src_adds = raw.get("source_addition", [])
    if not isinstance(raw_src_adds, list):
        raise field_error(path, "source_addition", "must be a list of tables")
    source_additions: list[SourceAddition] = []
    seen_src_add_ids: set[str] = set()
    for idx, sa_raw in enumerate(raw_src_adds):
        prefix = f"source_addition[{idx}]"
        if not isinstance(sa_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        sid = require_non_empty_str(sa_raw, "id", path, f"{prefix}.id")
        if sid in seen_src_add_ids:
            raise field_error(
                path, f"{prefix}.id", f"duplicate source_addition for source id {sid!r}"
            )
        if sid in seen_source_ids:
            raise field_error(
                path,
                f"{prefix}.id",
                f"source id {sid!r} is declared both as a new source and under [[source_addition]]",
            )
        seen_src_add_ids.add(sid)

        forbidden_present = tuple(
            sorted(k for k in sa_raw if k in _SOURCE_ADDITION_FORBIDDEN_SHARED_KEYS)
        )
        unknown_keys = sorted(set(sa_raw) - SOURCE_KEYS)
        if unknown_keys:
            allowed_desc = ", ".join(sorted(_SOURCE_ADDITION_ALLOWED_KEYS))
            raise field_error(
                path,
                f"{prefix}.{unknown_keys[0]}",
                f"is unknown (allowed: {allowed_desc})",
            )
        transcription = optional_non_empty_str(
            sa_raw, "transcription", path, f"{prefix}.transcription"
        )
        note = (
            parse_election_note(sa_raw["note"], path, f"{prefix}.note", default_kind="provenance")
            if "note" in sa_raw and sa_raw["note"] is not None
            else None
        )
        role_raw = optional_non_empty_str(sa_raw, "role", path, f"{prefix}.role")
        if role_raw is not None and role_raw not in SOURCE_ROLES:
            raise field_error(
                path,
                f"{prefix}.role",
                f"must be one of {sorted(SOURCE_ROLES)}, got {role_raw!r}",
            )
        area_name = optional_non_empty_str(sa_raw, "area_name", path, f"{prefix}.area_name")
        area_key = optional_non_empty_str(sa_raw, "area_key", path, f"{prefix}.area_key")
        encoding = optional_non_empty_str(sa_raw, "encoding", path, f"{prefix}.encoding")
        if (
            not forbidden_present
            and transcription is None
            and note is None
            and role_raw is None
            and area_name is None
            and area_key is None
            and encoding is None
        ):
            raise field_error(
                path,
                prefix,
                f"source_addition for {sid!r} must add at least one field",
            )
        source_additions.append(
            SourceAddition(
                source_id=sid,
                path=path,
                prefix=prefix,
                transcription=transcription,
                note=note,
                role=cast("SourceRole | None", role_raw),
                area_name=area_name,
                area_key=area_key,
                encoding=encoding,
                forbidden_keys=forbidden_present,
            )
        )

    raw_without = raw.get("without", [])
    if not isinstance(raw_without, list):
        raise field_error(path, "without", "must be a list of tables")
    exclusions: list[SourceExclusion] = []
    seen_excl_slugs: set[str] = set()
    seen_excl_ids: set[str] = set()
    for idx, w_raw in enumerate(raw_without):
        prefix = f"without[{idx}]"
        if not isinstance(w_raw, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(w_raw, _WITHOUT_KEYS, path, prefix)
        w_slug = optional_non_empty_str(w_raw, "slug", path, f"{prefix}.slug")
        w_id = optional_non_empty_str(w_raw, "id", path, f"{prefix}.id")
        if (w_slug is None) == (w_id is None):
            raise field_error(path, prefix, "must set exactly one of 'slug' or 'id'")
        reason = parse_bilingual_text(w_raw.get("reason"), path, f"{prefix}.reason")
        if w_slug is not None:
            if w_slug in seen_excl_slugs:
                raise field_error(path, f"{prefix}.slug", f"duplicate [[without]] for {w_slug!r}")
            seen_excl_slugs.add(w_slug)
        if w_id is not None:
            if w_id in seen_excl_ids:
                raise field_error(path, f"{prefix}.id", f"duplicate [[without]] for {w_id!r}")
            seen_excl_ids.add(w_id)
        exclusions.append(
            SourceExclusion(
                path=path,
                prefix=prefix,
                reason=reason,
                slug=w_slug,
                source_id=w_id,
            )
        )

    return ParsedInstanceSources(
        path=path,
        elections=tuple(elections),
        additions=tuple(additions),
        source_additions=tuple(source_additions),
        exclusions=tuple(exclusions),
    )
