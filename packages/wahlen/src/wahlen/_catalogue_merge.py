"""Merge election catalogue entries with an instance's declarations and checks.

Selects country entries and election-day state entries (resolving former
regional keys via :func:`malenter.instance.ars_on_date`), applies instance
``[[addition]]``, ``[[source_addition]]`` and ``[[without]]`` entries, and
enforces uniqueness, immutability of shared facts and single-primary rules.
Records every excluded and dormant catalogue source so nothing disappears
silently. Knows no municipality, state, party or year.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Literal

from election_files import get_format
from malenter.instance import AreaConfig, InstanceConfigError, ars_on_date, field_error
from wahlen._instance_sources_parse import (
    ElectionAddition,
    ParsedInstanceSources,
    SourceAddition,
    SourceExclusion,
    parse_instance_sources_file,
)
from wahlen._sources_parse import (
    ElectionDecl,
    ElectionSourceDecl,
    election_sort_key,
    parse_checks_file,
    source_sort_key,
)
from wahlen.catalogue import SourceCatalogue, load_catalogue
from wahlen.checks import AcceptedCheck
from wahlen.model import BilingualText

_LOG = logging.getLogger("wahlen.catalogue")

DormantReasonKind = Literal["transcription", "primary_source"]


@dataclass(frozen=True)
class ExcludedCatalogueSource:
    """One catalogue file omitted by an instance ``[[without]]`` declaration."""

    slug: str
    source_id: str
    archive: str | None
    file: str
    companion: str | None
    reason: BilingualText


@dataclass(frozen=True)
class DormantCatalogueSource:
    """One catalogue file left inactive because the instance has not activated it."""

    slug: str
    source_id: str
    archive: str | None
    file: str
    companion: str | None
    missing: DormantReasonKind
    reason: str


@dataclass(frozen=True)
class ResolvedInstanceSources:
    """Result of merging the shipped catalogue with an instance's elections config."""

    elections: tuple[ElectionDecl, ...]
    accepted_checks: tuple[AcceptedCheck, ...]
    excluded_sources: tuple[ExcludedCatalogueSource, ...] = ()
    dormant_sources: tuple[DormantCatalogueSource, ...] = ()


def state_for_election_date(area: AreaConfig, on_date: date) -> str | None:
    """Return the 2-digit state key valid for ``area`` on ``on_date``."""
    try:
        return ars_on_date(area, on_date)[:2]
    except ValueError:
        all_states = {area.ars[:2], *(fk.ars[:2] for fk in area.former_keys)}
        if len(all_states) == 1:
            return area.ars[:2]
        bounded = [fk for fk in area.former_keys if fk.valid_from is not None]
        if bounded:
            earliest = min(bounded, key=lambda fk: fk.valid_from or date.min)
            return earliest.ars[:2]
        return None


def candidate_state_keys(area: AreaConfig) -> tuple[str, ...]:
    """Return every sorted 2-digit state prefix declared across ``area`` and its former keys."""
    keys = {area.ars[:2], *(fk.ars[:2] for fk in area.former_keys)}
    return tuple(sorted(keys))


def _check_state_country_compatibility(existing: ElectionDecl, state_decl: ElectionDecl) -> None:
    path = state_decl.declared_in or Path("catalogue")
    for field_name, exp, got in (
        ("kind", existing.kind, state_decl.kind),
        ("date", existing.election_date, state_decl.election_date),
        ("round", existing.round, state_decl.round),
        ("title", existing.title, state_decl.title),
        ("votes_per_voter", existing.votes_per_voter, state_decl.votes_per_voter),
        (
            "votes_per_voter_source",
            existing.votes_per_voter_source,
            state_decl.votes_per_voter_source,
        ),
    ):
        if got != exp:
            raise field_error(
                path,
                f"election.{field_name}",
                f"state catalogue entry for country election {state_decl.slug!r} "
                f"cannot change or add {field_name!r} ({got!r} != {exp!r})",
            )
    if state_decl.note is not None and state_decl.note != existing.note:
        raise field_error(
            path,
            "election.note",
            f"state catalogue entry for country election {state_decl.slug!r} "
            "cannot override country election 'note'",
        )


