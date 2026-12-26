"""Unit tests for multi-table releases, total row order, references and undeclared-file guards."""

from __future__ import annotations

import csv
import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
import yaml

from malenter.instance import AreaConfig, InstanceConfig
from malenter.release import (
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    SourceRow,
    TableReference,
    populate_dataset_release_dir,
    release_dataset,
    render_license_text,
    write_dataset_release_files,
)

pytestmark = pytest.mark.unit


def _write_demo_table_specs(spec_dir: Path) -> Path:
    spec_dir.mkdir(parents=True, exist_ok=True)
    specs = {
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
                {"name": "group_slug", "type": "text", "description": "Parent group slug."},
                {"name": "item_slug", "type": "text", "description": "Item slug."},
                {"name": "score", "type": "integer", "description": "Item score."},
            ],
        },
        "published.demo_note.yaml": {
            "table": "published.demo_note",
            "description": "Invented notes table.",
            "primary_key": ["release_id", "note_id"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "note_id", "type": "text", "description": "Note id."},
                {"name": "group_slug", "type": "text", "description": "Referenced group slug."},
                {
                    "name": "item_slug",
                    "type": "text",
                    "nullable": True,
                    "description": "Optional referenced item slug.",
                },
                {"name": "body", "type": "text", "description": "Note body."},
            ],
        },
    }
    for filename, doc in specs.items():
        (spec_dir / filename).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec_dir


def _demo_exports(
    *,
    notes_allow_empty: bool = True,
    notes_parquet: bool = False,
) -> tuple[ReleaseTableExport, ReleaseTableExport, ReleaseTableExport]:
    groups = ReleaseTableExport(
        name="groups",
        table_spec_file="published.demo_group.yaml",
        file="groups.csv",
        columns=("group_slug", "title"),
        key=("group_slug",),
        normalize_row=lambda r: (str(r[0]), str(r[1])),
        sort_key=lambda r: (str(r[0]),),
        parquet=False,
    )
    items = ReleaseTableExport(
        name="items",
        table_spec_file="published.demo_item.yaml",
        file="items.csv",
        columns=("group_slug", "item_slug", "score"),
        key=("group_slug", "item_slug"),
        normalize_row=lambda r: (str(r[0]), str(r[1]), int(r[2])),
        sort_key=lambda r: (str(r[0]), str(r[1])),
        parquet=True,
        references=(TableReference(("group_slug",), "groups", ("group_slug",)),),
    )
    notes = ReleaseTableExport(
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
        parquet=notes_parquet,
        allow_empty=notes_allow_empty,
        references=(
            TableReference(("group_slug",), "groups", ("group_slug",)),
            TableReference(("group_slug", "item_slug"), "items", ("group_slug", "item_slug")),
        ),
    )
    return groups, items, notes


class _InMemoryMultiTableDb:
    """Transactional in-memory DB stub simulating three tables and rollback."""

    def __init__(self) -> None:
        self.loaded: dict[str, list[tuple[Any, ...]]] = {"groups": [], "items": [], "notes": []}
        self.committed: dict[str, list[tuple[Any, ...]]] = {
            "core.release": [],
            "published.release": [],
            "published.source": [],
            "groups": [],
            "items": [],
            "notes": [],
        }
        self._working: dict[str, list[tuple[Any, ...]]] | None = None
        self.fail_on_insert_table: str | None = None

    @property
    def active(self) -> dict[str, list[tuple[Any, ...]]]:
        return self.committed if self._working is None else self._working

    @contextmanager
    def transaction(self) -> Any:
        self._working = {k: list(v) for k, v in self.committed.items()}
        try:
            yield None
        except Exception:
            self._working = None
            raise
        else:
            self.committed = self._working
            self._working = None

    def cursor(self) -> _InMemoryCursor:
        return _InMemoryCursor(self)


