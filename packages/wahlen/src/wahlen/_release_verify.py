"""Pre-release verification and active-option filtering for ``wahlen.release``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from election_files import ElectionKind
from malenter.instance import InstanceConfigError, ars_on_date
from malenter.release import ReleaseError
from wahlen._load_db import _place_comparability_for, accepted_reason_for
from wahlen._release_rows import utc_date
from wahlen._sources_parse import format_declaration_source
from wahlen.aggregate import active_positions_map
from wahlen.instance import ElectionsInstanceConfig
from wahlen.load_source import load_publisher_source
from wahlen.math_rules import gap_between
from wahlen.model import ElectionInput
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, resolve_election_places


def _opt_clean_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _reload_hint(root: Any) -> str:
    return (
        f"Load or reload them with `just wahlen-load --instance {root} --source <publisher> "
        f"--fetched-at <YYYY-MM-DD> <file>` (or `just pipeline --instance {root}`)."
    )


def verify_declared_sources_loaded(
    *,
    cfg: ElectionsInstanceConfig,
    loaded_sources: Sequence[Sequence[Any]],
    catalogue_dir: Path | None = None,
) -> None:
    """Refuse release when any declared source or publisher metadata is missing or outdated."""
    loaded_map: dict[tuple[str, str], Sequence[Any]] = {
        (str(r[1]), str(r[2])): r for r in loaded_sources
    }
    missing: list[str] = []
    outdated: list[str] = []

    for decl in cfg.elections:
        for src in decl.sources:
            key = (decl.slug, src.meta.id)
            row = loaded_map.get(key)
            if row is None:
                missing.append(f"{src.meta.id} ({decl.slug})")
                continue
            stored_role = str(row[4])
            stored_publisher = str(row[5]).strip()
            stored_title = str(row[6]).strip()
            stored_url = str(row[7]).strip()
            stored_sha = str(row[8]).strip()
            stored_retrieved = utc_date(row[9])
            stored_licence = _opt_clean_str(row[10])
            stored_channel = str(row[11])

            mismatches: list[str] = []
            if stored_sha != src.meta.sha256:
                mismatches.append(f"sha256 {stored_sha[:12]} != {src.meta.sha256[:12]}")
            if stored_role != src.meta.role:
                mismatches.append(f"role {stored_role!r} != {src.meta.role!r}")
            if stored_publisher != src.meta.publisher:
                mismatches.append(f"publisher {stored_publisher!r} != {src.meta.publisher!r}")
            if stored_title != src.meta.title:
                mismatches.append(f"title {stored_title!r} != {src.meta.title!r}")
            if stored_url != src.meta.official_url:
                mismatches.append(f"official_url {stored_url!r} != {src.meta.official_url!r}")
            if stored_retrieved != src.meta.retrieved_on:
                mismatches.append(
                    f"retrieved_on {stored_retrieved.isoformat()} != {src.meta.retrieved_on.isoformat()}"
                )
            if stored_licence != src.meta.licence:
                mismatches.append(f"licence {stored_licence!r} != {src.meta.licence!r}")
            if stored_channel != src.meta.channel:
                mismatches.append(f"channel {stored_channel!r} != {src.meta.channel!r}")
            if mismatches:
                outdated.append(f"{src.meta.id} ({decl.slug}: " + ", ".join(mismatches) + ")")

    checked_publishers: set[str] = set()
    for row in loaded_sources:
        core_id = str(row[3]).strip()
        if core_id in checked_publishers:
            continue
        checked_publishers.add(core_id)
        try:
            pub = load_publisher_source(cfg.root, core_id, catalogue_dir=catalogue_dir)
        except InstanceConfigError as exc:
            outdated.append(f"publisher {core_id} ({exc})")
            continue
        stored_pub_mismatches: list[str] = []
        if str(row[15]).strip() != pub.title:
            stored_pub_mismatches.append(f"title {str(row[15]).strip()!r} != {pub.title!r}")
        if str(row[5]).strip() != pub.publisher:
            stored_pub_mismatches.append(f"publisher {str(row[5]).strip()!r} != {pub.publisher!r}")
        if str(row[16]).strip() != pub.address:
            stored_pub_mismatches.append(f"address {str(row[16]).strip()!r} != {pub.address!r}")
        if _opt_clean_str(row[17]) != pub.licence:
            stored_pub_mismatches.append(f"licence {_opt_clean_str(row[17])!r} != {pub.licence!r}")
        if _opt_clean_str(row[18]) != pub.terms:
            stored_pub_mismatches.append(f"terms {_opt_clean_str(row[18])!r} != {pub.terms!r}")
        if stored_pub_mismatches:
            outdated.append(
                f"publisher {core_id} (sources/{core_id}.toml: "
                + ", ".join(stored_pub_mismatches)
                + ")"
            )

    if not missing and not outdated:
        return

    parts: list[str] = []
    if missing:
        parts.append("not loaded in database: " + ", ".join(missing))
    if outdated:
        parts.append("outdated against instance configuration: " + ", ".join(outdated))
    raise ReleaseError(
        "Cannot release elections; declared source(s) "
        + "; ".join(parts)
        + ". "
        + _reload_hint(cfg.root)
    )


def verify_declared_elections_loaded(
    *,
    cfg: ElectionsInstanceConfig,
    loaded_elections: Sequence[Sequence[Any]],
) -> None:
    """Refuse release when any declared election's metadata in ``sources.toml`` drifted."""
    loaded_map: dict[str, Sequence[Any]] = {str(r[1]): r for r in loaded_elections}
    missing: list[str] = []
    outdated: list[str] = []

    for decl in cfg.elections:
        row = loaded_map.get(decl.slug)
        if row is None:
            missing.append(decl.slug)
            continue
        mismatches: list[str] = []
        if str(row[2]) != decl.kind:
            mismatches.append(f"kind {str(row[2])!r} != {decl.kind!r}")
        if utc_date(row[3]) != decl.election_date:
            mismatches.append(
                f"election_date {utc_date(row[3]).isoformat()} != {decl.election_date.isoformat()}"
            )
        if int(row[4]) != decl.round:
            mismatches.append(f"round {int(row[4])} != {decl.round}")
        if str(row[5]) != decl.title.de:
            mismatches.append(f"title {str(row[5])!r} != {decl.title.de!r}")
        if str(row[6]) != decl.title.en:
            mismatches.append(f"title_en {str(row[6])!r} != {decl.title.en!r}")
        exp_note_de = None if decl.note is None else decl.note.de
        exp_note_en = None if decl.note is None else decl.note.en
        if _opt_clean_str(row[11]) != exp_note_de:
            mismatches.append(f"note_de {_opt_clean_str(row[11])!r} != {exp_note_de!r}")
        if _opt_clean_str(row[12]) != exp_note_en:
            mismatches.append(f"note_en {_opt_clean_str(row[12])!r} != {exp_note_en!r}")
        if mismatches:
            loc = format_declaration_source(decl.declared_in, cfg.root)
            outdated.append(f"{decl.slug} ({loc}: " + ", ".join(mismatches) + ")")

    if not missing and not outdated:
        return

    parts: list[str] = []
    if missing:
        parts.append("not loaded in database: " + ", ".join(missing))
    if outdated:
        parts.append("outdated against declared configuration: " + ", ".join(outdated))
    raise ReleaseError(
        "Cannot release elections; declared election(s) "
        + "; ".join(parts)
        + ". "
        + _reload_hint(cfg.root)
    )


