"""Regression tests reproducing review_1 (round 3) Findings 2 and 3.

Committed red before their fixes so each guard/behaviour is proven to fail
against the unfixed reader and pass after the fix. Uses invented Musterstadt /
Musterland fixtures only.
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


def _base_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "muster_1978.pdf",
            "sha256": _SHA,
            "title": "Wahl 1978",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 1",
            "pdf_pages": [10],
            "printed_pages": ["10"],
            "pdf_page_count": 20,
        },
        "election": {
            "kind": "state",
            "election_date": "1978-03-05",
            "year": 1978,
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
                        "pdf_pages": [10],
                        "printed_pages": ["10"],
                        "table": "Tabelle 1",
                        "counts": {
                            "Wahlberechtigte": 2000,
                            "Wähler": 1000,
                            "Ungültig": 0,
                            "Gültig": 1000,
                            "ALP": 600,
                            "BLP": 400,
                        },
                        "prints_percents": False,
                        "printed_percents": {},
                        "remarks": ["Unrelated note on a party name."],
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
                "prints_percents": False,
                "printed_percents": {},
                "remarks": ["Unrelated note on a party name."],
            }
        ],
    }


def test_review3_finding2_prints_percents_false_requires_percents_reason(tmp_path: Path) -> None:
    """prints_percents=false requires percents_reason on vote rows and reference tables."""
    doc = _base_doc()
    with pytest.raises(ElectionFileError, match="percents_reason"):
        read_report_transcription(_write(tmp_path, "vote_no_pct_reason.json", doc))

    with pytest.raises(ElectionFileError, match="percents_reason"):
        total_report_transcription(
            _write(tmp_path, "ref_no_pct_reason.json", doc), area_key_prefix="91"
        )

    # Stale percents_reason beside prints_percents=true is refused
    stale = copy.deepcopy(doc)
    row = stale["contests"][0]["rows"][0]
    row["prints_percents"] = True
    row["percents_reason"] = "Should not be present when percents are printed."
    row["printed_percents"] = {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"}
    with pytest.raises(ElectionFileError, match="percents_reason"):
        read_report_transcription(_write(tmp_path, "vote_stale_pct_reason.json", stale))


def test_review3_finding3_explained_missing_parts_load_cleanly(tmp_path: Path) -> None:
    """Explained missing card parts, split-table cell, entitled denominator, and A3 load cleanly."""
    # 1. Both voter-with-card parts missing and explained beside printed voters_with_card
    doc_cards = _base_doc()
    c0 = doc_cards["contests"][0]
    c0["headings"] = [
        {"column": "Wahlberechtigte", "role": "entitled"},
        {"column": "Wähler", "role": "voters"},
        {"column": "Mit Wahlschein", "role": "voters_with_card"},
        {"column": "Urne mit Wahlschein", "role": "voters_ballot_box_with_card"},
        {"column": "Briefwähler", "role": "voters_postal"},
        {"column": "Ungültig", "role": "invalid"},
        {"column": "Gültig", "role": "valid"},
        {"column": "ALP", "role": "option", "option_kind": "list"},
        {"column": "BLP", "role": "option", "option_kind": "list"},
    ]
    r0 = c0["rows"][0]
    r0["prints_percents"] = True
    r0["counts"] = {
        "Wahlberechtigte": 2000,
        "Wähler": 1000,
        "Mit Wahlschein": 250,
        "Urne mit Wahlschein": None,
        "Briefwähler": None,
        "Ungültig": 0,
        "Gültig": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    r0["missing"] = {
        "Urne mit Wahlschein": "Cell is smudged in scan.",
        "Briefwähler": "Cell is smudged in scan.",
    }
    r0["printed_percents"] = {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"}
    reading_cards = read_report_transcription(_write(tmp_path, "cards_missing.json", doc_cards))
    assert reading_cards.printed_totals[0].contests[0].turnout.voters_with_card == 250
    assert reading_cards.printed_totals[0].contests[0].turnout.voters_postal is None

    # 2. Split-table triad with explained missing invalid count on ballot_box row
    doc_split = _base_doc()
    doc_split["evidence"] = {
        "postal": {
            "basis": "excluded",
            "pdf_page": 4,
            "printed_page": "4",
            "quote": "Ohne Briefwahl.",
            "reason": "Ballot-box table excludes postal votes.",
        },
        "amt_equivalence": {
            "pdf_page": 5,
            "printed_page": "5",
            "quote": "Amt Musterstadt umfasst nur Musterstadt.",
            "reason": "Amt equals municipality.",
        },
    }
    split_headings = [
        {"column": "Wahlberechtigte", "role": "entitled"},
        {"column": "Wähler", "role": "voters"},
        {"column": "Ungültig", "role": "invalid"},
        {"column": "Gültig", "role": "valid"},
        {"column": "ALP", "role": "option", "option_kind": "list"},
        {"column": "BLP", "role": "option", "option_kind": "list"},
    ]
    doc_split["contests"][0]["headings"] = split_headings
    doc_split["contests"][0]["rows"] = [
        {
            "row_kind": "municipality_ballot_box",
            "area_key": "910110001001",
            "printed_name": "Musterstadt",
            "pdf_pages": [10],
            "printed_pages": ["10"],
            "table": "Tabelle 1",
            "counts": {
                "Wahlberechtigte": 2000,
                "Wähler": 810,
                "Ungültig": None,
                "Gültig": 800,
                "ALP": 480,
                "BLP": 320,
            },
            "missing": {"Ungültig": "Cell is smudged in scan."},
            "printed_percents": {"Wähler": "40,5", "ALP": "60,0", "BLP": "40,0"},
            "remarks": [],
        },
        {
            "row_kind": "amt_total",
            "area_key": "910110001001",
            "printed_name": "Amt Musterstadt",
            "pdf_pages": [10],
            "printed_pages": ["10"],
            "table": "Tabelle 2",
            "counts": {
                "Wahlberechtigte": 2000,
                "Wähler": 1012,
                "Ungültig": 12,
                "Gültig": 1000,
                "ALP": 600,
                "BLP": 400,
            },
            "printed_percents": {"Wähler": "50,6", "ALP": "60,0", "BLP": "40,0"},
            "remarks": [],
        },
        {
            "row_kind": "amt_postal",
            "area_key": "910110001001",
            "printed_name": "Amt Musterstadt Briefwahl",
            "pdf_pages": [10],
            "printed_pages": ["10"],
            "table": "Tabelle 2",
            "counts": {
                "Wahlberechtigte": None,
                "Wähler": 202,
                "Ungültig": 2,
                "Gültig": 200,
                "ALP": 120,
                "BLP": 80,
            },
            "printed_percents": {"ALP": "60,0", "BLP": "40,0"},
            "remarks": [],
        },
    ]
    reading_split = read_report_transcription(_write(tmp_path, "split_missing.json", doc_split))
    assert reading_split.printed_totals[0].contests[0].turnout.invalid is None

    # 3. Explained missing entitled with printed turnout percentage preserved
    doc_den = _base_doc()
    r_den = doc_den["contests"][0]["rows"][0]
    r_den["prints_percents"] = True
    r_den["counts"]["Wahlberechtigte"] = None
    r_den["missing"] = {"Wahlberechtigte": "Cell is smudged in scan."}
    r_den["printed_percents"] = {"Wähler": "81,7", "ALP": "60,0", "BLP": "40,0"}
    reading_den = read_report_transcription(_write(tmp_path, "entitled_missing.json", doc_den))
    assert reading_den.printed_totals[0].contests[0].turnout.entitled is None
    assert any("unchecked because denominator" in n.message for n in reading_den.notes)

    # 4. Explained missing entitled_added when A1 + A2 < A
    doc_a3 = _base_doc()
    c_a3 = doc_a3["contests"][0]
    c_a3["headings"] = [
        {"column": "A", "role": "entitled"},
        {"column": "A1", "role": "entitled_without_card"},
        {"column": "A2", "role": "entitled_with_card"},
        {"column": "A3", "role": "entitled_added"},
        {"column": "W", "role": "voters"},
        {"column": "U", "role": "invalid"},
        {"column": "G", "role": "valid"},
        {"column": "ALP", "role": "option", "option_kind": "list"},
        {"column": "BLP", "role": "option", "option_kind": "list"},
    ]
    r_a3 = c_a3["rows"][0]
    r_a3["prints_percents"] = True
    r_a3["counts"] = {
        "A": 2000,
        "A1": 1800,
        "A2": 190,
        "A3": None,
        "W": 1000,
        "U": 0,
        "G": 1000,
        "ALP": 600,
        "BLP": 400,
    }
    r_a3["missing"] = {"A3": "Cell is smudged in scan."}
    r_a3["printed_percents"] = {"W": "50,0", "ALP": "60,0", "BLP": "40,0"}
    reading_a3 = read_report_transcription(_write(tmp_path, "a3_missing.json", doc_a3))
    assert reading_a3.printed_totals[0].contests[0].turnout.entitled_added is None
