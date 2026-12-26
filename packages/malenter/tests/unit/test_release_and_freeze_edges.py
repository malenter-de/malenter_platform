"""Edge-case and regression tests for multi-table release and multi-parameter freeze."""

from __future__ import annotations

import csv
import os
import stat
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from malenter.freeze import (
    ContractValidator,
    FreezeError,
    FreezeSpec,
    FrozenOperation,
    ReleaseRow,
    freeze_dataset_release,
    load_contract_validator,
    write_frozen_answers,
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
    populate_dataset_release_dir,
    release_dataset,
    write_dataset_release_files,
)

pytestmark = pytest.mark.unit


def _write_two_table_specs(spec_dir: Path) -> Path:
    spec_dir.mkdir(parents=True, exist_ok=True)
    for filename, doc in {
        "published.edge_parent.yaml": {
            "table": "published.edge_parent",
            "description": "Parent table.",
            "primary_key": ["release_id", "code"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "code", "type": "text", "description": "Parent code."},
                {"name": "weight", "type": "integer", "description": "Numeric weight."},
            ],
        },
        "published.edge_child.yaml": {
            "table": "published.edge_child",
            "description": "Child table.",
            "primary_key": ["release_id", "child_id"],
            "columns": [
                {"name": "release_id", "type": "integer", "description": "Release id."},
                {"name": "child_id", "type": "text", "description": "Child id."},
                {
                    "name": "parent_code",
                    "type": "text",
                    "nullable": False,
                    "description": "Required parent code.",
                },
            ],
        },
    }.items():
        (spec_dir / filename).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec_dir