def verify_declared_votes_per_voter(
    *,
    cfg: ElectionsInstanceConfig,
    inputs: Sequence[ElectionInput],
) -> None:
    """Refuse release when a declared ``votes_per_voter`` is not the one stored at load.

    A stored value without a declaration is left alone: the file may have stated it.
    """
    declared = {
        d.slug: (d.votes_per_voter, format_declaration_source(d.declared_in, cfg.root))
        for d in cfg.elections
        if d.votes_per_voter is not None
    }
    outdated = [
        f"{inp.slug} ({declared[inp.slug][1]}: votes_per_voter "
        f"{contest.votes_per_voter!r} != {declared[inp.slug][0]!r})"
        for inp in inputs
        if inp.slug in declared
        for contest in inp.contests
        if contest.votes_per_voter != declared[inp.slug][0]
    ]
    if outdated:
        raise ReleaseError(
            "Cannot release elections; outdated against declared configuration: "
            + ", ".join(outdated)
            + ". "
            + _reload_hint(cfg.root)
        )


def verify_accepted_reasons_current(
    *,
    cfg: ElectionsInstanceConfig,
    check_rows: Sequence[Sequence[Any]],
) -> None:
    """Refuse release when ``checks.toml`` states another reason than the one stored at load."""
    outdated: list[str] = []
    for row in check_rows:
        slug, source_id, name, accepted, stored = (
            str(row[1]),
            str(row[2]),
            str(row[3]),
            row[6],
            row[7],
        )
        if not accepted:
            continue
        current = accepted_reason_for(cfg.accepted_checks, election_slug=slug, check_name=name)
        if _opt_clean_str(stored) != current:
            outdated.append(f"{slug} ({source_id}: {name} {stored!r} != {current!r})")
    if outdated:
        raise ReleaseError(
            "Cannot release elections; accepted reasons outdated against elections/checks.toml: "
            + ", ".join(outdated)
            + ". "
            + _reload_hint(cfg.root)
        )


