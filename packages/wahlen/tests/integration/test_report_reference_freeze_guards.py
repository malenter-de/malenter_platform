"""Integration guard tests for ``_freeze_refs.py`` report-transcription and CSV error branches.

Covers the four surviving ``_freeze_refs.py`` mutants named in review_1 Finding 6:
report prefix filtering, report reference_error, report SHA-256 verification, and
coded-CSV reference_error handling.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import ElectionFileError
from wahlen._freeze_refs import read_reference_totals_for_source
from wahlen.freeze import read_verified_election_source
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.model import BilingualText, SourceMeta
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.references import (
    ElectionKindReferenceRule,
    ReferenceAreaDef,
    ReferenceRegistry,
)

from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

_STATE_REF_REG = ReferenceRegistry(
    country=ReferenceAreaDef(
        level="country",
        key="000000000000",
        name=BilingualText(de="Testbund", en="Sample Country"),
    ),
    states_by_prefix={
        "91": ReferenceAreaDef(
            level="state",
            key="910000000000",
            name=BilingualText(de="Musterland", en="Sample State"),
            prefix="91",
        )
    },
    rules_by_kind={"state": ElectionKindReferenceRule(level="state")},
)

_PARTY_REG = build_party_registry(
    [
        PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
        PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
    ]
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_report_doc(
    pdf_name: str, pdf_sha: str, *, ref_area_key: str, ref_alp: int
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": pdf_name,
            "sha256": pdf_sha,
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
        "reference_tables": [
            {
                "area_key": ref_area_key,
                "area_name": "Anderland" if ref_area_key.startswith("92") else "Musterland",
                "contest_kind": "single",
                "contest_position": 1,
                "postal_mode": "included",
                "pdf_pages": [5],
                "printed_pages": ["5"],
                "table": "Tabelle 1.1",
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
                    "ALP": ref_alp,
                    "BLP": 4000,
                },
                "printed_percents": {"Wähler": "50,0", "ALP": "60,0", "BLP": "40,0"},
                "remarks": [],
            }
        ],
    }


def _make_report_decl(pdf_path: Path, tx_path: Path) -> tuple[ElectionDecl, ElectionSourceDecl]:
    src = ElectionSourceDecl(
        meta=SourceMeta(
            id="src-ltw-1984",
            title="Landtagswahl 1984",
            publisher="Statistisches Landesamt Musterland",
            official_url="https://example.invalid/ltw-1984.pdf",
            retrieved_on=date(2026, 1, 1),
            licence="DL-DE->Zero-2.0",
            sha256=_sha256(pdf_path),
            role="primary",
            channel="transcribed",
        ),
        format="report_transcription",
        file=pdf_path.name,
        transcription=tx_path.name,
    )
    decl = ElectionDecl(
        slug="landtagswahl-1984",
        kind="state",
        election_date=date(1984, 5, 13),
        round=1,
        title=BilingualText(de="Landtagswahl 1984", en="State election 1984"),
        sources=(src,),
    )
    return decl, src


def test_freeze_refs_report_prefix_error_sha_and_csv_error_branches(
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Exercise all four _freeze_refs.py branches named in review_1 Finding 6."""
    _ = sandbox_worker_if_no_bwrap
    pdf = tmp_path / "muster_1984.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%muster\n")
    sha = _sha256(pdf)

    # 1. Report reference table belongs to foreign state 92 -> filtered out by area_key_prefix='91'
    tx_foreign = tmp_path / "foreign_ref.json"
    tx_foreign.write_text(
        json.dumps(_make_report_doc(pdf.name, sha, ref_area_key="920000000000", ref_alp=6000)),
        encoding="utf-8",
    )
    decl, src = _make_report_decl(pdf, tx_foreign)
    el_foreign, _, _ = read_verified_election_source(
        decl,
        src,
        file_path=pdf,
        companion_path=None,
        transcription_path=tx_foreign,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_foreign.references == ()
    assert el_foreign.reference_error is None

    # 2. Report reference table fails arithmetic check -> sets reference_error cleanly
    tx_bad_ref = tmp_path / "bad_ref.json"
    tx_bad_ref.write_text(
        json.dumps(_make_report_doc(pdf.name, sha, ref_area_key="910000000000", ref_alp=5999)),
        encoding="utf-8",
    )
    decl_b, src_b = _make_report_decl(pdf, tx_bad_ref)
    el_bad_ref, _, _ = read_verified_election_source(
        decl_b,
        src_b,
        file_path=pdf,
        companion_path=None,
        transcription_path=tx_bad_ref,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_bad_ref.references == ()
    assert el_bad_ref.reference_error is not None

    # 2b. Report totals branch forwards expected_report_sha256 (wrong SHA -> reference_error)
    tx_ok = tmp_path / "ok_ref.json"
    tx_ok.write_text(
        json.dumps(_make_report_doc(pdf.name, sha, ref_area_key="910000000000", ref_alp=6000)),
        encoding="utf-8",
    )
    decl_ok, src_ok = _make_report_decl(pdf, tx_ok)
    refs_wrong_sha, err_wrong_sha = read_reference_totals_for_source(
        decl_ok,
        src_ok,
        file_path=pdf,
        companion_path=None,
        transcription_path=tx_ok,
        actual_sha="f" * 64,
        ars="910110001001",
        intake_exceptions=(),
        reference_registry=_STATE_REF_REG,
    )
    assert refs_wrong_sha == []
    assert err_wrong_sha is not None and "SHA-256" in err_wrong_sha

    # 3. Coded CSV with broken option sum in a foreign county sets reference_error cleanly
    comp = tmp_path / "comp.xlsx"
    write_minimal_xlsx(
        comp,
        [
            (
                "Feldbezeichnungen",
                [
                    ["Landtagswahl 2022", "", "", "", ""],
                    ["ALP", "BLP", "Einzelbewerber:in", "ALP", "BLP"],
                    ["D1", "D2", "D3", "F1", "F2"],
                ],
            )
        ],
    )
    csv_bad = tmp_path / "bad_foreign.csv"
    csv_bad.write_text(
        "\n".join(
            [
                "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
                "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
                "Waehlende gesamt (B);Briefwaehlende (B2b);"
                "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
                "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2",
                "910110001001;11001001;STIMMBEZIRK;Musterstadt;200;40;100;20;0;100;60;40;0;100;55;45",
                "910120002002;12002001;STIMMBEZIRK;Anderstadt;200;40;100;20;0;100;60;35;0;100;55;45",
            ]
        ),
        encoding="utf-8",
    )
    csv_src = ElectionSourceDecl(
        meta=SourceMeta(
            id="src-csv-2022",
            title="Landtagswahl 2022",
            publisher="Statistisches Landesamt Musterland",
            official_url="https://example.invalid/ltw-2022.csv",
            retrieved_on=date(2026, 1, 1),
            licence="DL-DE->Zero-2.0",
            sha256=_sha256(csv_bad),
            role="primary",
            channel="official",
        ),
        format="wahlen_sh_csv",
        file=csv_bad.name,
        companion=comp.name,
        companion_sha256=_sha256(comp),
        state_prefix="910",
    )
    csv_decl = ElectionDecl(
        slug="landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        round=1,
        title=BilingualText(de="Landtagswahl 2022", en="State election 2022"),
        sources=(csv_src,),
    )
    el_csv, _, _ = read_verified_election_source(
        csv_decl,
        csv_src,
        file_path=csv_bad,
        companion_path=comp,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_csv.references == ()
    assert el_csv.reference_error is not None


def test_finding5_freeze_refuses_foreign_report_sha256_and_missing_transcription_path(
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Finding 5: read_verified_election_source refuses foreign report.sha256 and missing tx path."""
    _ = sandbox_worker_if_no_bwrap
    pdf = tmp_path / "muster_1984.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%muster\n")

    # 1. Foreign report.sha256 inside the transcription (PDF itself matches sources.toml) -> refused
    tx_foreign_sha = tmp_path / "foreign_sha.json"
    tx_foreign_sha.write_text(
        json.dumps(_make_report_doc(pdf.name, "e" * 64, ref_area_key="910000000000", ref_alp=6000)),
        encoding="utf-8",
    )
    decl, src = _make_report_decl(pdf, tx_foreign_sha)
    with pytest.raises(ElectionFileError, match="SHA-256"):
        read_verified_election_source(
            decl,
            src,
            file_path=pdf,
            companion_path=None,
            transcription_path=tx_foreign_sha,
            ars="910110001001",
            party_registry=_PARTY_REG,
            reference_registry=_STATE_REF_REG,
        )

    # 2. Missing transcription_path for format='report_transcription' -> refused by format check
    with pytest.raises(ValueError, match="report_transcription"):
        read_verified_election_source(
            decl,
            src,
            file_path=pdf,
            companion_path=None,
            transcription_path=None,
            ars="910110001001",
            party_registry=_PARTY_REG,
            reference_registry=_STATE_REF_REG,
        )
