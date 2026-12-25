"""Regression tests reproducing review 1 findings (F1, F2, F4, F5, F9)."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from malenter.freeze import (
    FreezeError,
    FreezeSpec,
    FrozenOperation,
    ReleaseRow,
    freeze_dataset_release,
    load_contract_validator,
    write_frozen_answers,
)
from malenter.release import (
    ReleaseError,
    ReleaseTableExport,
    TableReference,
    populate_dataset_release_dir,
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


def test_f2_license_text_must_list_every_declared_table_file(tmp_path: Path) -> None:
    """F2: release refuses a LICENSE.txt that omits any declared table file."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    parent = ReleaseTableExport(
        name="parents",
        table_spec_file="published.edge_parent.yaml",
        file="parents.csv",
        columns=("code", "weight"),
        key=("code",),
        normalize_row=lambda r: (str(r[0]), int(r[1])),
        sort_key=lambda r: (str(r[0]),),
    )
    child = ReleaseTableExport(
        name="children",
        table_spec_file="published.edge_child.yaml",
        file="children.csv",
        columns=("child_id", "parent_code"),
        key=("child_id",),
        normalize_row=lambda r: (str(r[0]), str(r[1])),
        sort_key=lambda r: (str(r[0]),),
        references=(TableReference(("parent_code",), "parents", ("code",)),),
    )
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
            rows_by_table={
                "parents": [("p1", 1)],
                "children": [("c1", "p1")],
            },
            license_text="Dataset edges: only mentions parents.csv.\n",
            manifest_extra={},
            spec_tables_dir=spec_dir,
        )


def test_f4_nan_sort_key_is_rejected_as_not_a_total_order(tmp_path: Path) -> None:
    """F4: a sort key yielding NaN is not a total order and must be refused."""
    spec_dir = _write_two_table_specs(tmp_path / "specs")
    nan_export = ReleaseTableExport(
        name="parents",
        table_spec_file="published.edge_parent.yaml",
        file="parents.csv",
        columns=("code", "weight"),
        key=("code",),
        normalize_row=lambda r: (str(r[0]), int(r[1])),
        sort_key=lambda _r: (float("nan"),),
    )
    with pytest.raises(ReleaseError, match=r"not total|NaN|order"):
        write_dataset_release_files(
            tmp_path / "nan_multi",
            dataset_id="edges",
            exports=(nan_export,),
            label="2026-12-25.1",
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="990550028028",
            area_name="Musterstadt",
            note=None,
            rows_by_table={"parents": [("x", 1), ("y", 2), ("z", 3)]},
            license_text="Files: parents.csv\n",
            manifest_extra={},
            spec_tables_dir=spec_dir,
        )

    # Single-row table with NaN sort key is also rejected.
    with pytest.raises(ReleaseError, match=r"not total|NaN|order"):
        write_dataset_release_files(
            tmp_path / "nan_single",
            dataset_id="edges",
            exports=(nan_export,),
            label="2026-12-25.1",
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="990550028028",
            area_name="Musterstadt",
            note=None,
            rows_by_table={"parents": [("x", 1)]},
            license_text="Files: parents.csv\n",
            manifest_extra={},
            spec_tables_dir=spec_dir,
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
    parent = ReleaseTableExport(
        name="parents",
        table_spec_file="published.edge_parent.yaml",
        file="parents.csv",
        columns=("code", "weight"),
        key=("code",),
        normalize_row=lambda r: (str(r[0]), int(r[1])),
        sort_key=lambda r: (str(r[0]),),
    )
    child = ReleaseTableExport(
        name="children",
        table_spec_file="published.edge_child.yaml",
        file="children.csv",
        columns=("child_id", "parent_code"),
        key=("child_id",),
        normalize_row=lambda r: (str(r[0]), r[1]),
        sort_key=lambda r: (str(r[0]),),
        references=(TableReference(("parent_code",), "parents", ("code",)),),
    )
    with pytest.raises(ReleaseError, match=r"children.*parent_code.*non-nullable"):
        write_dataset_release_files(
            tmp_path / "null_ref",
            dataset_id="edges",
            exports=(parent, child),
            label="2026-12-25.1",
            released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="990550028028",
            area_name="Musterstadt",
            note=None,
            rows_by_table={
                "parents": [("p1", 1)],
                "children": [("c1", None)],
            },
            license_text="Files: parents.csv, children.csv\n",
            manifest_extra={},
            spec_tables_dir=spec_dir,
        )
