"""Unit tests for ``wahlen`` loader source resolution, CLI and invented municipality scenarios."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.config import DATABASE_URL_ENV
from malenter.freeze import ContractValidator
from malenter.instance import InstanceConfigError
from malenter.load import LoadError
from wahlen.aggregate import is_leading_contest
from wahlen.answers import prepare_wahlen_data
from wahlen.cli import _build_parser
from wahlen.cli import main as wahlen_main
from wahlen.db_read import read_election_inputs_from_db
from wahlen.freeze import default_release_meta, freeze_prepared_data
from wahlen.load import load_election_input
from wahlen.load_source import (
    default_reader_label,
    load_publisher_source,
    resolve_election_file,
    resolve_election_file_all,
)
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

pytestmark = pytest.mark.unit


def test_invented_lower_saxony_municipality_covers_all_five_scenarios_and_validates(
    tmp_path: Path,
    invented_municipality: Any,
    wahlen_validator: ContractValidator,
) -> None:
    """Req. 8: shared postal district, merged ballot box, run-off, referendum and split village."""
    bundle = invented_municipality
    ni_ars = bundle.ars
    release = default_release_meta(bundle.cfg)
    data = prepare_wahlen_data(
        release=release,
        area=bundle.cfg.area,
        elections=bundle.all_combined_inputs(),
        places_config=bundle.cfg.places,
        party_registry=bundle.cfg.parties,
        gaps=bundle.cfg.gaps,
        accepted_checks=bundle.cfg.accepted_checks,
    )
    out_dir = tmp_path / "frozen"
    written = freeze_prepared_data(data, out_dir)
    assert written

    base = out_dir / "v1" / "elections" / ni_ars

    # 1 & 2: Federal 2025 has shared postal district + merged ballot box + split village Norddorf.
    btw25 = json.loads(
        (base / "elections" / "bundestagswahl-2025.json").read_text(encoding="utf-8")
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{ni_ars}/elections/bundestagswahl-2025", btw25
    )
    norddorf_25 = next(p for p in btw25["places"] if p["slug"] == "norddorf")
    assert norddorf_25["unit_numbers"] == ["001", "002"]
    assert btw25["result"][0]["turnout"]["basis"] == "without_postal"
    assert btw25["result"][0]["turnout"]["turnout_percent"] is None
    assert any(
        c["name"] == "second_source" and c.get("status") == "not_compared" for c in btw25["checks"]
    )

    # 3: Run-off (round 1 and round 2) + Süddorf break between rounds.
    r1 = json.loads(
        (base / "elections" / "buergermeisterwahl-2024.json").read_text(encoding="utf-8")
    )
    r2 = json.loads(
        (base / "elections" / "buergermeisterwahl-2024-stichwahl.json").read_text(encoding="utf-8")
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{ni_ars}/elections/buergermeisterwahl-2024", r1
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{ni_ars}/elections/buergermeisterwahl-2024-stichwahl", r2
    )
    assert r1["election"]["round"] == 1
    assert r2["election"]["round"] == 2
    assert r2["previous"] == "buergermeisterwahl-2024"

    # 4: Municipal referendum carries its ballot question, Ja/Nein answers and passing second_source.
    ref = json.loads(
        (base / "elections" / "buergerentscheid-2024.json").read_text(encoding="utf-8")
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{ni_ars}/elections/buergerentscheid-2024", ref
    )
    assert ref["result"][0]["kind"] == "question"
    assert ref["result"][0]["question"] == "Soll das Freibad Musterhausen saniert werden?"
    assert {o["printed_name"] for o in ref["result"][0]["options"]} == {"Ja", "Nein"}
    assert any(c["name"] == "second_source" and c["passed"] is True for c in ref["checks"])

    # 5: Municipal council carries 3 votes_per_voter and official seats (regular=19, total=21).
    grw = json.loads(
        (base / "elections" / "gemeinderatswahl-2021.json").read_text(encoding="utf-8")
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{ni_ars}/elections/gemeinderatswahl-2021", grw
    )
    assert grw["result"][0]["votes_per_voter"] == 3
    assert grw["seats"]["regular"] == 19
    assert grw["seats"]["total"] == 21
    assert grw["seats"]["majority"] == 11


def test_load_publisher_source_and_resolve_election_file(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Publisher source resolution matches archive-relative paths and companion workbooks."""
    bundle = invented_municipality

    # Resolve by filename stem or declared id.
    src_by_stem = load_publisher_source(bundle.instance_dir, "wahlen_niedersachsen")
    assert src_by_stem.id == "wahlen_niedersachsen"
    assert src_by_stem.archive == "niedersachsen"

    # Reject a source belonging to another dataset.
    other_toml = bundle.instance_dir / "sources" / "other.toml"
    other_toml.write_text(
        'id = "other"\ndataset = "bevoelkerung"\ntitle = "Other"\n'
        'publisher = "Pub"\naddress = "https://example.invalid"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="bevoelkerung"):
        load_publisher_source(bundle.instance_dir, "other")

    # Match archive-relative file path cleanly.
    arch_file = tmp_path / "arch" / "bundestag-2025" / "btw25_wbz.zip"
    arch_file.parent.mkdir(parents=True)
    arch_file.write_bytes(b"zip")
    resolved = resolve_election_file(bundle.cfg, src_by_stem, arch_file)
    assert resolved.election_decl.slug == "bundestagswahl-2025"
    assert resolved.source_decl.meta.id == "ni-btw-2025"
    assert resolved.companion_path is None

    # Unknown file raises LoadError naming the path and sources.toml.
    unknown = tmp_path / "arch" / "unknown.zip"
    unknown.write_bytes(b"zip")
    with pytest.raises(LoadError, match=r"unknown\.zip"):
        resolve_election_file(bundle.cfg, src_by_stem, unknown)

    # Unexpected --companion raises LoadError.
    extra_comp = tmp_path / "arch" / "comp.xlsx"
    extra_comp.write_bytes(b"xlsx")
    with pytest.raises(LoadError, match="--companion"):
        resolve_election_file(bundle.cfg, src_by_stem, arch_file, companion=extra_comp)

    assert default_reader_label("federal_zip").startswith("federal_zip ")


def test_resolve_election_file_finds_companion_workbook_automatically(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """Coded CSV declarations resolve their companion workbook without duplicating paths."""
    inst = tmp_path / "instances" / "coded"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'state = "SH"\n[area]\nars = "{helpers.invented_ars}"\nname = "Coded"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_sh.toml").write_text(
        'id = "wahlen_sh"\ndataset = "wahlen"\ntitle = "SH"\n'
        'publisher = "Statistik Nord"\naddress = "https://example.invalid"\n'
        '[load]\narchive = "wahlen_sh"\norder = 100\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[unresolved]]\nelection = "landtagswahl-2022"\nreason = { de = "Test.", en = "Test." }\n',
        encoding="utf-8",
    )
    sha_a = "a" * 64
    sha_b = "b" * 64
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "landtagswahl-2022"
kind = "state"
date = 2022-05-08
round = 1
title = {{ de = "Landtagswahl 2022", en = "State election 2022" }}

[[election.source]]
id = "wsh-ltw-2022"
archive = "wahlen_sh"
format = "wahlen_sh_csv"
file = "landtag-2022/ergebnis-download.csv"
companion = "landtag-2022/Feldbezeichnungen.xlsx"
companion_sha256 = "{sha_b}"
publisher = "Statistik Nord"
title = "LTW 2022"
official_url = "https://example.invalid/ltw.csv"
sha256 = "{sha_a}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    from wahlen.instance import load_elections_instance

    cfg = load_elections_instance(inst)
    pub = load_publisher_source(inst, "wahlen_sh")

    csv_path = tmp_path / "wsh_root" / "landtag-2022" / "ergebnis-download.csv"
    comp_path = tmp_path / "wsh_root" / "landtag-2022" / "Feldbezeichnungen.xlsx"
    csv_path.parent.mkdir(parents=True)
    csv_path.write_text("x\n", encoding="utf-8")

    # Missing companion fails loudly before reading.
    with pytest.raises(LoadError, match="Feldbezeichnungen"):
        resolve_election_file(cfg, pub, csv_path)

    comp_path.write_bytes(b"xlsx")
    resolved = resolve_election_file(cfg, pub, csv_path)
    assert resolved.companion_path == comp_path


def test_cli_load_and_release_argument_parsing_and_missing_db_url(
    tmp_path: Path,
    invented_municipality: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI parses load and release flags cleanly and reports missing MALENTER_DATABASE_URL."""
    parser = _build_parser()
    parsed = parser.parse_args(
        [
            "load",
            "--instance",
            "instances/malente",
            "--source",
            "wahlen_bundeswahlleiterin",
            "--fetched-at",
            "2026-12-25",
            "btw25_wbz.zip",
        ]
    )
    assert parsed.command == "load"
    assert parsed.source == "wahlen_bundeswahlleiterin"
    assert parsed.fetched_at == "2026-12-25"
    assert parsed.files == [Path("btw25_wbz.zip")]

    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    bundle = invented_municipality
    rc = wahlen_main(
        [
            "load",
            "--instance",
            str(bundle.instance_dir),
            "--source",
            "wahlen_niedersachsen",
            "--fetched-at",
            "2026-12-25",
            "btw25_wbz.zip",
        ]
    )
    assert rc == 1
    assert DATABASE_URL_ENV in capsys.readouterr().err
    parsed_rel = parser.parse_args(
        [
            "release",
            "--instance",
            str(bundle.instance_dir),
            "--out",
            str(tmp_path / "out"),
            "--released-by",
            "Tester",
        ]
    )
    assert parsed_rel.command == "release"
    assert Path(parsed_rel.instance) == bundle.instance_dir
    assert Path(parsed_rel.out) == tmp_path / "out"
    assert parsed_rel.released_by == "Tester"
    rc_rel = wahlen_main(
        [
            "release",
            "--instance",
            str(bundle.instance_dir),
            "--out",
            str(tmp_path / "out"),
            "--released-by",
            "Tester",
        ]
    )
    assert rc_rel == 1
    assert DATABASE_URL_ENV in capsys.readouterr().err
    assert sys.executable  # keep import clean


def test_l2_two_question_referendum_has_single_leading_contest_and_loads(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L2: a two-question referendum marks only the first question as leading and loads cleanly."""
    bundle = invented_municipality
    decl = next(
        s
        for e in bundle.cfg.elections
        if e.slug == "buergerentscheid-2024"
        for s in e.sources
        if s.meta.role == "primary"
    )
    c1 = ContestRow(
        kind="question",
        position=1,
        question="Frage 1: Soll das Freibad saniert werden?",
        options=(
            OptionRow(1, "answer", "Ja", "Ja", "Q1 Ja"),
            OptionRow(2, "answer", "Nein", "Nein", "Q1 Nein"),
        ),
    )
    c2 = ContestRow(
        kind="question",
        position=2,
        question="Frage 2: Soll der Eintritt stabil bleiben?",
        options=(
            OptionRow(1, "answer", "Ja", "Ja", "Q2 Ja"),
            OptionRow(2, "answer", "Nein", "Nein", "Q2 Nein"),
        ),
    )
    contests = (c1, c2)
    leading = [is_leading_contest(c, contests) for c in contests]
    assert leading == [True, False]

    two_q = ElectionInput(
        slug="buergerentscheid-2024",
        kind="municipal_referendum",
        election_date=date(2024, 10, 6),
        round=1,
        title=BilingualText("Bürgerentscheid 2024", "Municipal referendum 2024"),
        result_status="final",
        contests=contests,
        units=(
            UnitRow(
                area_key=bundle.ars,
                number="001",
                printed_name="Norddorf Schule",
                kind="ballot_box",
                postal_mode="included",
                source_ref="row 1",
                contests=(
                    UnitContestRow(
                        "question",
                        1,
                        TurnoutRow(entitled=100, voters=60, invalid=0, valid=60),
                        (VoteRow(1, 40), VoteRow(2, 20)),
                    ),
                    UnitContestRow(
                        "question",
                        2,
                        TurnoutRow(entitled=100, voters=60, invalid=0, valid=60),
                        (VoteRow(1, 35), VoteRow(2, 25)),
                    ),
                ),
            ),
            UnitRow(
                area_key=bundle.ars,
                number="002",
                printed_name="Norddorf Feuerwehr",
                kind="ballot_box",
                postal_mode="included",
                source_ref="row 2",
                contests=(
                    UnitContestRow(
                        "question",
                        1,
                        TurnoutRow(entitled=80, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 25), VoteRow(2, 15)),
                    ),
                    UnitContestRow(
                        "question",
                        2,
                        TurnoutRow(entitled=80, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 20), VoteRow(2, 20)),
                    ),
                ),
            ),
            UnitRow(
                area_key=bundle.ars,
                number="003",
                printed_name="Süddorf Hof",
                kind="ballot_box",
                postal_mode="included",
                source_ref="row 3",
                contests=(
                    UnitContestRow(
                        "question",
                        1,
                        TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                        (VoteRow(1, 25), VoteRow(2, 25)),
                    ),
                    UnitContestRow(
                        "question",
                        2,
                        TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                        (VoteRow(1, 30), VoteRow(2, 20)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(decl.meta,),
    )

    conn = fake_wahlen_conn_factory()
    res = load_election_input(
        conn,
        two_q,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=decl,
        filename="two_q.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=512,
        fetched_at="2026-12-25",
    )
    assert res.action == "inserted"
    assert sum(1 for c in conn.contests if c["leads"]) == 1
    assert read_election_inputs_from_db(conn, ars=bundle.ars) == (two_q,)


def test_finding5_resolve_election_file_all_refuses_ambiguous_non_report_formats(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Finding 5: resolve_election_file_all refuses duplicate filenames unless all are report_transcription."""
    from dataclasses import replace

    bundle = invented_municipality
    src_by_stem = load_publisher_source(bundle.instance_dir, "wahlen_niedersachsen")

    # 1. Two non-report_transcription declarations sharing one file -> LoadError
    first = bundle.cfg.elections[0]
    dup_decl = replace(
        first,
        slug=f"{first.slug}-dup",
        sources=(
            replace(
                first.sources[0],
                meta=replace(first.sources[0].meta, id=f"{first.sources[0].meta.id}-dup"),
            ),
        ),
    )
    cfg_dup_non_tx = replace(bundle.cfg, elections=(first, dup_decl))
    dup_file = tmp_path / first.sources[0].file
    dup_file.parent.mkdir(parents=True, exist_ok=True)
    dup_file.write_bytes(b"zip")
    with pytest.raises(LoadError, match="multiple declarations"):
        resolve_election_file_all(cfg_dup_non_tx, src_by_stem, dup_file)

    # 2. Two report_transcription declarations sharing one PDF -> allowed by resolve_election_file_all
    tx1 = replace(
        first,
        slug="kreiswahl-1986",
        sources=(
            replace(
                first.sources[0],
                format="report_transcription",
                file="shared_report.pdf",
                companion=None,
                transcription="transcriptions/kw.json",
                meta=replace(first.sources[0].meta, id="tx-kw"),
            ),
        ),
    )
    tx2 = replace(
        first,
        slug="gemeindewahl-1986",
        sources=(
            replace(
                first.sources[0],
                format="report_transcription",
                file="shared_report.pdf",
                companion=None,
                transcription="transcriptions/gw.json",
                meta=replace(first.sources[0].meta, id="tx-gw"),
            ),
        ),
    )
    cfg_two_tx = replace(bundle.cfg, elections=(tx1, tx2))
    pdf_file = tmp_path / "shared_report.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    matched = resolve_election_file_all(cfg_two_tx, src_by_stem, pdf_file)
    assert [m.source_decl.meta.id for m in matched] == ["tx-kw", "tx-gw"]
    with pytest.raises(LoadError, match="multiple declarations"):
        resolve_election_file(cfg_two_tx, src_by_stem, pdf_file)