def compute_active_positions_by_slug(
    inputs: Sequence[ElectionInput],
) -> dict[str, dict[tuple[str, int], frozenset[int]] | None]:
    """Compute active option positions per election using :func:`wahlen.aggregate.active_positions_map`."""
    return {inp.slug: active_positions_map(inp) for inp in inputs}


def _is_active_option(
    active_by_slug: Mapping[str, Mapping[tuple[str, int], frozenset[int]] | None],
    slug: str,
    contest_kind: str,
    contest_position: int,
    option_position: int,
) -> bool:
    active_map = active_by_slug.get(slug)
    if active_map is None:
        return True
    active_pos = active_map.get((contest_kind, contest_position))
    return active_pos is None or option_position in active_pos


def filter_active_release_rows(
    *,
    active_by_slug: Mapping[str, Mapping[tuple[str, int], frozenset[int]] | None],
    options_rows: Sequence[Sequence[Any]],
    votes_rows: Sequence[Sequence[Any]],
    seats_rows: Sequence[Sequence[Any]],
) -> tuple[list[Sequence[Any]], list[Sequence[Any]], list[Sequence[Any]]]:
    """Keep only active option, vote and seat rows matching ``api/`` (no foreign zero candidates)."""
    active_options = [
        r
        for r in options_rows
        if _is_active_option(active_by_slug, str(r[1]), str(r[2]), int(r[3]), int(r[7]))
    ]
    active_votes = [
        r
        for r in votes_rows
        if _is_active_option(active_by_slug, str(r[2]), str(r[3]), int(r[4]), int(r[5]))
    ]
    active_seats = [
        r
        for r in seats_rows
        if _is_active_option(active_by_slug, str(r[2]), str(r[3]), int(r[4]), int(r[5]))
    ]
    return active_options, active_votes, active_seats


