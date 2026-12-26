"""PostgreSQL system tests for ``wahlen`` transactional release into ``published.wahlen_*``.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostGIS database under ``just test-db`` and in the GitHub
``full`` job.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest

from malenter import db
from malenter.config import DATABASE_URL_ENV
from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from malenter.pipeline import _RELEASE_LABEL_RE
from malenter.register import register_datasets
from malenter.release import ReleaseError
from wahlen._release_spec import RELEASE_EXPORTS
from wahlen.answers import prepare_wahlen_data
from wahlen.cli import main as wahlen_main
from wahlen.freeze import freeze_prepared_data
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    ReleaseMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.release import release

pytestmark = pytest.mark.system

PUBLISHED_WAHLEN_TABLES = (
    "wahlen_election",
    "wahlen_option",
    "wahlen_place",
    "wahlen_unit",
    "wahlen_turnout",
    "wahlen_vote",
    "wahlen_seat",
    "wahlen_gap",
    "wahlen_date",
    "wahlen_council",
    "wahlen_source",
    "wahlen_check",
)


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _prepare_and_load_musterhausen(
    conn: psycopg.Connection[Any],
    bundle: Any,
) -> tuple[Any, tuple[Any, ...]]:
    elections_dir = bundle.instance_dir / "elections"
    (elections_dir / "gaps.toml").write_text(
        '[[gap]]\nkind = "european"\nfrom = 2019-05-26\nto = 2019-05-26\n'
        'missing = "everything"\n'
        'note = { de = "Europawahl 2019 fehlt im DB-Test.", en = "2019 European election missing in DB test." }\n',
        encoding="utf-8",
    )
    (elections_dir / "coming.toml").write_text(
        """
[[coming]]
kind = "federal"
certainty = "fixed"
date = 2025-02-23
title = { de = "Vergangene Wahl", en = "Past election" }
when = { de = "Sonntag, 23. Februar 2025", en = "Sunday, 23 February 2025" }
source_url = "https://example.invalid/ni/past"
checked_on = 2026-12-25

[[coming]]
kind = "state"
certainty = "fixed"
date = 2027-10-10
title = { de = "Landtagswahl Niedersachsen", en = "Lower Saxony state election" }
when = { de = "Sonntag, 10. Oktober 2027", en = "Sunday, 10 October 2027" }
source_url = "https://example.invalid/ni/dates"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )

    members: list[str] = []
    idx = 0
    for grp, count in (("CDU", 10), ("SPD", 7), ("BLM", 4)):
        for n in range(1, count + 1):
            idx += 1
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                + ('role = { de = "Ratsvorsitzende", en = "Council chair" }\n' if idx == 1 else "")
                + "since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )
    (elections_dir / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        + "\n".join(members),
        encoding="utf-8",
    )

    sources_toml = elections_dir / "sources.toml"
    raw_sources = sources_toml.read_text(encoding="utf-8")
    sources_toml.write_text(
        raw_sources.replace(
            'id = "ni-btw-2025"\narchive = "niedersachsen"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Landeswahlleitung Niedersachsen"\n',
            'id = "ni-btw-2025"\narchive = "federal"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n',
            1,
        ).replace('licence = "DL-DE-BY-2.0"\n', "", 1),
        encoding="utf-8",
    )
    (bundle.instance_dir / "sources" / "wahlen_bund_test.toml").write_text(
        'id = "wahlen_bund_test"\ndataset = "wahlen"\n'
        'title = "Bundeswahlergebnisse (Test)"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'address = "https://example.invalid/bund"\n'
        'terms = "Reproduce with source attribution."\n\n'
        '[load]\narchive = "federal"\norder = 10\n',
        encoding="utf-8",
    )

    inst = load_instance(bundle.instance_dir)
    register_datasets(conn, inst)

    cfg = load_elections_instance(bundle.instance_dir)
    federal_pub = load_publisher_source(bundle.instance_dir, "wahlen_bund_test")
    fed_decl = _decl_for(cfg, "ni-btw-2025")
    fed_primary = replace(bundle.federal_primary, sources=(fed_decl.meta,))

    loads = [
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip", federal_pub),
        (bundle.federal_second, "ni-btw-2025-second", "btw25_second.xlsx", bundle.publisher_source),
        (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx", bundle.publisher_source),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx", bundle.publisher_source),
        (bundle.referendum_primary, "ni-be-2024", "be24.xlsx", bundle.publisher_source),
        (
            bundle.referendum_second,
            "ni-be-2024-second",
            "be24_second.xlsx",
            bundle.publisher_source,
        ),
        (bundle.council, "ni-grw-2021", "grw21.xlsx", bundle.publisher_source),
    ]
    for inp, sid, fname, pub in loads:
        src_decl = _decl_for(cfg, sid)
        res = load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=pub,
            source_decl=src_decl,
            filename=fname,
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        assert res.action == "inserted"

    combined = list(bundle.all_combined_inputs())
    combined[0] = replace(combined[0], sources=(fed_decl.meta, *bundle.federal_second.sources))
    return cfg, tuple(combined)


