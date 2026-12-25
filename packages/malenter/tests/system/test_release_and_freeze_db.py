"""PostgreSQL system tests for multi-table releases, rollback, references and multi-param freeze.

Uses the ``database_url`` fixture from ``packages/malenter/tests/conftest.py``
(skips cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset) and runs under
``just test-db``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml

from malenter import db
from malenter.freeze import (
    FreezeSpec,
    FrozenOperation,
    ReleaseRow,
    freeze_dataset_release,
    load_published_release_row,
)
from malenter.instance import AreaConfig, InstanceConfig
from malenter.release import (
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    SourceRow,
    TableReference,
    release_dataset,
    render_license_text,
)

pytestmark = pytest.mark.system


def _write_demo_specs(base: Path) -> tuple[Path, Path]:
    spec_dir = base / "tables"
    spec_dir.mkdir(parents=True, exist_ok=True)
    for filename, doc in {
        "published.demo_group.yaml": {
            "table": "published.demo_group",
            "description": "Invented groups table.",
            "primary_key": ["release_id", "group_slug"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "group_slug", "type": "text", "description": "Group slug."},
                {"name": "title", "type": "text", "description": "Group title."},
            ],
        },
        "published.demo_item.yaml": {
            "table": "published.demo_item",
            "description": "Invented items table.",
            "primary_key": ["release_id", "group_slug", "item_slug"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "group_slug", "type": "text", "description": "Group slug."},
                {"name": "item_slug", "type": "text", "description": "Item slug."},
                {"name": "score", "type": "integer", "description": "Score."},
            ],
        },
        "published.demo_note.yaml": {
            "table": "published.demo_note",
            "description": "Invented notes table.",
            "primary_key": ["release_id", "note_id"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "note_id", "type": "text", "description": "Note id."},
                {"name": "group_slug", "type": "text", "description": "Group slug."},
                {
                    "name": "item_slug",
                    "type": "text",
                    "nullable": True,
                    "description": "Optional item slug.",
                },
                {"name": "body", "type": "text", "description": "Note body."},
            ],
        },
    }.items():
        (spec_dir / filename).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    openapi_path = base / "demo.openapi.yaml"
    openapi_doc = {
        "openapi": "3.1.0",
        "paths": {
            "/v1/catalog": {
                "get": {
                    "operationId": "listCatalogAreas",
                    "x-frozen": True,
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Payload"}
                                }
                            }
                        }
                    },
                }
            },
            "/v1/catalog/{ars}/groups/{group}": {
                "get": {
                    "operationId": "getCatalogGroup",
                    "x-frozen": True,
                    "parameters": [
                        {"$ref": "#/components/parameters/Ars"},
                        {
                            "name": "group",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Payload"}
                                }
                            }
                        }
                    },
                }
            },
            "/v1/catalog/{ars}/groups/{group}/items/{item}": {
                "get": {
                    "operationId": "getCatalogItem",
                    "x-frozen": True,
                    "parameters": [
                        {"$ref": "#/components/parameters/Ars"},
                        {
                            "name": "group",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "item",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Payload"}
                                }
                            }
                        }
                    },
                }
            },
        },
        "components": {
            "parameters": {
                "Ars": {
                    "name": "ars",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string", "pattern": "^[0-9]{12}$"},
                }
            },
            "schemas": {
                "Payload": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["label"],
                    "properties": {"label": {"type": "string"}},
                }
            },
        },
    }
    openapi_path.write_text(yaml.safe_dump(openapi_doc, sort_keys=False), encoding="utf-8")
    return spec_dir, openapi_path


def _create_demo_tables(conn: psycopg.Connection[Any]) -> None:
    conn.execute(
        """
        CREATE SCHEMA demo;
        CREATE TABLE demo.group_loaded (
            ars char(12) NOT NULL,
            group_slug text NOT NULL,
            title text NOT NULL
        );
        CREATE TABLE demo.item_loaded (
            ars char(12) NOT NULL,
            group_slug text NOT NULL,
            item_slug text NOT NULL,
            score integer NOT NULL
        );
        CREATE TABLE demo.note_loaded (
            ars char(12) NOT NULL,
            note_id text NOT NULL,
            group_slug text NOT NULL,
            item_slug text,
            body text NOT NULL
        );
        CREATE TABLE published.demo_group (
            release_id integer NOT NULL REFERENCES core.release(id),
            group_slug text NOT NULL,
            title text NOT NULL,
            PRIMARY KEY (release_id, group_slug)
        );
        CREATE TABLE published.demo_item (
            release_id integer NOT NULL REFERENCES core.release(id),
            group_slug text NOT NULL,
            item_slug text NOT NULL,
            score integer NOT NULL,
            PRIMARY KEY (release_id, group_slug, item_slug)
        );
        CREATE TABLE published.demo_note (
            release_id integer NOT NULL REFERENCES core.release(id),
            note_id text NOT NULL,
            group_slug text NOT NULL,
            item_slug text,
            body text NOT NULL CHECK (body <> 'FORBIDDEN'),
            PRIMARY KEY (release_id, note_id)
        );
        GRANT USAGE ON SCHEMA demo TO malenter_release;
        GRANT SELECT ON ALL TABLES IN SCHEMA demo TO malenter_release;
        GRANT SELECT, INSERT, UPDATE, DELETE ON
            published.demo_group, published.demo_item, published.demo_note
            TO malenter_release;
        GRANT SELECT ON
            published.demo_group, published.demo_item, published.demo_note
            TO malenter_api;
        INSERT INTO core.area (level, key_scheme, key, ars, name)
        VALUES ('municipality', 'ars', '990550028028', '990550028028', 'Musterstadt');
        INSERT INTO core.dataset (id, title, description, licence, cadence)
        VALUES ('demo_catalog', 'Demo Catalog', 'Invented 3-table dataset.', 'CC-BY-4.0', 'yearly');
        """
    )
    conn.commit()


def _build_release_spec() -> DatasetReleaseSpec[None, None, dict[str, Any]]:
    source = SourceRow(
        source_id="demo_src",
        title="Demo Source",
        publisher="Demo Office",
        address="https://demo.example.invalid/source",
        licence="CC-BY-4.0",
    )
    return DatasetReleaseSpec(
        dataset_id="demo_catalog",
        tables=(
            ReleaseTableSpec(
                export=ReleaseTableExport(
                    name="groups",
                    table_spec_file="published.demo_group.yaml",
                    file="groups.csv",
                    columns=("group_slug", "title"),
                    key=("group_slug",),
                    normalize_row=lambda r: (str(r[0]), str(r[1])),
                    sort_key=lambda r: (str(r[0]),),
                ),
                select_loaded_sql="SELECT group_slug, title FROM demo.group_loaded WHERE ars = %s",
                insert_published_sql=(
                    "INSERT INTO published.demo_group (release_id, group_slug, title) "
                    "VALUES (%s, %s, %s)"
                ),
                select_published_sql=(
                    "SELECT group_slug, title FROM published.demo_group WHERE release_id = %s"
                ),
                to_published_row=lambda rid, r: (rid, r[0], r[1]),
            ),
            ReleaseTableSpec(
                export=ReleaseTableExport(
                    name="items",
                    table_spec_file="published.demo_item.yaml",
                    file="items.csv",
                    columns=("group_slug", "item_slug", "score"),
                    key=("group_slug", "item_slug"),
                    normalize_row=lambda r: (str(r[0]), str(r[1]), int(r[2])),
                    sort_key=lambda r: (str(r[0]), str(r[1])),
                    parquet=True,
                    references=(TableReference(("group_slug",), "groups", ("group_slug",)),),
                ),
                select_loaded_sql=(
                    "SELECT group_slug, item_slug, score FROM demo.item_loaded WHERE ars = %s"
                ),
                insert_published_sql=(
                    "INSERT INTO published.demo_item (release_id, group_slug, item_slug, score) "
                    "VALUES (%s, %s, %s, %s)"
                ),
                select_published_sql=(
                    "SELECT group_slug, item_slug, score FROM published.demo_item "
                    "WHERE release_id = %s"
                ),
                to_published_row=lambda rid, r: (rid, r[0], r[1], r[2]),
            ),
            ReleaseTableSpec(
                export=ReleaseTableExport(
                    name="notes",
                    table_spec_file="published.demo_note.yaml",
                    file="notes.csv",
                    columns=("note_id", "group_slug", "item_slug", "body"),
                    key=("note_id",),
                    normalize_row=lambda r: (
                        str(r[0]),
                        str(r[1]),
                        None if r[2] is None else str(r[2]),
                        str(r[3]),
                    ),
                    sort_key=lambda r: (str(r[0]),),
                    allow_empty=True,
                    references=(
                        TableReference(("group_slug",), "groups", ("group_slug",)),
                        TableReference(
                            ("group_slug", "item_slug"), "items", ("group_slug", "item_slug")
                        ),
                    ),
                ),
                select_loaded_sql=(
                    "SELECT note_id, group_slug, item_slug, body FROM demo.note_loaded "
                    "WHERE ars = %s"
                ),
                insert_published_sql=(
                    "INSERT INTO published.demo_note "
                    "(release_id, note_id, group_slug, item_slug, body) "
                    "VALUES (%s, %s, %s, %s, %s)"
                ),
                select_published_sql=(
                    "SELECT note_id, group_slug, item_slug, body FROM published.demo_note "
                    "WHERE release_id = %s"
                ),
                to_published_row=lambda rid, r: (rid, r[0], r[1], r[2], r[3]),
            ),
        ),
        prepare=lambda _loaded, _pre: PreparedDatasetRelease(
            source_rows=(source,),
            manifest_extra={"sources": [{"id": source.source_id}]},
            context=None,
        ),
        render_license=lambda *, label, licence, files, **_kw: render_license_text(
            dataset_id="demo_catalog",
            label=label,
            licence=licence,
            source_credit="Demo source.",
            processor_credit="Demo processor.",
            suggested_attribution=f"Demo {label}",
            files=files,
        ),
        build_result=lambda **kw: kw,
    )


@dataclass(frozen=True)
class _DbDemoSnap:
    release: ReleaseRow
    groups: tuple[str, ...]
    items: tuple[tuple[str, str], ...]


def _load_db_demo_snap(conn: psycopg.Connection[Any], release: str) -> _DbDemoSnap:
    with conn.cursor() as cur:
        rel = load_published_release_row(cur, "demo_catalog", release)
        groups = tuple(
            str(r[0])
            for r in cur.execute(
                "SELECT group_slug FROM published.demo_group WHERE release_id = %s ORDER BY group_slug",
                (rel.release_id,),
            ).fetchall()
        )
        items = tuple(
            (str(r[0]), str(r[1]))
            for r in cur.execute(
                "SELECT group_slug, item_slug FROM published.demo_item WHERE release_id = %s ORDER BY group_slug, item_slug",
                (rel.release_id,),
            ).fetchall()
        )
    return _DbDemoSnap(release=rel, groups=groups, items=items)


@pytest.mark.timeout(30)
def test_three_table_release_and_multi_param_freeze_against_postgres(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Real PostgreSQL 3-table release, 2/3-param freeze, rollback on table 3 and cross-release isolation."""
    db.upgrade(database_url, "head")
    spec_dir, openapi_path = _write_demo_specs(tmp_path / "spec")
    inst = InstanceConfig(
        root=tmp_path, area=AreaConfig("990550028028", "Musterstadt", "municipality")
    )
    rel_spec = _build_release_spec()

    with psycopg.connect(database_url) as conn:
        _create_demo_tables(conn)
        conn.execute("INSERT INTO demo.group_loaded VALUES ('990550028028', 'alpha', 'Alpha')")
        conn.execute("INSERT INTO demo.item_loaded VALUES ('990550028028', 'alpha', 'item-1', 42)")
        # Seed a note that violates the DB CHECK constraint on table 3.
        conn.execute(
            "INSERT INTO demo.note_loaded VALUES ('990550028028', 'n1', 'alpha', 'item-1', 'FORBIDDEN')"
        )
        conn.commit()

    # 1. Breaking table 3 rolls back all rows and leaves no release or staging folder (Req 2).
    out_dir = tmp_path / "releases"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(psycopg.errors.CheckViolation):
            release_dataset(
                conn,
                inst,
                rel_spec,
                released_by="tester",
                out_dir=out_dir,
                released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
                spec_tables_dir=spec_dir,
            )

    with psycopg.connect(database_url) as conn:
        for table in (
            "core.release",
            "published.release",
            "published.source",
            "published.demo_group",
            "published.demo_item",
            "published.demo_note",
        ):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    dataset_dir = out_dir / "demo_catalog"
    assert not dataset_dir.exists() or list(dataset_dir.iterdir()) == []

    # 2. Fix table 3 and release successfully; freeze 2-param & 3-param answers under malenter_api.
    with psycopg.connect(database_url) as conn:
        conn.execute("UPDATE demo.note_loaded SET body = 'Valid note'")
        conn.commit()

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        res = release_dataset(
            conn,
            inst,
            rel_spec,
            released_by="tester",
            out_dir=out_dir,
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            spec_tables_dir=spec_dir,
        )
    assert res["row_counts"] == {"groups": 1, "items": 1, "notes": 1}
    assert (res["out_dir"] / "items.parquet").is_file()

    freeze_spec: FreezeSpec[_DbDemoSnap] = FreezeSpec(
        default_spec_path=openapi_path,
        prune_subdir=Path("v1/catalog"),
        release_type=_DbDemoSnap,
        load_release=_load_db_demo_snap,
        operations={
            "listCatalogAreas": FrozenOperation(
                list_params=lambda _d: ({},),
                build_answer=lambda d, _p: {"label": d.release.label},
            ),
            "getCatalogGroup": FrozenOperation(
                list_params=lambda d: ({"ars": d.release.ars, "group": g} for g in d.groups),
                build_answer=lambda _d, p: {"label": f"{p['ars']}:{p['group']}"},
            ),
            "getCatalogItem": FrozenOperation(
                list_params=lambda d: (
                    {"ars": d.release.ars, "group": g, "item": i} for g, i in d.items
                ),
                build_answer=lambda _d, p: {"label": f"{p['ars']}:{p['group']}:{p['item']}"},
            ),
        },
    )
    api_dir = res["out_dir"] / "api"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        written = freeze_dataset_release(conn, api_dir, freeze_spec, release="latest")
    assert {p.relative_to(api_dir).as_posix() for p in written} == {
        "v1/catalog.json",
        "v1/catalog/990550028028/groups/alpha.json",
        "v1/catalog/990550028028/groups/alpha/items/item-1.json",
    }
    assert json.loads(
        (api_dir / "v1/catalog/990550028028/groups/alpha/items/item-1.json").read_text("utf-8")
    ) == {"label": "990550028028:alpha:item-1"}

    # 3. Release 2 drops 'alpha' from groups while items still point to 'alpha':
    # must NOT resolve against Release 1's row (Req 3) and must leave Release 1 intact.
    with psycopg.connect(database_url) as conn:
        conn.execute("DELETE FROM demo.group_loaded")
        conn.execute("INSERT INTO demo.group_loaded VALUES ('990550028028', 'beta', 'Beta')")
        conn.execute("DELETE FROM demo.note_loaded")
        conn.commit()

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(ReleaseError) as ref_exc:
            release_dataset(
                conn,
                inst,
                rel_spec,
                released_by="tester",
                out_dir=out_dir,
                released_at=datetime(2026, 12, 25, 13, 0, tzinfo=UTC),
                spec_tables_dir=spec_dir,
            )
    assert "items" in str(ref_exc.value)
    assert "group_slug" in str(ref_exc.value)
    assert "alpha" in str(ref_exc.value)

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.release").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM published.demo_group").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM published.demo_item").fetchone() == (1,)
    assert [p.name for p in dataset_dir.iterdir()] == ["2026-12-25.1"]