def _collect_applicable_catalogue_elections(
    catalogue: SourceCatalogue,
    area: AreaConfig,
) -> dict[str, ElectionDecl]:
    by_slug: dict[str, ElectionDecl] = {e.slug: e for e in catalogue.country.elections}

    for state_key in candidate_state_keys(area):
        sec = catalogue.states.get(state_key)
        if sec is None:
            continue
        for decl in sec.elections:
            if state_for_election_date(area, decl.election_date) != state_key:
                continue
            if decl.slug in by_slug:
                existing = by_slug[decl.slug]
                _check_state_country_compatibility(existing, decl)
                merged_sources = tuple(
                    sorted((*existing.sources, *decl.sources), key=source_sort_key)
                )
                by_slug[decl.slug] = replace(existing, sources=merged_sources)
            else:
                by_slug[decl.slug] = decl
    return by_slug


def _apply_source_addition(
    src: ElectionSourceDecl,
    sa: SourceAddition,
    *,
    owner_slug: str,
) -> ElectionSourceDecl:
    if sa.forbidden_keys:
        bad = sa.forbidden_keys[0]
        raise field_error(
            sa.path,
            f"{sa.prefix}.{bad}",
            f"cannot change shared field {bad!r} of source {src.meta.id!r} "
            f"in election {owner_slug!r}",
        )
    fmt_spec = get_format(src.format)
    new_transcription = sa.transcription if sa.transcription is not None else src.transcription
    if new_transcription is not None and not fmt_spec.needs_transcription:
        raise field_error(
            sa.path,
            f"{sa.prefix}.transcription",
            f"is not used by format {src.format!r} (source {src.meta.id!r}, election {owner_slug!r})",
        )
    new_role = sa.role if sa.role is not None else src.meta.role
    if new_role == "reference" and not fmt_spec.can_total_area:
        raise field_error(
            sa.path,
            f"{sa.prefix}.role",
            f"role 'reference' requires a format that produces area totals, got {src.format!r} "
            f"(source {src.meta.id!r}, election {owner_slug!r})",
        )
    new_area_key = sa.area_key if sa.area_key is not None else src.area_key
    if new_area_key is not None and "area_key" not in (fmt_spec.options | fmt_spec.totals_options):
        raise field_error(
            sa.path,
            f"{sa.prefix}.area_key",
            f"is not used by format {src.format!r} (source {src.meta.id!r}, election {owner_slug!r})",
        )
    new_encoding = sa.encoding if sa.encoding is not None else src.encoding
    if new_encoding is not None and "encoding" not in (fmt_spec.options | fmt_spec.totals_options):
        raise field_error(
            sa.path,
            f"{sa.prefix}.encoding",
            f"is not used by format {src.format!r} (source {src.meta.id!r}, election {owner_slug!r})",
        )
    new_meta = replace(
        src.meta,
        role=new_role,
        note=sa.note if sa.note is not None else src.meta.note,
    )
    return replace(
        src,
        meta=new_meta,
        transcription=new_transcription,
        area_name=sa.area_name if sa.area_name is not None else src.area_name,
        area_key=new_area_key,
        encoding=new_encoding,
    )


