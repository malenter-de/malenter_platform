"""Pre-release verification and active-option filtering for ``wahlen.release``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from election_files import ElectionKind
from malenter.release import ReleaseError
from wahlen._load_db import _place_comparability_for
from wahlen.aggregate import active_positions_map
from wahlen.instance import ElectionsInstanceConfig
from wahlen.math_rules import gap_between
from wahlen.model import ElectionInput
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, resolve_election_places


def verify_declared_sources_loaded(
    *,
    cfg: ElectionsInstanceConfig,
    loaded_sources: Sequence[Sequence[Any]],
) -> None:
    """Refuse release when any declared election/source in ``sources.toml`` is missing or outdated."""
    loaded_map: dict[tuple[str, str], tuple[str, str]] = {
        (str(r[1]), str(r[2])): (str(r[8]).strip(), str(r[4])) for r in loaded_sources
    }
    missing: list[str] = []
    outdated: list[str] = []

    for decl in cfg.elections:
        for src in decl.sources:
            key = (decl.slug, src.meta.id)
            loaded = loaded_map.get(key)
            if loaded is None:
                missing.append(f"{src.meta.id} ({decl.slug})")
                continue
            stored_sha, stored_role = loaded
            if stored_sha != src.meta.sha256:
                outdated.append(
                    f"{src.meta.id} ({decl.slug}: db sha256 {stored_sha[:12]} != "
                    f"sources.toml {src.meta.sha256[:12]})"
                )
            elif stored_role != src.meta.role:
                outdated.append(
                    f"{src.meta.id} ({decl.slug}: db role {stored_role!r} != {src.meta.role!r})"
                )

    if not missing and not outdated:
        return

    parts: list[str] = []
    if missing:
        parts.append("not loaded in database: " + ", ".join(missing))
    if outdated:
        parts.append("outdated against elections/sources.toml: " + ", ".join(outdated))
    raise ReleaseError(
        "Cannot release elections; declared source(s) "
        + "; ".join(parts)
        + f". Load or reload them with `just wahlen-load --instance {cfg.root} --source <publisher> "
        f"--fetched-at <YYYY-MM-DD> <file>` (or `just pipeline --instance {cfg.root}`)."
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
        active_for_inp = active_by_slug.get(inp.slug)
        try:
            mapped = cfg.parties.for_election(inp.kind).map_contests(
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
                raise ReleaseError(
                    f"Election {inp.slug!r} option {opt_key} stored party {got_party[0]!r} "
                    f"disagrees with current parties.toml ({exp_party[0]!r}); "
                    f"reload {inp.slug!r} before releasing."
                )