class _InMemoryCursor:
    def __init__(self, db: _InMemoryMultiTableDb) -> None:
        self._db = db
        self._one: Any = None
        self._all: list[Any] = []

    def __enter__(self) -> _InMemoryCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Any = None) -> _InMemoryCursor:
        q = " ".join(query.split())
        if q.startswith("SELECT licence FROM core.dataset"):
            self._one = ("CC-BY-4.0",)
        elif q.startswith("SELECT name FROM core.area"):
            self._one = ("Musterstadt",)
        elif q.startswith("SELECT label FROM core.release"):
            self._all = [(r[2],) for r in self._db.active["core.release"]]
        elif q.startswith("INSERT INTO core.release"):
            next_id = len(self._db.active["core.release"]) + 1
            self._db.active["core.release"].append((next_id, *params))
            self._one = (next_id,)
        elif q.startswith("INSERT INTO published.release"):
            self._db.active["published.release"].append(tuple(params))
        elif "FROM demo.group" in q:
            self._all = list(self._db.loaded["groups"])
        elif "FROM demo.item" in q:
            self._all = list(self._db.loaded["items"])
        elif "FROM demo.note" in q:
            self._all = list(self._db.loaded["notes"])
        elif "FROM published.demo_group" in q:
            rel_id = params[0]
            self._all = [r[1:] for r in self._db.active["groups"] if r[0] == rel_id]
        elif "FROM published.demo_item" in q:
            rel_id = params[0]
            self._all = [r[1:] for r in self._db.active["items"] if r[0] == rel_id]
        elif "FROM published.demo_note" in q:
            rel_id = params[0]
            self._all = [r[1:] for r in self._db.active["notes"] if r[0] == rel_id]
        return self

    def executemany(self, query: str, params: Any) -> None:
        q = " ".join(query.split())
        rows = [tuple(r) for r in params]
        if "INSERT INTO published.source" in q:
            self._db.active["published.source"].extend(rows)
        elif "INSERT INTO published.demo_group" in q:
            if self._db.fail_on_insert_table == "groups":
                raise RuntimeError("boom on groups")
            self._db.active["groups"].extend(rows)
        elif "INSERT INTO published.demo_item" in q:
            if self._db.fail_on_insert_table == "items":
                raise RuntimeError("boom on items")
            self._db.active["items"].extend(rows)
        elif "INSERT INTO published.demo_note" in q:
            if self._db.fail_on_insert_table == "notes":
                raise RuntimeError("boom on notes")
            self._db.active["notes"].extend(rows)

    def fetchone(self) -> Any:
        return self._one

    def fetchall(self) -> list[Any]:
        return self._all


def _make_demo_release_spec(
    *,
    notes_allow_empty: bool = True,
    notes_parquet: bool = False,
) -> DatasetReleaseSpec[None, None, dict[str, Any]]:
    groups, items, notes = _demo_exports(
        notes_allow_empty=notes_allow_empty,
        notes_parquet=notes_parquet,
    )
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
                export=groups,
                select_loaded_sql="SELECT group_slug, title FROM demo.group WHERE ars = %s",
                insert_published_sql="INSERT INTO published.demo_group VALUES (%s, %s, %s)",
                select_published_sql="SELECT group_slug, title FROM published.demo_group WHERE release_id = %s",
                to_published_row=lambda rid, r: (rid, r[0], r[1]),
            ),
            ReleaseTableSpec(
                export=items,
                select_loaded_sql="SELECT group_slug, item_slug, score FROM demo.item WHERE ars = %s",
                insert_published_sql="INSERT INTO published.demo_item VALUES (%s, %s, %s, %s)",
                select_published_sql="SELECT group_slug, item_slug, score FROM published.demo_item WHERE release_id = %s",
                to_published_row=lambda rid, r: (rid, r[0], r[1], r[2]),
            ),
            ReleaseTableSpec(
                export=notes,
                select_loaded_sql="SELECT note_id, group_slug, item_slug, body FROM demo.note WHERE ars = %s",
                insert_published_sql="INSERT INTO published.demo_note VALUES (%s, %s, %s, %s, %s)",
                select_published_sql="SELECT note_id, group_slug, item_slug, body FROM published.demo_note WHERE release_id = %s",
                to_published_row=lambda rid, r: (rid, r[0], r[1], r[2], r[3]),
            ),
        ),
        prepare=lambda _loaded, _pre: PreparedDatasetRelease(
            source_rows=(source,),
            manifest_extra={"sources": [{"id": source.source_id}]},
            context=None,
        ),
        render_license=lambda *, label, licence, area_name, ars, files, project_name, **_kw: (
            render_license_text(
                dataset_id="demo_catalog",
                label=label,
                licence=licence,
                source_credit=f"Demo source for {area_name} ({ars}).",
                processor_credit=f"Released by {project_name or 'platform'}.",
                suggested_attribution=f"Demo catalog {label}",
                files=files,
            )
        ),
        build_result=lambda **kw: kw,
    )


