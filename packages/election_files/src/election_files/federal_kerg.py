"""Reader for Bundeswahlleiterin national final-result ZIP archives (``*_kerg.zip``).

Reads one declared CSV member from ``btw_kerg.zip`` or ``ew_kerg.zip`` strictly
in memory inside the safe-intake sandbox, enforcing archive member count, path
safety and per-member byte limits before delegating CSV decoding, header
validation and row-total verification to :mod:`election_files._federal_kerg_parse`.

Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from election_files._federal_kerg_parse import ParsedKergArea, parse_kerg_csv
from election_files.area_totals import (
    AreaTotals,
    BasisOptionTotal,
    BasisTotals,
    ContestTotals,
)
from election_files.reading import (
    AreaRef,
    DocumentMeta,
    ElectionFileError,
    OptionVote,
    Reading,
    Turnout,
    Unit,
    UnitContestResult,
    ZipLimitError,
    format_reader,
)
from election_files.zip_io import (
    DEFAULT_MAX_MEMBER_BYTES,
    ZIP_CORRUPT_ERRORS,
    read_zip_member,
    sha256_file,
)

MAX_ZIP_MEMBERS = 1000
_DEFAULT_AREA_KEY = "999"


def _validate_member_name(member: str | None, *, filename: str) -> str:
    if member is None or not isinstance(member, str) or not member.strip():
        raise ElectionFileError(
            f"File {filename!r} (format 'federal_kerg_zip'): requires a declared archive member name"
        )
    clean = member.strip()
    if (
        "\x00" in clean
        or clean.startswith(("/", "\\"))
        or "\\" in clean
        or ".." in clean.split("/")
    ):
        raise ElectionFileError(
            f"File {filename!r} (format 'federal_kerg_zip'): unsafe archive member name {member!r}"
        )
    if not clean.lower().endswith(".csv"):
        raise ElectionFileError(
            f"File {filename!r} (format 'federal_kerg_zip'): archive member {member!r} must be a .csv file"
        )
    return clean


def _validate_zip_directory(archive: zipfile.ZipFile, *, filename: str) -> dict[str, str]:
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise ZipLimitError(
            f"ZIP archive {filename!r} has {len(infos)} members, exceeding limit {MAX_ZIP_MEMBERS}"
        )
    by_lower: dict[str, str] = {}
    for info in infos:
        name = info.filename
        if (
            "\x00" in name
            or name.startswith(("/", "\\"))
            or "\\" in name
            or ".." in name.split("/")
        ):
            raise ElectionFileError(
                f"ZIP archive {filename!r} contains unsafe member path {name!r}"
            )
        low = name.lower()
        if low in by_lower:
            raise ElectionFileError(
                f"ZIP archive {filename!r} contains duplicate member name {name!r}"
            )
        by_lower[low] = name
    return by_lower


def _read_kerg_member(
    path: Path,
    *,
    member: str | None,
    area_key: str,
    encoding: str | None,
    max_member_bytes: int,
) -> tuple[str, ParsedKergArea]:
    if not path.is_file():
        raise ElectionFileError(f"Election archive not found: {path}")
    clean_member = _validate_member_name(member, filename=path.name)
    digest = sha256_file(path)

    try:
        archive_ctx = zipfile.ZipFile(path, "r")
    except ZIP_CORRUPT_ERRORS as exc:
        raise ElectionFileError(
            f"File {path.name!r} does not fit format 'federal_kerg_zip': "
            f"Cannot read ZIP archive {path.name}: {exc}"
        ) from exc

    with archive_ctx as archive:
        try:
            by_lower = _validate_zip_directory(archive, filename=path.name)
        except ElectionFileError:
            raise
        except ZIP_CORRUPT_ERRORS as exc:
            raise ElectionFileError(
                f"File {path.name!r} does not fit format 'federal_kerg_zip': "
                f"Cannot inspect ZIP archive {path.name}: {exc}"
            ) from exc

        actual_member = by_lower.get(clean_member.lower())
        if actual_member is None:
            raise ElectionFileError(
                f"File {path.name!r} does not fit format 'federal_kerg_zip': "
                f"ZIP member {clean_member!r} not found"
            )
        raw = read_zip_member(archive, actual_member, max_bytes=max_member_bytes)

    parsed = parse_kerg_csv(
        raw,
        member_name=actual_member,
        area_key=area_key,
        encoding=encoding,
    )
    return digest, parsed


@format_reader("federal_kerg_zip")
def total_federal_kerg_zip(
    path: Path,
    *,
    member: str | None = None,
    area_key: str = _DEFAULT_AREA_KEY,
    encoding: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> AreaTotals:
    """Read one area row (default ``'999'``) of a ``*_kerg.zip`` member into :class:`AreaTotals`."""
    digest, parsed = _read_kerg_member(
        path,
        member=member,
        area_key=area_key,
        encoding=encoding,
        max_member_bytes=max_member_bytes,
    )
    contests = tuple(pc.contest for pc in parsed.contests)
    totals: list[ContestTotals] = []
    for pc in parsed.contests:
        all_votes = tuple(BasisOptionTotal(option_position=pos, votes=val) for pos, val in pc.votes)
        empty_votes = tuple(
            BasisOptionTotal(option_position=pos, votes=None) for pos, _ in pc.votes
        )
        bases = (
            BasisTotals(
                basis="all",
                districts=1,
                entitled=pc.entitled,
                entitled_with_card=None,
                voters=pc.voters,
                voters_with_card=None,
                invalid=pc.invalid,
                valid=pc.valid,
                votes=all_votes,
            ),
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
        )
        totals.append(
            ContestTotals(
                contest_kind=pc.contest.kind,
                contest_position=pc.contest.position,
                bases=bases,
            )
        )

    prefix = (
        parsed.area_key if parsed.area_key.isdigit() and 1 <= len(parsed.area_key) <= 12 else None
    )
    return AreaTotals(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=parsed.election,
        result_status=parsed.result_status,
        area_key_prefix=prefix,
        contests=contests,
        totals=tuple(totals),
        notes=parsed.notes,
    )


@format_reader("federal_kerg_zip")
def read_federal_kerg_zip(
    path: Path,
    *,
    member: str | None = None,
    key: str | None = None,
    encoding: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> Reading:
    """Read one area row (default ``'999'``) of a ``*_kerg.zip`` member into a neutral :class:`Reading`."""
    area_key = _DEFAULT_AREA_KEY if key is None else key
    digest, parsed = _read_kerg_member(
        path,
        member=member,
        area_key=area_key,
        encoding=encoding,
        max_member_bytes=max_member_bytes,
    )
    unit_contests = tuple(
        UnitContestResult(
            contest_kind=pc.contest.kind,
            contest_position=pc.contest.position,
            turnout=Turnout(
                entitled=pc.entitled,
                voters=pc.voters,
                invalid=pc.invalid,
                valid=pc.valid,
            ),
            votes=tuple(OptionVote(option_position=pos, votes=val) for pos, val in pc.votes),
        )
        for pc in parsed.contests
    )
    total_unit = Unit(
        area_key=parsed.area_key,
        number="",
        printed_name=parsed.area_name,
        kind="total",
        postal_mode="included",
        source_ref=parsed.source_ref,
        areas=(AreaRef(level="country", key=parsed.area_key, name=parsed.area_name),),
        contests=unit_contests,
    )
    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=parsed.election,
        result_status=parsed.result_status,
        contests=tuple(pc.contest for pc in parsed.contests),
        units=(),
        printed_totals=(total_unit,),
        notes=parsed.notes,
    )


__all__ = [
    "MAX_ZIP_MEMBERS",
    "read_federal_kerg_zip",
    "total_federal_kerg_zip",
]
