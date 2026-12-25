"""Unit tests for multi-parameter OpenAPI freeze, filename safety and scoped pruning."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from malenter import freeze as freeze_mod
from malenter.freeze import (
    ContractValidationError,
    FreezeError,
    FreezeSpec,
    FrozenOperation,
    ReleaseRow,
    build_frozen_answers,
    freeze_dataset_release,
    load_contract_validator,
    write_frozen_answers,
)

pytestmark = pytest.mark.unit


def _write_multi_param_openapi(spec_path: Path) -> Path:
    doc = {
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
            "/v1/catalog/{ars}": {
                "get": {
                    "operationId": "getCatalogArea",
                    "x-frozen": True,
                    "parameters": [{"$ref": "#/components/parameters/Ars"}],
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
                        {"$ref": "#/components/parameters/Group"},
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
                        {"$ref": "#/components/parameters/Group"},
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
            "/v1/catalog/{ars}/years/{year}": {
                "get": {
                    "operationId": "getCatalogYear",
                    "x-frozen": True,
                    "parameters": [
                        {"$ref": "#/components/parameters/Ars"},
                        {
                            "name": "year",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer", "minimum": 1900},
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
            "/v1/catalog/{ars}/live": {
                "get": {
                    "operationId": "liveOnly",
                    "parameters": [{"$ref": "#/components/parameters/Ars"}],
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
                },
                "Group": {
                    "name": "group",
                    "in": "path",
                    "required": True,
                    "schema": {"$ref": "#/components/schemas/GroupSlug"},
                },
            },
            "schemas": {
                "GroupSlug": {"type": "string", "enum": ["alpha", "beta_1", "gamma-2"]},
                "Payload": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["label"],
                    "properties": {"label": {"type": "string"}},
                },
            },
        },
    }
    spec_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return spec_path


@dataclass(frozen=True)
class _DemoSnap:
    release: ReleaseRow
    ars: str
    groups: tuple[str, ...]
    items: tuple[tuple[str, str], ...]
    years: tuple[Any, ...] = (2025,)


def _sample_rel() -> ReleaseRow:
    return ReleaseRow(
        1,
        "demo_catalog",
        "2026-12-25.1",
        datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "CC-BY-4.0",
        "990550028028",
        "Musterstadt",
    )


def _make_demo_freeze_spec(spec_path: Path) -> FreezeSpec[_DemoSnap]:
    return FreezeSpec(
        default_spec_path=spec_path,
        prune_subdir=Path("v1/catalog"),
        release_type=_DemoSnap,
        load_release=lambda _c, _r: (_ for _ in ()).throw(AssertionError("unused")),
        operations={
            "listCatalogAreas": FrozenOperation(
                list_params=lambda _d: ({},),
                build_answer=lambda _d, _p: {"label": "areas"},
            ),
            "getCatalogArea": FrozenOperation(
                list_params=lambda d: ({"ars": d.ars},),
                build_answer=lambda _d, p: {"label": f"area:{p['ars']}"},
            ),
            "getCatalogGroup": FrozenOperation(
                list_params=lambda d: ({"ars": d.ars, "group": g} for g in d.groups),
                build_answer=lambda _d, p: {"label": f"group:{p['ars']}:{p['group']}"},
            ),
            "getCatalogItem": FrozenOperation(
                list_params=lambda d: ({"ars": d.ars, "group": g, "item": i} for g, i in d.items),
                build_answer=lambda _d, p: {"label": f"item:{p['ars']}:{p['group']}:{p['item']}"},
            ),
            "getCatalogYear": FrozenOperation(
                list_params=lambda d: ({"ars": d.ars, "year": y} for y in d.years),
                build_answer=lambda _d, p: {"label": f"year:{p['ars']}:{p['year']}"},
            ),
        },
    )


def test_multi_parameter_freeze_two_and_three_params_and_scoped_pruning(tmp_path: Path) -> None:
    """Invented dataset freezes 0-, 1-, 2-, and 3-param answers and prunes only its folder (Reqs 6, 8, 11)."""
    spec_path = _write_multi_param_openapi(tmp_path / "catalog.openapi.yaml")
    snap = _DemoSnap(
        release=_sample_rel(),
        ars="990550028028",
        groups=("alpha", "beta_1"),
        items=(("alpha", "item-1"), ("beta_1", "item_2")),
        years=(2025,),
    )
    freeze_spec = _make_demo_freeze_spec(spec_path)

    out_dir = tmp_path / "api"
    stale_nested = out_dir / "v1/catalog/990550028028/groups/old/items/x.json"
    sibling_ds = out_dir / "v1/other-dataset/990550028028.json"
    sibling_root = out_dir / "v1/other-dataset.json"
    readme = out_dir / "README.md"
    for p in (stale_nested, sibling_ds, sibling_root, readme):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"keep": true}\n', encoding="utf-8")

    written = freeze_dataset_release(snap, out_dir, freeze_spec)
    assert {p.relative_to(out_dir).as_posix() for p in written} == {
        "v1/catalog.json",
        "v1/catalog/990550028028.json",
        "v1/catalog/990550028028/groups/alpha.json",
        "v1/catalog/990550028028/groups/beta_1.json",
        "v1/catalog/990550028028/groups/alpha/items/item-1.json",
        "v1/catalog/990550028028/groups/beta_1/items/item_2.json",
        "v1/catalog/990550028028/years/2025.json",
    }
    assert not stale_nested.exists()
    assert not (out_dir / "v1/catalog/990550028028/groups/old").exists()
    assert sibling_ds.is_file()
    assert sibling_root.is_file()
    assert readme.is_file()


def test_freeze_rejects_missing_extra_duplicate_and_undeclared_params(tmp_path: Path) -> None:
    """Missing handler, extra handler, duplicate address and undeclared param all fail by name (Req 6)."""
    spec_path = _write_multi_param_openapi(tmp_path / "catalog.openapi.yaml")
    validator = load_contract_validator(spec_path)
    base_spec = _make_demo_freeze_spec(spec_path)
    snap = _DemoSnap(_sample_rel(), "990550028028", ("alpha",), (("alpha", "i1"),))

    # 1. Frozen operation without a function.
    ops_missing = {k: v for k, v in base_spec.operations.items() if k != "getCatalogItem"}
    with pytest.raises(FreezeError, match="getCatalogItem"):
        build_frozen_answers(
            snap,
            FreezeSpec(
                spec_path, Path("v1/catalog"), _DemoSnap, base_spec.load_release, ops_missing
            ),
            validator=validator,
        )

    # 2. Function without an x-frozen operation (liveOnly is not marked x-frozen).
    ops_extra = {
        **base_spec.operations,
        "liveOnly": FrozenOperation(lambda _d: (), lambda _d, _p: {"label": "x"}),
    }
    with pytest.raises(FreezeError, match="liveOnly"):
        build_frozen_answers(
            snap,
            FreezeSpec(spec_path, Path("v1/catalog"), _DemoSnap, base_spec.load_release, ops_extra),
            validator=validator,
        )

    # 3. Two answers with one address within one operation.
    dup_snap = _DemoSnap(_sample_rel(), "990550028028", ("alpha", "alpha"), ())
    with pytest.raises(FreezeError, match=r"/v1/catalog/990550028028/groups/alpha"):
        build_frozen_answers(dup_snap, base_spec, validator=validator)

    # 4. Two different operations colliding on one address.
    collide_spec_path = tmp_path / "collide.openapi.yaml"
    collide_spec_path.write_text(
        yaml.safe_dump(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/v1/x/fixed": {
                        "get": {
                            "operationId": "getFixed",
                            "x-frozen": True,
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"$ref": "#/components/schemas/P"}
                                        }
                                    }
                                }
                            },
                        }
                    },
                    "/v1/x/{slug}": {
                        "get": {
                            "operationId": "getSlug",
                            "x-frozen": True,
                            "parameters": [
                                {
                                    "name": "slug",
                                    "in": "path",
                                    "required": True,
                                    "schema": {"type": "string"},
                                }
                            ],
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"$ref": "#/components/schemas/P"}
                                        }
                                    }
                                }
                            },
                        }
                    },
                },
                "components": {"schemas": {"P": {"type": "object"}}},
            }
        ),
        encoding="utf-8",
    )
    collide_validator = load_contract_validator(collide_spec_path)
    collide_spec: FreezeSpec[_DemoSnap] = FreezeSpec(
        collide_spec_path,
        Path("v1/x"),
        _DemoSnap,
        base_spec.load_release,
        {
            "getFixed": FrozenOperation(lambda _d: ({},), lambda _d, _p: {}),
            "getSlug": FrozenOperation(lambda _d: ({"slug": "fixed"},), lambda _d, _p: {}),
        },
    )
    with pytest.raises(FreezeError, match=r"/v1/x/fixed.*getFixed.*getSlug"):
        build_frozen_answers(snap, collide_spec, validator=collide_validator)

    # 5. Parameter not listed in the contract.
    ops_extra_param = {
        **base_spec.operations,
        "getCatalogGroup": FrozenOperation(
            list_params=lambda d: ({"ars": d.ars, "group": "alpha", "ghost": "x"},),
            build_answer=lambda _d, _p: {"label": "x"},
        ),
    }
    with pytest.raises(FreezeError, match=r"getCatalogGroup.*ghost"):
        build_frozen_answers(
            snap,
            FreezeSpec(
                spec_path, Path("v1/catalog"), _DemoSnap, base_spec.load_release, ops_extra_param
            ),
            validator=validator,
        )

    # 6. Missing required contract parameter.
    ops_missing_param = {
        **base_spec.operations,
        "getCatalogGroup": FrozenOperation(
            list_params=lambda d: ({"ars": d.ars},),
            build_answer=lambda _d, _p: {"label": "x"},
        ),
    }
    with pytest.raises(FreezeError, match=r"getCatalogGroup.*group"):
        build_frozen_answers(
            snap,
            FreezeSpec(
                spec_path, Path("v1/catalog"), _DemoSnap, base_spec.load_release, ops_missing_param
            ),
            validator=validator,
        )


@pytest.mark.parametrize(
    "bad_item",
    [
        pytest.param("..", id="dot-dot-traversal"),
        pytest.param("/", id="slash-alone"),
        pytest.param("sub/item", id="embedded-slash"),
        pytest.param("", id="empty-string"),
        pytest.param("Capital", id="capital-letter"),
        pytest.param("valid\n", id="trailing-newline"),
    ],
)
def test_freeze_rejects_unsafe_parameter_filename_segments(
    tmp_path: Path,
    bad_item: str,
) -> None:
    """Parameters becoming filenames refuse '..', '/', empty and capital letters (Req 7, F6)."""
    spec_path = _write_multi_param_openapi(tmp_path / "catalog.openapi.yaml")
    freeze_spec = _make_demo_freeze_spec(spec_path)
    snap = _DemoSnap(_sample_rel(), "990550028028", ("alpha",), (("alpha", bad_item),))
    with pytest.raises(FreezeError, match=r"parameter 'item'.*not a safe filename segment"):
        freeze_dataset_release(snap, tmp_path / "api", freeze_spec)
    assert not (tmp_path / "api").exists()


def test_freeze_rejects_pattern_enum_bool_and_preserves_old_answers_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rejects contract pattern/enum/type violations, unsafe prune_subdir, and preserves old files on failure (Reqs 7, 8)."""
    spec_path = _write_multi_param_openapi(tmp_path / "catalog.openapi.yaml")
    validator = load_contract_validator(spec_path)
    freeze_spec = _make_demo_freeze_spec(spec_path)

    # Matches [a-z0-9_-]+, but violates ^[0-9]{12}$ in contract.
    with pytest.raises(FreezeError, match=r"ars.*OpenAPI contract"):
        freeze_dataset_release(
            _DemoSnap(_sample_rel(), "not-12-digits", (), ()), tmp_path / "a1", freeze_spec
        )

    # Matches [a-z0-9_-]+, but not in GroupSlug enum.
    with pytest.raises(FreezeError, match=r"group.*OpenAPI contract"):
        freeze_dataset_release(
            _DemoSnap(_sample_rel(), "990550028028", ("unknown_group",), ()),
            tmp_path / "a2",
            freeze_spec,
        )

    # Rejects bool passed for integer parameter and integer below minimum.
    with pytest.raises(FreezeError, match="year"):
        freeze_dataset_release(
            _DemoSnap(_sample_rel(), "990550028028", (), (), years=(True,)),
            tmp_path / "a3",
            freeze_spec,
        )
    with pytest.raises(FreezeError, match=r"year.*OpenAPI contract"):
        freeze_dataset_release(
            _DemoSnap(_sample_rel(), "990550028028", (), (), years=(1800,)),
            tmp_path / "a4",
            freeze_spec,
        )

    # Existing answers are NOT pruned when a new answer fails schema validation.
    out_dir = tmp_path / "preserve"
    existing = out_dir / "v1/catalog/990550028028.json"
    existing.parent.mkdir(parents=True)
    existing.write_text('{"label": "old"}\n', encoding="utf-8")
    with pytest.raises(ContractValidationError):
        write_frozen_answers(
            [
                ("listCatalogAreas", "/v1/catalog", {"label": "ok"}),
                ("getCatalogArea", "/v1/catalog/990550028028", {"wrong": 1}),
            ],
            out_dir,
            validator=validator,
            prune_subdir=Path("v1/catalog"),
        )
    assert existing.read_text("utf-8") == '{"label": "old"}\n'
    assert not (out_dir / "v1/catalog.json").exists()

    # Existing stale answers are NOT pruned if writing one of the new files fails mid-way.
    stale = out_dir / "v1/catalog/990550099099.json"
    stale.write_text('{"label": "stale"}\n', encoding="utf-8")
    real_write = freeze_mod._write_text_atomic
    calls = 0

    def _fail_second_write(path: Path, content: str) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated disk error")
        real_write(path, content)

    monkeypatch.setattr(freeze_mod, "_write_text_atomic", _fail_second_write)
    with pytest.raises(OSError, match="simulated disk error"):
        write_frozen_answers(
            [
                ("listCatalogAreas", "/v1/catalog", {"label": "ok"}),
                ("getCatalogArea", "/v1/catalog/990550028028", {"label": "new"}),
            ],
            out_dir,
            validator=validator,
            prune_subdir=Path("v1/catalog"),
        )
    assert stale.is_file()
    monkeypatch.setattr(freeze_mod, "_write_text_atomic", real_write)

    # Unsafe prune_subdir values are rejected before writing or pruning anything.
    for bad_prune in (Path(".."), Path(), Path("/tmp"), Path("v1/../../escape")):
        with pytest.raises(FreezeError, match="prune_subdir"):
            write_frozen_answers(
                [("listCatalogAreas", "/v1/catalog", {"label": "ok"})],
                out_dir,
                validator=validator,
                prune_subdir=bad_prune,
            )
    assert stale.is_file()
