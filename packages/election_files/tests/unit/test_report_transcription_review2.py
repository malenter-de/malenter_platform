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
