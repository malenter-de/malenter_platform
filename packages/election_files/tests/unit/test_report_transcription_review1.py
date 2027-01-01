"""Regression tests reproducing review_1 Findings 2, 3, and 6.

Committed red before their fixes so each guard is proven to fail against the
unfixed reader and pass after the fix. Uses invented Musterstadt / Musterland
fixtures only.
"""

from __future__ import annotations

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
            "file": "muster_1986.pdf",
            "sha256": _SHA,
            "title": "Landtagswahl 1986",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 1",
            "pdf_pages": [12],
            "printed_pages": ["12"],
            "pdf_page_count": 20,
        },
        "election": {
            "kind": "state",
            "election_date": "1986-05-11",
            "year": 1986,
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
                    {"column": "Mit Wahlschein", "role": "entitled_with_card"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Briefwähler", "role": "voters_postal"},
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
                            "Mit Wahlschein": 200,
                            "Wähler": 1000,
                            "Briefwähler": 150,
                            "Ungültig": 0,
                            "Gültig": 1000,
                            "ALP": 600,
                            "BLP": 400,
                        },
                        "printed_percents": {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"},
                        "remarks": ["Unrelated note about a minor party spelling."],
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
                "postal_mode": "included",
                "table": "Tabelle 0",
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


def _seat_doc_with_unrelated_remark() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_kw_1986.pdf",
            "sha256": _SHA,
            "title": "Gemeindewahl 1986",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 3",
            "pdf_pages": [12],
            "printed_pages": ["12"],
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
                        "pdf_pages": [12],
                        "printed_pages": ["12"],
                        "table": "Tabelle 3",
                        "seats": {"Sitze": 23, "ALP": 11, "BLP": 8, "CLP": 4},
                        "direct_seats": {"Sitze": 12, "ALP": 9, "BLP": 3, "CLP": None},
                        "missing": {"CLP": "Printed as '4/' (blank after slash)."},
                        "remarks": ["Printed as '23/12', '*11/ 9', '8/ 3', '4/'."],
                    }
                ],
            }
        ],
    }


def test_review1_finding2_unrelated_remark_never_excuses_unexplained_null_columns(
    tmp_path: Path,
) -> None:
    """Finding 2: an unrelated row remark must not excuse null invalid/with-card/postal/direct."""
    for col in ("Ungültig", "Mit Wahlschein", "Briefwähler"):
        doc = _vote_doc_with_unrelated_remark()
        doc["contests"][0]["rows"][0]["counts"][col] = None
        with pytest.raises(ElectionFileError, match="missing"):
            read_report_transcription(_write(tmp_path, f"f2_vote_{col}.json", doc))

    # Seat row: ALP direct seats dropped while printed total and unrelated remark stay
    doc_alp_null = _seat_doc_with_unrelated_remark()
    doc_alp_null["contests"][0]["rows"][0]["direct_seats"]["ALP"] = None
    with pytest.raises(ElectionFileError, match="missing"):
        read_report_transcription(_write(tmp_path, "f2_seat_alp.json", doc_alp_null))

    # Seat row: ALP and total direct seats dropped while unrelated remark stays
    doc_both_null = _seat_doc_with_unrelated_remark()
    doc_both_null["contests"][0]["rows"][0]["direct_seats"]["Sitze"] = None
    doc_both_null["contests"][0]["rows"][0]["direct_seats"]["ALP"] = None
    with pytest.raises(ElectionFileError, match="missing"):
        read_report_transcription(_write(tmp_path, "f2_seat_both.json", doc_both_null))


def test_review1_finding3_pages_beyond_report_page_count_refused_for_refs_and_evidence(
    tmp_path: Path,
) -> None:
    """Finding 3: reference_tables[] and evidence.* pages beyond report.pdf_page_count are refused."""
    doc_ref = _vote_doc_with_unrelated_remark()
    doc_ref["reference_tables"][0]["pdf_pages"] = [9999]
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        total_report_transcription(_write(tmp_path, "f3_ref_page.json", doc_ref))

    doc_ev_ek = _seat_doc_with_unrelated_remark()
    doc_ev_ek["evidence"]["election_kind"]["pdf_page"] = 9999
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        read_report_transcription(_write(tmp_path, "f3_ev_ek.json", doc_ev_ek))

    doc_ev_po = _vote_doc_with_unrelated_remark()
    doc_ev_po["evidence"]["postal"]["pdf_page"] = 9999
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        read_report_transcription(_write(tmp_path, "f3_ev_po.json", doc_ev_po))


def test_review1_finding6_omitted_direct_seats_object_requires_missing_reason(
    tmp_path: Path,
) -> None:
    """Finding 6: setting direct_seats to null without missing['direct_seats'] is refused."""
    doc_no_ds = _seat_doc_with_unrelated_remark()
    doc_no_ds["contests"][0]["rows"][0]["direct_seats"] = None
    doc_no_ds["contests"][0]["rows"][0]["missing"] = {}
    doc_no_ds["contests"][0]["rows"][0]["remarks"] = []
    with pytest.raises(ElectionFileError, match="direct_seats"):
        read_report_transcription(_write(tmp_path, "f6_no_ds.json", doc_no_ds))

    # Even with an unrelated remark, omitting direct_seats without missing['direct_seats'] is refused
    doc_no_ds_rem = _seat_doc_with_unrelated_remark()
    doc_no_ds_rem["contests"][0]["rows"][0]["direct_seats"] = None
    doc_no_ds_rem["contests"][0]["rows"][0]["missing"] = {}
    with pytest.raises(ElectionFileError, match="direct_seats"):
        read_report_transcription(_write(tmp_path, "f6_no_ds_rem.json", doc_no_ds_rem))