def _merge_elections(
    cat_elections: Mapping[str, ElectionDecl],
    parsed: ParsedInstanceSources | None,
    sources_path: Path,
) -> tuple[
    tuple[ElectionDecl, ...],
    tuple[ExcludedCatalogueSource, ...],
    tuple[DormantCatalogueSource, ...],
]:
    cat_source_owner: dict[str, str] = {
        src.meta.id: slug for slug, decl in cat_elections.items() for src in decl.sources
    }
    excluded_slugs: dict[str, SourceExclusion] = {}
    excluded_source_ids: dict[str, SourceExclusion] = {}
    amended_source_ids: set[str] = set()
    additions_by_slug: dict[str, ElectionAddition] = {}
    src_adds_by_id: dict[str, SourceAddition] = {}
    own_elections: list[ElectionDecl] = []

    if parsed is not None:
        for excl in parsed.exclusions:
            if excl.slug is not None:
                if excl.slug not in cat_elections:
                    raise field_error(
                        excl.path,
                        f"{excl.prefix}.slug",
                        f"election {excl.slug!r} is not in the catalogue for this area",
                    )
                excluded_slugs[excl.slug] = excl
            elif excl.source_id is not None:
                if excl.source_id not in cat_source_owner:
                    raise field_error(
                        excl.path,
                        f"{excl.prefix}.id",
                        f"source id {excl.source_id!r} is not in the catalogue for this area",
                    )
                excluded_source_ids[excl.source_id] = excl

        cat_files: dict[tuple[str | None, str], tuple[str, str, str]] = {}
        for c_slug, c_decl in cat_elections.items():
            for c_src in c_decl.sources:
                cat_files.setdefault(
                    (c_src.archive, c_src.file), (c_slug, c_src.meta.id, c_src.meta.sha256)
                )

        for add in parsed.additions:
            if add.slug not in cat_elections:
                raise field_error(
                    add.path,
                    f"{add.prefix}.slug",
                    f"election {add.slug!r} is not in the catalogue for this area",
                )
            if add.slug in excluded_slugs:
                raise field_error(
                    add.path,
                    f"{add.prefix}.slug",
                    f"election {add.slug!r} cannot be both excluded under [[without]] "
                    "and amended under [[addition]]",
                )
            for s in add.sources:
                if s.meta.id in cat_source_owner:
                    raise field_error(
                        add.path,
                        f"{add.prefix}.source.id",
                        f"source id {s.meta.id!r} already exists in the catalogue "
                        f"(election {cat_source_owner[s.meta.id]!r}); use [[source_addition]]",
                    )
                existing_file = cat_files.get((s.archive, s.file))
                if existing_file is not None and existing_file[2] != s.meta.sha256:
                    raise field_error(
                        add.path,
                        f"{add.prefix}.source.sha256",
                        f"election {add.slug!r}: source {s.meta.id!r} restates catalogue file "
                        f"{s.file!r} (catalogue source {existing_file[1]!r}) with a different "
                        "sha256; shared file checksums cannot be overridden",
                    )
            additions_by_slug[add.slug] = add

        for sa in parsed.source_additions:
            if sa.source_id not in cat_source_owner:
                raise field_error(
                    sa.path,
                    f"{sa.prefix}.id",
                    f"source id {sa.source_id!r} is not in the catalogue for this area",
                )
            owner_slug = cat_source_owner[sa.source_id]
            if owner_slug in excluded_slugs or sa.source_id in excluded_source_ids:
                raise field_error(
                    sa.path,
                    f"{sa.prefix}.id",
                    f"source {sa.source_id!r} (election {owner_slug!r}) cannot be both "
                    "excluded under [[without]] and amended under [[source_addition]]",
                )
            src_adds_by_id[sa.source_id] = sa
            amended_source_ids.add(sa.source_id)

        for own in parsed.elections:
            if own.slug in cat_elections:
                raise field_error(
                    parsed.path,
                    "election.slug",
                    f"election {own.slug!r} is already declared in the catalogue; "
                    "use [[addition]] to add fields or files to it",
                )
            for s in own.sources:
                if s.meta.id in cat_source_owner:
                    raise field_error(
                        parsed.path,
                        "election.source.id",
                        f"source id {s.meta.id!r} is already declared in the catalogue "
                        f"(election {cat_source_owner[s.meta.id]!r})",
                    )
            own_elections.append(own)

    merged: list[ElectionDecl] = []
    excluded_records: list[ExcludedCatalogueSource] = []
    dormant_records: list[DormantCatalogueSource] = []

    for slug, cat_decl in cat_elections.items():
        if slug in excluded_slugs:
            excl = excluded_slugs[slug]
            for src in cat_decl.sources:
                excluded_records.append(
                    ExcludedCatalogueSource(
                        slug=slug,
                        source_id=src.meta.id,
                        archive=src.archive,
                        file=src.file,
                        companion=src.companion,
                        reason=excl.reason,
                    )
                )
            continue
        add = additions_by_slug.get(slug)
        touched_sources = any(
            s.meta.id in amended_source_ids or s.meta.id in excluded_source_ids
            for s in cat_decl.sources
        )
        instance_touched = add is not None or touched_sources

        active_sources: list[ElectionSourceDecl] = []
        for src in cat_decl.sources:
            if src.meta.id in excluded_source_ids:
                excl = excluded_source_ids[src.meta.id]
                excluded_records.append(
                    ExcludedCatalogueSource(
                        slug=slug,
                        source_id=src.meta.id,
                        archive=src.archive,
                        file=src.file,
                        companion=src.companion,
                        reason=excl.reason,
                    )
                )
                continue
            sa = src_adds_by_id.get(src.meta.id)
            updated = _apply_source_addition(src, sa, owner_slug=slug) if sa is not None else src
            fmt_spec = get_format(updated.format)
            if fmt_spec.needs_transcription and updated.transcription is None:
                if sa is not None:
                    raise field_error(
                        sa.path,
                        f"{sa.prefix}.transcription",
                        f"is required for format {updated.format!r} "
                        f"(source {updated.meta.id!r}, election {slug!r})",
                    )
                dormant_records.append(
                    DormantCatalogueSource(
                        slug=slug,
                        source_id=updated.meta.id,
                        archive=updated.archive,
                        file=updated.file,
                        companion=updated.companion,
                        missing="transcription",
                        reason=(
                            f"{slug} ({updated.meta.id}): waiting for municipality transcription "
                            "(add via [[source_addition]] in elections/sources.toml)"
                        ),
                    )
                )
                continue
            active_sources.append(updated)

        if add is not None:
            active_sources.extend(add.sources)

        primaries = [s.meta.id for s in active_sources if s.meta.role == "primary"]
        if len(primaries) > 1:
            ids = ", ".join(repr(sid) for sid in sorted(primaries))
            err_path = (
                add.path
                if add is not None
                else (sources_path if instance_touched else (cat_decl.declared_in or sources_path))
            )
            raise field_error(
                err_path,
                "source",
                f"election {slug!r} has {len(primaries)} primary sources without a decision "
                f"({ids}); set role = 'second_source' via [[source_addition]] or omit one via [[without]]",
            )
        if not primaries:
            if instance_touched:
                err_path = add.path if add is not None else sources_path
                raise field_error(
                    err_path,
                    "source",
                    f"election {slug!r} must declare exactly 1 primary source, got 0",
                )
            for src in active_sources:
                dormant_records.append(
                    DormantCatalogueSource(
                        slug=slug,
                        source_id=src.meta.id,
                        archive=src.archive,
                        file=src.file,
                        companion=src.companion,
                        missing="primary_source",
                        reason=(
                            f"{slug} ({src.meta.id}): catalogue election has no primary source "
                            "for this instance (add via [[addition]] in elections/sources.toml)"
                        ),
                    )
                )
            continue

        merged.append(
            ElectionDecl(
                slug=cat_decl.slug,
                kind=cat_decl.kind,
                election_date=cat_decl.election_date,
                round=cat_decl.round,
                title=add.title if add is not None and add.title is not None else cat_decl.title,
                sources=tuple(sorted(active_sources, key=source_sort_key)),
                note=add.note if add is not None and add.note is not None else cat_decl.note,
                votes_per_voter=(
                    add.votes_per_voter
                    if add is not None and add.votes_per_voter is not None
                    else cat_decl.votes_per_voter
                ),
                votes_per_voter_source=(
                    add.votes_per_voter_source
                    if add is not None and add.votes_per_voter_source is not None
                    else cat_decl.votes_per_voter_source
                ),
                declared_in=(
                    add.path
                    if add is not None
                    and (
                        add.title is not None
                        or add.note is not None
                        or add.votes_per_voter is not None
                    )
                    else cat_decl.declared_in
                ),
            )
        )

    merged.extend(own_elections)
    if not merged:
        raise field_error(sources_path, "election", "must declare at least one active election")
    merged.sort(key=election_sort_key)

    if dormant_records:
        slugs = sorted({d.slug for d in dormant_records})
        _LOG.info(
            "Dormant catalogue entries for %s: %d election(s), %d file(s) waiting for "
            "transcription or primary source (%s)",
            sources_path.parent.parent.name,
            len(slugs),
            len(dormant_records),
            ", ".join(slugs),
        )
    return tuple(merged), tuple(excluded_records), tuple(dormant_records)


