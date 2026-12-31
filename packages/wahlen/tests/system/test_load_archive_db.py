"""Real-archive PostgreSQL round-trip test for all 62 archived Malente election files.

Skipped when ``MALENTER_TEST_DATABASE_URL`` or any of the eight election
archive environment variables are unset. Automatically selected by
``just test-archive`` when all eight archives (and Postgres) are available.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import psycopg
import pytest

from malenter import db
from malenter.areas import build_local_key, find_area
from wahlen.db_read import freeze_from_db, read_checks_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_files

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
MALENTE_ARS = "010550028028"


@pytest.mark.timeout(300)
def test_db_malente_archive_roundtrip_equals_file_freeze_byte_for_byte(
    database_url: str,
    federal_archive: Path,
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
    kreis_oh_archive: Path,
    kreis_ploen_archive: Path,
    malente_archive: Path,
    gerda_archive: Path,
    statistische_bibliothek_archive: Path,
    bundeswahlleiterin_laender_archive: Path,
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 5 & 11: loading all Malente archive files into Postgres freezes byte-for-byte equal."""
    _ = sandbox_worker_if_no_bwrap
    db.upgrade(database_url, "head")

    archives = {
        "bundeswahlleiterin": federal_archive,
        "bundeswahlleiterin_laender": bundeswahlleiterin_laender_archive,
        "statistik_nord": statistik_nord_archive,
        "wahlen_sh": wahlen_sh_archive,
        "kreis_oh": kreis_oh_archive,
        "kreis_ploen": kreis_ploen_archive,
        "malente_de": malente_archive,
        "gerda": gerda_archive,
        "statistische_bibliothek": statistische_bibliothek_archive,
    }
    source_order = (
        ("wahlen_bundeswahlleiterin", federal_archive),
        ("wahlen_statistik_nord", statistik_nord_archive),
        ("wahlen_sh", wahlen_sh_archive),
        ("wahlen_kreis_ostholstein", kreis_oh_archive),
        ("wahlen_kreis_ploen", kreis_ploen_archive),
        ("wahlen_gemeinde_malente", malente_archive),
        ("wahlen_gerda", gerda_archive),
        ("wahlen_statistische_bibliothek", statistische_bibliothek_archive),
        ("wahlen_bundeswahlleiterin_laender", bundeswahlleiterin_laender_archive),
    )

    loaded: list[tuple[str, Path, str]] = []
    with psycopg.connect(database_url) as conn:
        for source_id, arch_root in source_order:
            raw = tomllib.loads(
                (MALENTE_INSTANCE / "sources" / f"{source_id}.toml").read_text(encoding="utf-8")
            )
            for doc in raw["load"]["documents"]:
                if "fetched_at" not in doc:
                    continue
                results = load_election_files(
                    conn,
                    instance_dir=MALENTE_INSTANCE,
                    source_id=source_id,
                    files=(arch_root / doc["path"],),
                    fetched_at=doc["fetched_at"],
                )
                assert results and all(r.action == "inserted" for r in results), (
                    f"{source_id}:{doc['path']}"
                )
                loaded.append((source_id, arch_root / doc["path"], doc["fetched_at"]))

        assert len(loaded) == 65

        # A second load of every file finds nothing to change.
        for source_id, file_path, fetched_at in loaded:
            again = load_election_files(
                conn,
                instance_dir=MALENTE_INSTANCE,
                source_id=source_id,
                files=(file_path,),
                fetched_at=fetched_at,
            )
            assert again and all(r.action == "unchanged" for r in again), (
                f"{source_id}:{file_path.name}"
            )

        # Verify Malente localities and second_source checks in Postgres.
        with conn.cursor() as cur:
            timmdorf = find_area(
                cur, key_scheme="local", key=build_local_key(MALENTE_ARS, "timmdorf")
            )
            assert timmdorf is not None and timmdorf.level == "locality"

            for slug in ("bundestagswahl-2021", "europawahl-2024", "bundestagswahl-2025"):
                row = cur.execute(
                    """
                    SELECT l.id
                    FROM wahlen.load l
                    JOIN wahlen.election e ON e.id = l.election_id
                    WHERE e.slug = %s AND l.role = 'primary' AND l.is_current
                    """,
                    (slug,),
                ).fetchone()
                assert row is not None
                checks = {c.name: c for c in read_checks_from_db(cur, load_id=int(row[0]))}
                assert checks["second_source"].passed is True, slug

        out_db = tmp_path / "out_db"
        out_files = tmp_path / "out_files"
        written_db = freeze_from_db(conn, MALENTE_INSTANCE, out_db)
        written_files = freeze_instance(MALENTE_INSTANCE, archives, out_files)

    assert len(written_db) == 83
    assert [p.relative_to(out_db) for p in written_db] == [
        p.relative_to(out_files) for p in written_files
    ]
    for p_db, p_f in zip(written_db, written_files, strict=True):
        assert p_db.read_bytes() == p_f.read_bytes(), str(p_db.relative_to(out_db))
