"""PostgreSQL system tests for ``wahlen`` round-trip, NULL preservation and CLI load.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostGIS database under ``just test-db`` and in the GitHub
``full`` job.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest

from malenter import db
from malenter.areas import build_local_key, build_unit_key, find_area
from malenter.config import DATABASE_URL_ENV
from wahlen.answers import prepare_wahlen_data
from wahlen.cli import main as wahlen_main
from wahlen.db_read import freeze_from_db, read_election_inputs_from_db
from wahlen.freeze import default_release_meta, freeze_instance, freeze_prepared_data
from wahlen.load import load_election_input
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    SeatGroupRow,
    SeatsRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

pytestmark = pytest.mark.system


def _decl_for(bundle_cfg: Any, source_id: str) -> Any:
    for decl in bundle_cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


@pytest.mark.timeout(60)
def test_db_invented_municipality_roundtrip_equals_file_freeze_byte_for_byte(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2, 5, 8: all 5 invented-municipality scenarios round-trip through Postgres identically."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    ni_ars = bundle.ars

    with psycopg.connect(database_url) as conn:
        loads = [
            (bundle.federal_primary, "ni-btw-2025", "btw25_wbz.zip"),
            (bundle.federal_second, "ni-btw-2025-second", "btw25_second.xlsx"),
            (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx"),
            (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx"),
            (bundle.referendum_primary, "ni-be-2024", "be24.xlsx"),
            (bundle.referendum_second, "ni-be-2024-second", "be24_second.xlsx"),
            (bundle.council, "ni-grw-2021", "grw21.xlsx"),
        ]
        for inp, sid, fname in loads:
            src_decl = _decl_for(bundle.cfg, sid)
            res = load_election_input(
                conn,
                inp,
                cfg=bundle.cfg,
                publisher_source=bundle.publisher_source,
                source_decl=src_decl,
                filename=fname,
                sha256=src_decl.meta.sha256,
                file_bytes=2048,
                fetched_at="2026-12-25",
            )
            assert res.action == "inserted"

        with conn.cursor() as cur:
            muni = find_area(cur, key_scheme="ars", key=ni_ars)
            assert muni is not None and muni.level == "municipality"

            norddorf = find_area(cur, key_scheme="local", key=build_local_key(ni_ars, "norddorf"))
            assert norddorf is not None and norddorf.level == "locality"
            assert norddorf.valid_from is None and norddorf.valid_to is None

            unit_key = build_unit_key(ni_ars, "bundestagswahl-2025", "polling", "001")
            u001 = find_area(cur, key_scheme="unit", key=unit_key, on_date=date(2025, 2, 23))
            assert u001 is not None and u001.level == "polling_district"
            assert u001.valid_from == date(2025, 2, 23) and u001.valid_to == date(2025, 2, 23)

            postal_key = build_unit_key(ni_ars, "bundestagswahl-2025", "postal", "9001")
            p9001 = find_area(cur, key_scheme="unit", key=postal_key, on_date=date(2025, 2, 23))
            assert p9001 is not None and p9001.level == "postal_district"

            rel_count = cur.execute(
                "SELECT count(*) FROM core.area_relation "
                "WHERE parent_id = %s AND hierarchy = 'administrative'",
                (muni.id,),
            ).fetchone()
            assert rel_count is not None and int(rel_count[0]) >= 6

            runoff_link = cur.execute(
                """
                SELECT e2.slug, e1.slug
                FROM wahlen.election e2
                JOIN wahlen.election e1 ON e1.id = e2.runs_after_id
                WHERE e2.slug = 'buergermeisterwahl-2024-stichwahl'
                """
            ).fetchone()
            assert runoff_link == ("buergermeisterwahl-2024-stichwahl", "buergermeisterwahl-2024")

            pu_break = cur.execute(
                """
                SELECT pu.comparable, pu.break_reason_de, pu.break_reason_en
                FROM wahlen.place_unit pu
                JOIN wahlen.place p ON p.id = pu.place_id
                JOIN wahlen.unit u ON u.id = pu.unit_id
                JOIN wahlen.load l ON l.id = u.load_id
                JOIN wahlen.election e ON e.id = l.election_id
                WHERE e.slug = 'buergermeisterwahl-2024-stichwahl' AND p.slug = 'sueddorf'
                """
            ).fetchone()
            assert pu_break is not None and pu_break[0] is False and pu_break[1] and pu_break[2]

        out_db = tmp_path / "out_db"
        out_direct = tmp_path / "out_direct"
        written_db = freeze_from_db(
            conn, bundle.instance_dir, out_db, catalogue_dir=bundle.catalogue_dir
        )

        release = default_release_meta(bundle.cfg)
        direct_data = prepare_wahlen_data(
            release=release,
            area=bundle.cfg.area,
            elections=bundle.all_combined_inputs(),
            places_config=bundle.cfg.places,
            party_registry=bundle.cfg.parties,
            gaps=bundle.cfg.gaps,
            accepted_checks=bundle.cfg.accepted_checks,
        )
        written_direct = freeze_prepared_data(direct_data, out_direct)

        assert [p.relative_to(out_db) for p in written_db] == [
            p.relative_to(out_direct) for p in written_direct
        ]
        for p_db, p_dir in zip(written_db, written_direct, strict=True):
            assert p_db.read_bytes() == p_dir.read_bytes(), str(p_db.relative_to(out_db))


@pytest.mark.timeout(60)
def test_db_all_nullable_fields_stay_null_and_printed_share_verbatim(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """Req. 5 (L1, L6, L9): all nullable fields stay NULL, printed_share verbatim, seats-only round-trips."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    ni_ars = bundle.ars
    grw_decl = _decl_for(bundle.cfg, "ni-grw-2021")
    decl_no_lic = replace(grw_decl, meta=replace(grw_decl.meta, licence=None))

    null_election = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="unstated",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                votes_per_voter=None,
                question=None,
                options=(
                    OptionRow(1, "list", "CDU", None, "CDU %"),
                    OptionRow(2, "list", "SPD", None, "SPD %"),
                ),
            ),
        ),
        units=(),
        printed_totals=(
            UnitRow(
                area_key=ni_ars,
                number="",
                printed_name=None,
                kind="total",
                postal_mode=None,
                source_ref="share.xlsx:row 1",
                election_kind=None,
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(),
                        votes=(
                            VoteRow(option_position=1, votes=None, printed_share="12.5"),
                            VoteRow(option_position=2, votes=None, printed_share="34.567"),
                        ),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(decl_no_lic.meta,),
    )

    with psycopg.connect(database_url) as conn:
        load_election_input(
            conn,
            null_election,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=decl_no_lic,
            filename="share.xlsx",
            sha256=decl_no_lic.meta.sha256,
            file_bytes=512,
            fetched_at="2026-12-25",
        )
        loaded = read_election_inputs_from_db(conn, ars=ni_ars)
        assert loaded == (null_election,)

        # Seats-only reading (no units) writes wahlen.seat with unit_id=NULL and round-trips.
        seats_only = ElectionInput(
            slug="buergerentscheid-2024",
            kind="municipal_referendum",
            election_date=date(2024, 6, 9),
            round=1,
            title=BilingualText("Sitzverteilung", "Seat allocation"),
            result_status="final",
            contests=(
                ContestRow(
                    kind="single",
                    position=1,
                    votes_per_voter=1,
                    options=(
                        OptionRow(1, "list", "CDU", "CDU", "CDU"),
                        OptionRow(2, "list", "SPD", "SPD", "SPD"),
                    ),
                ),
            ),
            units=(),
            printed_totals=(),
            notes=(),
            sources=(_decl_for(bundle.cfg, "ni-be-2024").meta,),
            seats=SeatsRow(
                total=17,
                majority=9,
                regular=15,
                groups=(
                    SeatGroupRow("CDU", "cdu", 10, direct_seats=None, women=4, men=6),
                    SeatGroupRow("SPD", "spd", 7, direct_seats=2, women=None, men=None),
                ),
            ),
        )
        be_decl = _decl_for(bundle.cfg, "ni-be-2024")
        load_election_input(
            conn,
            seats_only,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=be_decl,
            filename="seats_only.xlsx",
            sha256=be_decl.meta.sha256,
            file_bytes=512,
            fetched_at="2026-12-25",
        )
        loaded_seats = read_election_inputs_from_db(
            conn, ars=ni_ars, election_slugs=("buergerentscheid-2024",)
        )
        assert loaded_seats == (seats_only,)


@pytest.mark.timeout(60)
def test_db_absent_option_distinct_from_zero_votes_and_negative_note(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """Req. 5: absent option has no vote row while 0-vote option has a row; negative vote links note."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    ni_ars = bundle.ars
    src_decl = _decl_for(bundle.cfg, "ni-btw-2025")

    with psycopg.connect(database_url) as conn:
        load_election_input(
            conn,
            bundle.federal_primary,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=src_decl,
            filename="btw25_wbz.zip",
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        inputs = read_election_inputs_from_db(conn, ars=ni_ars)
        assert len(inputs) == 1
        u001 = next(u for u in inputs[0].units if u.number == "001")
        u003 = next(u for u in inputs[0].units if u.number == "003")
        p9001 = next(u for u in inputs[0].units if u.number == "9001")

        assert u001.contests[0].turnout.voters_postal is None
        assert u003.contests[0].turnout.entitled_added is None
        assert p9001.contests[0].turnout.entitled is None
        assert p9001.contests[0].turnout.voters_postal == 180

        u001_votes = {v.option_position: v.votes for v in u001.contests[0].votes}
        assert u001_votes == {1: 0, 2: 0, 3: 0}
        assert 4 not in u001_votes

        neg_election = ElectionInput(
            slug="buergerentscheid-2024",
            kind="municipal_referendum",
            election_date=date(2024, 6, 9),
            round=1,
            title=BilingualText("Bürgerentscheid 2024", "Referendum 2024"),
            result_status="final",
            contests=(
                ContestRow(
                    "question",
                    1,
                    (
                        OptionRow(1, "answer", "Ja", "Ja", "Ja"),
                        OptionRow(2, "answer", "Nein", "Nein", "Nein"),
                    ),
                    question="Frage?",
                ),
            ),
            units=(
                UnitRow(
                    ni_ars,
                    "001",
                    "Norddorf Nord",
                    "ballot_box",
                    "included",
                    "neg.csv:line 2",
                    (
                        UnitContestRow(
                            "question",
                            1,
                            TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                            (VoteRow(1, votes=51), VoteRow(2, votes=-1)),
                        ),
                    ),
                ),
                UnitRow(
                    ni_ars,
                    "002",
                    "Norddorf Süd",
                    "ballot_box",
                    "included",
                    "neg.csv:line 3",
                    (
                        UnitContestRow(
                            "question",
                            1,
                            TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                            (VoteRow(1, votes=30), VoteRow(2, votes=20)),
                        ),
                    ),
                ),
                UnitRow(
                    ni_ars,
                    "003",
                    "Süddorf",
                    "ballot_box",
                    "included",
                    "neg.csv:line 4",
                    (
                        UnitContestRow(
                            "question",
                            1,
                            TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                            (VoteRow(1, votes=25), VoteRow(2, votes=25)),
                        ),
                    ),
                ),
            ),
            printed_totals=(),
            notes=(NoteRow("negative_vote_count", "Source prints -1 for Nein.", "neg.csv:line 2"),),
            sources=(bundle.referendum_primary.sources[0],),
        )
        ref_decl = _decl_for(bundle.cfg, "ni-be-2024")
        res_neg = load_election_input(
            conn,
            neg_election,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=ref_decl,
            filename="neg.csv",
            sha256=ref_decl.meta.sha256,
            file_bytes=512,
            fetched_at="2026-12-25",
        )
        linked = conn.execute(
            "SELECT v.votes, n.code FROM wahlen.vote v JOIN wahlen.note n ON n.id = v.negative_note_id "
            "WHERE n.load_id = %s",
            (res_neg.load_id,),
        ).fetchall()
        assert linked == [(-1, "negative_vote_count")]


@pytest.mark.timeout(60)
def test_db_cli_load_end_to_end_equals_file_freeze(
    database_url: str,
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """End-to-end ``python -m wahlen load`` loads a real federal ZIP and freezes identically."""
    _ = sandbox_worker_if_no_bwrap
    db.upgrade(database_url, "head")

    arch_dir = tmp_path / "arch"
    zip_path = arch_dir / "bundestag-2025" / "btw25_wbz.zip"
    csv_text = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
        "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen\n"
        "53;03;1;59;0016;016;001;0;200;160;40;0;120;5;1;119;60;59;2;118;65;53\n"
        "53;03;1;59;0016;016;002;0;150;120;30;0;90;4;0;90;45;45;1;89;49;40\n"
        "53;03;1;59;0016;016;901;5;0;0;0;0;65;65;1;64;32;32;1;64;34;30\n"
    )
    digest = helpers.write_federal_zip(
        zip_path, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text
    )

    inst = tmp_path / "inst"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'state = "NI"\n[area]\nars = "{helpers.invented_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_bwl.toml").write_text(
        'id = "wahlen_bwl"\ndataset = "wahlen"\ntitle = "BTW"\n'
        'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid"\n'
        '[load]\narchive = "bwl"\norder = 80\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "norddorf"\nname = "Norddorf"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001", "002"]\n'
        'evidence = { de = "Register.", en = "Register." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\ndate = 2025-02-23\nround = 1\n'
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n\n'
        '[[election.source]]\nid = "bwl-btw-2025"\narchive = "bwl"\nformat = "federal_zip"\n'
        'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n'
        'title = "Bundestagswahl 2025"\nofficial_url = "https://example.invalid/btw25_wbz.zip"\n'
        f'sha256 = "{digest}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    (inst / "elections" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", '
        'en = "Synthetic test archive without nationwide districts." }\n',
        encoding="utf-8",
    )

    monkeypatch.setenv(DATABASE_URL_ENV, database_url)
    rc = wahlen_main(
        [
            "load",
            "--instance",
            str(inst),
            "--catalogue",
            str(empty_catalogue),
            "--source",
            "wahlen_bwl",
            "--fetched-at",
            "2026-12-25",
            str(zip_path),
        ]
    )
    assert rc == 0

    out_files = tmp_path / "out_files"
    out_db = tmp_path / "out_db"
    w_files = freeze_instance(inst, {"bwl": arch_dir}, out_files, catalogue_dir=empty_catalogue)
    with psycopg.connect(database_url) as conn:
        w_db = freeze_from_db(conn, inst, out_db, catalogue_dir=empty_catalogue)

    assert [p.relative_to(out_db) for p in w_db] == [p.relative_to(out_files) for p in w_files]
    for p_db, p_f in zip(w_db, w_files, strict=True):
        assert p_db.read_bytes() == p_f.read_bytes()


@pytest.mark.timeout(60)
def test_db_roundtrip_preserves_structured_note_and_reference_note_fields(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """PostgreSQL load and read-back preserve partner_area, partner_number, amount and contest."""
    from wahlen.checks import AcceptedCheck
    from wahlen.references import (
        ReferenceAreaDef,
        ReferenceBasisInput,
        ReferenceContestInput,
        ReferenceOptionInput,
        ReferenceTotalInput,
    )

    db.upgrade(database_url, "head")
    bundle = invented_municipality
    cfg = replace(
        bundle.cfg,
        accepted_checks=(
            *bundle.cfg.accepted_checks,
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Synthetischer Test.", en="Synthetic test."),
            ),
        ),
    )
    src_decl = _decl_for(cfg, "ni-btw-2025")
    expected_notes = (
        NoteRow("merged_ballot_box", "prose", "btw25.csv:line 2", bundle.ars, "002"),
        NoteRow("votes_sum_mismatch", "prose", "btw25.csv:line 3", amount=-3, contest="first_vote"),
    )
    expected_ref_notes = (
        NoteRow(
            "ballots_voters_mismatch",
            "ref prose",
            "btw25.csv:line 99",
            amount=-80,
            contest="first_vote",
        ),
        NoteRow("municipality_level_mixed_postal", "ref prose", "btw25.csv", contest="first_vote"),
    )
    basis = ReferenceBasisInput(
        basis="all",
        districts=2,
        entitled=300,
        entitled_with_card=50,
        voters=200,
        voters_with_card=40,
        invalid=2,
        valid=198,
        options=(
            ReferenceOptionInput(1, "CDU", "CDU", "list", 100),
            ReferenceOptionInput(2, "SPD", "SPD", "list", 98),
        ),
    )
    ref_in = ReferenceTotalInput(
        area=ReferenceAreaDef(
            level="country", key="000000000000", name=bundle.federal_primary.title
        ),
        election_kind=bundle.federal_primary.kind,
        election_date=bundle.federal_primary.election_date,
        round=bundle.federal_primary.round,
        source_key=src_decl.meta.id,
        sha256=src_decl.meta.sha256,
        result_status=bundle.federal_primary.result_status,
        contests=(ReferenceContestInput("first_vote", 1, (basis,)),),
        notes=expected_ref_notes,
        reader="federal_zip_totals 0.1.0",
        filename="btw25_wbz.zip",
    )
    inp = replace(
        bundle.federal_primary,
        notes=(*bundle.federal_primary.notes, *expected_notes),
        references=(ref_in,),
    )
    with psycopg.connect(database_url) as conn:
        res = load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=bundle.publisher_source,
            source_decl=src_decl,
            filename="btw25_wbz.zip",
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        assert res.action == "inserted"
        got = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert len(got) == 1 and got[0].notes == inp.notes
    assert len(got[0].references) == 1 and got[0].references[0].notes == expected_ref_notes
