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

from election_files.federal_columns import parse_query_key
from election_files.federal_leitband import LeitbandIndex, parse_leitband
from election_files.federal_rows import (
    ParsedTable,
    district_kind_and_mode,
    pair_tables,
    parse_result_csv,
    record_duplicate_unit_notes,
    row_to_unit,
    total_kind_and_mode,
)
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
)
from election_files.zip_io import (
    DEFAULT_MAX_MEMBER_BYTES,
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
) -> tuple[str | None, str | None, list[str]]:
    leitband: str | None = None
    hinweise: str | None = None
    result_csvs: list[str] = []
    for info in sorted(archive.infolist(), key=lambda i: i.filename.lower()):
        name = info.filename
        if info.is_dir() or "__MACOSX" in name.split("/"):
            continue
        base = Path(name).name.lower()
        if base.endswith(".csv"):
            if "leitband" in base:
                leitband = name
            else:
                result_csvs.append(name)
        elif "hinweis" in base and base.endswith((".pdf", ".txt")):
            hinweise = name
    if not result_csvs:
        raise ElectionFileError("No election result CSV member found in ZIP archive")
    return leitband, hinweise, result_csvs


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
        status: ResultStatus = "corrected"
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

    with zipfile.ZipFile(path, "r") as archive:
        leitband_name, hinweise_name, result_names = _classify_zip_members(archive)
        leitband = LeitbandIndex()
        if leitband_name is not None:
            lb_raw = read_zip_member(archive, leitband_name, max_bytes=max_member_bytes)
            lb_text = decode_text_bytes(lb_raw, member_name=leitband_name)
            leitband = parse_leitband(lb_text, member_name=leitband_name)

        hinweise_text = ""
        if hinweise_name is not None:
            hw_raw = read_zip_member(archive, hinweise_name, max_bytes=max_member_bytes)
            hinweise_text = extract_remark_text(hw_raw, member_name=hinweise_name)

        first_member: str | None = None
        second_member: str | None = None
        single_member: str | None = None
        for name in result_names:
            low = Path(name).name.lower()
            if "erststimmen" in low:
                first_member = name
            elif "zweitstimmen" in low:
                second_member = name
            else:
                single_member = name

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
            second_table = parse_result_csv(
                raw,
                member_name=second_member,
                default_contest_kind="second_vote",
                contest_position=2 if first_table is not None else 1,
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

    contests: list[Contest] = []
    units: list[Unit] = []
    printed_totals: list[Unit] = []

    if single_table is not None:
        contests.extend(single_table.contests)
        for row in single_table.rows:
            notes.extend(row.notes)
            kind, mode = district_kind_and_mode(row.unit_kind_code)
            units.append(row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband))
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
                units.append(row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband))
            for row in first_table.rows:
                notes.extend(row.notes)
                kind, mode = total_kind_and_mode(
                    row.unit_kind_code,
                    ags=row.row_key.ags,
                    own_postal_ags=first_table.has_postal_by_ags,
                    peer_postal_ags=second_table.has_postal_by_ags,
                )
                printed_totals.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband)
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
            units.append(row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband))
    elif first_table is not None:
        contests.extend(first_table.contests)
        for row in first_table.rows:
            notes.extend(row.notes)
            if first_table.is_municipality_level:
                kind, mode = total_kind_and_mode(
                    row.unit_kind_code,
                    ags=row.row_key.ags,
                    own_postal_ags=first_table.has_postal_by_ags,
                    peer_postal_ags=frozenset(),
                )
                printed_totals.append(
                    row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband)
                )
            else:
                kind, mode = district_kind_and_mode(row.unit_kind_code)
                units.append(row_to_unit(row, kind=kind, postal_mode=mode, leitband=leitband))

    record_duplicate_unit_notes(units, notes)

    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind=el_kind, election_date=None, year=el_year, round=None),
        result_status=result_status,
        contests=tuple(contests),
        units=tuple(units),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )
