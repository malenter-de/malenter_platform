"""PostgreSQL system tests for ``wahlen`` transactional release into ``published.wahlen_*``.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostGIS database under ``just test-db`` and in the GitHub
``full`` job.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from datetime import UTC, datetime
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
from wahlen.model import ReleaseMeta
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
OPTIONAL_PUBLISHED_WAHLEN_TABLES = (
    "wahlen_reference_turnout",
    "wahlen_reference",
    "wahlen_direct_vote",
    "wahlen_direct_vote_option",
    "wahlen_direct_vote_result",
    "wahlen_direct_vote_count",
    "wahlen_direct_vote_rule",
    "wahlen_council_earlier",
    "wahlen_council_change",
    "wahlen_council_elsewhere",
    "wahlen_election_note",
)


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_FIX = _load_helper("_db_m2_fixture", "release_m2_fixture.py")
_EXP = _load_helper("_db_release_expected_rows", "release_expected_rows.py")
_PARITY_FIX = _load_helper("_db_parity_fixture", "release_parity_fixture.py")
_PARITY = _load_helper("_db_parity_checks", "release_parity.py")


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.mark.timeout(60)
def test_db_release_invented_municipality_full_folder_and_api_equals_file_freeze(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 1-4, 6-8 + M2: real PostgreSQL release publishes all 12 tables, exact rows and matching api/."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        cfg, combined_inputs, sha_by_source = _FIX.prepare_and_load_m2_musterhausen(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )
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
            catalogue_dir=invented_municipality.catalogue_dir,
        )
        assert res.label == "2026-12-26.1"
        assert res.out_dir == out_root / "wahlen" / "2026-12-26.1"
        release_dir = res.out_dir

        # Role contract: malenter_api reads all published wahlen tables; malenter_loader is refused.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_api")
            for tbl, exp in zip(
                (*PUBLISHED_WAHLEN_TABLES, *OPTIONAL_PUBLISHED_WAHLEN_TABLES),
                RELEASE_EXPORTS,
                strict=True,
            ):
                row = cur.execute(
                    f"SELECT count(*) FROM published.{tbl} WHERE release_id = %s",
                    (res.release_id,),
                ).fetchone()
                assert row is not None and int(row[0]) == res.row_counts[exp.name]
                if tbl in PUBLISHED_WAHLEN_TABLES:
                    assert int(row[0]) >= 1
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            conn.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute("SET LOCAL ROLE malenter_loader")
            cur.execute("SELECT 1 FROM published.wahlen_election LIMIT 1")

        # Verify manifest hashes, Parquet parity and complete hand-written rows for all 12 CSVs.
        manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            raw = (release_dir / entry["path"]).read_bytes()
            assert entry["bytes"] == len(raw)
            assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        for exp in RELEASE_EXPORTS:
            assert len(_read_csv_dicts(release_dir / exp.file)) == res.row_counts[exp.name]
        assert pl.read_parquet(release_dir / "turnout.parquet").height == res.row_counts["turnout"]
        assert pl.read_parquet(release_dir / "votes.parquet").height == res.row_counts["votes"]

        _EXP.assert_m2_complete_release_rows(
            release_dir,
            ars=invented_municipality.ars,
            sha_by_source=sha_by_source,
        )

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


@pytest.mark.timeout(60)
def test_db_second_release_leaves_first_untouched(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2 & 8: two releases coexist in published.wahlen_* and on disk without mutating .1."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _FIX.prepare_and_load_m2_musterhausen(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )
        inst = load_instance(invented_municipality.instance_dir)
        out_root = tmp_path / "releases"
        ts = datetime(2026, 12, 26, 11, 0, 0, tzinfo=UTC)

        r1 = release(
            conn,
            inst,
            released_by="op",
            out_dir=out_root,
            released_at=ts,
            catalogue_dir=invented_municipality.catalogue_dir,
        )
        assert r1.out_dir is not None
        r1_files = {
            p.relative_to(r1.out_dir): p.read_bytes()
            for p in sorted(r1.out_dir.rglob("*"))
            if p.is_file()
        }
        r2 = release(
            conn,
            inst,
            released_by="op",
            out_dir=out_root,
            released_at=ts,
            catalogue_dir=invented_municipality.catalogue_dir,
        )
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
        _FIX.prepare_and_load_m2_musterhausen(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )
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
            release(
                conn,
                inst,
                released_by="op",
                out_dir=out_root,
                released_at=ts,
                catalogue_dir=invented_municipality.catalogue_dir,
            )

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
        _FIX.prepare_and_load_m2_musterhausen(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )

    out_root = tmp_path / "cli_out"
    monkeypatch.setenv(DATABASE_URL_ENV, database_url)
    rc = wahlen_main(
        [
            "release",
            "--instance",
            str(invented_municipality.instance_dir),
            "--catalogue",
            str(invented_municipality.catalogue_dir),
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
    """M2: real PostgreSQL release preserves printed_share (numeric(9,6)) and negative_note."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _FIX.prepare_and_load_share_and_negative(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )
        inst = load_instance(invented_municipality.instance_dir)
        res = release(
            conn,
            inst,
            released_by="db-m2",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
            catalogue_dir=invented_municipality.catalogue_dir,
        )
    assert res.out_dir is not None
    _EXP.assert_share_and_negative_rows(res.out_dir, ars=invented_municipality.ars)


@pytest.mark.timeout(60)
def test_db_release_populates_all_published_tables_and_matches_api(
    database_url: str,
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Rich PostgreSQL release inserts non-empty rows through all 23 published tables and CHECKs."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _PARITY_FIX.prepare_and_load_rich_parity_instance(
            conn,
            invented_municipality,
            register_fn=lambda: register_datasets(
                conn, load_instance(invented_municipality.instance_dir)
            ),
        )
        inst = load_instance(invented_municipality.instance_dir)
        res = release(
            conn,
            inst,
            released_by="db-parity-test",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 13, 0, 0, tzinfo=UTC),
            catalogue_dir=invented_municipality.catalogue_dir,
        )
        assert res.out_dir is not None
        release_dir = res.out_dir

        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_api")
            for tbl in (*PUBLISHED_WAHLEN_TABLES, *OPTIONAL_PUBLISHED_WAHLEN_TABLES):
                row = cur.execute(
                    f"SELECT count(*) FROM published.{tbl} WHERE release_id = %s",
                    (res.release_id,),
                ).fetchone()
                assert row is not None and int(row[0]) >= 1, (
                    f"published.{tbl} must have >= 1 row in rich PostgreSQL release"
                )
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            conn.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute("SET LOCAL ROLE malenter_loader")
            cur.execute("SELECT 1 FROM published.wahlen_direct_vote LIMIT 1")

        _PARITY.assert_gaps_api_matches_csv(release_dir, ars=invented_municipality.ars)
        _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=invented_municipality.ars)
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=invented_municipality.ars)

        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_owner")
            cur.execute(
                "UPDATE published.wahlen_direct_vote SET scope = NULL WHERE kind <> 'petition'"
            )

        # Migration 0050: every released note carries a valid kind, earlier rows may keep NULL,
        # unknown kinds fail CHECK, and wahlen.load comments name the shared source catalogue.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_api")
            note_kinds = cur.execute(
                "SELECT kind FROM published.wahlen_election_note WHERE release_id = %s",
                (res.release_id,),
            ).fetchall()
            assert note_kinds and all(
                r[0] in ("reading", "valid_votes_summed", "provenance") for r in note_kinds
            )
        # The API role may not look into the internal schema, so the comments are read without it.
        with conn.transaction(), conn.cursor() as cur:
            title_comment = cur.execute(
                "SELECT col_description('wahlen.load'::regclass, "
                "(SELECT attnum FROM pg_attribute "
                "WHERE attrelid = 'wahlen.load'::regclass AND attname = 'source_title'))"
            ).fetchone()
            url_comment = cur.execute(
                "SELECT col_description('wahlen.load'::regclass, "
                "(SELECT attnum FROM pg_attribute "
                "WHERE attrelid = 'wahlen.load'::regclass AND attname = 'official_url'))"
            ).fetchone()
            assert title_comment is not None and "shared source catalogue" in str(title_comment[0])
            assert url_comment is not None and "shared source catalogue" in str(url_comment[0])

        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_owner")
            cur.execute(
                "UPDATE published.wahlen_election_note SET kind = 'other' WHERE release_id = %s",
                (res.release_id,),
            )

        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_owner")
            cur.execute(
                "UPDATE published.wahlen_election_note SET kind = NULL WHERE release_id = %s",
                (res.release_id,),
            )
            raise psycopg.Rollback()