def test_three_table_release_exports_all_files_deterministically_and_allows_empty(
    tmp_path: Path,
) -> None:
    """Invented 3-table release writes deterministic CSVs, Parquet, datapackage, LICENSE and manifest (Reqs 1, 4, 5, 11)."""
    spec_dir = _write_demo_table_specs(tmp_path / "specs")
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig("990550028028", "Musterstadt", "municipality"),
        project_name="Musterstadt Open Data",
    )
    ts = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    db1: Any = _InMemoryMultiTableDb()
    db1.loaded["groups"] = [("beta", "Beta"), ("alpha", "Alpha")]
    db1.loaded["items"] = [("beta", "b1", 20), ("alpha", "a2", 12), ("alpha", "a1", 10)]
    db1.loaded["notes"] = [
        ("n2", "alpha", None, "Group-level note"),
        ("n1", "alpha", "a1", "Item-level note"),
    ]

    rel_spec = _make_demo_release_spec()
    res1 = release_dataset(
        db1,
        inst,
        rel_spec,
        released_by="tester",
        out_dir=tmp_path / "run1",
        released_at=ts,
        spec_tables_dir=spec_dir,
    )
    release_dir = res1["out_dir"]
    assert release_dir == tmp_path / "run1" / "demo_catalog" / "2026-12-25.1"
    assert res1["row_counts"] == {"groups": 2, "items": 3, "notes": 2}

    expected_files = {
        "groups.csv",
        "items.csv",
        "items.parquet",
        "notes.csv",
        "datapackage.json",
        "LICENSE.txt",
        "manifest.json",
    }
    assert {p.name for p in release_dir.iterdir()} == expected_files

    # Second run with reversed loaded order yields identical bytes across every file.
    db2: Any = _InMemoryMultiTableDb()
    db2.loaded = {k: list(reversed(v)) for k, v in db1.loaded.items()}
    res2 = release_dataset(
        db2,
        inst,
        rel_spec,
        released_by="tester",
        out_dir=tmp_path / "run2",
        released_at=ts,
        spec_tables_dir=spec_dir,
    )
    for name in expected_files:
        assert (release_dir / name).read_bytes() == (res2["out_dir"] / name).read_bytes()

    with (release_dir / "items.csv").open("r", encoding="utf-8", newline="") as fh:
        assert list(csv.reader(fh)) == [
            ["group_slug", "item_slug", "score"],
            ["alpha", "a1", "10"],
            ["alpha", "a2", "12"],
            ["beta", "b1", "20"],
        ]
    assert pl.read_parquet(release_dir / "items.parquet")["item_slug"].to_list() == [
        "a1",
        "a2",
        "b1",
    ]

    manifest = json.loads((release_dir / "manifest.json").read_text("utf-8"))
    assert [f["path"] for f in manifest["files"]] == sorted(expected_files - {"manifest.json"})
    for entry in manifest["files"]:
        raw = (release_dir / entry["path"]).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()

    dp = json.loads((release_dir / "datapackage.json").read_text("utf-8"))
    assert [r["path"] for r in dp["resources"]] == ["groups.csv", "items.csv", "notes.csv"]
    assert "Files: groups.csv, items.csv, items.parquet, notes.csv" in (
        release_dir / "LICENSE.txt"
    ).read_text("utf-8")

    # Empty optional table with parquet=True writes header-only CSV and 0-row typed Parquet.
    db1.loaded["notes"] = []
    res_empty = release_dataset(
        db1,
        inst,
        _make_demo_release_spec(notes_allow_empty=True, notes_parquet=True),
        released_by="tester",
        out_dir=tmp_path / "run1",
        released_at=datetime(2026, 12, 25, 13, 0, tzinfo=UTC),
        spec_tables_dir=spec_dir,
    )
    empty_dir = res_empty["out_dir"]
    assert (empty_dir / "notes.csv").read_text("utf-8") == "note_id,group_slug,item_slug,body\n"
    empty_df = pl.read_parquet(empty_dir / "notes.parquet")
    assert empty_df.height == 0
    assert list(empty_df.columns) == ["note_id", "group_slug", "item_slug", "body"]


