"""Reader for ``wahlen-sh.de`` coded-column CSV downloads.

Handles all portal CSV forms — state, county, municipal, federal and European —
resolving coded columns (``D1``, ``F1``, …) strictly by code from the companion
XLSX, separating empty cells (no candidate) from ``0`` (zero votes), and
determining ``postal_mode`` and mixed ``election_kind`` strictly from the
file's own columns.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from election_files.excel_io import DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES
from election_files.federal_assemble import record_duplicate_unit_notes
from election_files.federal_checks import RowCheckInput, validate_contest_options
from election_files.federal_columns import (
    QueryKey,
    clean_optional_label,
    parse_optional_int,
    parse_query_key,
)
from election_files.reading import (
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    Option,
    OptionVote,
    Reading,
    ReadingNote,
    Unit,
    UnitContestResult,
    UnitKind,
    format_reader,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    make_turnout,
    record_postal_district_card_note,
    resolve_ballot_box_postal_mode,
    resolve_reading_election_kind,
    split_constituency_ref,
    turnout_collects_other_postal_votes,
    unit_election_kind_for_area,
)
from election_files.wahlen_sh_companion import (
    CompanionMap,
    companion_map_from_dict,
    read_companion_xlsx,
)
from election_files.wahlen_sh_rows import (
    ParsedCsvHeader,
    RowIdentity,
    csv_cell,
    infer_csv_kind,
    parse_csv_header,
    resolve_contest_options_and_votes,
    resolve_row_identities,
)
from election_files.zip_io import (
    decode_text_bytes,
    detect_delimiter,
    parse_csv_with_line_numbers,
    sha256_file,
)

_BINARY_MAGICS = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"%PDF-")


def _pooled_postal_targets(
    ident: RowIdentity,
    *,
    postal_by_amt_prefix: dict[str, list[str]],
    amt_name_postal: dict[tuple[str, str], list[str]],
    vg_name_postal: dict[tuple[str, str], list[str]],
) -> list[str]:
    """Return pooled postal district key(s) linked to ``ident`` by Amt or administrative union."""
    if ident.association_prefix:
        targets = postal_by_amt_prefix.get(ident.association_prefix, [])
        if targets:
            return targets
    if ident.association_name:
        targets = amt_name_postal.get((ident.district_name or "", ident.association_name), [])
        if targets:
            return targets
    if ident.admin_union_name:
        targets = vg_name_postal.get((ident.district_name or "", ident.admin_union_name), [])
        if len(targets) == 1:
            return targets
    return []


def _check_csv_offenders_on_full_file(
    identities: Sequence[tuple[int, list[str], RowIdentity]],
    header: ParsedCsvHeader,
    *,
    filename: str,
    has_second: bool,
    contest_index: int,
    candidates: Sequence[Option],
) -> tuple[list[Option], bool]:
    """Judge candidate non-option columns and valid-row presence across the full CSV."""
    code_cols = header.d_cols if contest_index == 0 else header.f_cols
    valid_role = (
        ("first_valid" if has_second else "single_valid") if contest_index == 0 else "second_valid"
    )
    valid_col = header.roles.get(valid_role)
    if valid_col is None:
        return list(candidates), False
    col_by_code = {code: idx for idx, code in code_cols}
    remaining = list(candidates)
    has_valid_row = False
    for line_no, row, _ident in identities:
        if not remaining and has_valid_row:
            break
        source_ref = f"{filename}:line {line_no}"
        valid_val = parse_optional_int(
            row[valid_col], column=header.headings[valid_col], source_ref=source_ref
        )
        if valid_val is None:
            continue
        row_sum = 0
        vals_by_col: dict[int, int] = {}
        for col_idx, code in code_cols:
            raw = row[col_idx].strip()
            if not raw:
                continue
            val = parse_optional_int(raw, column=code, source_ref=source_ref)
            if val is not None:
                row_sum += val
                vals_by_col[col_idx] = val
        if row_sum == valid_val:
            has_valid_row = True
            remaining = [
                opt for opt in remaining if vals_by_col.get(col_by_code[opt.source_column], 0) == 0
            ]
        else:
            remaining = [
                opt
                for opt in remaining
                if (row_sum - vals_by_col.get(col_by_code[opt.source_column], 0)) == valid_val
            ]
    return remaining, has_valid_row


@format_reader("wahlen_sh_csv")
def read_wahlen_sh_csv(
    path: Path,
    *,
    companion: Path | None = None,
    companion_map: CompanionMap | Mapping[str, Any] | None = None,
    key: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    state_prefix: str | None = None,
) -> Reading:
    """Read a ``wahlen-sh.de`` coded CSV file together with its companion XLSX or parsed map."""
    if not path.is_file():
        raise ElectionFileError(f"Election CSV file not found: {path}")
    if path.suffix.lower() != ".csv":
        raise ElectionFileError(
            f"File {path.name!r} does not fit format 'wahlen_sh_csv': "
            f"Expected .csv file, got {path.suffix!r} for {path.name}"
        )
    if companion is None and companion_map is None:
        raise ElectionFileError(
            f"Coded CSV {path.name} (format 'wahlen_sh_csv') requires a companion "
            "field-name workbook (--companion)"
        )

    raw_bytes = path.read_bytes()
    if not raw_bytes or raw_bytes.startswith(_BINARY_MAGICS):
        raise ElectionFileError(
            f"File {path.name!r} does not fit format 'wahlen_sh_csv': "
            f"File {path.name} is empty or binary, not a valid CSV"
        )
    digest = sha256_file(path)
    if companion_map is not None:
        cmap = (
            companion_map
            if isinstance(companion_map, CompanionMap)
            else companion_map_from_dict(companion_map)
        )
    else:
        assert companion is not None
        cmap = read_companion_xlsx(companion, max_member_bytes=max_member_bytes)

    text = decode_text_bytes(raw_bytes, member_name=path.name)
    delimiter = detect_delimiter(text.splitlines())
    _preamble, _hdr_line, header_cells, numbered_rows = parse_csv_with_line_numbers(
        text, delimiter, member_name=path.name
    )
    header = parse_csv_header(header_cells, filename=path.name)
    query_key: QueryKey | None = parse_query_key(key) if key is not None else None

    resolved_prefix = state_prefix or cmap.state_prefix
    (
        identities,
        postal_by_ags,
        postal_by_amt_prefix,
        amt_name_postal,
        vg_name_postal,
    ) = resolve_row_identities(
        numbered_rows,
        header,
        filename=path.name,
        state_prefix=resolved_prefix,
        companion=cmap,
    )
    if not identities:
        raise ElectionFileError(f"Election CSV {path.name} contains headings but no data rows")

    matched = [
        item
        for item in identities
        if query_key is None or ags_matches_query(query_key, item[2].ags)
    ]

    notes: list[ReadingNote] = list(cmap.notes)
    roles = header.roles
    has_second = bool(header.f_cols)
    first_kind: ContestKind = "first_vote" if has_second else "single"

    d_opts, d_votes = resolve_contest_options_and_votes(
        matched,
        header.d_cols,
        contest_kind=first_kind,
        companion=cmap,
        filename=path.name,
        notes=notes,
    )
    contests_raw: list[Contest] = [
        Contest(kind=first_kind, position=1, options=d_opts, votes_per_voter=None)
    ]
    f_votes: list[tuple[OptionVote, ...]] | None = None
    if has_second:
        f_opts, f_votes = resolve_contest_options_and_votes(
            matched,
            header.f_cols,
            contest_kind="second_vote",
            companion=cmap,
            filename=path.name,
            notes=notes,
        )
        contests_raw.append(
            Contest(kind="second_vote", position=2, options=f_opts, votes_per_voter=None)
        )

    check_inputs: list[RowCheckInput] = []
    for idx, (line_no, row, _ident) in enumerate(matched):
        source_ref = f"{path.name}:line {line_no}"

        def _int_role(role_name: str, _row: list[str] = row, _ref: str = source_ref) -> int | None:
            col_i = roles.get(role_name)
            if col_i is None:
                return None
            return parse_optional_int(_row[col_i], column=header.headings[col_i], source_ref=_ref)

        inv1_role = "first_invalid" if has_second else "single_invalid"
        val1_role = "first_valid" if has_second else "single_valid"
        t1 = make_turnout(
            filename=path.name,
            source_ref=source_ref,
            entitled=_int_role("entitled"),
            entitled_without_card=_int_role("entitled_without_card"),
            entitled_with_card=_int_role("entitled_with_card"),
            entitled_added=_int_role("entitled_added"),
            voters=_int_role("voters"),
            voters_without_card=_int_role("voters_without_card"),
            voters_with_card=_int_role("voters_with_card"),
            voters_ballot_box_with_card=_int_role("voters_ballot_box_with_card"),
            voters_postal=_int_role("voters_postal"),
            invalid=_int_role(inv1_role),
            valid=_int_role(val1_role),
        )
        ucs: list[UnitContestResult] = [
            UnitContestResult(
                contest_kind=first_kind,
                contest_position=1,
                turnout=t1,
                votes=d_votes[idx],
            )
        ]
        if has_second and f_votes is not None:
            t2 = make_turnout(
                filename=path.name,
                source_ref=source_ref,
                entitled=t1.entitled,
                entitled_without_card=t1.entitled_without_card,
                entitled_with_card=t1.entitled_with_card,
                entitled_added=t1.entitled_added,
                voters=t1.voters,
                voters_without_card=t1.voters_without_card,
                voters_with_card=t1.voters_with_card,
                voters_ballot_box_with_card=t1.voters_ballot_box_with_card,
                voters_postal=t1.voters_postal,
                invalid=_int_role("second_invalid"),
                valid=_int_role("second_valid"),
            )
            ucs.append(
                UnitContestResult(
                    contest_kind="second_vote",
                    contest_position=2,
                    turnout=t2,
                    votes=f_votes[idx],
                )
            )
        check_inputs.append(RowCheckInput(source_ref=source_ref, contest_results=tuple(ucs)))

    checked_contests, checked_ucs, val_notes = validate_contest_options(
        tuple(contests_raw),
        check_inputs,
        member_name=path.name,
        full_file_check=(
            None
            if query_key is None
            else (
                lambda c_idx, cands: _check_csv_offenders_on_full_file(
                    identities,
                    header,
                    filename=path.name,
                    has_second=has_second,
                    contest_index=c_idx,
                    candidates=cands,
                )
            )
        ),
    )
    notes.extend(val_notes)

    el_kind, mixed, year = infer_csv_kind(cmap, filename=path.name)
    has_postal_col = "voters_postal" in roles
    has_cards_col = "entitled_with_card" in roles
    non_postal_ags: set[str] = set()
    cards_by_ags: dict[str, int] = defaultdict(int)
    linked_munis_by_postal_key: dict[str, set[str]] = defaultdict(set)
    postal_voters_by_key: dict[str, int] = defaultdict(int)
    postal_voters_by_ags: dict[str, int] = defaultdict(int)
    for ln, r, ident in identities:
        sref = f"{path.name}:line {ln}"
        if ident.is_postal:
            v_col = roles.get("voters")
            pv = (
                parse_optional_int(r[v_col], column=header.headings[v_col], source_ref=sref) or 0
                if v_col is not None
                else 0
            )
            postal_voters_by_key[ident.area_key] += pv
            if ident.ags in postal_by_ags:
                postal_voters_by_ags[ident.ags] += pv
        else:
            non_postal_ags.add(ident.ags)
            if has_cards_col:
                a2_i = roles["entitled_with_card"]
                a2_v = (
                    parse_optional_int(r[a2_i], column=header.headings[a2_i], source_ref=sref) or 0
                )
                a3_i = roles.get("entitled_added")
                a3_v = (
                    parse_optional_int(r[a3_i], column=header.headings[a3_i], source_ref=sref) or 0
                    if a3_i is not None
                    else 0
                )
                cards_by_ags[ident.ags] += a2_v + a3_v
            if ident.ags not in postal_by_ags:
                for tkey in _pooled_postal_targets(
                    ident,
                    postal_by_amt_prefix=postal_by_amt_prefix,
                    amt_name_postal=amt_name_postal,
                    vg_name_postal=vg_name_postal,
                ):
                    linked_munis_by_postal_key[tkey].add(ident.ags)

    file_has_postal_units = bool(
        postal_by_ags
        or postal_by_amt_prefix
        or amt_name_postal
        or vg_name_postal
        or any(ident.is_postal for _, _, ident in identities)
    )
    collectors_by_area: dict[str, list[str]] = defaultdict(list)
    if has_postal_col:
        for (_ln, _r, ident), checked_row_ucs in zip(matched, checked_ucs, strict=True):
            if ident.is_postal:
                continue
            has_sep = ident.ags in postal_by_ags or bool(
                _pooled_postal_targets(
                    ident,
                    postal_by_amt_prefix=postal_by_amt_prefix,
                    amt_name_postal=amt_name_postal,
                    vg_name_postal=vg_name_postal,
                )
            )
            if not has_sep and turnout_collects_other_postal_votes(checked_row_ucs[0].turnout):
                collectors_by_area[ident.area_key].append(ident.district_number)

    units: list[Unit] = []
    joint_noted: set[str] = set()
    assoc_changed_noted: set[str] = set()

    for (line_no, row, ident), checked_row_ucs in zip(matched, checked_ucs, strict=True):
        source_ref = f"{path.name}:line {line_no}"
        if ident.key_mismatch_note is not None:
            notes.append(ident.key_mismatch_note)
        if (
            query_key is not None
            and query_key.association is not None
            and ident.association is not None
            and ident.area_key not in assoc_changed_noted
        ):
            q_nz = query_key.association.lstrip("0")
            r_nz = ident.association.lstrip("0")
            if q_nz and r_nz and q_nz != r_nz:
                assoc_changed_noted.add(ident.area_key)
                notes.append(
                    ReadingNote(
                        code="key_association_changed",
                        message=(
                            f"Query key {query_key.raw!r} matched municipality "
                            f"{ident.area_key!r} with a different association code"
                        ),
                        source_ref=source_ref,
                    )
                )

        omitted_flag = csv_cell(row, roles, "omitted_flag").upper()
        merged_unit = clean_optional_label(csv_cell(row, roles, "merged_target_unit"))
        merged_ags = clean_optional_label(csv_cell(row, roles, "merged_target_ags"))
        if omitted_flag == "J" or merged_unit or merged_ags:
            target = " / ".join(p for p in (merged_unit, merged_ags) if p) or "elsewhere"
            notes.append(
                ReadingNote(
                    code="merged_ballot_box",
                    message=(
                        f"Polling district {ident.district_number} ({ident.area_key}) was "
                        f"counted in {target}"
                    ),
                    source_ref=source_ref,
                    partner_area=merged_ags,
                    partner_number=merged_unit,
                )
            )

        has_own_postal = ident.ags in postal_by_ags
        pooled_targets = (
            []
            if has_own_postal
            else _pooled_postal_targets(
                ident,
                postal_by_amt_prefix=postal_by_amt_prefix,
                amt_name_postal=amt_name_postal,
                vg_name_postal=vg_name_postal,
            )
        )

        if not ident.is_postal and pooled_targets and ident.area_key not in joint_noted:
            joint_noted.add(ident.area_key)
            via = (
                f"administrative union ({ident.admin_union_name}) postal district"
                if (
                    not ident.association_prefix
                    and not ident.association_name
                    and ident.admin_union_name
                )
                else "association postal district"
            )
            notes.append(
                ReadingNote(
                    code="joint_postal_district",
                    message=(
                        f"Postal votes for {ident.area_key} are counted in {via} "
                        f"{', '.join(pooled_targets)}"
                    ),
                    source_ref=source_ref,
                    partner_area=pooled_targets[0] if len(pooled_targets) == 1 else None,
                )
            )

        if ident.is_postal:
            if has_own_postal:
                linked_munis = {ident.ags} if ident.ags in non_postal_ags else set()
                group_pv = postal_voters_by_ags.get(ident.ags, 0)
            else:
                linked_munis = linked_munis_by_postal_key.get(ident.area_key, set())
                group_pv = postal_voters_by_key.get(ident.area_key, 0)
            linked_cards = sum(cards_by_ags.get(m, 0) for m in linked_munis)
            record_postal_district_card_note(
                postal_key=ident.area_key,
                postal_voters=group_pv,
                linked_municipalities=len(linked_munis),
                linked_cards=linked_cards,
                has_cards_col=has_cards_col,
                source_ref=source_ref,
                notes=notes,
                assigned_to_municipality=has_own_postal,
            )

        u_kind: UnitKind = "postal" if ident.is_postal else "ballot_box"
        colls = collectors_by_area.get(ident.area_key, [])
        p_mode = (
            None
            if ident.is_postal
            else resolve_ballot_box_postal_mode(
                checked_row_ucs[0].turnout,
                has_postal_column=has_postal_col,
                has_separate_postal_unit=(has_own_postal or bool(pooled_targets)),
                area_key=ident.area_key,
                source_ref=source_ref,
                notes=notes,
                sole_collecting_district=colls[0] if len(colls) == 1 else None,
                file_has_postal_units=file_has_postal_units,
            )
        )

        assoc_key = ident.association_prefix
        wk_level, wk_key, wk_name = split_constituency_ref(
            ident.constituency,
            election_kind=el_kind,
            state_code=ident.ags[:2],
            county_key=ident.county_key,
        )
        areas = build_state_areas(
            ags=ident.ags,
            area_key=ident.area_key,
            association=ident.association,
            district_name=ident.district_name,
            association_key=assoc_key,
            association_name=ident.association_name,
            municipality_name=ident.municipality_name,
            federal_constituency_key=wk_key if wk_level == "federal_constituency" else None,
            federal_constituency_name=wk_name if wk_level == "federal_constituency" else None,
            state_constituency_key=wk_key if wk_level == "state_constituency" else None,
            state_constituency_name=wk_name if wk_level == "state_constituency" else None,
            county_constituency_key=wk_key if wk_level == "county_constituency" else None,
            county_constituency_name=wk_name if wk_level == "county_constituency" else None,
            ward_key=ident.ward,
        )
        u_el_kind = unit_election_kind_for_area(
            el_kind, mixed_kreisfreie=mixed, ags=ident.ags, association=ident.association
        )
        units.append(
            Unit(
                area_key=ident.area_key,
                number=ident.district_number,
                printed_name=clean_optional_label(csv_cell(row, roles, "locality_name")),
                kind=u_kind,
                postal_mode=p_mode,
                source_ref=source_ref,
                areas=areas,
                contests=checked_row_ucs,
                election_kind=u_el_kind,
            )
        )

    record_duplicate_unit_notes(units, notes)
    if query_key is not None and not units:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )

    reading_el_kind = resolve_reading_election_kind(
        el_kind,
        mixed_kreisfreie=mixed,
        units=units,
        printed_totals=[],
        notes=notes,
    )
    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind=reading_el_kind, election_date=None, year=year, round=None),
        result_status="unstated",
        contests=checked_contests,
        units=tuple(units),
        printed_totals=(),
        notes=tuple(notes),
    )
