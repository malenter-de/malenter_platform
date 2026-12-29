"""Unit tests for proven-zero direct-seat derivation and ``report_transcription`` rules.

Uses invented Musterstadt / Musterland fixtures only; no real municipality,
state, year, or party is named.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from election_files import ElectionFileError, read_report_transcription
from election_files.reading import OptionSeat
from election_files.report_transcription import derive_proven_zero_direct_seats

pytestmark = pytest.mark.unit

_SHA = "a" * 64


def _write(tmp_path: Path, name: str, doc: dict[str, Any]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _seat_doc(
    *,
    seats: dict[str, int | None],
    direct_seats: dict[str, int | None] | None,
    remarks: list[str],
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1986.pdf",
            "sha256": _SHA,
            "title": "Musterland Gemeindewahl 1986",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 3",
            "pdf_pages": [70],
            "printed_pages": ["70"],
        },
        "election": {
            "kind": "municipal_council",
            "election_date": "1986-03-02",
            "year": 1986,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "election_kind": {
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Sitzverteilung der Gemeindewahl.",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Sitze", "role": "seats_total"},
                    {"column": "ALP", "role": "seats_option", "option_kind": "list"},
                    {"column": "BLP", "role": "seats_option", "option_kind": "list"},
                    {"column": "CLP", "role": "seats_option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_seats",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "pdf_pages": [70],
                        "printed_pages": ["70"],
                        "table": "Tabelle 3",
                        "seats": seats,
                        "direct_seats": direct_seats,
                        "remarks": remarks,
                    }
                ],
            }
        ],
    }


def test_derive_proven_zero_direct_seats_fills_only_when_total_proves_zero() -> None:
    """Named derivation function fills 0 only when printed direct_total equals known direct seats."""
    raw = (
        OptionSeat(option_position=1, seats=12, direct_seats=12),
        OptionSeat(option_position=2, seats=7, direct_seats=None),
        OptionSeat(option_position=3, seats=4, direct_seats=None),
    )

    # Total 12 == 12 proves the remaining options with seats hold 0 direct seats
    proven = derive_proven_zero_direct_seats(raw, direct_total=12)
    assert [(o.option_position, o.direct_seats) for o in proven] == [(1, 12), (2, 0), (3, 0)]

    # Total 13 > 12 does NOT prove them zero -> both stay None
    unproven = derive_proven_zero_direct_seats(raw, direct_total=13)
    assert [(o.option_position, o.direct_seats) for o in unproven] == [
        (1, 12),
        (2, None),
        (3, None),
    ]

    # Missing total (None) does NOT prove them zero -> both stay None
    no_total = derive_proven_zero_direct_seats(raw, direct_total=None)
    assert [(o.option_position, o.direct_seats) for o in no_total] == [
        (1, 12),
        (2, None),
        (3, None),
    ]


def test_read_report_transcription_derives_proven_zero_and_keeps_unproven_missing(
    tmp_path: Path,
) -> None:
    """End-to-end seat reading derives 0 when total proves it and preserves None otherwise."""
    # 1. Total proves unprinted zeros ('7/', '4/')
    doc_proven = _seat_doc(
        seats={"Sitze": 23, "ALP": 12, "BLP": 7, "CLP": 4},
        direct_seats={"Sitze": 12, "ALP": 12, "BLP": None, "CLP": None},
        remarks=["Printed as '23/12', '12/12', '7/', '4/'."],
    )
    r_proven = read_report_transcription(_write(tmp_path, "proven.json", doc_proven))
    alloc_p = r_proven.printed_totals[0].contests[0].seats
    assert alloc_p is not None
    assert [(o.option_position, o.seats, o.direct_seats) for o in alloc_p.options] == [
        (1, 12, 12),
        (2, 7, 0),
        (3, 4, 0),
    ]

    # 2. Total does NOT prove zero (direct total 14 > known 12; BLP and CLP direct seats smudged)
    doc_unproven = _seat_doc(
        seats={"Sitze": 23, "ALP": 12, "BLP": 7, "CLP": 4},
        direct_seats={"Sitze": 14, "ALP": 12, "BLP": None, "CLP": None},
        remarks=["BLP and CLP direct-seat digits are unreadable on the scan."],
    )
    r_unproven = read_report_transcription(_write(tmp_path, "unproven.json", doc_unproven))
    alloc_u = r_unproven.printed_totals[0].contests[0].seats
    assert alloc_u is not None
    assert [(o.option_position, o.seats, o.direct_seats) for o in alloc_u.options] == [
        (1, 12, 12),
        (2, 7, None),
        (3, 4, None),
    ]

    # 3. Missing direct_seats total with remark -> unprinted option direct seats stay None
    doc_no_total = _seat_doc(
        seats={"Sitze": 23, "ALP": 12, "BLP": 7, "CLP": 4},
        direct_seats={"Sitze": None, "ALP": 12, "BLP": None, "CLP": None},
        remarks=["Direct-seat total and BLP/CLP digits are unreadable on the scan."],
    )
    r_no_tot = read_report_transcription(_write(tmp_path, "no_tot.json", doc_no_total))
    alloc_n = r_no_tot.printed_totals[0].contests[0].seats
    assert alloc_n is not None
    assert [(o.option_position, o.seats, o.direct_seats) for o in alloc_n.options] == [
        (1, 12, 12),
        (2, 7, None),
        (3, 4, None),
    ]

    # 4. Unreachable direct_seats total (known 10 + BLP capacity 2 < total 15) -> refused
    doc_impossible = _seat_doc(
        seats={"Sitze": 23, "ALP": 21, "BLP": 2, "CLP": None},
        direct_seats={"Sitze": 15, "ALP": 10, "BLP": None, "CLP": None},
        remarks=["BLP direct seats unreadable."],
    )
    with pytest.raises(ElectionFileError, match="cannot reach"):
        read_report_transcription(_write(tmp_path, "impossible.json", doc_impossible))