def test_breaking_third_table_rolls_back_all_rows_and_leaves_no_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the 3rd of 3 tables fails on insert or file write, no DB row and no folder remain (Req 2)."""
    spec_dir = _write_demo_table_specs(tmp_path / "specs")
    inst = InstanceConfig(
        root=tmp_path, area=AreaConfig("990550028028", "Musterstadt", "municipality")
    )
    db: Any = _InMemoryMultiTableDb()
    db.loaded["groups"] = [("alpha", "Alpha")]
    db.loaded["items"] = [("alpha", "a1", 10)]
    db.loaded["notes"] = [("n1", "alpha", "a1", "Ok")]
    db.fail_on_insert_table = "notes"

    out_dir = tmp_path / "releases"
    with pytest.raises(RuntimeError, match="boom on notes"):
        release_dataset(
            db,
            inst,
            _make_demo_release_spec(),
            released_by="tester",
            out_dir=out_dir,
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            spec_tables_dir=spec_dir,
        )
    assert all(len(rows) == 0 for rows in db.committed.values())
    assert not (out_dir / "demo_catalog").exists()

    # Also test failure during file staging of table 3 (notes.csv).
    from malenter import release as release_mod

    db.fail_on_insert_table = None
    real_write_csv = release_mod.write_csv

    def _fail_notes_csv(path: Path, cols: Any, rows: Any, **kwargs: Any) -> None:
        if path.name == "notes.csv":
            raise OSError("disk full on notes.csv")
        real_write_csv(path, cols, rows, **kwargs)

    monkeypatch.setattr(release_mod, "write_csv", _fail_notes_csv)
    with pytest.raises(OSError, match=r"disk full on notes\.csv"):
        release_dataset(
            db,
            inst,
            _make_demo_release_spec(),
            released_by="tester",
            out_dir=out_dir,
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            spec_tables_dir=spec_dir,
        )
    assert all(len(rows) == 0 for rows in db.committed.values())
    dataset_dir = out_dir / "demo_catalog"
    assert not dataset_dir.exists() or list(dataset_dir.iterdir()) == []


def test_intra_release_references_and_cross_release_isolation(tmp_path: Path) -> None:
    """Dangling references fail with table, column and value, never matching an earlier release (Req 3)."""
    spec_dir = _write_demo_table_specs(tmp_path / "specs")
    inst = InstanceConfig(
        root=tmp_path, area=AreaConfig("990550028028", "Musterstadt", "municipality")
    )
    db: Any = _InMemoryMultiTableDb()
    db.loaded["groups"] = [("alpha", "Alpha")]
    db.loaded["items"] = [("alpha", "a1", 10)]
    db.loaded["notes"] = []
    rel_spec = _make_demo_release_spec()

    release_dataset(
        db,
        inst,
        rel_spec,
        released_by="tester",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        spec_tables_dir=spec_dir,
    )

    # Release 2 drops 'alpha' from groups while items still point to 'alpha' (exists ONLY in Release 1).
    db.loaded["groups"] = [("beta", "Beta")]
    db.loaded["items"] = [("alpha", "a1", 10)]
    with pytest.raises(ReleaseError) as exc_info:
        release_dataset(
            db,
            inst,
            rel_spec,
            released_by="tester",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 25, 13, 0, tzinfo=UTC),
            spec_tables_dir=spec_dir,
        )
    msg = str(exc_info.value)
    assert "items" in msg and "group_slug" in msg and "alpha" in msg
    assert len(db.committed["core.release"]) == 1
    assert [p.name for p in (tmp_path / "out" / "demo_catalog").iterdir()] == ["2026-12-25.1"]

    # Composite reference pointing at nothing in table 3 fails naming table, columns and value.
    db.loaded["groups"] = [("beta", "Beta")]
    db.loaded["items"] = [("beta", "b1", 5)]
    db.loaded["notes"] = [("n1", "beta", "missing-item", "Bad composite ref")]
    with pytest.raises(ReleaseError) as comp_exc:
        release_dataset(
            db,
            inst,
            rel_spec,
            released_by="tester",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 25, 14, 0, tzinfo=UTC),
            spec_tables_dir=spec_dir,
        )
    comp_msg = str(comp_exc.value)
    assert "notes" in comp_msg and "group_slug" in comp_msg and "item_slug" in comp_msg
    assert "missing-item" in comp_msg


def test_total_sort_order_duplicate_keys_empty_guard_and_undeclared_files(tmp_path: Path) -> None:
    """Rejects duplicate sort keys, duplicate keys, disallowed empty tables, bad refs and stray files (Reqs 3, 4, 5)."""
    spec_dir = _write_demo_table_specs(tmp_path / "specs")
    groups, items, notes = _demo_exports(notes_allow_empty=False)
    common: dict[str, Any] = {
        "dataset_id": "demo_catalog",
        "label": "2026-12-25.1",
        "released_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "licence": "CC-BY-4.0",
        "ars": "990550028028",
        "area_name": "Musterstadt",
        "note": None,
        "license_text": "Files: groups.csv, items.csv, items.parquet, notes.csv\n",
        "manifest_extra": {},
        "spec_tables_dir": spec_dir,
    }

    # Disallowed empty table.
    with pytest.raises(ReleaseError, match=r"notes.*no rows.*empty"):
        write_dataset_release_files(
            tmp_path / "empty_fail",
            exports=(groups, items, notes),
            rows_by_table={
                "groups": [("alpha", "Alpha")],
                "items": [("alpha", "a1", 10)],
                "notes": [],
            },
            **common,
        )

    # Duplicate key.
    with pytest.raises(ReleaseError, match="duplicate key"):
        write_dataset_release_files(
            tmp_path / "dup_key",
            exports=(groups,),
            rows_by_table={"groups": [("alpha", "A1"), ("alpha", "A2")]},
            **common,
        )

    # Non-total sort order (two distinct keys sharing the same sort_key).
    non_total_groups = ReleaseTableExport(
        name="groups",
        table_spec_file="published.demo_group.yaml",
        file="groups.csv",
        columns=("group_slug", "title"),
        key=("group_slug",),
        normalize_row=lambda r: (str(r[0]), str(r[1])),
        sort_key=lambda r: str(r[1]),
    )
    with pytest.raises(ReleaseError, match="not total"):
        write_dataset_release_files(
            tmp_path / "dup_sort",
            exports=(non_total_groups,),
            rows_by_table={"groups": [("a", "Same"), ("b", "Same")]},
            **common,
        )

    # Undeclared file in release folder fails naming the stray file.
    stray_dir = tmp_path / "stray_target"
    stray_dir.mkdir()
    (stray_dir / "stray.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ReleaseError, match=r"undeclared.*stray\.csv"):
        populate_dataset_release_dir(
            stray_dir,
            exports=(groups,),
            rows_by_table={"groups": [("alpha", "Alpha")]},
            **common,
        )

    # Reference to an undeclared target table is rejected before writing.
    bad_ref_items = ReleaseTableExport(
        name="items",
        table_spec_file="published.demo_item.yaml",
        file="items.csv",
        columns=("group_slug", "item_slug", "score"),
        key=("group_slug", "item_slug"),
        normalize_row=lambda r: (str(r[0]), str(r[1]), int(r[2])),
        sort_key=lambda r: (str(r[0]), str(r[1])),
        references=(TableReference(("group_slug",), "ghost_table", ("group_slug",)),),
    )
    with pytest.raises(ReleaseError, match="ghost_table"):
        write_dataset_release_files(
            tmp_path / "bad_ref",
            exports=(bad_ref_items,),
            rows_by_table={"items": [("alpha", "a1", 10)]},
            **common,
        )
