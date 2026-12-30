"""Guard unit tests for ``report_transcription`` proof checks and refusal rules.

Covers every refusal path reported in review_1 Finding 6 using invented
Musterstadt / Musterland fixtures.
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


def _base_vote_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1984.pdf",
            "sha256": _SHA,
            "title": "Musterland Landtagswahl 1984",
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
                "quote": "Die Briefwähler sind in den Gemeindeergebnissen enthalten.",
                "reason": "Report explicitly includes postal voters.",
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
                        "printed_percents": {
                            "Wähler": "50,0",
                            "ALP": "60,0",
                            "BLP": "40,0",
                        },
                        "remarks": [],
                    }
                ],
            }
        ],
    }


def _base_split_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "eu_1989.pdf",
            "sha256": _SHA,
            "title": "Musterland Europawahl 1989",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabellen 6 und 7",
            "pdf_pages": [20, 40],
            "printed_pages": ["20", "40"],
            "pdf_page_count": 60,
        },
        "election": {
            "kind": "european",
            "election_date": "1989-06-18",
            "year": 1989,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "included",
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Amtsfreie Gemeinden stehen in Tabelle 6 und 7.",
                "reason": "Table 7 includes postal voters for amtsfreie Gemeinden.",
            },
            "amt_equivalence": {
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Amtsfreie Gemeinden stehen in Tabelle 6 und 7.",
                "reason": "Matching entitled voters prove single-municipality Amt.",
            },
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Ohne Wahlschein", "role": "entitled_without_card"},
                    {"column": "Mit Wahlschein", "role": "entitled_with_card"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Wähler mit Wahlschein", "role": "voters_with_card"},
                    {"column": "Ungültig", "role": "invalid"},
                    {"column": "Gültig", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_ballot_box",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": "excluded",
                        "pdf_pages": [20],
                        "printed_pages": ["20"],
                        "table": "Tabelle 6",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "Ohne Wahlschein": 900,
                            "Mit Wahlschein": 100,
                            "Wähler": 500,
                            "Wähler mit Wahlschein": 1,
                            "Ungültig": 0,
                            "Gültig": 500,
                            "ALP": 300,
                            "BLP": 200,
                        },
                        "printed_percents": {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"},
                        "remarks": [],
                    },
                    {
                        "row_kind": "amt_total",
                        "area_key": "910110001001",
                        "printed_key": "11 49",
                        "printed_name": "Musterstadt",
                        "postal_mode": "included",
                        "pdf_pages": [40],
                        "printed_pages": ["40"],
                        "table": "Tabelle 7",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "Ohne Wahlschein": 900,
                            "Mit Wahlschein": 100,
                            "Wähler": 580,
                            "Wähler mit Wahlschein": 81,
                            "Ungültig": 0,
                            "Gültig": 580,
                            "ALP": 348,
                            "BLP": 232,
                        },
                        "printed_percents": {"Wähler": "58,0", "ALP": "60,0", "BLP": "40,0"},
                        "remarks": [],
                    },
                    {
                        "row_kind": "amt_postal",
                        "area_key": "910110001001",
                        "printed_key": "11 49 BRIEF",
                        "printed_name": "DARUNTER BRIEFWAHL",
                        "postal_mode": None,
                        "pdf_pages": [40],
                        "printed_pages": ["40"],
                        "table": "Tabelle 7",
                        "counts": {
                            "Wahlberechtigte": None,
                            "Ohne Wahlschein": None,
                            "Mit Wahlschein": None,
                            "Wähler": 80,
                            "Wähler mit Wahlschein": 80,
                            "Ungültig": 0,
                            "Gültig": 80,
                            "ALP": 48,
                            "BLP": 32,
                        },
                        "printed_percents": {"ALP": "60,0", "BLP": "40,0"},
                        "remarks": [],
                    },
                ],
            }
        ],
    }


def _write(tmp_path: Path, name: str, doc: dict[str, Any]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_finding6_new_proof_checks_refuse_missing_percents_null_entitled_card_parts_and_ref_mode(
    tmp_path: Path,
) -> None:
    """Finding 6 new proof checks: missing %, null entitled without remark, B2 parts, Amt card, ref postal_mode."""
    # 1. All printed_percents omitted without prints_percents=false -> refused
    doc_no_pct = _base_vote_doc()
    doc_no_pct["contests"][0]["rows"][0]["printed_percents"] = {}
    with pytest.raises(ElectionFileError, match="printed_percents"):
        read_report_transcription(_write(tmp_path, "no_pct.json", doc_no_pct))

    # 2. One party's printed percentage dropped -> refused
    doc_missing_opt_pct = _base_vote_doc()
    del doc_missing_opt_pct["contests"][0]["rows"][0]["printed_percents"]["ALP"]
    with pytest.raises(ElectionFileError, match="ALP"):
        read_report_transcription(_write(tmp_path, "missing_alp_pct.json", doc_missing_opt_pct))

    # 3. Explicit prints_percents=false with percents_reason passes and emits a no_printed_percents note
    doc_explicit_no_pct = _base_vote_doc()
    doc_explicit_no_pct["contests"][0]["rows"][0]["prints_percents"] = False
    doc_explicit_no_pct["contests"][0]["rows"][0]["percents_reason"] = (
        "Table prints absolute counts only."
    )
    doc_explicit_no_pct["contests"][0]["rows"][0]["printed_percents"] = {}
    reading = read_report_transcription(
        _write(tmp_path, "explicit_no_pct.json", doc_explicit_no_pct)
    )
    assert any(
        n.code == "no_printed_percents" and "Table prints absolute counts only." in n.message
        for n in reading.notes
    )

    # 4. Null Wahlberechtigte on non-postal row without a remark -> refused
    doc_null_ent = _base_vote_doc()
    doc_null_ent["contests"][0]["rows"][0]["counts"]["Wahlberechtigte"] = None
    del doc_null_ent["contests"][0]["rows"][0]["printed_percents"]["Wähler"]
    with pytest.raises(ElectionFileError, match="remark"):
        read_report_transcription(_write(tmp_path, "null_ent.json", doc_null_ent))

    # 5. Voter-with-card parts mismatch without voters_without_card (1982 pattern: 443 != 1 + 441)
    doc_card_parts = _base_vote_doc()
    doc_card_parts["contests"][0]["headings"] = [
        {"column": "Wahlberechtigte", "role": "entitled"},
        {"column": "Wähler", "role": "voters"},
        {"column": "Mit Wahlschein zus.", "role": "voters_with_card"},
        {"column": "Persönlich", "role": "voters_ballot_box_with_card"},
        {"column": "Briefwähler", "role": "voters_postal"},
        {"column": "Ungültig", "role": "invalid"},
        {"column": "Gültig", "role": "valid"},
        {"column": "ALP", "role": "option", "option_kind": "list"},
        {"column": "BLP", "role": "option", "option_kind": "list"},
    ]
    doc_card_parts["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Mit Wahlschein zus.": 443,
        "Persönlich": 1,
        "Briefwähler": 441,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="card"):
        read_report_transcription(_write(tmp_path, "bad_card_parts.json", doc_card_parts))

    # 6. Amt split mismatch on voters_with_card (1 + 80 != 70) -> refused
    doc_amt_card = _base_split_doc()
    doc_amt_card["contests"][0]["rows"][1]["counts"]["Wähler mit Wahlschein"] = 70
    with pytest.raises(ElectionFileError, match="Wähler mit Wahlschein"):
        read_report_transcription(_write(tmp_path, "bad_amt_card.json", doc_amt_card))

    # 7. Reference table marked postal_mode='excluded' must never populate basis='all'
    doc_ref_excl = _base_vote_doc()
    doc_ref_excl["reference_tables"] = [
        {
            "area_key": "910000000000",
            "area_name": "Musterland",
            "contest_kind": "single",
            "contest_position": 1,
            "postal_mode": "excluded",
            "pdf_pages": [5],
            "printed_pages": ["5"],
            "table": "Tabelle 1.1",
            "headings": copy.deepcopy(doc_ref_excl["contests"][0]["headings"]),
            "counts": copy.deepcopy(doc_ref_excl["contests"][0]["rows"][0]["counts"]),
            "printed_percents": copy.deepcopy(
                doc_ref_excl["contests"][0]["rows"][0]["printed_percents"]
            ),
            "remarks": [],
        }
    ]
    tot = total_report_transcription(_write(tmp_path, "ref_excl.json", doc_ref_excl))
    all_b = next(b for b in tot.totals[0].bases if b.basis == "all")
    bb_b = next(b for b in tot.totals[0].bases if b.basis == "ballot_box")
    assert all_b.valid is None
    assert bb_b.valid == 1000

    # 8. Reference table with postal_mode=None is refused
    doc_ref_null = copy.deepcopy(doc_ref_excl)
    doc_ref_null["reference_tables"][0]["postal_mode"] = None
    with pytest.raises(ElectionFileError, match="postal_mode"):
        total_report_transcription(_write(tmp_path, "ref_null.json", doc_ref_null))


def test_finding6_existing_reader_refusal_rules_kill_all_14_mutants(tmp_path: Path) -> None:
    """Pin all 14 surviving reader mutants from review_1 Finding 6."""
    # 1. Split rows without evidence.amt_equivalence
    d1 = _base_split_doc()
    del d1["evidence"]["amt_equivalence"]
    with pytest.raises(ElectionFileError, match="amt_equivalence"):
        read_report_transcription(_write(tmp_path, "m1.json", d1))

    # 2. Incomplete split (missing amt_postal)
    d2 = _base_split_doc()
    d2["contests"][0]["rows"] = d2["contests"][0]["rows"][:2]
    with pytest.raises(ElectionFileError, match="split-table"):
        read_report_transcription(_write(tmp_path, "m2.json", d2))

    # 3. Differing entitled card parts between municipality and Amt
    d3 = _base_split_doc()
    d3["contests"][0]["rows"][1]["counts"]["Ohne Wahlschein"] = 910
    d3["contests"][0]["rows"][1]["counts"]["Mit Wahlschein"] = 90
    with pytest.raises(ElectionFileError, match="entitled_without_card"):
        read_report_transcription(_write(tmp_path, "m3.json", d3))

    # 4. Duplicate row (same area_key + row_kind)
    d4 = _base_vote_doc()
    d4["contests"][0]["rows"].append(copy.deepcopy(d4["contests"][0]["rows"][0]))
    with pytest.raises(ElectionFileError, match="duplicate row"):
        read_report_transcription(_write(tmp_path, "m4.json", d4))

    # 5. Row postal_mode contradicts evidence.postal.basis
    d5 = _base_vote_doc()
    d5["contests"][0]["rows"][0]["postal_mode"] = "excluded"
    with pytest.raises(ElectionFileError, match="does not match"):
        read_report_transcription(_write(tmp_path, "m5.json", d5))

    # 6. Null postal_mode without evidence.postal.basis == 'unknown'
    d6 = _base_vote_doc()
    d6["contests"][0]["rows"][0]["postal_mode"] = None
    with pytest.raises(ElectionFileError, match="unknown"):
        read_report_transcription(_write(tmp_path, "m6.json", d6))

    # 7. Voters above entitled
    d7 = _base_vote_doc()
    d7["contests"][0]["rows"][0]["counts"]["Wahlberechtigte"] = 900
    d7["contests"][0]["rows"][0]["printed_percents"] = {"ALP": "60,0", "BLP": "40,0"}
    with pytest.raises(ElectionFileError, match="exceed entitled"):
        read_report_transcription(_write(tmp_path, "m7.json", d7))

    # 8. voters_postal above voters
    d8 = _base_vote_doc()
    d8["contests"][0]["headings"].insert(2, {"column": "Briefwähler", "role": "voters_postal"})
    d8["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Briefwähler": 1001,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="voters_postal"):
        read_report_transcription(_write(tmp_path, "m8.json", d8))

    # 9. direct_seats above total seats
    d9 = _base_seat_doc()
    d9["contests"][0]["rows"][0]["direct_seats"] = {"Sitze": 7, "ALP": 7, "BLP": 0}
    with pytest.raises(ElectionFileError, match="direct_seats"):
        read_report_transcription(_write(tmp_path, "m9.json", d9))

    # 10. Missing evidence.postal.reason
    d10 = _base_vote_doc()
    d10["evidence"]["postal"]["reason"] = ""
    with pytest.raises(ElectionFileError, match="reason"):
        read_report_transcription(_write(tmp_path, "m10.json", d10))

    # 11. Missing evidence.postal.quote when basis != 'unknown'
    d11 = _base_vote_doc()
    d11["evidence"]["postal"]["quote"] = ""
    with pytest.raises(ElectionFileError, match="quote"):
        read_report_transcription(_write(tmp_path, "m11.json", d11))

    # 12. Null voters
    d12 = _base_vote_doc()
    d12["contests"][0]["rows"][0]["counts"]["Wähler"] = None
    d12["contests"][0]["rows"][0]["printed_percents"] = {"ALP": "60,0", "BLP": "40,0"}
    with pytest.raises(ElectionFileError, match="voters and valid"):
        read_report_transcription(_write(tmp_path, "m12.json", d12))

    # 13. Wrong expected_report_filename
    d13 = _base_vote_doc()
    with pytest.raises(ElectionFileError, match="does not match registered source"):
        read_report_transcription(
            _write(tmp_path, "m13.json", d13), expected_report_filename="other.pdf"
        )

    # 14. election.year disagrees with election.election_date.year
    d14 = _base_vote_doc()
    d14["election"]["year"] = 1985
    with pytest.raises(ElectionFileError, match="must equal election_date"):
        read_report_transcription(_write(tmp_path, "m14.json", d14))


def _base_seat_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": _base_vote_doc()["report"],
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
                        "seats": {"Sitze": 10, "ALP": 6, "BLP": 4},
                        "direct_seats": {"Sitze": 6, "ALP": 4, "BLP": 2},
                        "remarks": [],
                    }
                ],
            }
        ],
    }


def test_finding4_refuses_unexplained_nulls_missing_turnout_pct_missing_kind_evidence_and_bad_page(
    tmp_path: Path,
) -> None:
    """Finding 4: one refused case per bullet (null columns, turnout %, election_kind, page bounds)."""
    # 1a. Null invalid votes without remark -> refused
    doc_inv = _base_vote_doc()
    doc_inv["contests"][0]["rows"][0]["counts"]["Ungültig"] = None
    with pytest.raises(ElectionFileError, match="null invalid"):
        read_report_transcription(_write(tmp_path, "f4_inv.json", doc_inv))

    # 1b. Null entitled_with_card without remark -> refused
    doc_ewc = _base_vote_doc()
    doc_ewc["contests"][0]["headings"].insert(
        1, {"column": "Mit Wahlschein", "role": "entitled_with_card"}
    )
    doc_ewc["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Mit Wahlschein": None,
        "Wähler": 1000,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="null entitled_with_card"):
        read_report_transcription(_write(tmp_path, "f4_ewc.json", doc_ewc))

    # 1c. Null voters_postal without remark -> refused
    doc_vp = _base_vote_doc()
    doc_vp["contests"][0]["headings"].insert(2, {"column": "Briefwähler", "role": "voters_postal"})
    doc_vp["contests"][0]["rows"][0]["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Briefwähler": None,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    with pytest.raises(ElectionFileError, match="null voters_postal"):
        read_report_transcription(_write(tmp_path, "f4_vp.json", doc_vp))

    # 1d. Null direct_seats on an option that won seats without remark -> refused
    doc_ds_opt = _base_seat_doc()
    doc_ds_opt["contests"][0]["rows"][0]["direct_seats"] = {"Sitze": 6, "ALP": 6, "BLP": None}
    with pytest.raises(ElectionFileError, match="null direct_seats on 'BLP'"):
        read_report_transcription(_write(tmp_path, "f4_ds_opt.json", doc_ds_opt))

    # 1e. Null direct_seats total without remark -> refused
    doc_ds_tot = _base_seat_doc()
    doc_ds_tot["contests"][0]["rows"][0]["direct_seats"] = {"Sitze": None, "ALP": 4, "BLP": 2}
    with pytest.raises(ElectionFileError, match="null direct_seats total"):
        read_report_transcription(_write(tmp_path, "f4_ds_tot.json", doc_ds_tot))

    # 2a. Missing turnout percentage when report prints percentages -> refused (even if entitled altered)
    doc_no_turnout = _base_vote_doc()
    doc_no_turnout["contests"][0]["rows"][0]["counts"]["Wahlberechtigte"] = 9000
    del doc_no_turnout["contests"][0]["rows"][0]["printed_percents"]["Wähler"]
    with pytest.raises(ElectionFileError, match="missing printed turnout percentage"):
        read_report_transcription(_write(tmp_path, "f4_no_turnout.json", doc_no_turnout))

    # 2b. prints_turnout_percent=false without a remark -> refused
    doc_turnout_no_rem = _base_vote_doc()
    doc_turnout_no_rem["contests"][0]["rows"][0]["prints_turnout_percent"] = False
    del doc_turnout_no_rem["contests"][0]["rows"][0]["printed_percents"]["Wähler"]
    with pytest.raises(ElectionFileError, match="prints_turnout_percent=false requires"):
        read_report_transcription(_write(tmp_path, "f4_turnout_no_rem.json", doc_turnout_no_rem))

    # 3a. County election row without evidence.election_kind -> refused
    doc_county = _base_vote_doc()
    doc_county["election"]["kind"] = "district_council"
    with pytest.raises(ElectionFileError, match=r"evidence\.election_kind"):
        read_report_transcription(_write(tmp_path, "f4_county.json", doc_county))

    # 3b. Municipal election row without evidence.election_kind -> refused
    doc_muni = _base_seat_doc()
    del doc_muni["evidence"]["election_kind"]
    with pytest.raises(ElectionFileError, match=r"evidence\.election_kind"):
        read_report_transcription(_write(tmp_path, "f4_muni.json", doc_muni))

    # 4. Row pdf_pages containing a page outside report.pdf_pages -> refused
    doc_bad_page = _base_vote_doc()
    doc_bad_page["contests"][0]["rows"][0]["pdf_pages"] = [99]
    with pytest.raises(ElectionFileError, match=r"outside report\.pdf_pages"):
        read_report_transcription(_write(tmp_path, "f4_bad_page.json", doc_bad_page))
