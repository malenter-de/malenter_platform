"""Integration tests for state-level reference extraction in ``read_verified_election_source``.

Guards ``freeze.py`` branches for ``state_workbook`` and ``wahlen_sh_csv`` on
invented two-county and single-county files (review_1 Finding 2).
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pytest

from wahlen.freeze import read_verified_election_source
from wahlen.instance import ElectionDecl, ElectionSourceDecl, SourceFormat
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

_WB_HEADERS: list[list[object]] = [
    ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
    [
        "Landesschlüssel",
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte insgesamt",
        "Wahlberechtigte mit Sperrvermerk",
        "Wähler insgesamt",
        "Briefwähler",
        "Ungültige Erststimmen",
        "Gültige Erststimmen",
        "ALP Erststimmen",
        "BLP Erststimmen",
        "Ungültige Zweitstimmen",
        "Gültige Zweitstimmen",
        "ALP Zweitstimmen",
        "BLP Zweitstimmen",
    ],
    ["", "", "", "A", "A2", "B", "B2b", "C", "D", "D1", "D2", "E", "F", "F1", "F2"],
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_decl(
    *,
    slug: str,
    election_date: date,
    fmt: SourceFormat,
    file_path: Path,
    companion_path: Path | None = None,
) -> tuple[ElectionDecl, ElectionSourceDecl]:
    src = ElectionSourceDecl(
        meta=SourceMeta(
            id=f"src-{slug}",
            title=slug,
            publisher="Statistisches Landesamt Musterland",
            official_url="https://example.invalid/ltw",
            retrieved_on=date(2026, 1, 1),
            licence="DL-DE->Zero-2.0",
            sha256=_sha256(file_path),
            role="primary",
            channel="official",
        ),
        format=fmt,
        file=file_path.name,
        companion=None if companion_path is None else companion_path.name,
        companion_sha256=None if companion_path is None else _sha256(companion_path),
        state_prefix="910",
    )
    decl = ElectionDecl(
        slug=slug,
        kind="state",
        election_date=election_date,
        round=1,
        title=BilingualText(de=slug, en=slug),
        sources=(src,),
    )
    return decl, src


def test_read_verified_source_attaches_state_reference_for_workbook_and_csv(
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Both state_workbook and wahlen_sh_csv produce state references via freeze path."""
    # 1. Two-county state_workbook -> state reference attached with summed totals
    wb_path = tmp_path / "ltw_2020.xlsx"
    write_minimal_xlsx(
        wb_path,
        [
            (
                "Tabelle1",
                [
                    *_WB_HEADERS,
                    [
                        "910",
                        "11001001",
                        "Nordstadt",
                        200,
                        40,
                        120,
                        20,
                        2,
                        118,
                        70,
                        48,
                        1,
                        119,
                        68,
                        51,
                    ],
                    [
                        "910",
                        "12002001",
                        "Osthausen",
                        300,
                        50,
                        180,
                        30,
                        3,
                        177,
                        100,
                        77,
                        2,
                        178,
                        95,
                        83,
                    ],
                    # Second state 92 must be filtered out by area_key_prefix="91"
                    [
                        "920",
                        "21001001",
                        "Fremdstadt",
                        400,
                        80,
                        250,
                        40,
                        5,
                        245,
                        140,
                        105,
                        4,
                        246,
                        130,
                        116,
                    ],
                ],
            )
        ],
    )
    decl_wb, src_wb = _make_decl(
        slug="landtagswahl-2020",
        election_date=date(2020, 5, 14),
        fmt="state_workbook",
        file_path=wb_path,
    )
    el_wb, _, _ = read_verified_election_source(
        decl_wb,
        src_wb,
        file_path=wb_path,
        companion_path=None,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_wb.reference_error is None
    assert len(el_wb.references) == 1
    ref_wb = el_wb.references[0]
    assert ref_wb.area.level == "state" and ref_wb.area.key == "910000000000"
    sec_wb = next(c for c in ref_wb.contests if c.contest_kind == "second_vote")
    all_wb = next(b for b in sec_wb.bases if b.basis == "all")
    assert all_wb.entitled == 500
    assert all_wb.valid == 297
    assert [o.votes for o in all_wb.options] == [163, 134]

    # 2. Single-county state_workbook -> omits references cleanly without error
    wb_one = tmp_path / "ltw_one_county.xlsx"
    write_minimal_xlsx(
        wb_one,
        [
            (
                "Tabelle1",
                [
                    *_WB_HEADERS,
                    [
                        "910",
                        "11001001",
                        "Nordstadt",
                        200,
                        40,
                        120,
                        20,
                        2,
                        118,
                        70,
                        48,
                        1,
                        119,
                        68,
                        51,
                    ],
                    [
                        "910",
                        "11002001",
                        "Norddorf",
                        150,
                        30,
                        90,
                        15,
                        1,
                        89,
                        50,
                        39,
                        1,
                        89,
                        48,
                        41,
                    ],
                ],
            )
        ],
    )
    decl_one, src_one = _make_decl(
        slug="landtagswahl-2020-one",
        election_date=date(2020, 5, 14),
        fmt="state_workbook",
        file_path=wb_one,
    )
    el_one, _, _ = read_verified_election_source(
        decl_one,
        src_one,
        file_path=wb_one,
        companion_path=None,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_one.reference_error is None
    assert el_one.references == ()

    # 3. Two-county wahlen_sh_csv + global companion -> state reference attached
    comp_path = tmp_path / "ltw_2022_comp.xlsx"
    write_minimal_xlsx(
        comp_path,
        [
            (
                "Feldbezeichnungen",
                [
                    ["Landtagswahl 2022", "", "", ""],
                    ["ALP", "BLP", "ALP", "BLP"],
                    ["D1", "D2", "F1", "F2"],
                ],
            )
        ],
    )
    csv_path = tmp_path / "ltw_2022.csv"
    csv_path.write_text(
        "\n".join(
            [
                (
                    "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
                    "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
                    "Waehlende gesamt (B);Briefwaehlende (B2b);"
                    "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
                    "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
                ),
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;110;0;1;109;60;49;2;108;58;50",
                "910110001001;11001901;BRIEFWAHLBEZIRK;Nordstadt;0;0;35;35;0;35;20;15;0;35;19;16",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;130;0;2;128;70;58;1;129;69;60",
                "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;45;45;0;45;25;20;0;45;24;21",
                # Second state 92 must be filtered out by area_key_prefix="91"
                "920210001001;21001001;STIMMBEZIRK;Fremdstadt;400;80;240;0;4;236;120;116;3;237;119;118",
            ]
        ),
        encoding="utf-8",
    )
    decl_csv, src_csv = _make_decl(
        slug="landtagswahl-2022",
        election_date=date(2022, 5, 8),
        fmt="wahlen_sh_csv",
        file_path=csv_path,
        companion_path=comp_path,
    )
    el_csv, _, _ = read_verified_election_source(
        decl_csv,
        src_csv,
        file_path=csv_path,
        companion_path=comp_path,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_csv.reference_error is None
    assert len(el_csv.references) == 1
    ref_csv = el_csv.references[0]
    assert ref_csv.area.level == "state" and ref_csv.area.key == "910000000000"
    sec_csv = next(c for c in ref_csv.contests if c.contest_kind == "second_vote")
    all_csv = next(b for b in sec_csv.bases if b.basis == "all")
    assert all_csv.entitled == 450
    assert all_csv.valid == 317
    assert [o.votes for o in all_csv.options] == [170, 147]

    # 4. Broken option sum in another municipality of state_workbook surfaces reference_error
    wb_bad = tmp_path / "ltw_2020_bad_ref.xlsx"
    write_minimal_xlsx(
        wb_bad,
        [
            (
                "Tabelle1",
                [
                    *_WB_HEADERS,
                    [
                        "910",
                        "11001001",
                        "Nordstadt",
                        200,
                        40,
                        120,
                        20,
                        2,
                        118,
                        70,
                        48,
                        1,
                        119,
                        68,
                        51,
                    ],
                    # Broken second_vote option sum (90 + 80 = 170 != 178) in another county
                    [
                        "910",
                        "12002001",
                        "Osthausen",
                        300,
                        50,
                        180,
                        30,
                        3,
                        177,
                        100,
                        77,
                        2,
                        178,
                        90,
                        80,
                    ],
                ],
            )
        ],
    )
    decl_bad, src_bad = _make_decl(
        slug="landtagswahl-2020-bad",
        election_date=date(2020, 5, 14),
        fmt="state_workbook",
        file_path=wb_bad,
    )
    el_bad, _, _ = read_verified_election_source(
        decl_bad,
        src_bad,
        file_path=wb_bad,
        companion_path=None,
        ars="910110001001",
        party_registry=_PARTY_REG,
        reference_registry=_STATE_REF_REG,
    )
    assert el_bad.references == ()
    assert el_bad.reference_error is not None
    assert "Option votes sum" in el_bad.reference_error