def _write_simple_openapi(spec_path: Path) -> Path:
    doc = {
        "openapi": "3.1.0",
        "paths": {
            "/v1/items": {
                "get": {
                    "operationId": "listItems",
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
            "/v1/items/{ars}": {
                "get": {
                    "operationId": "getItem",
                    "x-frozen": True,
                    "parameters": [
                        {
                            "name": "ars",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string", "pattern": "^[0-9]{12}$"},
                        }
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
            "schemas": {
                "Payload": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["ok"],
                    "properties": {"ok": {"type": "boolean"}},
                }
            }
        },
    }
    spec_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec_path


def test_f1_frozen_answers_keep_umask_file_mode(tmp_path: Path) -> None:
    """F1: frozen JSON files must be created with 0o666 & ~umask (0o644 under umask 0o022), not 0o600."""
    spec_path = _write_simple_openapi(tmp_path / "items.openapi.yaml")
    validator = load_contract_validator(spec_path)
    old_umask = os.umask(0o022)
    try:
        written = write_frozen_answers(
            [
                ("listItems", "/v1/items", {"ok": True}),
                ("getItem", "/v1/items/990550028028", {"ok": True}),
            ],
            tmp_path / "api",
            validator=validator,
            prune_subdir=Path("v1/items"),
        )
    finally:
        os.umask(old_umask)

    for path in written:
        assert stat.S_IMODE(path.stat().st_mode) == 0o644


def _parent_export(
    *,
    name: str = "parents",
    file: str = "parents.csv",
    parquet: bool = False,
    normalize_row: Any = None,
    sort_key: Any = None,
) -> ReleaseTableExport:
    return ReleaseTableExport(
        name=name,
        table_spec_file="published.edge_parent.yaml",
        file=file,
        columns=("code", "weight"),
        key=("code",),
        normalize_row=normalize_row or (lambda r: (str(r[0]), int(r[1]))),
        sort_key=sort_key or (lambda r: (str(r[0]),)),
        parquet=parquet,
    )


def _child_export(
    *,
    name: str = "children",
    file: str = "children.csv",
    normalize_row: Any = None,
    references: tuple[TableReference, ...] = (),
) -> ReleaseTableExport:
    return ReleaseTableExport(
        name=name,
        table_spec_file="published.edge_child.yaml",
        file=file,
        columns=("child_id", "parent_code"),
        key=("child_id",),
        normalize_row=normalize_row or (lambda r: (str(r[0]), str(r[1]))),
        sort_key=lambda r: (str(r[0]),),
        references=references,
    )


def _write_edge_release(
    out_dir: Path,
    spec_dir: Path,
    *,
    exports: tuple[ReleaseTableExport, ...],
    rows_by_table: dict[str, list[tuple[Any, ...]]],
    license_text: str,
) -> Path:
    return write_dataset_release_files(
        out_dir,
        dataset_id="edges",
        exports=exports,
        label="2026-12-25.1",
        released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars="990550028028",
        area_name="Musterstadt",
        note=None,
        rows_by_table=rows_by_table,
        license_text=license_text,
        manifest_extra={},
        spec_tables_dir=spec_dir,
    )


def test_f2_license_text_must_list_every_declared_table_file(tmp_path: Path) -> None:
    """F2: release refuses a LICENSE.txt that omits any declared table file."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    parent = _parent_export()
    child = _child_export(references=(TableReference(("parent_code",), "parents", ("code",)),))
    target = tmp_path / "stage"
    target.mkdir()
    with pytest.raises(ReleaseError, match=r"children\.csv"):
        populate_dataset_release_dir(
            target,
            dataset_id="edges",
            exports=(parent, child),
            label="2026-12-25.1",
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="990550028028",
            area_name="Musterstadt",
            note=None,
            rows_by_table={"parents": [("p1", 1)], "children": [("c1", "p1")]},
            license_text="Dataset edges: only mentions parents.csv.\n",
            manifest_extra={},
            spec_tables_dir=spec_dir,
        )


def test_f4_nan_sort_key_is_rejected_as_not_a_total_order(tmp_path: Path) -> None:
    """F4: a sort key yielding NaN is not a total order and must be refused."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    nan_export = _parent_export(sort_key=lambda _r: (float("nan"),))
    for name, rows in (
        ("nan_multi", [("x", 1), ("y", 2), ("z", 3)]),
        ("nan_single", [("x", 1)]),
    ):
        with pytest.raises(
            ReleaseError,
            match=r"Table 'parents' sort_key contains NaN and is not a total order",
        ):
            _write_edge_release(
                tmp_path / name,
                spec_dir,
                exports=(nan_export,),
                rows_by_table={"parents": rows},
                license_text="Files: parents.csv\n",
            )


def test_f5_prune_subdir_must_match_datasets_own_contract_folder(tmp_path: Path) -> None:
    """F5: prune_subdir broader than the dataset's contract prefix or pointing elsewhere is refused."""
    spec_path = _write_simple_openapi(tmp_path / "items.openapi.yaml")
    rel = ReleaseRow(
        1,
        "items",
        "2026-12-25.1",
        datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "CC-BY-4.0",
        "990550028028",
        "Musterstadt",
    )
    out_dir = tmp_path / "api"
    neighbour = out_dir / "v1" / "other" / "990550028028.json"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_text('{"keep": true}\n', encoding="utf-8")

    # Too broad: Path("v1") would prune v1/other/... belonging to another dataset.
    broad_spec: FreezeSpec[ReleaseRow] = FreezeSpec(
        default_spec_path=spec_path,
        prune_subdir=Path("v1"),
        release_type=ReleaseRow,
        load_release=lambda _c, _r: rel,
        operations={
            "listItems": FrozenOperation(lambda _d: ({},), lambda _d, _p: {"ok": True}),
            "getItem": FrozenOperation(
                lambda d: ({"ars": d.ars},),
                lambda _d, _p: {"ok": True},
            ),
        },
    )
    with pytest.raises(FreezeError, match="prune_subdir"):
        freeze_dataset_release(rel, out_dir, broad_spec)
    assert neighbour.is_file()

    # Foreign folder: Path("v1/other") does not match /v1/items.
    foreign_spec: FreezeSpec[ReleaseRow] = FreezeSpec(
        default_spec_path=spec_path,
        prune_subdir=Path("v1/other"),
        release_type=ReleaseRow,
        load_release=lambda _c, _r: rel,
        operations=broad_spec.operations,
    )
    with pytest.raises(FreezeError, match="prune_subdir"):
        freeze_dataset_release(rel, out_dir, foreign_spec)
    assert neighbour.is_file()


def test_f9_non_nullable_reference_column_rejects_null_value(tmp_path: Path) -> None:
    """F9: None in a non-nullable referencing column raises ReleaseError naming table and column."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    parent = _parent_export()
    child = _child_export(
        normalize_row=lambda r: (str(r[0]), r[1]),
        references=(TableReference(("parent_code",), "parents", ("code",)),),
    )
    with pytest.raises(ReleaseError, match=r"children.*parent_code.*non-nullable"):
        _write_edge_release(
            tmp_path / "null_ref",
            spec_dir,
            exports=(parent, child),
            rows_by_table={"parents": [("p1", 1)], "children": [("c1", None)]},
            license_text="Files: parents.csv, children.csv\n",
        )


def test_l1_license_text_matches_whole_filename_not_substring(tmp_path: Path) -> None:
    """L1: LICENSE.txt must name each file as a whole filename, not as a substring of another."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    items = _parent_export(name="items", file="items.csv")
    line_items = _child_export(name="line_items", file="line_items.csv")
    rows = {"items": [("p1", 1)], "line_items": [("c1", "p1")]}

    # Prefix substring ("line_items.csv") and suffix extension ("items.csv.bak") must not match.
    for folder, text in (
        ("prefix_collision", "Dataset files: line_items.csv.\n"),
        ("suffix_collision", "Dataset files: items.csv.bak and line_items.csv.\n"),
    ):
        with pytest.raises(ReleaseError, match=r"items\.csv"):
            _write_edge_release(
                tmp_path / folder,
                spec_dir,
                exports=(items, line_items),
                rows_by_table=rows,
                license_text=text,
            )

    # Whole filenames with surrounding punctuation (comma and sentence period) succeed.
    written = _write_edge_release(
        tmp_path / "whole_names_ok",
        spec_dir,
        exports=(items, line_items),
        rows_by_table=rows,
        license_text="Dataset files: items.csv, line_items.csv.\n",
    )
    assert (written / "LICENSE.txt").is_file()


def test_l1_license_text_must_name_declared_parquet_files(tmp_path: Path) -> None:
    """L1: LICENSE.txt must name declared Parquet files alongside CSV files."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    parents = _parent_export(parquet=True)
    with pytest.raises(ReleaseError, match=r"parents\.parquet"):
        _write_edge_release(
            tmp_path / "missing_parquet_name",
            spec_dir,
            exports=(parents,),
            rows_by_table={"parents": [("p1", 1)]},
            license_text="Dataset file: parents.csv.\n",
        )

    written = _write_edge_release(
        tmp_path / "both_csv_and_parquet_named",
        spec_dir,
        exports=(parents,),
        rows_by_table={"parents": [("p1", 1)]},
        license_text="Dataset files: parents.csv and parents.parquet.\n",
    )
    assert (written / "parents.parquet").is_file()


def test_l2_prune_subdir_without_contract_operations_raises_before_writing(tmp_path: Path) -> None:
    """L2: pruning with no x-frozen operations in the contract raises before writing or pruning."""
    out_dir = tmp_path / "api"
    neighbour = out_dir / "v1" / "other" / "990550028028.json"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_text('{"keep": true}\n', encoding="utf-8")

    # 1. OpenAPI spec with no x-frozen operations via freeze_dataset_release.
    empty_spec_path = tmp_path / "no_frozen.openapi.yaml"
    empty_spec_path.write_text(
        yaml.safe_dump(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/v1/items": {
                        "get": {
                            "operationId": "listItems",
                            "x-frozen": False,
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"type": "object", "properties": {}}
                                        }
                                    }
                                }
                            },
                        }
                    }
                },
                "components": {"schemas": {}},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    rel = ReleaseRow(
        1,
        "items",
        "2026-12-25.1",
        datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "CC-BY-4.0",
        "990550028028",
        "Musterstadt",
    )
    spec: FreezeSpec[ReleaseRow] = FreezeSpec(
        default_spec_path=empty_spec_path,
        prune_subdir=Path("v1"),
        release_type=ReleaseRow,
        load_release=lambda _c, _r: rel,
        operations={},
    )
    with pytest.raises(FreezeError, match=r"Invalid prune_subdir.*no x-frozen operations"):
        freeze_dataset_release(rel, out_dir, spec)
    assert neighbour.is_file()

    # 2. Direct write_frozen_answers with a ContractValidator holding no operation_contracts.
    loaded_simple = load_contract_validator(_write_simple_openapi(tmp_path / "s.yaml"))
    validator = ContractValidator(
        operation_validators=loaded_simple._operation_validators,
        component_validators=loaded_simple._component_validators,
        spec_path=empty_spec_path,
        operation_contracts=None,
    )
    with pytest.raises(FreezeError, match=r"Invalid prune_subdir.*no x-frozen operations"):
        write_frozen_answers(
            [("listItems", "/v1/items", {"ok": True})],
            out_dir,
            validator=validator,
            prune_subdir=Path("v1"),
        )
    assert not (out_dir / "v1" / "items.json").exists()
    assert neighbour.is_file()


def test_l3_release_dataset_normalizes_each_row_once_and_writes_checked_values(
    tmp_path: Path,
) -> None:
    """L3: release_dataset normalises each published row once and writes those checked rows."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    normalize_calls: list[tuple[Any, ...]] = []

    def scale_once(row: Any) -> tuple[str, int]:
        normalize_calls.append(tuple(row))
        # Deliberately non-idempotent: a second pass would turn 25 into 2.
        return (str(row[0]).strip(), int(row[1]) // 10)

    export = _parent_export(normalize_row=scale_once)

    class _FakeCur:
        def __init__(self) -> None:
            self.inserted: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM loaded.parents" in q:
                self._all = [("p1", 250), ("p2", 400)]
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif "FROM published.edge_parent" in q:
                self._all = [row[1:] for row in self.inserted]
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "INSERT INTO published.edge_parent" in query:
                self.inserted = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCur:
            return self.cur

    rel_spec: DatasetReleaseSpec[None, None, Path | None] = DatasetReleaseSpec(
        dataset_id="edges",
        tables=(
            ReleaseTableSpec(
                export=export,
                select_loaded_sql="SELECT code, weight FROM loaded.parents WHERE ars = %s",
                insert_published_sql="INSERT INTO published.edge_parent VALUES (%s, %s, %s)",
                select_published_sql="SELECT code, weight FROM published.edge_parent WHERE release_id = %s",
                to_published_row=lambda rel_id, r: (rel_id, r[0], r[1]),
            ),
        ),
        prepare=lambda _rows, _pre: PreparedDatasetRelease(
            source_rows=(
                SourceRow(
                    source_id="src",
                    title="Source",
                    publisher="Publisher",
                    address="https://example.invalid",
                    licence="CC-BY-4.0",
                ),
            ),
            manifest_extra={},
            context=None,
        ),
        render_license=lambda *, files, **_kw: f"Files: {', '.join(files)}.\n",
        build_result=lambda *, out_dir, **_kw: out_dir,
    )
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig("990550028028", "Musterstadt", "municipality"),
    )
    conn: Any = _FakeConn()
    out_dir = release_dataset(
        conn,
        inst,
        rel_spec,
        released_by="tester",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        spec_tables_dir=spec_dir,
    )
    assert out_dir is not None
    assert len(normalize_calls) == 2
    with (out_dir / "parents.csv").open("r", encoding="utf-8", newline="") as handle:
        written_rows = list(csv.reader(handle))[1:]
    assert written_rows == [["p1", "25"], ["p2", "40"]]


def test_r2_l2_manifest_extra_cannot_overwrite_core_manifest_keys(tmp_path: Path) -> None:
    """L2: manifest_extra must not overwrite core manifest keys such as 'files' or 'dataset'."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    parents = _parent_export()
    for folder, bad_extra, expected_key in (
        ("overwrite_files", {"files": []}, "files"),
        ("overwrite_dataset", {"dataset": "hijacked"}, "dataset"),
    ):
        with pytest.raises(ReleaseError, match=expected_key):
            write_dataset_release_files(
                tmp_path / folder,
                dataset_id="edges",
                exports=(parents,),
                label="2026-12-25.1",
                released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
                licence="CC-BY-4.0",
                ars="990550028028",
                area_name="Musterstadt",
                note=None,
                rows_by_table={"parents": [("p1", 1)]},
                license_text="Dataset file: parents.csv.\n",
                manifest_extra=bad_extra,
                spec_tables_dir=spec_dir,
            )


def test_frozen_json_suffix_path_and_uuid_format_check(tmp_path: Path) -> None:
    """OpenAPI paths ending in .json write that exact path (no .json.json) and validate uuid."""
    spec_path = tmp_path / "static_json.openapi.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/api/v1/items.json": {
                        "get": {
                            "operationId": "listStaticItems",
                            "x-frozen": True,
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "additionalProperties": False,
                                                "required": ["id"],
                                                "properties": {
                                                    "id": {"type": "string", "format": "uuid"}
                                                },
                                            }
                                        }
                                    }
                                }
                            },
                        }
                    }
                },
                "components": {"schemas": {}},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    validator = load_contract_validator(spec_path)
    out_dir = tmp_path / "out"
    written = write_frozen_answers(
        [("listStaticItems", "/api/v1/items.json", {"id": "10000000-0000-4000-8000-000000000001"})],
        out_dir,
        validator=validator,
        prune_subdir=Path("api/v1"),
    )
    assert written == [out_dir / "api" / "v1" / "items.json"]
    assert not (out_dir / "api" / "v1" / "items.json.json").exists()

    with pytest.raises(ValueError, match="uuid"):
        validator.validate("listStaticItems", "/api/v1/items.json", {"id": "not-a-uuid"})
