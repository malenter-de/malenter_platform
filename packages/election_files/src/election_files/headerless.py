"""Declared column layouts for historical headerless workbooks, keyed by SHA-256.

Every layout is loaded strictly as data from ``headerless_layouts.json``,
recording the official description document and page it was transcribed from.
Any headerless workbook whose SHA-256 does not match a declared layout is
refused with ``ElectionFileError``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

from election_files.reading import (
    ELECTION_KINDS,
    OPTION_KINDS,
    RESULT_STATUSES,
    ElectionFileError,
    ElectionKind,
    OptionKind,
    ResultStatus,
)

_LAYOUTS_PATH = Path(__file__).with_name("headerless_layouts.json")
_TEXT_REPAIR_MODES = frozenset({"cp850_from_cp1252"})


def repair_text_encoding(text: str | None, mode: str | None) -> str | None:
    """Repair deterministic mojibake by one rule, or return ``None`` if undecodable."""
    if text is None or mode is None:
        return text
    if mode != "cp850_from_cp1252":
        raise ElectionFileError(f"Unsupported text_encoding_repair mode {mode!r}")
    raw = bytearray()
    for ch in text:
        code_pt = ord(ch)
        if code_pt < 256:
            raw.append(code_pt)
        else:
            try:
                enc = ch.encode("cp1252")
            except UnicodeEncodeError:
                return None
            if len(enc) != 1:
                return None
            raw.append(enc[0])
    try:
        return raw.decode("cp850")
    except UnicodeDecodeError:
        return None


@dataclass(frozen=True)
class HeaderlessColumn:
    """One column entry in a declared headerless workbook layout."""

    role: str
    code: str
    heading: str
    option_kind: OptionKind | None = None


@dataclass(frozen=True)
class HeaderlessLayout:
    """Declared layout for one headerless workbook identified by its SHA-256."""

    sha256: str
    description_document: str
    description_page: int
    election_kind: ElectionKind
    mixed_kreisfreie: bool
    election_date: date | None
    year: int | None
    result_status: ResultStatus
    state_prefix: str
    note: str | None
    columns: tuple[HeaderlessColumn, ...]
    text_encoding_repair: str | None = None
    expected_totals: Mapping[str, int] | None = None


def load_headerless_layouts(
    path: Path = _LAYOUTS_PATH,
) -> dict[str, HeaderlessLayout]:
    """Load declared headerless workbook layouts from JSON data."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ElectionFileError(f"Invalid headerless layout table in {path.name}")
    layouts: dict[str, HeaderlessLayout] = {}
    for digest, entry in raw.items():
        if not isinstance(digest, str) or len(digest) != 64:
            raise ElectionFileError(f"Invalid SHA-256 key {digest!r} in {path.name}")
        el_kind = entry["election_kind"]
        if el_kind not in ELECTION_KINDS:
            raise ElectionFileError(f"Invalid election_kind {el_kind!r} in {path.name}")
        status = entry["result_status"]
        if status not in RESULT_STATUSES:
            raise ElectionFileError(f"Invalid result_status {status!r} in {path.name}")
        raw_date = entry.get("election_date")
        parsed_date = date.fromisoformat(raw_date) if raw_date else None
        cols: list[HeaderlessColumn] = []
        for col in entry["columns"]:
            opt_kind_raw = col.get("option_kind")
            if opt_kind_raw is not None and opt_kind_raw not in OPTION_KINDS:
                raise ElectionFileError(f"Invalid option_kind {opt_kind_raw!r} in {path.name}")
            cols.append(
                HeaderlessColumn(
                    role=str(col["role"]),
                    code=str(col["code"]),
                    heading=str(col["heading"]),
                    option_kind=cast(OptionKind | None, opt_kind_raw),
                )
            )
        raw_prefix = entry.get("state_prefix")
        if (
            not isinstance(raw_prefix, str)
            or len(raw_prefix) != 3
            or not raw_prefix.isascii()
            or not raw_prefix.isdigit()
        ):
            raise ElectionFileError(
                f"Headerless layout {digest} in {path.name} must declare a 3-digit 'state_prefix'"
            )
        repair_raw = entry.get("text_encoding_repair")
        if repair_raw is not None and repair_raw not in _TEXT_REPAIR_MODES:
            raise ElectionFileError(f"Invalid text_encoding_repair {repair_raw!r} in {path.name}")
        raw_expected = entry.get("expected_totals")
        expected_totals: dict[str, int] | None = None
        if raw_expected is not None:
            if not isinstance(raw_expected, dict):
                raise ElectionFileError(f"Invalid expected_totals in {path.name}")
            expected_totals = {str(k): int(v) for k, v in raw_expected.items()}
        layouts[digest] = HeaderlessLayout(
            sha256=digest,
            description_document=str(entry["description_document"]),
            description_page=int(entry["description_page"]),
            election_kind=cast(ElectionKind, el_kind),
            mixed_kreisfreie=bool(entry.get("mixed_kreisfreie", False)),
            election_date=parsed_date,
            year=int(entry["year"]) if entry.get("year") is not None else None,
            result_status=cast(ResultStatus, status),
            state_prefix=raw_prefix,
            note=str(entry["note"]) if entry.get("note") else None,
            columns=tuple(cols),
            text_encoding_repair=str(repair_raw) if repair_raw is not None else None,
            expected_totals=expected_totals,
        )
    return layouts


def lookup_headerless_layout(
    digest: str,
    *,
    extra_layouts: Mapping[str, HeaderlessLayout] | None = None,
) -> HeaderlessLayout | None:
    """Return the declared layout for ``digest``, or ``None`` if undeclared."""
    if extra_layouts and digest in extra_layouts:
        return extra_layouts[digest]
    return load_headerless_layouts().get(digest)
