"""Unit assembly, two-file pairing and cross-unit notes for federal CSV tables."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from election_files.federal_checks import resolve_total_kind_and_mode
from election_files.federal_columns import QueryKey, association_differs
from election_files.federal_leitband import LeitbandIndex
from election_files.federal_rows import ParsedRow, ParsedTable, nonzero_code
from election_files.reading import (
    PostalMode,
    ReadingNote,
    Unit,
    UnitContestResult,
    UnitKind,
)

_DEDUP_UNIT_NOTE_CODES: frozenset[str] = frozenset(
    {
        "special_district",
        "unassigned_voters_district",
        "unexpected_district_type",
        "merged_ballot_box",
    }
)


def district_kind_and_mode(unit_kind_code: str) -> tuple[UnitKind, PostalMode | None]:
    """Map federal ``Bezirksart`` on district rows to ``(kind, postal_mode)``."""
    if unit_kind_code == "5":
        return "postal", None
    return "ballot_box", "separate"


def row_to_unit(
    row: ParsedRow,
    *,
    kind: UnitKind,
    postal_mode: PostalMode | None,
    leitband: LeitbandIndex,
    notes: list[ReadingNote],
    extra_contests: tuple[UnitContestResult, ...] = (),
    source_ref_override: str | None = None,
) -> Unit:
    """Convert one parsed row (with optional paired contest results) into a ``Unit``."""
    ref = source_ref_override or row.source_ref
    printed_name = row.district_name or leitband.lookup_unit_name(
        row.row_key.ags, row.number, row.unit_kind_code
    )
    areas, ambig_notes = leitband.build_areas(
        row.row_key, fallback_municipality_name=row.municipality_name, source_ref=ref
    )
    notes.extend(ambig_notes)
    return Unit(
        area_key=row.row_key.area_key,
        number=row.number,
        printed_name=printed_name,
        kind=kind,
        postal_mode=postal_mode,
        source_ref=ref,
        areas=areas,
        contests=(*row.contest_results, *extra_contests),
    )


def _merge_paired_row_notes(
    frow: ParsedRow,
    srow: ParsedRow,
    combined_ref: str,
) -> list[ReadingNote]:
    """Emit shared district-level notes once per paired unit rather than twice."""
    merged: list[ReadingNote] = []
    seen_shared: set[tuple[object, ...]] = set()
    for note in frow.notes:
        if note.code in _DEDUP_UNIT_NOTE_CODES:
            sig = (
                note.code,
                note.message,
                note.partner_area,
                note.partner_number,
                note.amount,
                note.contest,
            )
            seen_shared.add(sig)
            merged.append(replace(note, source_ref=combined_ref))
        else:
            merged.append(note)
    for note in srow.notes:
        sig = (
            note.code,
            note.message,
            note.partner_area,
            note.partner_number,
            note.amount,
            note.contest,
        )
        if note.code in _DEDUP_UNIT_NOTE_CODES and sig in seen_shared:
            continue
        merged.append(note)
    return merged


def pair_tables(
    first: ParsedTable,
    second: ParsedTable,
    *,
    is_total: bool,
    leitband: LeitbandIndex,
    notes: list[ReadingNote],
) -> list[Unit]:
    """Pair first- and second-vote rows by key and occurrence order."""

    def make_key(r: ParsedRow) -> tuple[object, ...]:
        norm_bez = "5" if r.unit_kind_code == "5" else "0"
        return (r.row_key.pairing_key, r.number, norm_bez)

    second_buckets: dict[tuple[object, ...], list[ParsedRow]] = defaultdict(list)
    for srow in second.rows:
        second_buckets[make_key(srow)].append(srow)

    own_postal = first.has_postal_by_scope | second.has_postal_by_scope
    units: list[Unit] = []
    for frow in first.rows:
        bucket = second_buckets.get(make_key(frow))
        if bucket:
            srow = bucket.pop(0)
            combined_ref = f"{frow.source_ref}; {srow.source_ref}"
            notes.extend(_merge_paired_row_notes(frow, srow, combined_ref))
            ft = frow.contest_results[0].turnout
            st = srow.contest_results[0].turnout
            if ft.entitled != st.entitled:
                notes.append(
                    ReadingNote(
                        code="paired_turnout_mismatch",
                        message=(
                            f"Paired rows disagree on entitled voters: {frow.source_ref} has "
                            f"{ft.entitled}, {srow.source_ref} has {st.entitled}"
                        ),
                        source_ref=combined_ref,
                    )
                )
            if ft.voters != st.voters:
                notes.append(
                    ReadingNote(
                        code="paired_turnout_mismatch",
                        message=(
                            f"Paired rows disagree on voters: {frow.source_ref} has "
                            f"{ft.voters}, {srow.source_ref} has {st.voters}"
                        ),
                        source_ref=combined_ref,
                    )
                )
            if is_total:
                kind, mode, mode_note = resolve_total_kind_and_mode(
                    frow.unit_kind_code,
                    scope=(frow.row_key.ags, frow.row_key.constituency),
                    total_voters=frow.contest_results[0].turnout.voters,
                    own_postal_scopes=own_postal,
                    peer_bb_voters=None,
                    peer_postal_voters=None,
                    peer_postal_scopes=None,
                    area_key=frow.row_key.area_key,
                    source_ref=combined_ref,
                )
                if mode_note is not None:
                    notes.append(mode_note)
            else:
                kind, mode = district_kind_and_mode(frow.unit_kind_code)
            if frow.district_name is None and srow.district_name is not None:
                frow = ParsedRow(
                    source_ref=frow.source_ref,
                    row_key=frow.row_key,
                    number=frow.number,
                    unit_kind_code=frow.unit_kind_code,
                    municipality_name=frow.municipality_name or srow.municipality_name,
                    district_name=srow.district_name,
                    merged_code=frow.merged_code or srow.merged_code,
                    contest_results=frow.contest_results,
                    notes=frow.notes,
                )
            units.append(
                row_to_unit(
                    frow,
                    kind=kind,
                    postal_mode=mode,
                    leitband=leitband,
                    notes=notes,
                    extra_contests=srow.contest_results,
                    source_ref_override=combined_ref,
                )
            )
        else:
            notes.extend(frow.notes)
            notes.append(
                ReadingNote(
                    code="unpaired_contest_row",
                    message=(
                        f"Row in {first.member_name} has no matching row in {second.member_name}"
                    ),
                    source_ref=frow.source_ref,
                )
            )
            if is_total:
                kind, mode, mode_note = resolve_total_kind_and_mode(
                    frow.unit_kind_code,
                    scope=(frow.row_key.ags, frow.row_key.constituency),
                    total_voters=frow.contest_results[0].turnout.voters,
                    own_postal_scopes=own_postal,
                    peer_bb_voters=None,
                    peer_postal_voters=None,
                    peer_postal_scopes=None,
                    area_key=frow.row_key.area_key,
                    source_ref=frow.source_ref,
                )
                if mode_note is not None:
                    notes.append(mode_note)
            else:
                kind, mode = district_kind_and_mode(frow.unit_kind_code)
            units.append(
                row_to_unit(frow, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
            )

    for leftover in second_buckets.values():
        for srow in leftover:
            notes.extend(srow.notes)
            notes.append(
                ReadingNote(
                    code="unpaired_contest_row",
                    message=(
                        f"Row in {second.member_name} has no matching row in {first.member_name}"
                    ),
                    source_ref=srow.source_ref,
                )
            )
            if is_total:
                kind, mode, mode_note = resolve_total_kind_and_mode(
                    srow.unit_kind_code,
                    scope=(srow.row_key.ags, srow.row_key.constituency),
                    total_voters=srow.contest_results[0].turnout.voters,
                    own_postal_scopes=own_postal,
                    peer_bb_voters=None,
                    peer_postal_voters=None,
                    peer_postal_scopes=None,
                    area_key=srow.row_key.area_key,
                    source_ref=srow.source_ref,
                )
                if mode_note is not None:
                    notes.append(mode_note)
            else:
                kind, mode = district_kind_and_mode(srow.unit_kind_code)
            units.append(
                row_to_unit(srow, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
            )

    return units


def record_association_change_notes(
    query_key: QueryKey,
    tables: list[ParsedTable],
    notes: list[ReadingNote],
) -> None:
    """Note when a query key matched a municipality whose association code changed."""
    seen_area_keys: set[str] = set()
    for table in tables:
        for row in table.rows:
            if row.row_key.area_key in seen_area_keys:
                continue
            if association_differs(query_key, row.row_key):
                seen_area_keys.add(row.row_key.area_key)
                notes.append(
                    ReadingNote(
                        code="key_association_changed",
                        message=(
                            f"Query key {query_key.raw!r} matched municipality "
                            f"{row.row_key.area_key!r} with a different association code"
                        ),
                        source_ref=row.source_ref,
                    )
                )


def record_joint_postal_notes(
    tables: list[ParsedTable],
    notes: list[ReadingNote],
) -> None:
    """Emit one ``joint_postal_district`` note per municipality whose postal votes stand elsewhere."""
    joint_map: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    joint_members: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)
    district_postal_ags: set[str] = set()
    assoc_999_map: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    for table in tables:
        for scope, keys in table.joint_postal_keys.items():
            for key in keys:
                if key not in joint_map[scope]:
                    joint_map[scope].append(key)
        for scope, members in table.joint_postal_members.items():
            joint_members[scope].update(members)
        if not table.is_municipality_level:
            district_postal_ags.update(table.postal_ags)
            for asc_scope, keys in table.assoc_999_postal_keys.items():
                for key in keys:
                    if key not in assoc_999_map[asc_scope]:
                        assoc_999_map[asc_scope].append(key)

    seen_area_group: set[tuple[str, str]] = set()
    noted_areas: set[str] = set()
    for table in tables:
        for row in table.rows:
            if row.unit_kind_code == "5":
                continue
            pg = nonzero_code(row.row_key.postal_group) if row.row_key.postal_group else None
            if pg is None:
                continue
            sig = (row.row_key.area_key, pg)
            if sig in seen_area_group:
                continue
            seen_area_group.add(sig)
            pg_scope = (row.row_key.state, row.row_key.region, row.row_key.district, pg)
            targets = joint_map.get(pg_scope)
            members = joint_members.get(pg_scope, set())
            # L1: an unshared postal district under the municipality's own key is not joint.
            if targets == [row.row_key.area_key] and members <= {row.row_key.area_key}:
                continue
            noted_areas.add(row.row_key.area_key)
            if targets:
                target_str = ", ".join(targets)
                msg = (
                    f"Postal votes for {row.row_key.area_key} (group {pg}) are counted in "
                    f"joint postal district {target_str}"
                )
            else:
                msg = (
                    f"Postal votes for {row.row_key.area_key} (group {pg}) are counted in "
                    "a joint postal district"
                )
            notes.append(
                ReadingNote(
                    code="joint_postal_district",
                    message=msg,
                    source_ref=row.source_ref,
                    partner_area=targets[0] if targets and len(targets) == 1 else None,
                )
            )

    # In district-level files without a postal-group code, note every
    # municipality that has ballot-box rows and no postal row of its own.
    for table in tables:
        if table.is_municipality_level:
            continue
        for row in table.rows:
            if row.unit_kind_code == "5":
                continue
            if row.row_key.area_key in noted_areas or row.row_key.ags in district_postal_ags:
                continue
            noted_areas.add(row.row_key.area_key)
            candidates: list[str] = []
            if row.row_key.association is not None and row.row_key.association.strip("0"):
                asc_scope = (
                    row.row_key.state,
                    row.row_key.region,
                    row.row_key.district,
                    row.row_key.association.lstrip("0"),
                )
                candidates = assoc_999_map.get(asc_scope, [])
            if len(candidates) == 1:
                msg = (
                    f"File has no own postal district row for {row.row_key.area_key}; "
                    f"shared postal district in same association is {candidates[0]}"
                )
            else:
                msg = (
                    f"File has no postal district row for {row.row_key.area_key}; "
                    "postal votes are counted elsewhere"
                )
            notes.append(
                ReadingNote(
                    code="joint_postal_district",
                    message=msg,
                    source_ref=row.source_ref,
                    partner_area=candidates[0] if len(candidates) == 1 else None,
                )
            )


def record_duplicate_unit_notes(units: list[Unit], notes: list[ReadingNote]) -> None:
    """Note repeated unit numbers within a municipality without renumbering anything."""
    by_area_number: dict[tuple[str, str], list[Unit]] = defaultdict(list)
    for unit in units:
        if unit.number:
            by_area_number[(unit.area_key, unit.number)].append(unit)
    for (area_key, number), group in by_area_number.items():
        if len(group) < 2:
            continue
        by_kind: dict[UnitKind, list[Unit]] = defaultdict(list)
        for u in group:
            by_kind[u.kind].append(u)
        if len(by_kind) > 1:
            refs = ", ".join(f"{u.kind} ({u.source_ref})" for u in group)
            notes.append(
                ReadingNote(
                    code="duplicate_unit_number_across_kinds",
                    message=(
                        f"Unit number {number!r} in {area_key} appears under multiple unit kinds: "
                        f"{refs}"
                    ),
                    source_ref=group[0].source_ref,
                )
            )
        for kind, kind_group in by_kind.items():
            if len(kind_group) > 1:
                refs = ", ".join(u.source_ref for u in kind_group)
                notes.append(
                    ReadingNote(
                        code="duplicate_unit_number",
                        message=(
                            f"Unit number {number!r} ({kind}) in {area_key} repeats "
                            f"{len(kind_group)} times: {refs}"
                        ),
                        source_ref=kind_group[0].source_ref,
                    )
                )
