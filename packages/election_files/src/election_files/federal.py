"""Reader for polling-district ZIP archives of the Federal Returning Officer.

Handles Bundestag and European Parliament archives in all published encodings
(UTF-8 with BOM, cp1252, UTF-16 with tabs), single- and two-file vote layouts,
8-/11-/12-digit key schemes, municipality-level first-vote files, ``Leitband``
name attachment, and data-description remarks — without hardcoding any year,
municipality, key or filename.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from election_files.federal_assemble import (
    district_kind_and_mode,
    pair_tables,
    record_association_change_notes,
    record_duplicate_unit_notes,
    record_joint_postal_notes,
    row_to_unit,
)
from election_files.federal_checks import resolve_total_kind_and_mode
from election_files.federal_columns import parse_query_key
from election_files.federal_leitband import LeitbandIndex, parse_leitband
from election_files.federal_rows import ParsedTable, parse_result_csv
from election_files.reading import (
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Reading,
    ReadingNote,
    ResultStatus,
    Unit,
    format_reader,
)
from election_files.zip_io import (
    DEFAULT_MAX_MEMBER_BYTES,
    ZIP_CORRUPT_ERRORS,
    decode_text_bytes,
    extract_remark_text,
    read_zip_member,
    sha256_file,
)

_ELECTION_TITLE_RE = re.compile(r"\b(Bundestagswahl|Europawahl)\s+(\d{4})\b", re.IGNORECASE)
_HYPHEN_BREAK_RE = re.compile(r"-\s*\n\s*")
_WHITESPACE_RE = re.compile(r"\s+")


def _classify_zip_members(
    archive: zipfile.ZipFile,
    *,
    filename: str = "",
) -> tuple[str | None, str | None, str | None, str | None, str | None]:
    leitband: str | None = None
    hinweise: str | None = None
    first_member: str | None = None
    second_member: str | None = None
    single_member: str | None = None

    for info in sorted(archive.infolist(), key=lambda i: i.filename.lower()):
        name = info.filename
        if info.is_dir() or "__MACOSX" in name.split("/"):
            continue
        base = Path(name).name.lower()
        if base.endswith(".csv"):
            if "leitband" in base:
                if leitband is not None:
                    raise ElectionFileError(
                        f"Multiple Leitband CSV members in ZIP archive: {leitband!r} and {name!r}"
                    )
                leitband = name
            elif "erststimmen" in base:
                if first_member is not None:
                    raise ElectionFileError(
                        f"Multiple first-vote CSV members in ZIP archive: {first_member!r} and {name!r}"
                    )
                first_member = name
            elif "zweitstimmen" in base:
                if second_member is not None:
                    raise ElectionFileError(
                        f"Multiple second-vote CSV members in ZIP archive: {second_member!r} and {name!r}"
                    )
                second_member = name
            else:
                if single_member is not None:
                    raise ElectionFileError(
                        f"Multiple unclassified result CSV members in ZIP archive: "
                        f"{single_member!r} and {name!r}"
                    )
                single_member = name
        elif "hinweis" in base and base.endswith((".pdf", ".txt")):
            hinweise = name

    if single_member is not None and (first_member is not None or second_member is not None):
        raise ElectionFileError(
            f"Ambiguous result CSV members in ZIP archive: {single_member!r} beside "
            f"{first_member or second_member!r}"
        )
    if first_member is None and second_member is None and single_member is None:
        where = f"File {filename!r} does not fit format 'federal_zip': " if filename else ""
        raise ElectionFileError(f"{where}No election result CSV member found in ZIP archive")
    return leitband, hinweise, first_member, second_member, single_member


def _infer_election_from_texts(texts: list[str]) -> tuple[ElectionKind | None, int | None]:
    kind: ElectionKind | None = None
    year: int | None = None
    for text in texts:
        match = _ELECTION_TITLE_RE.search(text)
        if not match:
            continue
        found_kind: ElectionKind = (
            "federal" if match.group(1).lower() == "bundestagswahl" else "european"
        )
        found_year = int(match.group(2))
        if kind is not None and kind != found_kind:
            raise ElectionFileError(
                f"Contradictory election kinds inside archive: {kind!r} vs {found_kind!r}"
            )
        if year is not None and year != found_year:
            raise ElectionFileError(
                f"Contradictory election years inside archive: {year} vs {found_year}"
            )
        kind = found_kind
        year = found_year
    return kind, year


def _normalize_paragraph(paragraph: str) -> str:
    joined = _HYPHEN_BREAK_RE.sub("", paragraph)
    return _WHITESPACE_RE.sub(" ", joined).strip()


def _parse_hinweise(
    text: str,
    preamble_texts: list[str],
    *,
    member_name: str | None,
) -> tuple[ResultStatus, list[ReadingNote]]:
    notes: list[ReadingNote] = []
    all_text = _normalize_paragraph("\n".join([*preamble_texts, text])).lower()
    if "wiederholung" in all_text:
        # L6: a repeat in parts of the country leaves individual municipality status unstated.
        status: ResultStatus = "unstated"
        notes.append(
            ReadingNote(
                code="partial_repeat_election",
                message=(
                    "Archive description mentions a repeat election; result_status is left "
                    "unstated because individual municipalities may be unaffected"
                ),
                source_ref=member_name,
            )
        )
    elif "endgültig" in all_text or "amtliche endergebnis" in all_text:
        status = "final"
    elif "vorläufig" in all_text:
        status = "preliminary"
    else:
        status = "unstated"

    if text and member_name is not None:
        for raw_para in re.split(r"\n\s*\n", text):
            para = _normalize_paragraph(raw_para)
            if not para:
                continue
            low = para.lower()
            if "rechnerischen methoden" in low and "angepasst" in low:
                notes.append(
                    ReadingNote(
                        code="adjusted_figures",
                        message=para,
                        source_ref=member_name,
                    )
                )
            elif "weichen teilweise geringfügig" in low:
                notes.append(
                    ReadingNote(
                        code="turnout_breakdown_deviation",
                        message=para,
                        source_ref=member_name,
                    )
                )
    return status, notes


@format_reader("federal_zip")
def read_federal_zip(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> Reading:
    """Read one Bundeswahlleiterin polling-district ZIP archive into a neutral ``Reading``.

    Reads archive members strictly in memory up to ``max_member_bytes``, needs
    no network, no environment variables and no write access, and computes no sums.
    """
    if not path.is_file():
        raise ElectionFileError(f"Election archive not found: {path}")
    query_key = parse_query_key(key) if key is not None else None
    digest = sha256_file(path)

    try:
        archive_ctx = zipfile.ZipFile(path, "r")
    except ZIP_CORRUPT_ERRORS as exc:
        raise ElectionFileError(f"Cannot read ZIP archive {path.name}: {exc}") from exc

    with archive_ctx as archive:
        try:
            leitband_name, hinweise_name, first_member, second_member, single_member = (
                _classify_zip_members(archive, filename=path.name)
            )
        except ElectionFileError:
            raise
        except ZIP_CORRUPT_ERRORS as exc:
            raise ElectionFileError(
                f"File {path.name!r} does not fit format 'federal_zip': "
                f"Cannot inspect ZIP archive {path.name}: {exc}"
            ) from exc
        leitband = LeitbandIndex()
        if leitband_name is not None:
            lb_raw = read_zip_member(archive, leitband_name, max_bytes=max_member_bytes)
            lb_text = decode_text_bytes(lb_raw, member_name=leitband_name)
            leitband = parse_leitband(lb_text, member_name=leitband_name)

        hinweise_text = ""
        if hinweise_name is not None:
            hw_raw = read_zip_member(archive, hinweise_name, max_bytes=max_member_bytes)
            hinweise_text = extract_remark_text(hw_raw, member_name=hinweise_name)

        tables: list[ParsedTable] = []
        first_table: ParsedTable | None = None
        second_table: ParsedTable | None = None
        single_table: ParsedTable | None = None

        if first_member is not None:
            raw = read_zip_member(archive, first_member, max_bytes=max_member_bytes)
            first_table = parse_result_csv(
                raw,
                member_name=first_member,
                default_contest_kind="first_vote",
                contest_position=1,
                query_key=query_key,
            )
            tables.append(first_table)
        if second_member is not None:
            raw = read_zip_member(archive, second_member, max_bytes=max_member_bytes)
            # L7: second_vote is always position 2, even when a file carries second votes alone.
            second_table = parse_result_csv(
                raw,
                member_name=second_member,
                default_contest_kind="second_vote",
                contest_position=2,
                query_key=query_key,
            )
            tables.append(second_table)
        if single_member is not None:
            raw = read_zip_member(archive, single_member, max_bytes=max_member_bytes)
            single_table = parse_result_csv(
                raw,
                member_name=single_member,
                default_contest_kind="single",
                contest_position=1,
                query_key=query_key,
            )
            tables.append(single_table)

    preamble_texts = [
        *leitband.preamble,
        *(line for t in tables for line in t.preamble),
    ]
    el_kind, el_year = _infer_election_from_texts([*preamble_texts, hinweise_text])
    result_status, notes = _parse_hinweise(hinweise_text, preamble_texts, member_name=hinweise_name)
    for table in tables:
        notes.extend(table.table_notes)

    contests: list[Contest] = []
    units: list[Unit] = []
    printed_totals: list[Unit] = []

    if single_table is not None:
        contests.extend(single_table.contests)
        for row in single_table.rows:
            notes.extend(row.notes)
            kind, mode = district_kind_and_mode(row.unit_kind_code)
            units.append(
                row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
            )
    elif first_table is not None and second_table is not None:
        contests.extend(first_table.contests)
        contests.extend(second_table.contests)
        if first_table.is_municipality_level and second_table.is_municipality_level:
            printed_totals.extend(
                pair_tables(
                    first_table, second_table, is_total=True, leitband=leitband, notes=notes
                )
            )
        elif first_table.is_municipality_level and not second_table.is_municipality_level:
            for row in second_table.rows:
                notes.extend(row.notes)
                kind, mode = district_kind_and_mode(row.unit_kind_code)
                units.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
                )
            for row in first_table.rows:
                notes.extend(row.notes)
                kind, mode, mode_note = resolve_total_kind_and_mode(
                    row.unit_kind_code,
                    scope=(row.row_key.ags, row.row_key.constituency),
                    total_voters=row.contest_results[0].turnout.voters,
                    own_postal_scopes=first_table.has_postal_by_scope,
                    peer_bb_voters=second_table.ballot_box_voters_by_scope,
                    peer_postal_voters=second_table.postal_voters_by_scope,
                    peer_postal_scopes=second_table.has_postal_by_scope,
                    area_key=row.row_key.area_key,
                    source_ref=row.source_ref,
                )
                if mode_note is not None:
                    notes.append(mode_note)
                printed_totals.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
                )
        else:
            units.extend(
                pair_tables(
                    first_table, second_table, is_total=False, leitband=leitband, notes=notes
                )
            )
    elif second_table is not None:
        contests.extend(second_table.contests)
        for row in second_table.rows:
            notes.extend(row.notes)
            kind, mode = district_kind_and_mode(row.unit_kind_code)
            units.append(
                row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
            )
    elif first_table is not None:
        contests.extend(first_table.contests)
        for row in first_table.rows:
            notes.extend(row.notes)
            if first_table.is_municipality_level:
                kind, mode, mode_note = resolve_total_kind_and_mode(
                    row.unit_kind_code,
                    scope=(row.row_key.ags, row.row_key.constituency),
                    total_voters=row.contest_results[0].turnout.voters,
                    own_postal_scopes=first_table.has_postal_by_scope,
                    peer_bb_voters=None,
                    peer_postal_voters=None,
                    peer_postal_scopes=None,
                    area_key=row.row_key.area_key,
                    source_ref=row.source_ref,
                )
                if mode_note is not None:
                    notes.append(mode_note)
                printed_totals.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
                )
            else:
                kind, mode = district_kind_and_mode(row.unit_kind_code)
                units.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband, notes=notes)
                )

    record_joint_postal_notes(tables, notes)
    record_duplicate_unit_notes(units, notes)
    if query_key is not None:
        record_association_change_notes(query_key, tables, notes)

    if query_key is not None and not units and not printed_totals:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )

    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind=el_kind, election_date=None, year=el_year, round=None),
        result_status=result_status,
        contests=tuple(contests),
        units=tuple(units),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )
