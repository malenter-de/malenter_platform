"""Aggregate area totals for federal polling-district ZIP archives.

Streams one Bundeswahlleiterin ZIP archive inside the sandbox and returns
per-contest, per-basis (``all``, ``ballot_box``, ``postal``) totals only,
reusing the exact member classification, encoding, header, key, integer and
district-kind rules of :mod:`election_files.federal`.

``Bezirksart`` classification follows the official data descriptions inside
every federal archive (``Hinweise zur Wahlbezirksstatistik``):
- ``"5"`` (``Briefwahlbezirk``) -> ``postal``;
- ``"0"`` (``Urnenwahlbezirk``), ``"6"`` (``Sonderwahlbezirk``, special
  ballot-box districts which the notes point out are not even marked
  separately by all municipalities), and ``"8"`` (``Bezirk für
  Wahlberechtigte ohne nähere Angaben``, carrying ballot-box voters without
  polling cards in European election archives) -> ``ballot_box``, matching
  :func:`election_files.federal_assemble.district_kind_and_mode` and keeping
  ``all == ballot_box + postal`` exact.

Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import itertools
import re
import zipfile
from pathlib import Path

from election_files._federal_totals_acc import (
    MAX_COMPENSATING_BASIS_DRIFT,
    finalize_contest,
    make_bucket,
)
from election_files.area_totals import AreaTotals, BasisOptionTotal, BasisTotals, ContestTotals
from election_files.federal import (
    _classify_zip_members,
    _infer_election_from_texts,
    _parse_hinweise,
)
from election_files.federal_assemble import district_kind_and_mode
from election_files.federal_columns import (
    RowKey,
    extract_row_key,
    infer_association_width,
    parse_optional_int,
    parse_result_header,
)
from election_files.reading import (
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    ReadingNote,
)
from election_files.zip_io import (
    DEFAULT_MAX_MEMBER_BYTES,
    ZIP_CORRUPT_ERRORS,
    decode_text_bytes,
    detect_delimiter,
    extract_remark_text,
    open_csv_with_line_numbers,
    read_zip_member,
    sha256_file,
)

_PREFIX_RE = re.compile(r"^[0-9]{1,12}$")
_PEEK_ROWS = 200


def _validate_prefix(area_key_prefix: str | None) -> str | None:
    if area_key_prefix is None:
        return None
    cleaned = area_key_prefix.strip()
    if not _PREFIX_RE.fullmatch(cleaned):
        raise ElectionFileError(
            f"area_key_prefix must be 1 to 12 ASCII digits, got {area_key_prefix!r}"
        )
    return cleaned


def _row_matches_prefix(row_key: RowKey, prefix: str | None) -> bool:
    if prefix is None:
        return True
    if len(prefix) <= 5:
        return row_key.ags.startswith(prefix)
    if len(prefix) == 8:
        return row_key.ags == prefix
    return row_key.area_key.startswith(prefix)


def _total_csv_member(
    raw: bytes,
    *,
    member_name: str,
    default_contest_kind: ContestKind,
    contest_position: int,
    prefix: str | None,
    notes: list[ReadingNote],
) -> tuple[tuple[str, ...], list[Contest], list[ContestTotals], int, bool]:
    text = decode_text_bytes(raw, member_name=member_name)
    delimiter = detect_delimiter(text.splitlines()[:16])
    preamble, _hdr_line, header_cells, row_iter = open_csv_with_line_numbers(
        text, delimiter, member_name=member_name
    )
    header = parse_result_header(
        header_cells,
        member_name=member_name,
        default_contest_kind=default_contest_kind,
        contest_position=contest_position,
    )
    expected_width = len(header_cells)
    headings = [c.strip() for c in header_cells]
    roles = header.roles
    is_muni_level = (
        "unit_number" not in roles
        or "nach gemeinden" in " ".join(preamble).lower()
        or "gemeinden" in Path(member_name).name.lower()
    )
    has_trailing_name = "district_name_anlage30" in roles or "unshortened_district_name" in roles

    peeked = list(itertools.islice(row_iter, _PEEK_ROWS))
    vg_width = (
        infer_association_width([r for _, r in peeked], roles)
        if prefix is not None and len(prefix) not in (1, 2, 3, 4, 5, 8)
        else 0
    )

    kind_idx = roles["unit_kind_code"]
    entitled_idx = roles["entitled"]
    ent_card_idx = roles.get("entitled_with_card")
    voters_idx = roles["voters"]
    vot_card_idx = roles.get("voters_with_card")

    all_accs = [
        make_bucket(
            has_entitled_with_card=ent_card_idx is not None,
            has_voters_with_card=vot_card_idx is not None,
            has_invalid=cc.invalid_index is not None,
            option_count=len(cc.options),
        )
        for cc in header.contests
    ]
    bb_accs = [
        make_bucket(
            has_entitled_with_card=ent_card_idx is not None,
            has_voters_with_card=vot_card_idx is not None,
            has_invalid=cc.invalid_index is not None,
            option_count=len(cc.options),
        )
        for cc in header.contests
    ]
    po_accs = [
        make_bucket(
            has_entitled_with_card=ent_card_idx is not None,
            has_voters_with_card=vot_card_idx is not None,
            has_invalid=cc.invalid_index is not None,
            option_count=len(cc.options),
        )
        for cc in header.contests
    ]

    saw_data_row = False
    matched_rows = 0
    unexpected_kinds: dict[str, tuple[int, str]] = {}

    for line_no, row in itertools.chain(peeked, row_iter):
        if not row or not any(c.strip() for c in row):
            continue
        saw_data_row = True
        source_ref = f"{member_name}:line {line_no}"
        if len(row) != expected_width:
            raise ElectionFileError(
                f"Row has {len(row)} columns, expected {expected_width} ({source_ref})"
            )
        for empty_idx in header.trailing_empty_indices:
            if row[empty_idx].strip() and not has_trailing_name:
                raise ElectionFileError(
                    f"Unexpected data {row[empty_idx]!r} in trailing empty column "
                    f"{empty_idx + 1} ({source_ref})"
                )

        if prefix is not None:
            row_key = extract_row_key(row, roles, vg_width=vg_width)
            if not _row_matches_prefix(row_key, prefix):
                continue

        matched_rows += 1
        unit_kind_code = row[kind_idx].strip()
        unit_kind, _ = district_kind_and_mode(unit_kind_code)
        if unit_kind_code not in {"0", "5", "6", "8"}:
            prev_cnt, first_ref = unexpected_kinds.get(unit_kind_code, (0, source_ref))
            unexpected_kinds[unit_kind_code] = (prev_cnt + 1, first_ref)

        entitled = parse_optional_int(
            row[entitled_idx], column=headings[entitled_idx], source_ref=source_ref
        )
        ent_card = (
            parse_optional_int(
                row[ent_card_idx], column=headings[ent_card_idx], source_ref=source_ref
            )
            if ent_card_idx is not None
            else None
        )
        voters = parse_optional_int(
            row[voters_idx], column=headings[voters_idx], source_ref=source_ref
        )
        vot_card = (
            parse_optional_int(
                row[vot_card_idx], column=headings[vot_card_idx], source_ref=source_ref
            )
            if vot_card_idx is not None
            else None
        )

        target_accs = po_accs if unit_kind == "postal" else bb_accs
        for c_idx, cc in enumerate(header.contests):
            buckets = (all_accs[c_idx], target_accs[c_idx])
            inv_val = (
                parse_optional_int(
                    row[cc.invalid_index],
                    column=headings[cc.invalid_index],
                    source_ref=source_ref,
                )
                if cc.invalid_index is not None
                else None
            )
            val_val = parse_optional_int(
                row[cc.valid_index],
                column=headings[cc.valid_index],
                source_ref=source_ref,
            )
            if (
                voters is not None
                and inv_val is not None
                and val_val is not None
                and inv_val + val_val != voters
            ):
                b_diff = (inv_val + val_val) - voters
                notes.append(
                    ReadingNote(
                        code="ballots_voters_mismatch",
                        message=(
                            f"Invalid ({inv_val}) + valid ({val_val}) = {inv_val + val_val} "
                            f"differs from voters ({voters}) by {b_diff:+d} ({cc.kind})"
                        ),
                        source_ref=source_ref,
                    )
                )
            for acc in buckets:
                acc.districts += 1
                acc.entitled.add(entitled, source_ref)
                acc.entitled_with_card.add(ent_card, source_ref)
                acc.voters.add(voters, source_ref)
                acc.voters_with_card.add(vot_card, source_ref)
                acc.invalid.add(inv_val, source_ref)
                acc.valid.add(val_val, source_ref)

            present_sum = 0
            has_negative = False
            empty_opt_indices: list[int] = []
            for o_idx, ocol in enumerate(cc.options):
                parsed = parse_optional_int(
                    row[ocol.column_index],
                    column=ocol.option.source_column,
                    source_ref=source_ref,
                    is_option_column=True,
                )
                if parsed is None:
                    empty_opt_indices.append(o_idx)
                else:
                    if parsed < 0:
                        has_negative = True
                        notes.append(
                            ReadingNote(
                                code="negative_vote_count",
                                message=(
                                    f"Source printed negative vote count {parsed} in column "
                                    f"{ocol.option.source_column!r}"
                                ),
                                source_ref=source_ref,
                            )
                        )
                    present_sum += parsed
                    for acc in buckets:
                        acc.options[o_idx].add_present(parsed)

            if val_val is not None:
                if not empty_opt_indices:
                    diff = present_sum - val_val
                    if diff != 0:
                        if abs(diff) > MAX_COMPENSATING_BASIS_DRIFT:
                            raise ElectionFileError(
                                f"Option votes sum to {present_sum}, printed valid is {val_val} "
                                f"({cc.kind}, {source_ref})"
                            )
                        for acc in buckets:
                            acc.complete_row_sum_diff += diff
                        notes.append(
                            ReadingNote(
                                code="votes_sum_mismatch",
                                message=(
                                    f"Option votes sum to {present_sum}, printed valid is {val_val} "
                                    f"({cc.kind})"
                                ),
                                source_ref=source_ref,
                            )
                        )
                elif not has_negative and present_sum == val_val:
                    for o_idx in empty_opt_indices:
                        for acc in buckets:
                            acc.options[o_idx].add_verified_zero(source_ref)
                elif not has_negative and present_sum > val_val:
                    raise ElectionFileError(
                        f"Present option votes sum to {present_sum}, exceeding printed valid "
                        f"{val_val} ({cc.kind}, {source_ref})"
                    )
                else:
                    for o_idx in empty_opt_indices:
                        for acc in buckets:
                            acc.options[o_idx].add_missing(source_ref)
            else:
                for o_idx in empty_opt_indices:
                    for acc in buckets:
                        acc.options[o_idx].add_missing(source_ref)

    if not saw_data_row:
        raise ElectionFileError(f"Result CSV {member_name!r} contains headings but no data rows")

    for code, (cnt, first_ref) in sorted(unexpected_kinds.items()):
        notes.append(
            ReadingNote(
                code="unexpected_district_type",
                message=(
                    f"Undocumented Bezirksart {code!r} in {cnt} row(s); counted in ballot_box"
                ),
                source_ref=first_ref,
            )
        )

    contests_out: list[Contest] = []
    totals_out: list[ContestTotals] = []
    for c_idx, cc in enumerate(header.contests):
        contest, c_totals = finalize_contest(
            cc,
            all_accs[c_idx],
            bb_accs[c_idx],
            po_accs[c_idx],
            member_name=member_name,
            notes=notes,
        )
        contests_out.append(contest)
        totals_out.append(c_totals)

    return tuple(preamble), contests_out, totals_out, matched_rows, is_muni_level


def total_federal_zip(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> AreaTotals:
    """Sum one Bundeswahlleiterin polling-district ZIP archive into :class:`AreaTotals`."""
    if not path.is_file():
        raise ElectionFileError(f"Election archive not found: {path}")
    prefix = _validate_prefix(area_key_prefix)
    digest = sha256_file(path)

    try:
        archive_ctx = zipfile.ZipFile(path, "r")
    except ZIP_CORRUPT_ERRORS as exc:
        raise ElectionFileError(f"Cannot read ZIP archive {path.name}: {exc}") from exc

    preamble_texts: list[str] = []
    contests: list[Contest] = []
    totals: list[ContestTotals] = []
    table_notes: list[ReadingNote] = []
    matched_total = 0

    with archive_ctx as archive:
        try:
            _leitband, hinweise_name, first_member, second_member, single_member = (
                _classify_zip_members(archive)
            )
        except ZIP_CORRUPT_ERRORS as exc:
            raise ElectionFileError(f"Cannot inspect ZIP archive {path.name}: {exc}") from exc

        hinweise_text = ""
        if hinweise_name is not None:
            hw_raw = read_zip_member(archive, hinweise_name, max_bytes=max_member_bytes)
            hinweise_text = extract_remark_text(hw_raw, member_name=hinweise_name)

        members: list[tuple[str, ContestKind, int]] = []
        if first_member is not None:
            members.append((first_member, "first_vote", 1))
        if second_member is not None:
            members.append((second_member, "second_vote", 2))
        if single_member is not None:
            members.append((single_member, "single", 1))

        member_results: list[tuple[str, list[ContestTotals], bool]] = []
        for member_name, default_kind, contest_pos in members:
            raw = read_zip_member(archive, member_name, max_bytes=max_member_bytes)
            preamble, c_list, t_list, matched, is_muni = _total_csv_member(
                raw,
                member_name=member_name,
                default_contest_kind=default_kind,
                contest_position=contest_pos,
                prefix=prefix,
                notes=table_notes,
            )
            preamble_texts.extend(preamble)
            contests.extend(c_list)
            member_results.append((member_name, t_list, is_muni))
            matched_total += matched

        district_postal_voters = {
            b.voters
            for _mname, t_list, is_muni in member_results
            if not is_muni
            for ct in t_list
            for b in ct.bases
            if b.basis == "postal" and b.voters is not None
        }
        for member_name, t_list, is_muni in member_results:
            for ct in t_list:
                po_b = next((b for b in ct.bases if b.basis == "postal"), None)
                if (
                    is_muni
                    and district_postal_voters
                    and po_b is not None
                    and po_b.voters not in district_postal_voters
                ):
                    all_b = next(b for b in ct.bases if b.basis == "all")
                    empty_votes = tuple(
                        BasisOptionTotal(option_position=v.option_position, votes=None)
                        for v in all_b.votes
                    )
                    totals.append(
                        ContestTotals(
                            contest_kind=ct.contest_kind,
                            contest_position=ct.contest_position,
                            bases=(
                                all_b,
                                BasisTotals(
                                    basis="ballot_box",
                                    districts=0,
                                    entitled=None,
                                    entitled_with_card=None,
                                    voters=None,
                                    voters_with_card=None,
                                    invalid=None,
                                    valid=None,
                                    votes=empty_votes,
                                ),
                                BasisTotals(
                                    basis="postal",
                                    districts=0,
                                    entitled=None,
                                    entitled_with_card=None,
                                    voters=None,
                                    voters_with_card=None,
                                    invalid=None,
                                    valid=None,
                                    votes=empty_votes,
                                ),
                            ),
                        )
                    )
                    table_notes.append(
                        ReadingNote(
                            code="municipality_level_mixed_postal",
                            message=(
                                f"Municipality-level {ct.contest_kind} table mixes postal-included "
                                "and separate rows; ballot_box and postal totals omitted"
                            ),
                            source_ref=member_name,
                        )
                    )
                else:
                    totals.append(ct)

    el_kind, el_year = _infer_election_from_texts([*preamble_texts, hinweise_text])
    result_status, notes = _parse_hinweise(hinweise_text, preamble_texts, member_name=hinweise_name)
    notes.extend(table_notes)

    if prefix is not None and matched_total == 0:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Area key prefix {prefix!r} matched no rows in {path.name}",
            )
        )

    return AreaTotals(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind=el_kind, election_date=None, year=el_year, round=None),
        result_status=result_status,
        area_key_prefix=prefix,
        contests=tuple(contests),
        totals=tuple(totals),
        notes=tuple(notes),
    )