def _merge_accepted_checks(
    catalogue: SourceCatalogue,
    area: AreaConfig,
    active_elections: tuple[ElectionDecl, ...],
    checks_path: Path,
) -> tuple[AcceptedCheck, ...]:
    active_by_slug = {e.slug: e for e in active_elections}
    cat_checks: dict[tuple[str, str], AcceptedCheck] = {}
    for acc in catalogue.country.accepted_checks:
        if acc.election in active_by_slug:
            cat_checks[(acc.election, acc.check)] = acc
    for state_key in candidate_state_keys(area):
        sec = catalogue.states.get(state_key)
        if sec is None:
            continue
        for acc in sec.accepted_checks:
            decl = active_by_slug.get(acc.election)
            if decl is None:
                continue
            if state_for_election_date(area, decl.election_date) != state_key:
                continue
            cat_checks[(acc.election, acc.check)] = acc

    inst_accepted, inst_exclusions = parse_checks_file(checks_path, allow_without=True)
    excluded_pairs: set[tuple[str, str]] = set()
    for excl in inst_exclusions:
        pair = (excl.election, excl.check)
        if pair not in cat_checks:
            raise field_error(
                excl.path,
                f"{excl.prefix}.check",
                f"accepted check ({excl.election!r}, {excl.check!r}) is not in the catalogue",
            )
        excluded_pairs.add(pair)

    merged_by_pair: dict[tuple[str, str], AcceptedCheck] = {
        pair: acc for pair, acc in cat_checks.items() if pair not in excluded_pairs
    }
    for idx, acc in enumerate(inst_accepted):
        pair = (acc.election, acc.check)
        existing = merged_by_pair.get(pair)
        if existing is None:
            merged_by_pair[pair] = acc
            continue
        if not existing.differences or not acc.differences:
            raise field_error(
                checks_path,
                f"accepted[{idx}].check",
                f"duplicate acceptance for election {acc.election!r} check {acc.check!r} "
                "(already declared in the catalogue)",
            )
        existing_keys = {(d.unit, d.contest, d.field) for d in existing.differences}
        overlap = [
            (d.unit, d.contest, d.field)
            for d in acc.differences
            if (d.unit, d.contest, d.field) in existing_keys
        ]
        if overlap:
            raise field_error(
                checks_path,
                f"accepted[{idx}].difference",
                f"overlapping difference {overlap[0]!r} for election {acc.election!r} "
                f"check {acc.check!r} (already accepted in the catalogue)",
            )
        merged_by_pair[pair] = AcceptedCheck(
            election=existing.election,
            check=existing.check,
            reason=BilingualText(
                de=f"{existing.reason.de} {acc.reason.de}",
                en=f"{existing.reason.en} {acc.reason.en}",
            ),
            differences=(*existing.differences, *acc.differences),
        )
    return tuple(merged_by_pair.values())


def resolve_instance_elections_and_checks(
    area: AreaConfig,
    *,
    instance_dir: Path,
    catalogue_dir: Path | None = None,
) -> ResolvedInstanceSources:
    """Merge the applicable catalogue entries with ``<instance_dir>/elections/``."""
    catalogue = load_catalogue(catalogue_dir)
    elections_dir = instance_dir / "elections"
    sources_path = elections_dir / "sources.toml"
    parsed = parse_instance_sources_file(sources_path) if sources_path.is_file() else None
    cat_elections = _collect_applicable_catalogue_elections(catalogue, area)
    if parsed is None and not cat_elections:
        raise InstanceConfigError(f"Configuration file not found: {sources_path}")
    elections, excluded_sources, dormant_sources = _merge_elections(
        cat_elections, parsed, sources_path
    )
    accepted_checks = _merge_accepted_checks(
        catalogue, area, elections, elections_dir / "checks.toml"
    )
    return ResolvedInstanceSources(
        elections=elections,
        accepted_checks=accepted_checks,
        excluded_sources=excluded_sources,
        dormant_sources=dormant_sources,
    )
