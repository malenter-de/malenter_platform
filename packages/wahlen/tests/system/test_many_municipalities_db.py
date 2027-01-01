"""PostgreSQL system test proving two municipalities share one database cleanly.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against
throwaway PostgreSQL databases under ``just test-db`` and in the GitHub
``full`` job.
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
from wahlen.release import release

pytestmark = pytest.mark.system


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_TWO = _load_helper("_db_two_municipalities_fixture", "two_municipalities_fixture.py")


def _build_pair(tmp_path: Path) -> tuple[Path, Any, Any]:
    cat_dir = _TWO.build_shared_catalogue(tmp_path)
    muni_a = _TWO.build_municipality_fixture(
        tmp_path,
        tag="a",
        ars="039990001001",
        name="Musterhausen",
        place_slug="norddorf",
        place_name="Norddorf",
        local_name="Bürgerliste Musterhausen",
        local_short="BLM",
        prev_local_name="Bürgerliste Musterhausen Alt",
        prev_local_short="BLMA",
        vote_offset=10,
        catalogue_dir=cat_dir,
    )
    muni_b = _TWO.build_municipality_fixture(
        tmp_path,
        tag="b",
        ars="039990002002",
        name="Anderstadt",
        place_slug="westfeld",
        place_name="Westfeld",
        local_name="Bürgerliste Anderstadt",
        local_short="BLA",
        prev_local_name="Bürgerliste Anderstadt Alt",
        prev_local_short="BLAA",
        vote_offset=25,
        catalogue_dir=cat_dir,
    )
    return cat_dir, muni_a, muni_b


@pytest.mark.timeout(120)
def test_db_two_municipalities_load_release_and_reload_match_solo_releases(
    database_url: str,
    second_database_url: str,
    third_database_url: str,
    tmp_path: Path,
) -> None:
    """Shared file + reference total, two councils, and changed-content reload match solo DBs."""
    cat_dir, muni_a, muni_b = _build_pair(tmp_path)
    inst_a = load_instance(muni_a.instance_dir)
    inst_b = load_instance(muni_b.instance_dir)
    ts_solo = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)

    # Solo database for municipality A (v1).
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn_a:
        register_datasets(conn_a, inst_a)
        _TWO.load_municipality(conn_a, muni_a)
        solo_a = release(
            conn_a,
            inst_a,
            released_by="op",
            out_dir=tmp_path / "solo_a",
            released_at=ts_solo,
            catalogue_dir=cat_dir,
        )

    # Solo database for municipality B.
    db.upgrade(second_database_url, "head")
    with psycopg.connect(second_database_url) as conn_b:
        register_datasets(conn_b, inst_b)
        _TWO.load_municipality(conn_b, muni_b)
        solo_b = release(
            conn_b,
            inst_b,
            released_by="op",
            out_dir=tmp_path / "solo_b",
            released_at=ts_solo,
            catalogue_dir=cat_dir,
        )

    # Shared database for both municipalities.
    db.upgrade(third_database_url, "head")
    with psycopg.connect(third_database_url) as shared:
        register_datasets(shared, inst_a)
        _TWO.load_municipality(shared, muni_a)
        register_datasets(shared, inst_b)
        _TWO.load_municipality(shared, muni_b)

        with shared.cursor() as cur:
            area_ids = dict(
                cur.execute(
                    "SELECT ars, id FROM core.area WHERE ars IN (%s, %s)",
                    (muni_a.ars, muni_b.ars),
                ).fetchall()
            )
            a_area_id = int(area_ids[muni_a.ars])
            b_area_id = int(area_ids[muni_b.ars])

            local_rows = cur.execute(
                "SELECT owner_area_id, is_local, name, short_name "
                "FROM wahlen.party WHERE key = 'buergerliste' ORDER BY name"
            ).fetchall()
            assert local_rows == [
                (b_area_id, True, "Bürgerliste Anderstadt", "BLA"),
                (a_area_id, True, "Bürgerliste Musterhausen", "BLM"),
            ]
            nat_rows = cur.execute(
                "SELECT key, owner_area_id, is_local FROM wahlen.party "
                "WHERE key IN ('cdu', 'spd') ORDER BY key"
            ).fetchall()
            assert nat_rows == [("cdu", None, False), ("spd", None, False)]
            ref_count = cur.execute(
                "SELECT COUNT(*) FROM wahlen.reference_load WHERE is_current"
            ).fetchone()
            assert ref_count == (1,)
        shared.commit()

        rel_a1 = release(
            shared,
            inst_a,
            released_by="op",
            out_dir=tmp_path / "shared_a1",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )
        rel_b1 = release(
            shared,
            inst_b,
            released_by="op",
            out_dir=tmp_path / "shared_b1",
            released_at=datetime(2026, 12, 26, 10, 5, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )

        # Idempotent unchanged reload of A, then release B and A again.
        r_fed_re, r_grw16_re, r_grw21_re = _TWO.load_municipality(shared, muni_a)
        assert (r_fed_re.action, r_grw16_re.action, r_grw21_re.action) == (
            "unchanged",
            "unchanged",
            "unchanged",
        )
        rel_b2 = release(
            shared,
            inst_b,
            released_by="op",
            out_dir=tmp_path / "shared_b2",
            released_at=datetime(2026, 12, 26, 10, 10, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )
        rel_a2 = release(
            shared,
            inst_a,
            released_by="op",
            out_dir=tmp_path / "shared_a2",
            released_at=datetime(2026, 12, 26, 10, 15, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )

        # Changed-content reload of A (2021 council votes + SHA changed) while B stays loaded.
        muni_a_v2 = _TWO.update_municipality_council(muni_a, vote_delta=5)
        r_fed_v2, r_grw16_v2, r_grw21_v2 = _TWO.load_municipality(shared, muni_a_v2)
        assert (r_fed_v2.action, r_grw16_v2.action, r_grw21_v2.action) == (
            "unchanged",
            "unchanged",
            "updated",
        )
        assert r_grw21_v2.version == 2

        with psycopg.connect(database_url) as conn_a:
            _TWO.load_municipality(conn_a, muni_a_v2)
            solo_a_v2 = release(
                conn_a,
                inst_a,
                released_by="op",
                out_dir=tmp_path / "solo_a_v2",
                released_at=datetime(2026, 12, 26, 9, 30, 0, tzinfo=UTC),
                catalogue_dir=cat_dir,
            )

        rel_b3 = release(
            shared,
            inst_b,
            released_by="op",
            out_dir=tmp_path / "shared_b3",
            released_at=datetime(2026, 12, 26, 10, 20, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )
        rel_a3 = release(
            shared,
            inst_a,
            released_by="op",
            out_dir=tmp_path / "shared_a3",
            released_at=datetime(2026, 12, 26, 10, 25, 0, tzinfo=UTC),
            catalogue_dir=cat_dir,
        )

        for rel_a in (rel_a1, rel_a2):
            assert rel_a.out_dir is not None and solo_a.out_dir is not None
            _TWO.assert_releases_match_except_meta(
                rel_a.out_dir,
                solo_a.out_dir,
                shared_label=rel_a.label,
                solo_label=solo_a.label,
                shared_released_at=format_iso_utc(rel_a.released_at),
                solo_released_at=format_iso_utc(solo_a.released_at),
            )
        assert rel_a3.out_dir is not None and solo_a_v2.out_dir is not None
        _TWO.assert_releases_match_except_meta(
            rel_a3.out_dir,
            solo_a_v2.out_dir,
            shared_label=rel_a3.label,
            solo_label=solo_a_v2.label,
            shared_released_at=format_iso_utc(rel_a3.released_at),
            solo_released_at=format_iso_utc(solo_a_v2.released_at),
        )
        for rel_b in (rel_b1, rel_b2, rel_b3):
            assert rel_b.out_dir is not None and solo_b.out_dir is not None
            _TWO.assert_releases_match_except_meta(
                rel_b.out_dir,
                solo_b.out_dir,
                shared_label=rel_b.label,
                solo_label=solo_b.label,
                shared_released_at=format_iso_utc(rel_b.released_at),
                solo_released_at=format_iso_utc(solo_b.released_at),
            )

        # PostgreSQL refuses cross-municipality links between the two live loaded sets.
        with shared.cursor() as cur:
            opt_a = int(
                cur.execute(
                    "SELECT o.id FROM wahlen.option o WHERE o.municipality_id = %s LIMIT 1",
                    (a_area_id,),
                ).fetchone()[0]  # type: ignore[index]
            )
            party_b = int(
                cur.execute(
                    "SELECT id FROM wahlen.party WHERE owner_area_id = %s AND key = 'buergerliste'",
                    (b_area_id,),
                ).fetchone()[0]  # type: ignore[index]
            )
            place_a = int(
                cur.execute(
                    "SELECT id FROM wahlen.place WHERE municipality_id = %s LIMIT 1",
                    (a_area_id,),
                ).fetchone()[0]  # type: ignore[index]
            )
            unit_b = int(
                cur.execute(
                    "SELECT id FROM wahlen.unit WHERE municipality_id = %s LIMIT 1",
                    (b_area_id,),
                ).fetchone()[0]  # type: ignore[index]
            )
        shared.commit()

        with (
            pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation)),
            shared.transaction(),
        ):
            shared.execute(
                "UPDATE wahlen.option "
                "SET party_id = %s, party_is_local = true, party_owner_area_id = %s "
                "WHERE id = %s",
                (party_b, b_area_id, opt_a),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), shared.transaction():
            shared.execute(
                "UPDATE wahlen.place_unit SET municipality_id = %s, place_id = %s WHERE unit_id = %s",
                (a_area_id, place_a, unit_b),
            )
