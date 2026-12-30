"""Regression tests reproducing review_round2 Finding 3.

Committed red before the fix so the guard is proven to fail against the unfixed
reader and pass after the fix. Uses invented Musterstadt / Musterland fixtures.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    ElectionFileError,
    read_report_transcription,
    total_report_transcription,
)

pytestmark = pytest.mark.unit

_SHA = "a" * 64


def _write(tmp_path: Path, name: str, doc: dict[str, Any]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _vote_doc_with_unrelated_remark() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1976.pdf",
            "sha256": _SHA,
            "title": "Bundestagswahl 1976",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 6",
            "pdf_pages": [12],
            "printed_pages": ["12"],
            "pdf_page_count": 20,
        },
        "election": {
            "kind": "federal",
            "election_date": "1976-10-03",
            "year": 1976,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "excluded",
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Briefwähler sind nicht enthalten.",
                "reason": "Report excludes postal voters.",
            }
        },
        "contests": [
            {
                "kind": "second_vote",
                "position": 2,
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
                        "postal_mode": "excluded",
                        "pdf_pages": [12],
                        "printed_pages": ["12"],
                        "table": "Tabelle 6",
                        "counts": {
                            "Wahlberechtigte": 2000,
                            "Wähler": 1000,
                            "Ungültig": 0,
                            "Gültig": 1000,
                            "ALP": 600,
                            "BLP": 400,
                        },
                        "prints_turnout_percent": False,
                        "printed_percents": {"ALP": "60,0", "BLP": "40,0"},
                        "remarks": ["An unrelated note on a party name."],
                    }
                ],
            }
        ],
        "reference_tables": [
            {
                "area_key": "910000000000",
                "printed_name": "Musterland",
                "contest_kind": "second_vote",
                "contest_position": 2,
                "postal_mode": "included",
                "table": "Tabelle 1",
                "pdf_pages": [6],
                "printed_pages": ["6"],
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
                "prints_turnout_percent": False,
                "printed_percents": {"ALP": "60,0", "BLP": "40,0"},
                "remarks": ["An unrelated note on a party name."],
            }
        ],
    }


def test_review2_finding3_prints_turnout_percent_false_rejects_unrelated_remark(
    tmp_path: Path,
) -> None:
    """prints_turnout_percent=false requires turnout_percent_reason, not an unrelated remark."""
    doc = _vote_doc_with_unrelated_remark()
    with pytest.raises(ElectionFileError, match="turnout_percent_reason"):
        read_report_transcription(_write(tmp_path, "vote_no_reason.json", doc))

    with pytest.raises(ElectionFileError, match="turnout_percent_reason"):
        total_report_transcription(
            _write(tmp_path, "ref_no_reason.json", doc), area_key_prefix="91"
        )

    # Setting turnout_percent_reason alongside prints_turnout_percent=true is also refused
    stale = copy.deepcopy(doc)
    row = stale["contests"][0]["rows"][0]
    row["prints_turnout_percent"] = True
    row["turnout_percent_reason"] = "Should not be present when turnout percent is printed."
    row["printed_percents"]["Wähler"] = "50,0"
    with pytest.raises(ElectionFileError, match="turnout_percent_reason"):
        read_report_transcription(_write(tmp_path, "vote_stale_reason.json", stale))

    # Setting turnout_percent_reason alongside prints_percents=false is also refused
    no_pct = copy.deepcopy(doc)
    row_np = no_pct["contests"][0]["rows"][0]
    row_np["prints_percents"] = False
    row_np["printed_percents"] = {}
    row_np["turnout_percent_reason"] = "Should not be present when prints_percents is false."
    with pytest.raises(ElectionFileError, match="turnout_percent_reason"):
        read_report_transcription(_write(tmp_path, "vote_no_pct_reason.json", no_pct))


def _seat_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_council_1986.pdf",
            "sha256": _SHA,
            "title": "Gemeindewahl 1986",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 5",
            "pdf_pages": [10],
            "printed_pages": ["10"],
            "pdf_page_count": 20,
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
                "pdf_page": 10,
                "printed_page": "10",
                "quote": "Gemeindewahlen am 2. März 1986",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Sitze insgesamt", "role": "seats_total"},
                    {"column": "ALP", "role": "seats_option", "option_kind": "list"},
                    {"column": "BLP", "role": "seats_option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_seats",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "pdf_pages": [10],
                        "printed_pages": ["10"],
                        "table": "Tabelle 5",
                        "seats": {"Sitze insgesamt": 10, "ALP": 6, "BLP": 4},
                        "direct_seats": {"Sitze insgesamt": 5, "ALP": 5, "BLP": None},
                        "missing": {"BLP": "Printed as '4/' with blank direct-seat slot."},
                        "remarks": ["Printed as '10/5', '6/5', '4/'."],
                    }
                ],
            }
        ],
    }


def test_review2_finding5_kills_four_remaining_surviving_mutants(tmp_path: Path) -> None:
    """Finding 5: seat missing unknown/extra keys, and reference missing + prints_turnout_percent."""
    # Control: unaltered seat fixture must be a valid document (review 3 Finding 4)
    reading_ok = read_report_transcription(_write(tmp_path, "seat_ok.json", _seat_doc()))
    seat_alloc = reading_ok.printed_totals[0].contests[0].seats
    assert seat_alloc is not None
    assert seat_alloc.awarded == 10
    assert [o.direct_seats for o in seat_alloc.options] == [5, 0]

    # 1. _report_transcription_seats.py:85 — unknown column in missing of a seat row -> refused
    seat_unknown = _seat_doc()
    seat_unknown["contests"][0]["rows"][0]["missing"]["UNKNOWN_COL"] = "Not a heading."
    with pytest.raises(ElectionFileError, match="unknown column"):
        read_report_transcription(_write(tmp_path, "seat_unknown_missing.json", seat_unknown))

    # 2. _report_transcription_seats.py:69 — extra keys in missing when direct_seats is omitted -> refused
    seat_extra = _seat_doc()
    seat_extra["contests"][0]["rows"][0]["direct_seats"] = None
    seat_extra["contests"][0]["rows"][0]["missing"] = {
        "direct_seats": "Table prints total seats only.",
        "ALP": "Extra key not allowed when whole block is omitted.",
    }
    with pytest.raises(ElectionFileError, match="unexpected key"):
        read_report_transcription(_write(tmp_path, "seat_extra_missing.json", seat_extra))

    # Also pin declaring missing['direct_seats'] while direct_seats is present -> refused
    seat_stale_block = _seat_doc()
    seat_stale_block["contests"][0]["rows"][0]["missing"]["direct_seats"] = "Present."
    with pytest.raises(ElectionFileError, match="direct_seats is present"):
        read_report_transcription(_write(tmp_path, "seat_stale_block.json", seat_stale_block))

    # 3. _report_transcription_refs.py:132 — missing map on reference_tables[] is forwarded
    ref_missing_doc = _vote_doc_with_unrelated_remark()
    ref_row = ref_missing_doc["reference_tables"][0]
    ref_row["prints_turnout_percent"] = True
    ref_row["printed_percents"]["Wähler"] = "50,0"
    ref_row["counts"]["Ungültig"] = None
    ref_row["missing"] = {"Ungültig": "Cell left blank in print."}
    totals = total_report_transcription(
        _write(tmp_path, "ref_with_missing.json", ref_missing_doc), area_key_prefix="91"
    )
    all_b = next(b for b in totals.totals[0].bases if b.basis == "all")
    assert all_b.invalid is None
    assert any(n.code == "source_remark" and "Ungültig" in n.message for n in totals.notes)

    # 4. _report_transcription_refs.py:130 — prints_turnout_percent + turnout_percent_reason on reference_tables[]
    ref_tp_doc = _vote_doc_with_unrelated_remark()
    ref_tp_row = ref_tp_doc["reference_tables"][0]
    ref_tp_row["prints_turnout_percent"] = False
    ref_tp_row["turnout_percent_reason"] = (
        "Turnout percentage printed only on the first-vote table."
    )
    totals_tp = total_report_transcription(
        _write(tmp_path, "ref_with_turnout_flag.json", ref_tp_doc), area_key_prefix="91"
    )
    all_b_tp = next(b for b in totals_tp.totals[0].bases if b.basis == "all")
    assert all_b_tp.voters == 10000