@pytest.mark.timeout(60)
def test_db_release_invented_municipality_full_folder_and_api_equals_file_freeze(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 1-4, 6-8: real PostgreSQL release publishes all 12 tables, Parquet and matching api/."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        cfg, combined_inputs = _prepare_and_load_musterhausen(conn, invented_municipality)
        inst = load_instance(invented_municipality.instance_dir)
        out_root = tmp_path / "releases"
        rel_at = datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC)

        res = release(
            conn,
            inst,
            released_by="system-test",
            out_dir=out_root,
            note="DB system release",
            released_at=rel_at,
        )
        assert res.label == "2026-12-26.1"
        assert res.out_dir == out_root / "wahlen" / "2026-12-26.1"
        release_dir = res.out_dir

        # Role contract: malenter_api reads all 12 tables; malenter_loader is refused.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_api")
            for tbl in PUBLISHED_WAHLEN_TABLES:
                row = cur.execute(
                    f"SELECT count(*) FROM published.{tbl} WHERE release_id = %s",
                    (res.release_id,),
                ).fetchone()
                assert row is not None and int(row[0]) >= 1
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            conn.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute("SET LOCAL ROLE malenter_loader")
            cur.execute("SELECT 1 FROM published.wahlen_election LIMIT 1")

        # Verify manifest hashes, Parquet parity and vote sums == turnout valid.
        manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            raw = (release_dir / entry["path"]).read_bytes()
            assert entry["bytes"] == len(raw)
            assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        for exp in RELEASE_EXPORTS:
            assert len(_read_csv_dicts(release_dir / exp.file)) == res.row_counts[exp.name]
        assert pl.read_parquet(release_dir / "turnout.parquet").height == res.row_counts["turnout"]
        assert pl.read_parquet(release_dir / "votes.parquet").height == res.row_counts["votes"]

        turnout_rows = _read_csv_dicts(release_dir / "turnout.csv")
        vote_rows = _read_csv_dicts(release_dir / "votes.csv")
        sums: dict[tuple[str, str, str, str], int] = {}
        for vr in vote_rows:
            if vr["votes"] != "":
                key = (
                    vr["election_slug"],
                    vr["unit_key"],
                    vr["contest_kind"],
                    vr["contest_position"],
                )
                sums[key] = sums.get(key, 0) + int(vr["votes"])
        for tr in turnout_rows:
            key = (tr["election_slug"], tr["unit_key"], tr["contest_kind"], tr["contest_position"])
            if tr["valid"] != "" and key in sums:
                assert sums[key] == int(tr["valid"]), f"Vote sum mismatch for {key}"

        # Byte-for-byte parity between <release_dir>/api/ and direct file freeze.
        direct_api = tmp_path / "direct_api"
        rel_meta = ReleaseMeta(
            label=res.label,
            released_at=format_iso_utc(res.released_at),
            licence=res.licence,
        )
        direct_data = prepare_wahlen_data(
            release=rel_meta,
            area=cfg.area,
            elections=combined_inputs,
            places_config=cfg.places,
            party_registry=cfg.parties,
            gaps=cfg.gaps,
            accepted_checks=cfg.accepted_checks,
            coming=cfg.coming,
            council=cfg.council,
        )
        written_direct = freeze_prepared_data(direct_data, direct_api, votes=cfg.votes)
        rel_api_files = sorted(
            p.relative_to(release_dir / "api") for p in (release_dir / "api").rglob("*.json")
        )
        assert rel_api_files == sorted(p.relative_to(direct_api) for p in written_direct)
        for rel_path in rel_api_files:
            assert (release_dir / "api" / rel_path).read_bytes() == (
                direct_api / rel_path
            ).read_bytes(), str(rel_path)

        # M3: assert concrete hand-written values across all 12 CSVs to verify real SQL SELECT lists.
        elecs = {r["slug"]: r for r in _read_csv_dicts(release_dir / "elections.csv")}
        assert (
            elecs["buergermeisterwahl-2024-stichwahl"]["runs_after_slug"]
            == "buergermeisterwahl-2024"
        )
        opts = {
            (r["election_slug"], r["option_position"]): r
            for r in _read_csv_dicts(release_dir / "options.csv")
        }
        assert opts[("gemeinderatswahl-2021", "3")]["party_key"] == "buergerliste-musterhausen"
        assert opts[("gemeinderatswahl-2021", "3")]["printed_short"] == "BLM"
        units = {
            (r["election_slug"], r["number"]): r for r in _read_csv_dicts(release_dir / "units.csv")
        }
        u_brk = units[("buergermeisterwahl-2024-stichwahl", "003")]
        assert (
            u_brk["place_slug"],
            u_brk["place_comparable"],
            u_brk["place_break_reason_de"],
            u_brk["place_break_reason_en"],
        ) == (
            "sueddorf",
            "false",
            "Neuer Zuschnitt vor der Stichwahl.",
            "Boundary changed before run-off.",
        )
        t_grw = [r for r in turnout_rows if r["election_slug"] == "gemeinderatswahl-2021"]
        assert (t_grw[0]["entitled"], t_grw[0]["voters"], t_grw[0]["valid"]) == (
            "600",
            "360",
            "1050",
        )
        seats = {r["option_position"]: r for r in _read_csv_dicts(release_dir / "seats.csv")}
        assert (seats["1"]["seats"], seats["1"]["women"], seats["1"]["men"]) == ("", "4", "6")
        council = _read_csv_dicts(release_dir / "council.csv")
        assert (
            council[0]["member_name"],
            council[0]["party_key"],
            council[0]["role_de"],
            council[0]["role_en"],
        ) == ("Mitglied CDU 1", "cdu", "Ratsvorsitzende", "Council chair")
        srcs = {r["source_id"]: r for r in _read_csv_dicts(release_dir / "sources.csv")}
        assert (srcs["ni-btw-2025"]["role"], srcs["ni-btw-2025"]["licence"]) == ("primary", "")
        assert (srcs["ni-btw-2025-second"]["role"], srcs["ni-btw-2025-second"]["licence"]) == (
            "second_source",
            "DL-DE-BY-2.0",
        )
        gaps = _read_csv_dicts(release_dir / "gaps.csv")
        assert gaps[0]["note_de"] == "Europawahl 2019 fehlt im DB-Test."
        assert gaps[0]["note_en"] == "2019 European election missing in DB test."
        chks = {
            (r["election_slug"], r["source_id"], r["name"]): r
            for r in _read_csv_dicts(release_dir / "checks.csv")
        }
        assert chks[("bundestagswahl-2025", "ni-btw-2025", "second_source")]["note"] != ""


