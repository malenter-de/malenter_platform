"""PostgreSQL system test proving a municipality keeps one ``core.area`` across a key change.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
throwaway PostgreSQL database under ``just test-db`` and in the GitHub ``full``
job.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from malenter import db
from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from malenter.register import register_datasets
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.release import release

pytestmark = pytest.mark.system


def _load_fixture() -> Any:
    path = Path(__file__).resolve().parents[1] / "former_keys_fixture.py"
    spec = importlib.util.spec_from_file_location("_db_former_keys_fixture", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_FIX = _load_fixture()


@pytest.mark.timeout(120)
def test_db_municipality_with_former_key_loads_releases_and_matches_freeze(
    database_url: str,
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Load pre- and post-change files into PostgreSQL, check identity/links, and verify release."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_former_key_municipality(tmp_path, include_former_keys=True)
    inst = load_instance(bundle.instance_dir)

    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst)

        for file_path in bundle.files:
            res = load_election_file(
                conn,
                instance_dir=bundle.instance_dir,
                source_id="wahlen_musteramt",
                file_path=file_path,
                fetched_at="2026-12-25",
                catalogue_dir=empty_catalogue,
            )
            assert res.action == "inserted"

        # Reloading a pre-change file is idempotent.
        reloaded = load_election_file(
            conn,
            instance_dir=bundle.instance_dir,
            source_id="wahlen_musteramt",
            file_path=bundle.files[0],
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert reloaded.action == "unchanged"

        with conn.cursor() as cur:
            muni_rows = cur.execute(
                "SELECT id, ars FROM core.area WHERE level = 'municipality' ORDER BY id"
            ).fetchall()
            assert len(muni_rows) == 1
            muni_id = int(muni_rows[0][0])
            assert str(muni_rows[0][1]).strip() == _FIX.CURRENT_ARS

            elec_rows = cur.execute(
                """
                SELECT e.slug, e.area_id, prev.slug
                FROM wahlen.election e
                LEFT JOIN wahlen.election prev ON prev.id = e.runs_after_id
                ORDER BY e.election_date ASC, e.slug ASC
                """
            ).fetchall()
            assert elec_rows == [
                ("bundestagswahl-2015", muni_id, None),
                ("landtagswahl-2016-alt", muni_id, None),
                ("landtagswahl-2016-neu", muni_id, "landtagswahl-2016-alt"),
                ("bundestagswahl-2019", muni_id, "bundestagswahl-2015"),
            ]

            unit_key_rows = cur.execute(
                """
                SELECT e.slug, ARRAY_AGG(DISTINCT u.area_key ORDER BY u.area_key)
                FROM wahlen.unit u
                JOIN wahlen.load l ON l.id = u.load_id AND l.is_current
                JOIN wahlen.election e ON e.id = l.election_id
                GROUP BY e.slug
                ORDER BY e.slug
                """
            ).fetchall()
            unit_keys = {str(slug): set(keys) for slug, keys in unit_key_rows}
            assert unit_keys["bundestagswahl-2015"] == {_FIX.FORMER_ARS, _FIX.FORMER_AGS}
            assert unit_keys["landtagswahl-2016-alt"] == {_FIX.FORMER_AGS}
            assert unit_keys["landtagswahl-2016-neu"] == {_FIX.CURRENT_AGS}
            assert unit_keys["bundestagswahl-2019"] == {_FIX.CURRENT_ARS}
        conn.commit()

        rel_at = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)
        rel = release(
            conn,
            inst,
            released_by="system-test",
            out_dir=tmp_path / "releases",
            released_at=rel_at,
            catalogue_dir=empty_catalogue,
        )
        assert rel.out_dir is not None
        assert rel.ars == _FIX.CURRENT_ARS

    direct_api = tmp_path / "direct_freeze"
    written = freeze_instance(
        bundle.instance_dir,
        bundle.archive_dir,
        direct_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
        catalogue_dir=empty_catalogue,
    )
    rel_api_dir = rel.out_dir / "api"
    rel_files = sorted(p.relative_to(rel_api_dir) for p in rel_api_dir.rglob("*.json"))
    direct_files = sorted(p.relative_to(direct_api) for p in written)
    assert rel_files == direct_files
    for rel_path in rel_files:
        assert (rel_api_dir / rel_path).read_bytes() == (direct_api / rel_path).read_bytes()
