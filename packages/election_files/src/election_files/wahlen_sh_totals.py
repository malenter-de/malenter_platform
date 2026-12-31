"""Aggregate area totals for ``wahlen-sh.de`` coded-column CSV downloads.

Reuses the exact header, key, postal-district and companion-mapping rules of
:mod:`election_files.wahlen_sh_csv` together with the shared accumulators in
:mod:`election_files._totals_acc`. Knows no municipality, state, year, or party.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from election_files._totals_acc import (
    accumulate_contest_row,
    basis_split_note,
    finalize_contest_totals,
    make_bucket,
    row_matches_prefix,
    sub_state_coverage_note,
    validate_prefix,
)
from election_files.area_totals import AreaTotals, ContestTotals
from election_files.excel_io import DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES
from election_files.federal_columns import parse_optional_int
from election_files.reading import (
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Option,
    ReadingNote,
    format_reader,
)
from election_files.state_keys import (
    check_turnout_parts,
    classify_ballot_box_postal_mode,
    make_turnout,
    unit_election_kind_for_area,
)
from election_files.wahlen_sh_companion import (
    CompanionMap,
    CompanionOption,
    companion_map_from_dict,
    read_companion_xlsx,
)
from election_files.wahlen_sh_csv import _BINARY_MAGICS, _pooled_postal_targets
from election_files.wahlen_sh_rows import (
    RowIdentity,
    infer_csv_kind,
    parse_csv_header,
    resolve_row_identities,
)
from election_files.zip_io import (
    decode_text_bytes,
    detect_delimiter,
    parse_csv_with_line_numbers,
    sha256_file,
)


def _resolve_csv_totals_columns(
    matched: Sequence[tuple[int, list[str], RowIdentity]],
    code_cols: tuple[tuple[int, str], ...],
    *,
    contest_kind: ContestKind,
    companion: CompanionMap,
    filename: str,
    notes: list[ReadingNote],
) -> tuple[list[Option], list[list[int | None]]]:
    """Resolve CSV coded columns for area totals, using global labels for global companions."""
    if companion.scope == "global":
        options: list[Option] = []
        active_cols: list[tuple[int, str]] = []
        for col_idx, code in code_cols:
            opt_meta: CompanionOption | None = companion.global_codes.get(code)
            if opt_meta is None:
                for line_no, row, ident in matched:
                    raw = row[col_idx].strip()
                    if raw:
                        val = parse_optional_int(
                            raw, column=code, source_ref=f"{filename}:line {line_no}"
                        )
                        if val is not None:
                            raise ElectionFileError(
                                f"Coded column {code!r} has {val} votes in {ident.area_key} "
                                f"({filename}:line {line_no}) but has no name in companion "
                                f"{companion.filename}"
                            )
                if matched:
                    notes.append(
                        ReadingNote(
                            code="unmapped_empty_code_column",
                            message=(
                                f"Code column {code!r} has no name in companion "
                                f"{companion.filename} and no votes in any read row; omitted "
                                f"({contest_kind})"
                            ),
                            source_ref=filename,
                            contest=contest_kind,
                        )
                    )
                continue
            options.append(
                Option(
                    position=len(options) + 1,
                    kind=opt_meta.kind,
                    printed_name=opt_meta.printed_name,
                    printed_short=opt_meta.printed_short,
                    source_column=code,
                )
            )
            active_cols.append((col_idx, code))

        per_row_vals: list[list[int | None]] = []
        for line_no, row, _ident in matched:
            source_ref = f"{filename}:line {line_no}"
            per_row_vals.append(
                [
                    parse_optional_int(
                        row[col_idx],
                        column=code,
                        source_ref=source_ref,
                        is_option_column=True,
                    )
                    for col_idx, code in active_cols
                ]
            )
        return options, per_row_vals

    opt_index: dict[tuple[str, str, str], int] = {}
    options = []
    raw_rows: list[dict[int, int | None]] = []
    for line_no, row, ident in matched:
        source_ref = f"{filename}:line {line_no}"
        row_map: dict[int, int | None] = {}
        for col_idx, code in code_cols:
            resolved = companion.resolve(
                code,
                constituency=ident.constituency,
                county_key=ident.county_key,
                area_key=ident.area_key,
                ags=ident.ags,
            )
            parsed = parse_optional_int(
                row[col_idx],
                column=code,
                source_ref=source_ref,
                is_option_column=True,
            )
            if resolved is None:
                if parsed is not None:
                    raise ElectionFileError(
                        f"Coded column {code!r} has {parsed} votes in {ident.area_key} "
                        f"({source_ref}) but has no name in companion {companion.filename}"
                    )
                continue
            label = resolved.printed_short or resolved.printed_name
            sig = (code, label, resolved.kind)
            pos = opt_index.get(sig)
            if pos is None:
                pos = len(options)
                opt_index[sig] = pos
                options.append(
                    Option(
                        position=pos + 1,
                        kind=resolved.kind,
                        printed_name=label,
                        printed_short=resolved.printed_short,
                        source_column=code,
                    )
                )
            row_map[pos] = parsed
        raw_rows.append(row_map)

    per_row_vals = [[rmap.get(i) for i in range(len(options))] for rmap in raw_rows]
    return options, per_row_vals


@format_reader("wahlen_sh_csv")
def total_wahlen_sh_csv(
    path: Path,
    *,
    companion: Path | None = None,
    companion_map: CompanionMap | Mapping[str, Any] | None = None,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    state_prefix: str | None = None,
) -> AreaTotals:
    """Sum one ``wahlen-sh.de`` coded CSV file into :class:`AreaTotals`."""
    if not path.is_file():
        raise ElectionFileError(f"Election CSV file not found: {path}")
    if path.suffix.lower() != ".csv":
        raise ElectionFileError(f"Expected .csv file, got {path.suffix!r} for {path.name}")
    if companion is None and companion_map is None:
        raise ElectionFileError(
            f"Coded CSV {path.name} requires a companion field-name workbook (--companion)"
        )
    prefix = validate_prefix(area_key_prefix)

    raw_bytes = path.read_bytes()
    if not raw_bytes or raw_bytes.startswith(_BINARY_MAGICS):
        raise ElectionFileError(f"File {path.name} is empty or binary, not a valid CSV")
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
        item for item in identities if row_matches_prefix(item[2].ags, item[2].area_key, prefix)
    ]
    el_kind, mixed, year = infer_csv_kind(cmap, filename=path.name)
    notes: list[ReadingNote] = list(cmap.notes)

    distinct_counties = {ident.ags[:5] for _, _, ident in matched}
    distinct_munis = {ident.ags for _, _, ident in matched if not ident.is_postal}
    distinct_all_ags = {ident.ags for _, _, ident in matched}
    cov_note = sub_state_coverage_note(
        matched_rows=len(matched),
        prefix=prefix,
        distinct_counties=distinct_counties,
        distinct_municipalities=distinct_munis or distinct_all_ags,
        source_ref=path.name,
    )
    if cov_note is None and cmap.scope in ("county", "municipality"):
        cov_note = ReadingNote(
            code="sub_state_coverage_only",
            message=(
                f"Companion {cmap.filename} maps coded columns per {cmap.scope}; "
                "statewide area totals omitted"
            ),
            source_ref=path.name,
        )
    if cov_note is not None:
        notes.append(cov_note)
        return AreaTotals(
            document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
            election=ElectionMeta(
                kind=None if mixed else el_kind,
                election_date=None,
                year=year,
                round=None,
            ),
            result_status="unstated",
            area_key_prefix=prefix,
            contests=(),
            totals=(),
            notes=tuple(notes),
        )

    roles = header.roles
    has_second = bool(header.f_cols)
    first_kind: ContestKind = "first_vote" if has_second else "single"
    contest_specs: list[tuple[ContestKind, int, tuple[tuple[int, str], ...], str, str]] = [
        (
            first_kind,
            1,
            header.d_cols,
            "first_invalid" if has_second else "single_invalid",
            "first_valid" if has_second else "single_valid",
        )
    ]
    if has_second:
        contest_specs.append(("second_vote", 2, header.f_cols, "second_invalid", "second_valid"))

    contest_options: list[list[Option]] = []
    contest_row_vals: list[list[list[int | None]]] = []
    for c_kind, _c_pos, code_cols, _inv_r, _val_r in contest_specs:
        opts, row_vals = _resolve_csv_totals_columns(
            matched,
            code_cols,
            contest_kind=c_kind,
            companion=cmap,
            filename=path.name,
            notes=notes,
        )
        contest_options.append(opts)
        contest_row_vals.append(row_vals)

    has_postal_col = "voters_postal" in roles
    has_ent_card = "entitled_with_card" in roles
    has_vot_card = "voters_with_card" in roles

    all_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=inv_r in roles,
            option_count=len(contest_options[i]),
        )
        for i, (_ck, _cp, _cc, inv_r, _vr) in enumerate(contest_specs)
    ]
    bb_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=inv_r in roles,
            option_count=len(contest_options[i]),
        )
        for i, (_ck, _cp, _cc, inv_r, _vr) in enumerate(contest_specs)
    ]
    po_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=inv_r in roles,
            option_count=len(contest_options[i]),
        )
        for i, (_ck, _cp, _cc, inv_r, _vr) in enumerate(contest_specs)
    ]

    saw_postal_row = False
    saw_included_bb = False
    saw_unstated_bb = False
    observed_kinds: set[ElectionKind] = set()

    for r_idx, (line_no, row, ident) in enumerate(matched):
        source_ref = f"{path.name}:line {line_no}"
        u_kind_el = unit_election_kind_for_area(
            el_kind, mixed_kreisfreie=mixed, ags=ident.ags, association=ident.association
        )
        if u_kind_el is not None:
            observed_kinds.add(u_kind_el)

        def _int_role(role_name: str, _row: list[str] = row, _ref: str = source_ref) -> int | None:
            col_i = roles.get(role_name)
            if col_i is None:
                return None
            return parse_optional_int(_row[col_i], column=header.headings[col_i], source_ref=_ref)

        entitled = _int_role("entitled")
        ent_card = _int_role("entitled_with_card")
        voters = _int_role("voters")
        vot_card = _int_role("voters_with_card")
        vot_postal = _int_role("voters_postal")
        row_turnout = make_turnout(
            filename=path.name,
            source_ref=source_ref,
            entitled=entitled,
            entitled_without_card=_int_role("entitled_without_card"),
            entitled_with_card=ent_card,
            entitled_added=_int_role("entitled_added"),
            voters=voters,
            voters_without_card=_int_role("voters_without_card"),
            voters_with_card=vot_card,
            voters_ballot_box_with_card=_int_role("voters_ballot_box_with_card"),
            voters_postal=vot_postal,
        )
        check_turnout_parts(
            row_turnout,
            is_postal_row=ident.is_postal,
            filename=path.name,
            source_ref=source_ref,
        )

        if ident.is_postal:
            saw_postal_row = True
            target_accs = po_accs
        else:
            target_accs = bb_accs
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
            bb_cls = classify_ballot_box_postal_mode(
                row_turnout,
                has_postal_column=has_postal_col,
                has_separate_postal_unit=has_own_postal or bool(pooled_targets),
            )
            if bb_cls in ("included", "separate_with_postal_voters"):
                saw_included_bb = True
            elif bb_cls in ("unstated", "collects_other"):
                saw_unstated_bb = True

        for c_idx, (c_kind, _c_pos, _cc, inv_r, val_r) in enumerate(contest_specs):
            inv = _int_role(inv_r)
            val = _int_role(val_r)
            make_turnout(
                filename=path.name,
                source_ref=source_ref,
                invalid=inv,
                valid=val,
            )
            accumulate_contest_row(
                buckets=(all_accs[c_idx], target_accs[c_idx]),
                contest_kind=c_kind,
                entitled=entitled,
                entitled_with_card=ent_card,
                voters=voters,
                voters_with_card=vot_card,
                invalid=inv,
                valid=val,
                option_values=contest_row_vals[c_idx][r_idx],
                option_columns=[o.source_column for o in contest_options[c_idx]],
                source_ref=source_ref,
                notes=notes,
            )

    reading_el_kind = el_kind
    if mixed:
        if len(observed_kinds) == 1:
            reading_el_kind = next(iter(observed_kinds))
        elif len(observed_kinds) > 1:
            reading_el_kind = None

    can_split = not saw_included_bb and not saw_unstated_bb
    if matched and not can_split:
        notes.append(
            basis_split_note(
                saw_postal_row=saw_postal_row,
                saw_included_bb=saw_included_bb,
                source_ref=path.name,
            )
        )

    contests_out: list[Contest] = []
    totals_out: list[ContestTotals] = []
    for c_idx, (c_kind, c_pos, _cc, _inv_r, _val_r) in enumerate(contest_specs):
        contest, c_totals = finalize_contest_totals(
            kind=c_kind,
            position=c_pos,
            options=contest_options[c_idx],
            all_acc=all_accs[c_idx],
            bb=bb_accs[c_idx],
            po=po_accs[c_idx],
            member_name=path.name,
            notes=notes,
            split_by_basis=can_split,
        )
        contests_out.append(contest)
        totals_out.append(c_totals)

    if prefix is not None and not matched:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Area key prefix {prefix!r} matched no rows in {path.name}",
            )
        )

    return AreaTotals(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind=reading_el_kind, election_date=None, year=year, round=None),
        result_status="unstated",
        area_key_prefix=prefix,
        contests=tuple(contests_out),
        totals=tuple(totals_out),
        notes=tuple(notes),
    )


__all__ = ["total_wahlen_sh_csv"]
