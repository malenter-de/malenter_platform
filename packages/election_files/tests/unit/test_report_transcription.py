"""Unit tests for ``read_report_transcription`` and ``total_report_transcription``.

All fixtures are invented small tables (``Musterstadt``, ``Musterland``,
``ALP``/``BLP``/``CLP``); no real municipality, year, or report is copied here.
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
    read_election_file,
    read_report_transcription,
    reading_from_json,
    reading_to_json,
    total_report_transcription,
)

pytestmark = pytest.mark.unit

_SAMPLE_SHA = "a" * 64


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _state_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "B_VII_2_5_1989.pdf",
            "sha256": _SAMPLE_SHA,
            "title": "Landtagswahl 1989 in Musterland",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "6. Ergebnisse in den Gemeinden",
            "pdf_pages": [42, 43],
            "printed_pages": ["40", "41"],
            "pdf_page_count": 80,
        },
        "election": {
            "kind": "state",
            "election_date": "1989-05-14",
            "year": 1989,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "included",
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Briefwähler sind im Gemeindeergebnis enthalten.",
                "reason": "Report note p. 4 confirms postal votes are included.",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "ohne Wahlschein", "role": "entitled_without_card"},
                    {"column": "mit Wahlschein", "role": "entitled_with_card"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Urne ohne WS", "role": "voters_without_card"},
                    {"column": "Urne mit WS", "role": "voters_ballot_box_with_card"},
                    {"column": "Briefwähler", "role": "voters_postal"},
                    {"column": "Ungültige", "role": "invalid"},
                    {"column": "Gültige", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                    {"column": "CLP", "role": "option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_total",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": "included",
                        "pdf_pages": [42, 43],
                        "printed_pages": ["40", "41"],
                        "table": "6. Ergebnisse in den Gemeinden",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "ohne Wahlschein": 900,
                            "mit Wahlschein": 100,
                            "Wähler": 800,
                            "Urne ohne WS": 700,
                            "Urne mit WS": 10,
                            "Briefwähler": 90,
                            "Ungültige": 20,
                            "Gültige": 780,
                            "ALP": 400,
                            "BLP": 380,
                            "CLP": None,
                        },
                        "printed_percents": {
                            "Wähler": "80,0",
                            "Briefwähler": "11,3",
                            "Ungültige": "2,5",
                            "ALP": "51,3",
                            "BLP": "48,7",
                        },
                        "remarks": ["CLP did not stand in this constituency."],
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
                "table": "1. Landesergebnis",
                "pdf_pages": [5],
                "printed_pages": ["5"],
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültige", "role": "invalid"},
                    {"column": "Gültige", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                    {"column": "CLP", "role": "option", "option_kind": "list"},
                ],
                "counts": {
                    "Wahlberechtigte": 50000,
                    "Wähler": 40000,
                    "Ungültige": 400,
                    "Gültige": 39600,
                    "ALP": 20000,
                    "BLP": 17600,
                    "CLP": 2000,
                },
                "printed_percents": {
                    "Wähler": "80,0",
                    "Ungültige": "1,0",
                    "Gültige": "99,0",
                    "ALP": "50,5",
                    "BLP": "44,4",
                    "CLP": "5,05",
                },
                "remarks": [],
            }
        ],
    }


def test_read_and_total_state_transcription_roundtrip_and_dispatch(tmp_path: Path) -> None:
    """Valid state transcription reads via direct reader and dispatcher and extracts AreaTotals."""
    p = _write_json(tmp_path / "state.json", _state_payload())
    assert is_report_transcription_json(p.read_text(encoding="utf-8"))

    reading = read_report_transcription(
        p,
        key="910110001001",
        publisher_url="https://example.invalid/report.pdf",
        expected_report_sha256=_SAMPLE_SHA,
        expected_report_filename="B_VII_2_5_1989.pdf",
    )
    assert reading_from_json(reading_to_json(reading)) == reading
    assert reading.document.sha256 == _SAMPLE_SHA
    assert reading.document.filename == "B_VII_2_5_1989.pdf"
    assert reading.election.kind == "state"
    assert reading.result_status == "final"
    assert len(reading.printed_totals) == 1
    unit = reading.printed_totals[0]
    assert unit.kind == "total" and unit.postal_mode == "included"
    assert unit.contests[0].turnout.entitled == 1000
    assert [(v.option_position, v.votes) for v in unit.contests[0].votes] == [(1, 400), (2, 380)]

    # Unified dispatcher detects format by content
    dispatched = read_election_file(p, key="910110001001")
    assert dispatched.printed_totals == reading.printed_totals

    # AreaTotals extracts Musterland statewide reference
    totals = total_report_transcription(
        p,
        area_key_prefix="91",
        expected_report_sha256=_SAMPLE_SHA,
        expected_report_filename="B_VII_2_5_1989.pdf",
    )
    assert area_totals_from_json(area_totals_to_json(totals)) == totals
    assert len(totals.totals) == 1
    all_b = totals.totals[0].by_basis("all")
    assert all_b.entitled == 50000 and all_b.valid == 39600
    assert [v.votes for v in all_b.votes] == [20000, 17600, 2000]
    assert totals.totals[0].by_basis("ballot_box").districts == 0

    # Non-matching state prefix yields empty totals + key_not_found note
    other = total_report_transcription(p, area_key_prefix="92")
    assert other.totals == ()
    assert any(n.code == "key_not_found" for n in other.notes)


def test_proof_checks_reject_every_arithmetic_percent_order_and_hash_error(
    tmp_path: Path,
) -> None:
    """Every broken sum, printed percent, heading order, or report SHA-256 refuses loading."""
    base = _state_payload()

    # 1. Wrong expected SHA-256
    p_ok = _write_json(tmp_path / "ok.json", base)
    with pytest.raises(ElectionFileError, match="SHA-256"):
        read_report_transcription(p_ok, expected_report_sha256="b" * 64)

    # 2. Option sum != valid
    bad_opt = copy.deepcopy(base)
    bad_opt["contests"][0]["rows"][0]["counts"]["ALP"] = 401
    with pytest.raises(ElectionFileError, match="option votes sum"):
        read_report_transcription(_write_json(tmp_path / "bad_opt.json", bad_opt))

    # 3. invalid + valid != voters
    bad_bal = copy.deepcopy(base)
    bad_bal["contests"][0]["rows"][0]["counts"]["Ungültige"] = 21
    with pytest.raises(ElectionFileError, match=r"invalid .* valid .* voters"):
        read_report_transcription(_write_json(tmp_path / "bad_bal.json", bad_bal))

    # 4. Entitled parts != entitled
    bad_ent = copy.deepcopy(base)
    bad_ent["contests"][0]["rows"][0]["counts"]["mit Wahlschein"] = 101
    with pytest.raises(ElectionFileError, match="Entitled parts sum"):
        read_report_transcription(_write_json(tmp_path / "bad_ent.json", bad_ent))

    # 5. Voter parts != voters
    bad_vot = copy.deepcopy(base)
    bad_vot["contests"][0]["rows"][0]["counts"]["Briefwähler"] = 91
    with pytest.raises(ElectionFileError, match="Voter parts sum"):
        read_report_transcription(_write_json(tmp_path / "bad_vot.json", bad_vot))

    # 6. Printed percentage mismatch at printed precision
    bad_pct = copy.deepcopy(base)
    bad_pct["contests"][0]["rows"][0]["printed_percents"]["ALP"] = "51,4"
    with pytest.raises(ElectionFileError, match=r"printed '51,4' != computed 51\.3"):
        read_report_transcription(_write_json(tmp_path / "bad_pct.json", bad_pct))

    # 7. Swapped key order in counts vs headings
    bad_order = copy.deepcopy(base)
    counts = bad_order["contests"][0]["rows"][0]["counts"]
    items = list(counts.items())
    items[0], items[1] = items[1], items[0]
    bad_order["contests"][0]["rows"][0]["counts"] = dict(items)
    with pytest.raises(ElectionFileError, match="exact printed order"):
        read_report_transcription(_write_json(tmp_path / "bad_order.json", bad_order))

    # 8. Broken printed percentage in reference_tables
    bad_ref_pct = copy.deepcopy(base)
    bad_ref_pct["reference_tables"][0]["printed_percents"]["CLP"] = "5,06"
    with pytest.raises(ElectionFileError, match=r"printed '5,06' != computed 5\.05"):
        total_report_transcription(_write_json(tmp_path / "bad_ref.json", bad_ref_pct))


def test_split_table_amt_equivalence_and_unknown_postal_basis(tmp_path: Path) -> None:
    """Split European tables verify Amt equivalence and emit total(excluded) + postal units."""
    eu_payload: dict[str, Any] = {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "B_VII_5_5_1989.pdf",
            "sha256": _SAMPLE_SHA,
            "title": "Europawahl 1989",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "6. Gemeinden / 7. Ämter",
            "pdf_pages": [50, 120],
            "printed_pages": ["50", "120"],
            "pdf_page_count": 150,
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
                "quote": "Amtsfreie Gemeinden erscheinen in Tabelle 7 mit Briefwahl.",
            },
            "amt_equivalence": {
                "pdf_page": 120,
                "printed_page": "120",
                "quote": "Identische Wahlberechtigte (1000) belegen die amtsfreie Gemeinde.",
            },
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültige", "role": "invalid"},
                    {"column": "Gültige", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                    {"column": "SONSTIGE", "role": "option", "option_kind": "group"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_ballot_box",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": "excluded",
                        "pdf_pages": [50],
                        "printed_pages": ["50"],
                        "table": "6. Gemeinden",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "Wähler": 500,
                            "Ungültige": 10,
                            "Gültige": 490,
                            "ALP": 300,
                            "BLP": 180,
                            "SONSTIGE": 10,
                        },
                        "printed_percents": {
                            "Wähler": "50,0",
                            "ALP": "61,2",
                            "BLP": "36,7",
                            "SONSTIGE": "2,0",
                        },
                        "remarks": [],
                    },
                    {
                        "row_kind": "amt_total",
                        "area_key": "910110001001",
                        "printed_key": "11 49",
                        "printed_name": "Musterstadt",
                        "postal_mode": "included",
                        "pdf_pages": [120],
                        "printed_pages": ["120"],
                        "table": "7. Ämter",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "Wähler": 600,
                            "Ungültige": 12,
                            "Gültige": 588,
                            "ALP": 360,
                            "BLP": 218,
                            "SONSTIGE": 10,
                        },
                        "printed_percents": {
                            "Wähler": "60,0",
                            "ALP": "61,2",
                            "BLP": "37,1",
                            "SONSTIGE": "1,7",
                        },
                        "remarks": [],
                    },
                    {
                        "row_kind": "amt_postal",
                        "area_key": "910110001001",
                        "printed_key": "11 49 BRIEF.",
                        "printed_name": "DARUNTER BRIEFWAEHLER",
                        "postal_mode": None,
                        "pdf_pages": [120],
                        "printed_pages": ["120"],
                        "table": "7. Ämter (Briefwähler)",
                        "counts": {
                            "Wahlberechtigte": None,
                            "Wähler": 100,
                            "Ungültige": 2,
                            "Gültige": 98,
                            "ALP": 60,
                            "BLP": 38,
                            "SONSTIGE": None,
                        },
                        "printed_percents": {"ALP": "61,2", "BLP": "38,8"},
                        "remarks": [],
                    },
                ],
            }
        ],
    }

    r_eu = read_report_transcription(_write_json(tmp_path / "eu.json", eu_payload))
    assert len(r_eu.printed_totals) == 2
    u_bb, u_po = r_eu.printed_totals
    assert u_bb.kind == "total" and u_bb.postal_mode == "excluded"
    assert u_po.kind == "postal" and u_po.postal_mode is None
    # Verified zero on SONSTIGE in postal row stays 0 so bb + po == amt_total
    assert [(v.option_position, v.votes) for v in u_po.contests[0].votes] == [
        (1, 60),
        (2, 38),
        (3, 0),
    ]

    # Amt entitled mismatch raises
    bad_ent = copy.deepcopy(eu_payload)
    bad_ent["contests"][0]["rows"][1]["counts"]["Wahlberechtigte"] = 1001
    bad_ent["contests"][0]["rows"][1]["printed_percents"]["Wähler"] = "59,9"
    with pytest.raises(ElectionFileError, match="Amt entitled"):
        read_report_transcription(_write_json(tmp_path / "eu_bad_ent.json", bad_ent))

    # ballot_box + postal != amt_total raises
    bad_sum = copy.deepcopy(eu_payload)
    bad_sum["contests"][0]["rows"][2]["counts"]["ALP"] = 59
    bad_sum["contests"][0]["rows"][2]["counts"]["BLP"] = 39
    bad_sum["contests"][0]["rows"][2]["printed_percents"]["ALP"] = "60,2"
    bad_sum["contests"][0]["rows"][2]["printed_percents"]["BLP"] = "39,8"
    with pytest.raises(ElectionFileError, match=r"ballot_box .* postal .* Amt total"):
        read_report_transcription(_write_json(tmp_path / "eu_bad_sum.json", bad_sum))

    # Unknown postal basis requires reason and emits postal_mode_unstated note
    unk = _state_payload()
    unk["evidence"]["postal"] = {
        "basis": "unknown",
        "pdf_page": None,
        "printed_page": None,
        "quote": None,
        "reason": "Report makes no statement on postal votes.",
    }
    unk["contests"][0]["rows"][0]["postal_mode"] = None
    r_unk = read_report_transcription(_write_json(tmp_path / "unk.json", unk))
    assert r_unk.printed_totals[0].postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in r_unk.notes)


def test_seats_only_transcription_checks_totals_and_direct_seats(tmp_path: Path) -> None:
    """Seats-only transcription verifies seat sum, direct-seat sum, and direct <= total."""
    seats_payload: dict[str, Any] = {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "B_VII_3_5_1986.pdf",
            "sha256": _SAMPLE_SHA,
            "title": "Gemeindewahl 1986",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "3. Gemeinden (Zeile 3)",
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
                "quote": "3. Zeile: Sitzverteilung der Gemeindewahl.",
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
                    {"column": "WAEHLERGRUPPEN", "role": "seats_option", "option_kind": "group"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_seats",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "pdf_pages": [70],
                        "printed_pages": ["70"],
                        "table": "3. Gemeinden (Zeile 3)",
                        "seats": {
                            "Sitze insgesamt": 19,
                            "ALP": 10,
                            "BLP": 7,
                            "WAEHLERGRUPPEN": 2,
                        },
                        "direct_seats": {
                            "Sitze insgesamt": 10,
                            "ALP": 8,
                            "BLP": 2,
                            "WAEHLERGRUPPEN": 0,
                        },
                        "remarks": [],
                    }
                ],
            }
        ],
    }

    r_seats = read_report_transcription(_write_json(tmp_path / "seats.json", seats_payload))
    assert reading_from_json(reading_to_json(r_seats)) == r_seats
    uc = r_seats.printed_totals[0].contests[0]
    assert uc.votes == ()
    assert uc.seats is not None and uc.seats.awarded == 19
    assert [(o.option_position, o.seats, o.direct_seats) for o in uc.seats.options] == [
        (1, 10, 8),
        (2, 7, 2),
        (3, 2, 0),
    ]

    bad_seats = copy.deepcopy(seats_payload)
    bad_seats["contests"][0]["rows"][0]["seats"]["BLP"] = 8
    with pytest.raises(ElectionFileError, match="option seats sum"):
        read_report_transcription(_write_json(tmp_path / "bad_seats.json", bad_seats))

    bad_direct = copy.deepcopy(seats_payload)
    bad_direct["contests"][0]["rows"][0]["direct_seats"]["ALP"] = 9
    with pytest.raises(ElectionFileError, match="direct seats sum"):
        read_report_transcription(_write_json(tmp_path / "bad_direct.json", bad_direct))