def test_review1_finding4_kills_remaining_reader_mutants_and_new_guard_edges(
    tmp_path: Path,
) -> None:
    """Finding 4: pin turnout % with prints_turnout_percent=false, election_kind page, null parts, stale missing."""
    # 1. Turnout percentage supplied beside prints_turnout_percent = false -> refused
    doc_tp = _vote_doc_with_unrelated_remark()
    doc_tp["contests"][0]["rows"][0]["prints_turnout_percent"] = False
    with pytest.raises(ElectionFileError, match="prints_turnout_percent is false"):
        read_report_transcription(_write(tmp_path, "f4_tp_present.json", doc_tp))

    # 2. evidence.election_kind without pdf_page -> refused
    doc_ek_nop = _seat_doc_with_unrelated_remark()
    doc_ek_nop["evidence"]["election_kind"]["pdf_page"] = None
    with pytest.raises(ElectionFileError, match="election_kind requires pdf_page"):
        read_report_transcription(_write(tmp_path, "f4_ek_nop.json", doc_ek_nop))

    # 3. Null entitled_without_card without column-specific missing entry -> refused
    doc_ewoc = _vote_doc_with_unrelated_remark()
    doc_ewoc["contests"][0]["headings"].insert(
        1, {"column": "Ohne Wahlschein", "role": "entitled_without_card"}
    )
    doc_ewoc["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Ohne Wahlschein": None,
        "Mit Wahlschein": 200,
        "Wähler": 1000,
        "Briefwähler": 150,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="null entitled_without_card"):
        read_report_transcription(_write(tmp_path, "f4_ewoc.json", doc_ewoc))

    # 4. Null voters_without_card without column-specific missing entry -> refused
    doc_vwoc = _vote_doc_with_unrelated_remark()
    doc_vwoc["contests"][0]["headings"].insert(
        3, {"column": "Urne ohne WS", "role": "voters_without_card"}
    )
    doc_vwoc["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Mit Wahlschein": 200,
        "Wähler": 1000,
        "Urne ohne WS": None,
        "Briefwähler": 150,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="null voters_without_card"):
        read_report_transcription(_write(tmp_path, "f4_vwoc.json", doc_vwoc))

    # 5. Stale or unknown keys in missing are refused on both vote and seat rows
    doc_stale_vote = _vote_doc_with_unrelated_remark()
    doc_stale_vote["contests"][0]["rows"][0]["missing"] = {"Ungültig": "Not actually null."}
    with pytest.raises(ElectionFileError, match="non-null"):
        read_report_transcription(_write(tmp_path, "f4_stale_vote.json", doc_stale_vote))

    doc_unk_vote = _vote_doc_with_unrelated_remark()
    doc_unk_vote["contests"][0]["rows"][0]["missing"] = {"TypoCol": "Does not exist."}
    with pytest.raises(ElectionFileError, match="unknown column"):
        read_report_transcription(_write(tmp_path, "f4_unk_vote.json", doc_unk_vote))

    doc_stale_seat = _seat_doc_with_unrelated_remark()
    doc_stale_seat["contests"][0]["rows"][0]["missing"]["direct_seats"] = "Present."
    with pytest.raises(ElectionFileError, match="cannot be declared missing"):
        read_report_transcription(_write(tmp_path, "f4_stale_seat_blk.json", doc_stale_seat))

    doc_stale_seat_col = _seat_doc_with_unrelated_remark()
    doc_stale_seat_col["contests"][0]["rows"][0]["missing"]["ALP"] = "Present."
    with pytest.raises(ElectionFileError, match="non-null"):
        read_report_transcription(_write(tmp_path, "f4_stale_seat_col.json", doc_stale_seat_col))

    # 6. report.pdf_page_count missing or smaller than report.pdf_pages -> refused
    doc_no_pc = _vote_doc_with_unrelated_remark()
    del doc_no_pc["report"]["pdf_page_count"]
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        read_report_transcription(_write(tmp_path, "f4_no_pc.json", doc_no_pc))

    doc_small_pc = _vote_doc_with_unrelated_remark()
    doc_small_pc["report"]["pdf_page_count"] = 10
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        read_report_transcription(_write(tmp_path, "f4_small_pc.json", doc_small_pc))

    # 7. evidence.amt_equivalence.pdf_page beyond report.pdf_page_count -> refused
    doc_amt_oob = _vote_doc_with_unrelated_remark()
    doc_amt_oob["evidence"]["amt_equivalence"] = {
        "pdf_page": 99,
        "printed_page": "99",
        "quote": "Amtsfreie Gemeinde.",
    }
    with pytest.raises(ElectionFileError, match="pdf_page_count"):
        read_report_transcription(_write(tmp_path, "f4_amt_oob.json", doc_amt_oob))
