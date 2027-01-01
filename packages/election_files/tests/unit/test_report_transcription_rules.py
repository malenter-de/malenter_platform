"""Unit tests for proven-zero direct-seat derivation and ``report_transcription`` rules.

Uses invented Musterstadt / Musterland fixtures only; no real municipality,
state, year, or party is named.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    ElectionFileError,
    area_totals_from_json,
    area_totals_to_json,
    is_report_transcription_json,
    read_report_transcription,
    total_report_transcription,
)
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
    missing: dict[str, str] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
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
    if missing is not None:
        row["missing"] = missing
    elif direct_seats is None:
        row["missing"] = {"direct_seats": "Direct seats are not printed in this table."}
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
            "pdf_page_count": 100,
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
                "rows": [row],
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
        missing={"BLP": "Printed as '7/' (blank after slash).", "CLP": "Printed as '4/'."},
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
        missing={"BLP": "Unreadable on scan.", "CLP": "Unreadable on scan."},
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
        missing={
            "Sitze": "Direct-seat total unreadable on scan.",
            "BLP": "Unreadable on scan.",
            "CLP": "Unreadable on scan.",
        },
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
        missing={"BLP": "BLP direct seats unreadable."},
    )
    with pytest.raises(ElectionFileError, match="cannot reach"):
        read_report_transcription(_write(tmp_path, "impossible.json", doc_impossible))


def test_finding6_reference_table_accepts_unknown_with_reason_and_refuses_without_reason(
    tmp_path: Path,
) -> None:
    """Finding 6: reference_tables[] accepts postal_mode='unknown' + postal_reason, never fills all."""
    doc: dict[str, Any] = {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1954.pdf",
            "sha256": _SHA,
            "title": "Landtagswahl 1954",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle C",
            "pdf_pages": [20],
            "printed_pages": ["60"],
            "pdf_page_count": 60,
        },
        "election": {
            "kind": "state",
            "election_date": "1954-09-12",
            "year": 1954,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "unknown",
                "pdf_page": None,
                "printed_page": None,
                "quote": None,
                "reason": "Report makes no statement on postal voting.",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültig", "role": "invalid"},
                    {"column": "Gültig", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_total",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": None,
                        "pdf_pages": [20],
                        "printed_pages": ["60"],
                        "table": "Tabelle C",
                        "counts": {
                            "Wahlberechtigte": 2000,
                            "Wähler": 1000,
                            "Ungültig": 0,
                            "Gültig": 1000,
                            "ALP": 600,
                            "BLP": 400,
                        },
                        "prints_percents": False,
                        "percents_reason": "Table C prints absolute counts only.",
                        "printed_percents": {},
                        "remarks": ["No percentages printed."],
                    }
                ],
            }
        ],
        "reference_tables": [
            {
                "area_key": "910000000000",
                "printed_name": "Musterland",
                "contest_kind": "single",
                "contest_position": 1,
                "postal_mode": "unknown",
                "postal_reason": "Report mentions postal voting nowhere.",
                "table": "Tabelle A",
                "pdf_pages": [5],
                "printed_pages": ["5"],
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültig", "role": "invalid"},
                    {"column": "Gültig", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "counts": {
                    "Wahlberechtigte": 20000,
                    "Wähler": 10000,
                    "Ungültig": 0,
                    "Gültig": 10000,
                    "ALP": 6000,
                    "BLP": 4000,
                },
                "printed_percents": {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"},
                "remarks": [],
            }
        ],
    }

    totals = total_report_transcription(_write(tmp_path, "ref_unk.json", doc), area_key_prefix="91")
    assert area_totals_from_json(area_totals_to_json(totals)) == totals
    ct = totals.totals[0]
    assert ct.by_basis("all").districts == 0 and ct.by_basis("all").valid is None
    assert ct.by_basis("ballot_box").districts == 0
    assert ct.by_basis("postal").districts == 0
    unk_b = ct.by_basis("unknown")
    assert unk_b.districts == 1 and unk_b.valid == 10000
    assert any(n.code == "postal_mode_unstated" for n in totals.notes)

    # Without postal_reason -> refused
    doc["reference_tables"][0]["postal_reason"] = None
    with pytest.raises(ElectionFileError, match="postal_reason"):
        total_report_transcription(_write(tmp_path, "ref_unk_no_reason.json", doc))


def _vote_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1984.pdf",
            "sha256": _SHA,
            "title": "Landtagswahl 1984",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 1",
            "pdf_pages": [12],
            "printed_pages": ["12"],
            "pdf_page_count": 40,
        },
        "election": {
            "kind": "state",
            "election_date": "1984-05-13",
            "year": 1984,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "included",
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Briefwähler sind enthalten.",
                "reason": "Report includes postal voters.",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültig", "role": "invalid"},
                    {"column": "Gültig", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_total",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": "included",
                        "pdf_pages": [12],
                        "printed_pages": ["12"],
                        "table": "Tabelle 1",
                        "counts": {
                            "Wahlberechtigte": 2000,
                            "Wähler": 1000,
                            "Ungültig": 0,
                            "Gültig": 1000,
                            "ALP": 600,
                            "BLP": 400,
                        },
                        "printed_percents": {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"},
                        "remarks": [],
                    }
                ],
            }
        ],
    }


def test_finding5_reader_rules_kill_all_ten_surviving_mutants(tmp_path: Path) -> None:
    """Finding 5: pin every remaining reader rule named in review_reports.md."""
    # 1. voters_with_card above voters
    d_vwc = _vote_doc()
    d_vwc["contests"][0]["headings"].insert(2, {"column": "Mit WS", "role": "voters_with_card"})
    d_vwc["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Mit WS": 1001,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="voters_with_card"):
        read_report_transcription(_write(tmp_path, "f5_vwc.json", d_vwc))

    # 2. Duplicate heading column
    d_dup_h = _vote_doc()
    d_dup_h["contests"][0]["headings"].append(
        {"column": "ALP", "role": "option", "option_kind": "list"}
    )
    with pytest.raises(ElectionFileError, match="duplicate heading"):
        read_report_transcription(_write(tmp_path, "f5_dup_h.json", d_dup_h))

    # 3a. Duplicate non-option role in vote row
    d_dup_role = _vote_doc()
    d_dup_role["contests"][0]["headings"].insert(3, {"column": "Ungültig 2", "role": "invalid"})
    d_dup_role["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Ungültig": 0,
        "Ungültig 2": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="duplicate non-option role"):
        read_report_transcription(_write(tmp_path, "f5_dup_role.json", d_dup_role))

    # 3b. Duplicate seats_total role in seat row
    d_dup_st = _seat_doc(
        seats={"Sitze": 10, "ALP": 6, "BLP": 4, "CLP": None},
        direct_seats=None,
        remarks=[],
    )
    d_dup_st["contests"][0]["headings"].insert(1, {"column": "Sitze 2", "role": "seats_total"})
    d_dup_st["contests"][0]["rows"][0]["seats"] = {
        "Sitze": 10,
        "Sitze 2": 10,
        "ALP": 6,
        "BLP": 4,
        "CLP": None,
    }
    with pytest.raises(ElectionFileError, match="duplicate seats_total"):
        read_report_transcription(_write(tmp_path, "f5_dup_st.json", d_dup_st))

    # 4. Printed percentages supplied beside prints_percents = false
    d_pct_false = _vote_doc()
    d_pct_false["contests"][0]["rows"][0]["prints_percents"] = False
    with pytest.raises(ElectionFileError, match="must be empty"):
        read_report_transcription(_write(tmp_path, "f5_pct_false.json", d_pct_false))

    # 5. Printed percentage for a null count
    d_pct_null = _vote_doc()
    d_pct_null["contests"][0]["headings"].append(
        {"column": "CLP", "role": "option", "option_kind": "list"}
    )
    d_pct_null["contests"][0]["rows"][0]["counts"]["CLP"] = None
    d_pct_null["contests"][0]["rows"][0]["printed_percents"]["CLP"] = "0,0"
    with pytest.raises(ElectionFileError, match="null count"):
        read_report_transcription(_write(tmp_path, "f5_pct_null.json", d_pct_null))

    # 6a. Wrong column order in seats
    d_seat_ord = _seat_doc(
        seats={"ALP": 6, "Sitze": 10, "BLP": 4, "CLP": None},
        direct_seats=None,
        remarks=[],
    )
    with pytest.raises(ElectionFileError, match="exact printed order"):
        read_report_transcription(_write(tmp_path, "f5_seat_ord.json", d_seat_ord))

    # 6b. Wrong column order in direct_seats
    d_dir_ord = _seat_doc(
        seats={"Sitze": 10, "ALP": 6, "BLP": 4, "CLP": None},
        direct_seats={"ALP": 4, "Sitze": 6, "BLP": 2, "CLP": None},
        remarks=[],
    )
    with pytest.raises(ElectionFileError, match="exact printed order"):
        read_report_transcription(_write(tmp_path, "f5_dir_ord.json", d_dir_ord))

    # 7. Unsupported schema_version
    d_ver = _vote_doc()
    d_ver["schema_version"] = 2
    assert not is_report_transcription_json(json.dumps(d_ver))
    with pytest.raises(ElectionFileError, match="schema_version"):
        read_report_transcription(_write(tmp_path, "f5_ver.json", d_ver))

    # 8a & 8b. Zero or missing seats_total
    d_zero_st = _seat_doc(
        seats={"Sitze": 0, "ALP": None, "BLP": None, "CLP": None},
        direct_seats=None,
        remarks=[],
    )
    with pytest.raises(ElectionFileError, match="seats_total"):
        read_report_transcription(_write(tmp_path, "f5_zero_st.json", d_zero_st))
    d_null_st = _seat_doc(
        seats={"Sitze": None, "ALP": 6, "BLP": 4, "CLP": None},
        direct_seats=None,
        remarks=[],
    )
    with pytest.raises(ElectionFileError, match="seats_total"):
        read_report_transcription(_write(tmp_path, "f5_null_st.json", d_null_st))

    # 9. evidence.amt_equivalence without pdf_page
    d_amt_nop = _vote_doc()
    d_amt_nop["evidence"]["amt_equivalence"] = {
        "pdf_page": None,
        "printed_page": None,
        "quote": "Amtsfreie Gemeinde.",
    }
    with pytest.raises(ElectionFileError, match="amt_equivalence requires pdf_page"):
        read_report_transcription(_write(tmp_path, "f5_amt_nop.json", d_amt_nop))

    # 10. municipality_seats mixed with a vote row for the same area
    d_mix = _seat_doc(
        seats={"Sitze": 10, "ALP": 6, "BLP": 4, "CLP": None},
        direct_seats=None,
        remarks=[],
    )
    vote_row = copy.deepcopy(_vote_doc()["contests"][0]["rows"][0])
    vote_row["pdf_pages"] = [70]
    d_mix["contests"][0]["rows"].append(vote_row)
    with pytest.raises(ElectionFileError, match="cannot be combined with vote rows"):
        read_report_transcription(_write(tmp_path, "f5_mix.json", d_mix))
