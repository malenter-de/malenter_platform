"""Unit tests for independent recount verification of ``report_transcription`` files."""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system"))
tx_recount = importlib.import_module("recount_transcriptions")

pytestmark = pytest.mark.unit


def test_recount_rejects_printed_percentage_off_by_one_tenth(tmp_path: Path) -> None:
    """Recount must reject a printed percentage differing by 0.1 pp from the rounded share."""
    pdf = tmp_path / "muster_1980.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%muster\n")
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    doc = {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": pdf.name,
            "sha256": sha,
            "title": "Musterland Landtagswahl 1980",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "Tabelle 1",
            "pdf_pages": [10],
            "printed_pages": ["10"],
        },
        "election": {
            "kind": "state",
            "election_date": "1980-05-11",
            "year": 1980,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "included",
                "pdf_page": 2,
                "printed_page": "2",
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
                            "ALP": 505,
                            "BLP": 495,
                        },
                        "printed_percents": {
                            "Wähler": "50,0",
                            "ALP": "50,6",
                            "BLP": "49,5",
                        },
                        "remarks": [],
                    }
                ],
            }
        ],
    }
    tx_path = tmp_path / "muster_1980.json"
    tx_path.write_text(json.dumps(doc), encoding="utf-8")

    with pytest.raises(ValueError, match="ALP"):
        tx_recount.read_report_transcription(pdf, tx_path, ars="910110001001")
