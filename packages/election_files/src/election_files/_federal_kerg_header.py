"""Encoding, preamble and header parser for Bundeswahlleiterin ``*_kerg.csv`` tables.

Decodes one election CSV member, verifies German header umlauts, parses the
title line for election kind, calendar date and result status, and resolves all
columns strictly by heading text. Knows no municipality, year, or party.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from election_files.reading import (
    ContestKind,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    ResultStatus,
    UnknownColumnError,
)

_SUPPORTED_ENCODINGS: dict[str, str] = {
    "utf-8": "utf-8",
    "utf8": "utf-8",
    "utf-8-sig": "utf-8-sig",
    "cp1252": "cp1252",
    "windows-1252": "cp1252",
    "iso-8859-1": "iso-8859-1",
    "iso8859-1": "iso-8859-1",
    "latin-1": "iso-8859-1",
    "latin1": "iso-8859-1",
    "cp850": "cp850",
    "ibm850": "cp850",
    "cp437": "cp437",
    "ibm437": "cp437",
}
_AUTO_ENCODINGS: tuple[str, ...] = ("utf-8", "cp1252", "cp850", "cp437")

_GERMAN_MONTHS: dict[str, int] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}
_GERMAN_DATE_RE = re.compile(
    r"\b(\d{1,2})\.\s*(Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s+(\d{4})\b",
    re.IGNORECASE,
)
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_FEDERAL_RE = re.compile(r"\b(?:Deutschen\s+Bundestag|Bundestagswahl)\b", re.IGNORECASE)
_EUROPEAN_RE = re.compile(r"\b(?:Europäischen\s+Parlament|Europawahl)\b", re.IGNORECASE)
_AREA_KEY_ROW_RE = re.compile(r"^[0-9][0-9\s-]*$")

_VALID_SUBHEADERS = frozenset(
    {"", "Nr.", "Name", "zu", "Erststimmen", "Zweitstimmen", "Endgültig", "Vorperiode"}
)
_KEY_HEADERS = frozenset({("Wahlkreis", "Nr."), ("Nr", ""), ("Nr.", ""), ("Kreis-Nr.", "")})
_NAME_HEADERS = frozenset({("", "Name"), ("Wahlkreis", "Name"), ("Gebiet", ""), ("Text", "")})
_PARENT_HEADERS = frozenset({("Land", ""), ("gehört", "zu"), ("gehört zu", "")})
_ENTITLED_HEADERS = frozenset({("Wahlberechtigte", ""), ("Wahlberechtigte", "Endgültig")})
_VOTERS_HEADERS = frozenset(
    {
        ("Wähler", ""),
        ("Wählende", ""),
        ("Wähler", "Endgültig"),
        ("Wählende", "Endgültig"),
    }
)
_INVALID_HEADERS: dict[tuple[str, str], ContestKind] = {
    ("Ungültige", "Erststimmen"): "first_vote",
    ("Ungültige", "Zweitstimmen"): "second_vote",
    ("Ungültige", ""): "single",
    ("Ungültige", "Endgültig"): "single",
    ("Ungültig", ""): "single",
    ("Ungültig", "Endgültig"): "single",
}
_VALID_HEADERS: dict[tuple[str, str], ContestKind] = {
    ("Gültige", "Erststimmen"): "first_vote",
    ("Gültige", "Zweitstimmen"): "second_vote",
    ("Gültige", ""): "single",
    ("Gültige", "Endgültig"): "single",
    ("Gültig", ""): "single",
    ("Gültig", "Endgültig"): "single",
}
_FORBIDDEN_OPTION_HEADINGS = frozenset(
    {
        "wahlkreis",
        "kreis-nr.",
        "nr",
        "nr.",
        "gebiet",
        "text",
        "name",
        "land",
        "gehört",
        "gehört zu",
        "wahlberechtigte",
        "wähler",
        "wählende",
        "ungültige",
        "ungültig",
        "gültige",
        "gültig",
        "erststimmen",
        "zweitstimmen",
        "endgültig",
        "vorperiode",
        "wahlbeteiligung",
        "anteil",
        "prozent",
        "sitze",
        "mandate",
        "briefwahl",
        "briefwähler",
        "wahlschein",
        "wahlscheine",
        "differenz",
    }
)
_GROUP_OPTION_LABELS = frozenset({"übrige", "uebrige", "sonstige", "andere", "einzelbewerber"})
_CONTEST_POSITION: dict[ContestKind, int] = {"first_vote": 1, "second_vote": 2, "single": 1}


@dataclass(frozen=True)
class KergOptionColumn:
    """One parsed option column inside a ``*_kerg.csv`` table."""

    column_index: int
    option: Option


@dataclass(frozen=True)
class KergContestLayout:
    """Column indices for one contest inside a ``*_kerg.csv`` table."""

    kind: ContestKind
    position: int
    invalid_index: int
    valid_index: int
    options: tuple[KergOptionColumn, ...]


@dataclass(frozen=True)
class KergHeaderLayout:
    """Validated column layout for a ``*_kerg.csv`` table."""

    width: int
    key_index: int
    name_index: int
    entitled_index: int
    voters_index: int
    contests: tuple[KergContestLayout, ...]


def has_c1_or_replacement(text: str) -> bool:
    """Return whether ``text`` contains C1 control bytes or Unicode replacement characters."""
    return any((0x80 <= ord(ch) <= 0x9F) or ch == "\ufffd" for ch in text)


def _header_umlauts_valid(text: str) -> bool:
    for line in text.splitlines()[:20]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if has_c1_or_replacement(line):
            return False
        has_voters = "Wähler" in line or "Wählende" in line
        has_invalid = "Ungültige" in line or "Ungültig" in line
        has_valid = "Gültige" in line or "Gültig" in line
        return has_voters and has_invalid and has_valid
    return False


def decode_kerg_csv_bytes(
    raw: bytes,
    *,
    member_name: str,
    encoding: str | None = None,
) -> tuple[str, str]:
    """Decode ``*_kerg.csv`` bytes and verify German header umlauts came out cleanly."""
    if encoding is not None:
        canon = _SUPPORTED_ENCODINGS.get(encoding.strip().lower())
        if canon is None:
            known = ", ".join(sorted(set(_SUPPORTED_ENCODINGS.values())))
            raise ElectionFileError(
                f"{member_name!r}: unsupported character encoding {encoding!r} (supported: {known})"
            )
        try:
            text = raw.decode(canon, errors="strict")
        except UnicodeDecodeError as exc:
            raise ElectionFileError(
                f"{member_name!r}: cannot decode with declared encoding {canon!r}: {exc}"
            ) from exc
        if not _header_umlauts_valid(text):
            raise ElectionFileError(
                f"{member_name!r}: header umlauts (Wähler/Ungültige/Gültige) did not decode "
                f"cleanly under declared encoding {canon!r}"
            )
        return text, canon

    candidates: tuple[str, ...] = (
        ("utf-8-sig",) if raw.startswith(b"\xef\xbb\xbf") else _AUTO_ENCODINGS
    )
    for enc in candidates:
        try:
            text = raw.decode(enc, errors="strict")
        except UnicodeDecodeError:
            continue
        if _header_umlauts_valid(text):
            return text, enc
    raise ElectionFileError(
        f"{member_name!r}: could not decode header umlauts (Wähler/Ungültige/Gültige) "
        f"under any supported encoding ({', '.join(candidates)})"
    )


def parse_kerg_preamble(
    preamble_lines: Sequence[str],
    *,
    member_name: str,
) -> tuple[ElectionMeta, ResultStatus]:
    """Extract election kind, calendar date and result status from title/preamble lines."""
    cleaned = [line.lstrip("#").strip() for line in preamble_lines if line.lstrip("#").strip()]
    joined = "\n".join(cleaned)
    if has_c1_or_replacement(joined):
        raise ElectionFileError(f"{member_name!r}: preamble contains undecodable control bytes")

    is_fed = _FEDERAL_RE.search(joined) is not None
    is_eur = _EUROPEAN_RE.search(joined) is not None
    if is_fed and is_eur:
        raise ElectionFileError(
            f"{member_name!r}: title mentions both Bundestag and European election"
        )
    if not is_fed and not is_eur:
        raise ElectionFileError(
            f"{member_name!r}: title line states neither Bundestag nor European election"
        )
    kind: ElectionKind = "federal" if is_fed else "european"

    found_dates: set[date] = set()
    for match in _GERMAN_DATE_RE.finditer(joined):
        day_i = int(match.group(1))
        month_i = _GERMAN_MONTHS[match.group(2).lower()]
        year_i = int(match.group(3))
        try:
            found_dates.add(date(year_i, month_i, day_i))
        except ValueError as exc:
            raise ElectionFileError(
                f"{member_name!r}: invalid election date {match.group(0)!r} in title line"
            ) from exc
    if not found_dates:
        for match in _NUMERIC_DATE_RE.finditer(joined):
            day_i, month_i, year_i = int(match.group(1)), int(match.group(2)), int(match.group(3))
            try:
                found_dates.add(date(year_i, month_i, day_i))
            except ValueError as exc:
                raise ElectionFileError(
                    f"{member_name!r}: invalid election date {match.group(0)!r} in title line"
                ) from exc
    if not found_dates:
        raise ElectionFileError(f"{member_name!r}: title line carries no election date")
    if len(found_dates) > 1:
        dates_s = ", ".join(d.isoformat() for d in sorted(found_dates))
        raise ElectionFileError(
            f"{member_name!r}: contradictory election dates in title: {dates_s}"
        )
    election_date = next(iter(found_dates))

    low = joined.lower()
    if "endgültig" in low or "endergebnis" in low:
        status: ResultStatus = "final"
    elif "vorläufig" in low:
        status = "preliminary"
    else:
        status = "unstated"

    return (
        ElectionMeta(kind=kind, election_date=election_date, year=election_date.year, round=None),
        status,
    )


def is_second_header_row(h1: Sequence[str], candidate: Sequence[str]) -> bool:
    """Return whether ``candidate`` is a second header row beneath ``h1`` rather than data."""
    non_empty = [c.strip() for c in candidate if c.strip()]
    if not non_empty:
        return False
    first = non_empty[0]
    if _AREA_KEY_ROW_RE.fullmatch(first):
        return False
    if any(tok in _VALID_SUBHEADERS - {""} for tok in non_empty):
        return True
    h1_stripped = [c.strip() for c in h1 if c.strip()]
    return len(h1_stripped) != len(set(h1_stripped)) or not _AREA_KEY_ROW_RE.fullmatch(first)


def _trimmed_header_width(h1: Sequence[str], h2: Sequence[str] | None) -> int:
    width = max(len(h1), len(h2) if h2 is not None else 0)
    while width > 0:
        top = h1[width - 1].strip() if width - 1 < len(h1) else ""
        sub = h2[width - 1].strip() if h2 is not None and width - 1 < len(h2) else ""
        if top or sub:
            break
        width -= 1
    return width


def parse_kerg_header(
    h1: Sequence[str],
    h2: Sequence[str] | None,
    *,
    member_name: str,
) -> KergHeaderLayout:
    """Parse single- or two-row ``*_kerg.csv`` headings strictly by name, never by position."""
    width = _trimmed_header_width(h1, h2)
    if width < 6:
        raise ElectionFileError(f"{member_name!r}: header has too few columns ({width})")

    if h2 is not None:
        for idx in range(width):
            sub = h2[idx].strip() if idx < len(h2) else ""
            if sub not in _VALID_SUBHEADERS:
                raise UnknownColumnError(sub, member=member_name)

    key_index: int | None = None
    name_index: int | None = None
    parent_index: int | None = None
    entitled_index: int | None = None
    voters_index: int | None = None
    invalid_by_contest: dict[ContestKind, int] = {}
    valid_by_contest: dict[ContestKind, int] = {}
    options_by_contest: dict[ContestKind, list[KergOptionColumn]] = {}
    seen_option_names: dict[ContestKind, set[str]] = {}
    in_options = False
    uses_endgueltig = h2 is not None and any(
        (h2[i].strip() if i < len(h2) else "") == "Endgültig" for i in range(width)
    )

    for idx in range(width):
        top = h1[idx].strip() if idx < len(h1) else ""
        sub = h2[idx].strip() if h2 is not None and idx < len(h2) else ""
        pair = (top, sub)

        if sub == "Vorperiode":
            if not top:
                raise ElectionFileError(
                    f"{member_name!r}: column {idx + 1} has sub-header 'Vorperiode' without a name"
                )
            continue

        if not in_options:
            if pair in _KEY_HEADERS:
                if key_index is not None:
                    raise ElectionFileError(f"{member_name!r}: duplicate area-key column {top!r}")
                key_index = idx
                continue
            if pair in _NAME_HEADERS:
                if name_index is not None:
                    raise ElectionFileError(f"{member_name!r}: duplicate area-name column {top!r}")
                name_index = idx
                continue
            if pair in _PARENT_HEADERS:
                if parent_index is not None:
                    raise ElectionFileError(
                        f"{member_name!r}: duplicate parent-area column {top!r}"
                    )
                parent_index = idx
                continue
            if pair in _ENTITLED_HEADERS:
                if entitled_index is not None:
                    raise ElectionFileError(f"{member_name!r}: duplicate entitled column {top!r}")
                entitled_index = idx
                continue
            if pair in _VOTERS_HEADERS:
                if voters_index is not None:
                    raise ElectionFileError(f"{member_name!r}: duplicate voters column {top!r}")
                voters_index = idx
                continue
            if pair in _INVALID_HEADERS:
                ck = _INVALID_HEADERS[pair]
                if ck in invalid_by_contest:
                    raise ElectionFileError(f"{member_name!r}: duplicate invalid column for {ck!r}")
                invalid_by_contest[ck] = idx
                continue
            if pair in _VALID_HEADERS:
                ck = _VALID_HEADERS[pair]
                if ck in valid_by_contest:
                    raise ElectionFileError(f"{member_name!r}: duplicate valid column for {ck!r}")
                valid_by_contest[ck] = idx
                continue

            if not valid_by_contest:
                heading = f"{top} / {sub}" if sub else (top or f"column {idx + 1}")
                raise UnknownColumnError(heading, member=member_name)
            in_options = True

        if not top:
            raise ElectionFileError(f"{member_name!r}: party column {idx + 1} has no name")
        if top.casefold() in _FORBIDDEN_OPTION_HEADINGS:
            raise UnknownColumnError(f"{top} / {sub}" if sub else top, member=member_name)

        if "first_vote" in valid_by_contest or "second_vote" in valid_by_contest:
            if sub == "Erststimmen":
                ck = "first_vote"
            elif sub == "Zweitstimmen":
                ck = "second_vote"
            else:
                raise UnknownColumnError(f"{top} / {sub}" if sub else top, member=member_name)
        elif uses_endgueltig:
            if sub != "Endgültig":
                raise UnknownColumnError(f"{top} / {sub}" if sub else top, member=member_name)
            ck = "single"
        else:
            if sub:
                raise UnknownColumnError(f"{top} / {sub}", member=member_name)
            ck = "single"

        if ck not in valid_by_contest:
            raise UnknownColumnError(f"{top} / {sub}" if sub else top, member=member_name)
        seen_names = seen_option_names.setdefault(ck, set())
        if top in seen_names:
            raise ElectionFileError(
                f"{member_name!r}: duplicate party column {top!r} in contest {ck!r}"
            )
        seen_names.add(top)
        opts = options_by_contest.setdefault(ck, [])
        opt_kind: OptionKind = (
            "group"
            if top.casefold() in _GROUP_OPTION_LABELS
            else ("candidate" if ck == "first_vote" else "list")
        )
        opts.append(
            KergOptionColumn(
                column_index=idx,
                option=Option(
                    position=len(opts) + 1,
                    kind=opt_kind,
                    printed_name=top,
                    printed_short=top,
                    source_column=top,
                ),
            )
        )

    missing_struct = [
        lbl
        for lbl, val in (
            ("area key", key_index),
            ("area name", name_index),
            ("Wahlberechtigte", entitled_index),
            ("Wähler", voters_index),
        )
        if val is None
    ]
    if missing_struct or not valid_by_contest:
        raise ElectionFileError(
            f"{member_name!r}: missing required header column(s): "
            f"{', '.join([*missing_struct, *(() if valid_by_contest else ('Gültige',))])}"
        )

    assert key_index is not None
    assert name_index is not None
    assert entitled_index is not None
    assert voters_index is not None

    contests: list[KergContestLayout] = []
    for ck in ("first_vote", "second_vote", "single"):
        if ck not in valid_by_contest and ck not in invalid_by_contest:
            continue
        if ck not in invalid_by_contest or ck not in valid_by_contest:
            raise ElectionFileError(
                f"{member_name!r}: contest {ck!r} must have both Ungültige and Gültige columns"
            )
        opts_list = options_by_contest.get(ck, [])
        if not opts_list:
            raise ElectionFileError(f"{member_name!r}: contest {ck!r} has no party columns")
        contests.append(
            KergContestLayout(
                kind=ck,
                position=_CONTEST_POSITION[ck],
                invalid_index=invalid_by_contest[ck],
                valid_index=valid_by_contest[ck],
                options=tuple(opts_list),
            )
        )
    return KergHeaderLayout(
        width=width,
        key_index=key_index,
        name_index=name_index,
        entitled_index=entitled_index,
        voters_index=voters_index,
        contests=tuple(contests),
    )


__all__ = [
    "KergContestLayout",
    "KergHeaderLayout",
    "KergOptionColumn",
    "decode_kerg_csv_bytes",
    "has_c1_or_replacement",
    "is_second_header_row",
    "parse_kerg_header",
    "parse_kerg_preamble",
]