@pytest.mark.timeout(60)
def test_db_second_release_leaves_first_untouched(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2 & 8: two releases coexist in published.wahlen_* and on disk without mutating .1."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _prepare_and_load_musterhausen(conn, invented_municipality)
        inst = load_instance(invented_municipality.instance_dir)
        out_root = tmp_path / "releases"
        ts = datetime(2026, 12, 26, 11, 0, 0, tzinfo=UTC)

        r1 = release(conn, inst, released_by="op", out_dir=out_root, released_at=ts)
        assert r1.out_dir is not None
        r1_files = {
            p.relative_to(r1.out_dir): p.read_bytes()
            for p in sorted(r1.out_dir.rglob("*"))
            if p.is_file()
        }
        r2 = release(conn, inst, released_by="op", out_dir=out_root, released_at=ts)
        assert r1.label == "2026-12-26.1" and r2.label == "2026-12-26.2"
        assert {
            p.relative_to(r1.out_dir): p.read_bytes()
            for p in sorted(r1.out_dir.rglob("*"))
            if p.is_file()
        } == r1_files
        with conn.cursor() as cur:
            row = cur.execute(
                "SELECT count(*) FROM published.release WHERE dataset_id = 'wahlen'"
            ).fetchone()
            assert row == (2,)


@pytest.mark.timeout(60)
def test_db_failed_release_rolls_back_and_leaves_nothing(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2 & 8: mid-transaction release failure rolls back Postgres and leaves zero files."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _prepare_and_load_musterhausen(conn, invented_municipality)
        inst = load_instance(invented_municipality.instance_dir)
        out_root = tmp_path / "releases"
        ts = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)

        council_path = invented_municipality.instance_dir / "elections" / "council.toml"
        orig = council_path.read_text(encoding="utf-8")
        drop = (
            '[[member]]\nname = "Mitglied CDU 10"\ngroup = "CDU"\n'
            "since = 2021-09-12\n"
            'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
            'profile_url = "https://example.invalid/ni/council/10"\n'
        )
        council_path.write_text(
            orig.replace("seats = 10", "seats = 9")
            .replace("total = 21", "total = 20")
            .replace(drop, ""),
            encoding="utf-8",
        )
        with pytest.raises(ReleaseError):
            release(conn, inst, released_by="op", out_dir=out_root, released_at=ts)

        with conn.cursor() as cur:
            assert cur.execute("SELECT count(*) FROM core.release").fetchone() == (0,)
            assert cur.execute("SELECT count(*) FROM published.wahlen_election").fetchone() == (0,)
        assert not (out_root / "wahlen").exists()


@pytest.mark.timeout(60)
def test_db_cli_wahlen_release_end_to_end(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Req. 4: ``python -m wahlen release`` runs end to end against PostgreSQL."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _prepare_and_load_musterhausen(conn, invented_municipality)

    out_root = tmp_path / "cli_out"
    monkeypatch.setenv(DATABASE_URL_ENV, database_url)
    rc = wahlen_main(
        [
            "release",
            "--instance",
            str(invented_municipality.instance_dir),
            "--out",
            str(out_root),
            "--released-by",
            "cli-db-test",
        ]
    )
    assert rc == 0
    m = _RELEASE_LABEL_RE.search(capsys.readouterr().out.strip())
    assert m is not None
    label = m.group(1)
    assert (out_root / "wahlen" / label / "votes.parquet").is_file()
    assert (out_root / "wahlen" / label / "api" / "v1" / "elections.json").is_file()


@pytest.mark.timeout(60)
def test_db_release_preserves_printed_share_and_negative_note(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M3: real PostgreSQL release preserves printed_share (numeric(9,6)) and negative_note."""
    db.upgrade(database_url, "head")
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    parts = sources_toml.read_text(encoding="utf-8").split("[[election]]\n")
    sources_toml.write_text(
        parts[0]
        + "".join("[[election]]\n" + b for b in parts[1:] if '"gemeinderatswahl-2021"' in b),
        encoding="utf-8",
    )
    places_toml = invented_municipality.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8")
        + '\n[[unresolved]]\nelection = "gemeinderatswahl-2021"\n'
        'reason = { de = "Test.", en = "Test." }\n',
        encoding="utf-8",
    )
    inst = load_instance(invented_municipality.instance_dir)
    cfg = load_elections_instance(invented_municipality.instance_dir)
    decl = _decl_for(cfg, "ni-grw-2021")
    special_inp = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
                votes_per_voter=3,
            ),
        ),
        units=(
            UnitRow(
                area_key=invented_municipality.ars,
                number="001",
                printed_name="Norddorf 1",
                kind="ballot_box",
                postal_mode="included",
                source_ref="grw21.xlsx:row 5",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=200, voters=100, invalid=1, valid=99),
                        votes=(
                            VoteRow(option_position=1, votes=100),
                            VoteRow(option_position=2, votes=-1),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(
            UnitRow(
                area_key=invented_municipality.ars,
                number="",
                printed_name="Musterhausen",
                kind="total",
                postal_mode="included",
                source_ref="grw21.xlsx:row 4",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=200, voters=100),
                        votes=(
                            VoteRow(option_position=1, votes=None, printed_share="62.500000"),
                            VoteRow(option_position=2, votes=None, printed_share="37.500000"),
                        ),
                    ),
                ),
            ),
        ),
        notes=(
            NoteRow(
                code="negative_vote_count",
                message="Correction from returning officer notice",
                source_ref="grw21.xlsx:row 5",
            ),
        ),
        sources=(decl.meta,),
    )
    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst)
        load_election_input(
            conn,
            special_inp,
            cfg=cfg,
            publisher_source=invented_municipality.publisher_source,
            source_decl=decl,
            filename="grw21.xlsx",
            sha256=decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        res = release(
            conn,
            inst,
            released_by="db-m3",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        )
    assert res.out_dir is not None
    pq = pl.read_parquet(res.out_dir / "votes.parquet")
    pq_map = {(r["unit_key"], r["option_position"]): r for r in pq.iter_rows(named=True)}
    total_key = f"{invented_municipality.ars}:gemeinderatswahl-2021:total"
    unit_key = f"{invented_municipality.ars}:gemeinderatswahl-2021:polling:001"
    assert pq_map[(total_key, 1)]["votes"] is None
    assert pq_map[(total_key, 1)]["printed_share"] == Decimal("62.500000")
    assert pq_map[(unit_key, 2)]["votes"] == -1
    assert pq_map[(unit_key, 2)]["negative_note"] == "Correction from returning officer notice"