def verify_loaded_matches_instance(
    *,
    cfg: ElectionsInstanceConfig,
    inputs: Sequence[ElectionInput],
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    active_by_slug: Mapping[str, Mapping[tuple[str, int], frozenset[int]] | None],
) -> None:
    """Refuse release when load-time DB links/places/parties disagree with current instance TOML."""
    # 1. Declared places (slug, name, position) must match loaded wahlen.place rows.
    expected_places = [(p.slug, p.name, pos) for pos, p in enumerate(cfg.places.places, start=1)]
    stored_places = [(str(r[1]), str(r[3]), int(r[4])) for r in loaded_by_table["places"]]
    if stored_places != expected_places:
        raise ReleaseError(
            "Stored places in database disagree with current places.toml "
            f"(stored={stored_places!r}, current={expected_places!r}); "
            "reload elections before releasing."
        )

    # 2. Predecessor links (runs_after_slug) must match current gaps.toml and declared elections.
    expected_prev_by_slug: dict[str, tuple[int, str, date] | None] = {}
    by_kind: dict[ElectionKind, list[ElectionInput]] = {}
    for inp in inputs:
        by_kind.setdefault(inp.kind, []).append(inp)
    for kind, group in by_kind.items():
        ordered = sorted(group, key=lambda e: (e.election_date, e.round, e.slug))
        prev_entry: tuple[int, str, date] | None = None
        for idx, inp in enumerate(ordered, start=1):
            if (
                prev_entry is not None
                and gap_between(cfg.gaps, kind, prev_entry[2], inp.election_date, place_level=False)
                is None
            ):
                expected_prev_by_slug[inp.slug] = prev_entry
            else:
                expected_prev_by_slug[inp.slug] = None
            prev_entry = (idx, inp.slug, inp.election_date)

    for row in loaded_by_table["elections"]:
        slug = str(row[1])
        stored_prev = None if row[9] is None else str(row[9])
        exp_prev_entry = expected_prev_by_slug.get(slug)
        exp_prev = None if exp_prev_entry is None else exp_prev_entry[1]
        if stored_prev != exp_prev:
            raise ReleaseError(
                f"Election {slug!r} stored predecessor {stored_prev!r} disagrees with current "
                f"sources.toml/gaps.toml ({exp_prev!r}); reload {slug!r} before releasing."
            )

    # 3. Unit-to-place assignments, comparability and evidence must match current places.toml.
    units_by_slug: dict[str, dict[str, tuple[Any, ...]]] = {}
    for row in loaded_by_table["units"]:
        slug = str(row[2])
        if bool(row[5]):
            continue
        source_ref = str(row[16])
        units_by_slug.setdefault(slug, {})[source_ref] = (
            None if row[10] is None else str(row[10]),
            None if row[11] is None else bool(row[11]),
            None if row[12] is None else str(row[12]),
            None if row[13] is None else str(row[13]),
            None if row[14] is None else str(row[14]),
            None if row[15] is None else str(row[15]),
        )

    for inp in inputs:
        try:
            resolution = resolve_election_places(inp, cfg.places)
        except PlaceAssignmentError as exc:
            raise ReleaseError(
                f"Election {inp.slug!r} cannot be matched against current places.toml ({exc}); "
                f"reload {inp.slug!r} before releasing."
            ) from exc
        expected_by_ref: dict[str, tuple[Any, ...]] = {}
        prev_entry = expected_prev_by_slug.get(inp.slug)
        for rp in resolution.places:
            comp, br_de, br_en = _place_comparability_for(
                rp.place, rp.period_index, inp.slug, inp.election_date, prev_entry
            )
            val = (rp.place.slug, comp, br_de, br_en, rp.period.evidence.de, rp.period.evidence.en)
            for unit in rp.units:
                expected_by_ref[unit.source_ref] = val
        stored_map = units_by_slug.get(inp.slug, {})
        for unit in inp.units:
            exp_val = expected_by_ref.get(unit.source_ref, (None, None, None, None, None, None))
            got_val = stored_map.get(unit.source_ref, (None, None, None, None, None, None))
            if got_val != exp_val:
                raise ReleaseError(
                    f"Election {inp.slug!r} unit {unit.number or unit.source_ref!r} stored place "
                    f"assignment {got_val[0]!r} (comparable={got_val[1]!r}) disagrees with current "
                    f"places.toml ({exp_val[0]!r}, comparable={exp_val[1]!r}); "
                    f"reload {inp.slug!r} before releasing."
                )

    # 4. Active option party mappings must match current parties.toml (scoped by election kind).
    opts_by_slug: dict[str, dict[tuple[str, int, int], tuple[Any, ...]]] = {}
    for row in loaded_by_table["options"]:
        slug = str(row[1])
        key = (str(row[2]), int(row[3]), int(row[7]))
        opts_by_slug.setdefault(slug, {})[key] = (
            None if row[12] is None else str(row[12]),
            None if row[13] is None else str(row[13]),
            None if row[14] is None else str(row[14]),
            None if row[15] is None else str(row[15]),
            None if row[16] is None else str(row[16]),
        )

    for inp in inputs:
        state_prefix = ars_on_date(cfg.area, inp.election_date).strip()[:2] or None
        active_for_inp = active_by_slug.get(inp.slug)
        try:
            mapped = cfg.parties.for_election(
                inp.kind,
                state_prefix=state_prefix,
                election_date=inp.election_date,
            ).map_contests(
                inp.contests,
                election=inp.slug,
                active_positions=active_for_inp,
            )
        except PartyMappingError as exc:
            raise ReleaseError(
                f"Election {inp.slug!r} party mapping disagrees with current parties.toml ({exc}); "
                f"reload {inp.slug!r} before releasing."
            ) from exc
        stored_opts = opts_by_slug.get(inp.slug, {})
        for opt_key, pkey in mapped.items():
            if not _is_active_option(active_by_slug, inp.slug, opt_key[0], opt_key[1], opt_key[2]):
                continue
            ident = cfg.parties.parties_by_key.get(pkey) if pkey is not None else None
            exp_party = (
                (ident.key, ident.name, ident.short_name, ident.kind, ident.successor_of)
                if ident is not None
                else (None, None, None, None, None)
            )
            got_party = stored_opts.get(opt_key, (None, None, None, None, None))
            if got_party != exp_party:
                diffs = [
                    f"{field_name} {got_val!r} != {exp_val!r}"
                    for field_name, got_val, exp_val in zip(
                        ("key", "name", "short_name", "kind", "successor_of"),
                        got_party,
                        exp_party,
                        strict=True,
                    )
                    if got_val != exp_val
                ]
                raise ReleaseError(
                    f"Election {inp.slug!r} option {opt_key} stored party {got_party[0]!r} "
                    f"disagrees with current parties.toml ({', '.join(diffs)}); "
                    f"reload {inp.slug!r} before releasing."
                )
