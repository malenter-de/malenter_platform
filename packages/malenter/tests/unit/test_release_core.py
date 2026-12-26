"""Unit tests for shared dataset registration, release, export and freeze primitives in ``malenter``."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest
import yaml

from malenter import config
from malenter import freeze as freeze_mod
from malenter import release as release_mod
from malenter.export import (
    ColumnSpec,
    TableSpec,
    build_datapackage,
    file_digest_and_size,
    format_csv_cell,
    frictionless_field_from_column,
    load_table_spec,
    polars_dtype_for_pg_type,
    resolve_spec_tables_dir,
    write_csv,
    write_datapackage,
    write_parquet,
)
from malenter.freeze import (
    ContractValidationError,
    ProblemError,
    ReleaseRow,
    area_dict,
    format_iso_utc,
    load_contract_validator,
    load_published_release_row,
    release_dict,
    write_frozen_answers,
)
from malenter.register import (
    DatasetConfig,
    RegisterError,
    RegisterOutcome,
    RegisterResult,
    format_register_summary,
    load_instance_datasets,
    register_datasets,
)
from malenter.register import main as register_main
from malenter.release import (
    CC_BY_4_0_URL,
    ReleaseError,
    build_manifest_files,
    commit_staged_dir,
    ensure_utc,
    fetch_area_name,
    fetch_dataset_licence,
    insert_release_rows,
    license_title_and_url,
    next_release_label,
    render_license_text,
    stage_release_dir,
    validate_released_by,
    write_manifest,
)

pytestmark = pytest.mark.unit


class _FakeDatasetStore:
    def __init__(self) -> None:
        self.rows: dict[str, tuple[str, str, str, str]] = {}
        self.fail_privilege = False

    def cursor(self) -> _FakeDatasetCursor:
        return _FakeDatasetCursor(self)

    @contextmanager
    def transaction(self) -> Any:
        yield None

    def __enter__(self) -> _FakeDatasetStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class _FakeDatasetCursor:
    def __init__(self, store: _FakeDatasetStore) -> None:
        self._store = store
        self._one: Any = None

    def __enter__(self) -> _FakeDatasetCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeDatasetCursor:
        if self._store.fail_privilege:
            msg = "permission denied for table dataset"
            raise psycopg.errors.InsufficientPrivilege(msg)
        q = " ".join(query.split())
        if q.startswith("SELECT title, description, licence, cadence FROM core.dataset"):
            self._one = self._store.rows.get(str(params[0]))
        elif q.startswith("INSERT INTO core.dataset"):
            dataset_id, title, description, licence, cadence = params
            self._store.rows[str(dataset_id)] = (
                str(title),
                str(description),
                str(licence),
                str(cadence),
            )
        elif q.startswith("UPDATE core.dataset"):
            title, description, licence, cadence, dataset_id = params
            self._store.rows[str(dataset_id)] = (
                str(title),
                str(description),
                str(licence),
                str(cadence),
            )
        return self

    def fetchone(self) -> Any:
        return self._one


def test_register_loads_and_upserts_multiple_datasets_from_instance_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        (
            '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
            "[datasets.bevoelkerung]\n"
            'title = "Bevölkerung Musterstadt"\n'
            'description = "Einwohnerzahlen Musterstadt"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'cadence = "yearly"\n\n'
            "[datasets.haushalt]\n"
            'title = "Haushalt Musterstadt"\n'
            'description = "Haushaltspläne Musterstadt"\n'
            'licence = "CC-BY-4.0"\n'
            'cadence = "yearly"\n'
        ),
        encoding="utf-8",
    )

    loaded = load_instance_datasets(inst_dir)
    assert [d.id for d in loaded] == ["bevoelkerung", "haushalt"]

    store: Any = _FakeDatasetStore()
    first = register_datasets(store, inst_dir)
    assert [(o.dataset.id, o.action) for o in first.outcomes] == [
        ("bevoelkerung", "created"),
        ("haushalt", "created"),
    ]
    assert "bevoelkerung: created (DL-DE-BY-2.0, yearly)" in format_register_summary(first)

    second = register_datasets(store, inst_dir)
    assert all(o.action == "unchanged" for o in second.outcomes)

    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@127.0.0.1:5433/db")
    monkeypatch.setattr(psycopg, "connect", lambda _url: store)
    assert register_main(["--instance", str(inst_dir)]) == 0
    out = capsys.readouterr().out
    assert "bevoelkerung: unchanged" in out
    assert "haushalt: unchanged" in out

    store.fail_privilege = True
    with pytest.raises(RegisterError, match=r"owner"):
        register_datasets(store, inst_dir)

    assert (
        format_register_summary(
            RegisterResult(
                outcomes=(
                    RegisterOutcome(
                        dataset=DatasetConfig("x", "T", "D", "CC-BY-4.0", "daily"),
                        action="updated",
                    ),
                )
            )
        )
        == "x: updated (CC-BY-4.0, daily) — T"
    )


def test_export_reads_table_spec_writes_csv_parquet_and_datapackage(tmp_path: Path) -> None:
    specs_dir = resolve_spec_tables_dir()
    assert (specs_dir / "published.release.yaml").is_file()

    spec_path = tmp_path / "published.sample.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "table": "published.sample",
                "description": "Sample published rows.",
                "primary_key": ["release_id", "code"],
                "columns": [
                    {"name": "release_id", "type": "integer", "description": "Release id."},
                    {"name": "code", "type": "char(4)", "description": "Four-char code."},
                    {"name": "count", "type": "integer", "description": "Count.", "unit": "item"},
                    {"name": "flag", "type": "boolean", "nullable": True, "description": "Flag."},
                    {"name": "tags", "type": "text[]", "description": "Tag list."},
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    table_spec = load_table_spec(spec_path)
    assert isinstance(table_spec, TableSpec)
    assert table_spec.primary_key == ("code",)
    assert tuple(c.name for c in table_spec.columns) == ("code", "count", "flag", "tags")
    assert polars_dtype_for_pg_type("integer") == pl.Int32()
    assert frictionless_field_from_column(ColumnSpec("code", "char(4)", "Four-char code."))[
        "constraints"
    ] == {"required": True, "minLength": 4, "maxLength": 4}

    rows = [("A001", 10, True, ["x", "y"]), ("A002", 20, None, [])]
    csv_path = tmp_path / "sample.csv"
    pq_path = tmp_path / "sample.parquet"
    write_csv(csv_path, ("code", "count", "flag", "tags"), rows)
    write_parquet(pq_path, table_spec, ("code", "count", "flag", "tags"), rows)

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        parsed_csv = list(csv.reader(fh))
    assert parsed_csv == [
        ["code", "count", "flag", "tags"],
        ["A001", "10", "true", "x y"],
        ["A002", "20", "", ""],
    ]
    assert format_csv_cell(datetime(2026, 12, 17, 10, 0, tzinfo=timezone(timedelta(hours=1)))) == (
        "2026-12-17T09:00:00+00:00"
    )

    df = pl.read_parquet(pq_path)
    assert df.height == 2
    assert df["count"].to_list() == [10, 20]

    size, digest = file_digest_and_size(csv_path)
    dp = build_datapackage(
        dataset_name="sample",
        version="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        licence_id="CC-BY-4.0",
        licence_title="Creative Commons Attribution 4.0 International (CC BY 4.0)",
        licence_url=CC_BY_4_0_URL,
        resources=[("sample", "sample.csv", table_spec, size, digest)],
    )
    dp_path = tmp_path / "datapackage.json"
    write_datapackage(dp_path, dp)
    parsed_dp = json.loads(dp_path.read_text(encoding="utf-8"))
    assert parsed_dp["resources"][0]["hash"] == f"sha256:{digest}"


def test_release_helpers_label_rows_manifest_license_and_staging(tmp_path: Path) -> None:
    assert validate_released_by("  Alice  ") == "Alice"
    with pytest.raises(ReleaseError, match="released_by"):
        validate_released_by("   ")

    assert ensure_utc(datetime(2026, 12, 17, 10, 0)).tzinfo == UTC
    assert license_title_and_url("CC-BY-4.0")[1] == CC_BY_4_0_URL

    text = render_license_text(
        dataset_id="sample",
        label="2026-12-17.1",
        licence="CC-BY-4.0",
        source_credit="Source credit.",
        processor_credit="Processor credit.",
        suggested_attribution="Sample attribution.",
    )
    assert "Dataset: sample (release 2026-12-17.1)" in text
    assert "1. Source credit." in text
    assert '"Sample attribution."' in text

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []
            self.queries: list[str] = []

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            self.queries.append(q)
            if "FROM core.release" in q:
                self._all = [("2026-12-17.1",), ("2026-12-17.9",)]
            elif "FROM core.dataset" in q:
                self._one = ("CC-BY-4.0",)
            elif "FROM core.area" in q:
                self._one = ("Musterstadt",)
            elif q.startswith("INSERT INTO core.release"):
                self._one = (7,)
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    cur: Any = _FakeCur()
    assert next_release_label(cur, "sample", "2026-12-17") == "2026-12-17.10"
    assert (
        fetch_dataset_licence(
            cur, "sample", tmp_path, register_command="python -m malenter.register"
        )
        == "CC-BY-4.0"
    )
    assert fetch_area_name(cur, "999990000000", "Fallback") == "Musterstadt"
    rel_id = insert_release_rows(
        cur,
        dataset_id="sample",
        label="2026-12-17.10",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        released_by="Alice",
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note="Note",
    )
    assert rel_id == 7

    def populate(stage: Path) -> None:
        (stage / "a.txt").write_text("hello\n", encoding="utf-8")
        files = build_manifest_files(stage, ("a.txt",))
        write_manifest(
            stage / "manifest.json",
            dataset_id="sample",
            label="2026-12-17.10",
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="999990000000",
            area_name="Musterstadt",
            note="Note",
            files=files,
            extra={"custom": 1},
        )

    staged, target = stage_release_dir(tmp_path, "sample", "2026-12-17.10", populate)
    committed = commit_staged_dir(staged, target, label="2026-12-17.10", release_id=7)
    assert committed == tmp_path / "sample" / "2026-12-17.10"
    manifest = json.loads((committed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["custom"] == 1
    assert manifest["files"][0]["sha256"] == hashlib.sha256(b"hello\n").hexdigest()


def test_freeze_helpers_validate_and_write_answers_and_load_release_row(tmp_path: Path) -> None:
    rel = ReleaseRow(
        release_id=1,
        dataset_id="sample",
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 14, 0, tzinfo=timezone(timedelta(hours=2))),
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note=None,
    )
    assert format_iso_utc(rel.released_at) == "2026-12-17T12:00:00Z"
    assert release_dict(rel) == {
        "label": "2026-12-17.1",
        "released_at": "2026-12-17T12:00:00Z",
        "licence": "CC-BY-4.0",
    }
    assert area_dict("999990000000", "Musterstadt") == {
        "ars": "999990000000",
        "name": "Musterstadt",
    }

    class _Cur:
        def __init__(self, row: Any, available: list[tuple[str]]) -> None:
            self._row = row
            self._available = available

        def execute(self, _query: str, _params: Any = None) -> _Cur:
            return self

        def fetchone(self) -> Any:
            return self._row

        def fetchall(self) -> list[tuple[str]]:
            return self._available

    loaded = load_published_release_row(
        _Cur(  # type: ignore[arg-type]
            (
                1,
                "sample",
                "2026-12-17.1",
                rel.released_at,
                "CC-BY-4.0",
                "999990000000  ",
                "Musterstadt",
                None,
            ),
            [],
        ),
        "sample",
    )
    assert loaded.ars == "999990000000"

    with pytest.raises(ProblemError) as missing_exc:
        load_published_release_row(
            _Cur(None, [("2026-12-17.1",)]),  # type: ignore[arg-type]
            "sample",
            "2026-12-17.9",
        )
    assert missing_exc.value.code == "unknown_release"
    assert missing_exc.value.allowed == ("2026-12-17.1",)

    spec_path = tmp_path / "sample.openapi.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/v1/sample": {
                        "get": {
                            "operationId": "getSample",
                            "x-frozen": True,
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"$ref": "#/components/schemas/Sample"}
                                        }
                                    }
                                }
                            },
                        }
                    }
                },
                "components": {
                    "schemas": {
                        "Sample": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["name"],
                            "properties": {"name": {"type": "string"}},
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    validator = load_contract_validator(spec_path)
    out_dir = tmp_path / "api"
    written = write_frozen_answers(
        [("getSample", "/v1/sample", {"name": "Musterstadt"})],
        out_dir,
        validator=validator,
        prune_subdir=Path("v1/sample"),
    )
    assert written == [out_dir / "v1" / "sample.json"]

    with pytest.raises(ContractValidationError) as bad_exc:
        write_frozen_answers(
            [("getSample", "/v1/sample", {"wrong": 1})],
            tmp_path / "bad_api",
            validator=validator,
        )
    assert bad_exc.value.address == "/v1/sample"
    assert not (tmp_path / "bad_api").exists()


def test_export_supports_date_columns_in_csv_parquet_and_datapackage(tmp_path: Path) -> None:
    """PostgreSQL ``date`` columns map to ISO CSV dates, ``pl.Date`` Parquet and Frictionless ``date``."""
    spec_path = tmp_path / "published.dates.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "table": "published.dates",
                "description": "Date series.",
                "primary_key": ["release_id", "reference_date"],
                "columns": [
                    {"name": "release_id", "type": "integer", "description": "Release id."},
                    {"name": "reference_date", "type": "date", "description": "Reference date."},
                    {
                        "name": "optional_date",
                        "type": "date",
                        "nullable": True,
                        "description": "Optional date.",
                    },
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    table_spec = load_table_spec(spec_path)
    assert polars_dtype_for_pg_type("date") == pl.Date()
    assert frictionless_field_from_column(table_spec.columns[0]) == {
        "name": "reference_date",
        "type": "date",
        "title": "Reference date",
        "description": "Reference date.",
        "constraints": {"required": True},
    }

    rows = [(date(2025, 12, 31), None), (date(2024, 12, 31), date(2024, 6, 30))]
    csv_path = tmp_path / "dates.csv"
    pq_path = tmp_path / "dates.parquet"
    write_csv(csv_path, ("reference_date", "optional_date"), rows)
    write_parquet(pq_path, table_spec, ("reference_date", "optional_date"), rows)

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        assert list(csv.reader(fh)) == [
            ["reference_date", "optional_date"],
            ["2025-12-31", ""],
            ["2024-12-31", "2024-06-30"],
        ]

    df = pl.read_parquet(pq_path)
    assert dict(df.schema) == {"reference_date": pl.Date, "optional_date": pl.Date}
    assert df["reference_date"].to_list() == [date(2025, 12, 31), date(2024, 12, 31)]
    assert df["optional_date"].to_list() == [None, date(2024, 6, 30)]

    # Rejects datetime passed for a date column.
    with pytest.raises(ValueError, match="date"):
        write_parquet(
            tmp_path / "bad.parquet",
            table_spec,
            ("reference_date", "optional_date"),
            [(datetime(2025, 12, 31, 0, 0, tzinfo=UTC), None)],
        )


def test_license_title_and_url_recognises_dl_de_by_2_0() -> None:
    title, url = license_title_and_url("DL-DE-BY-2.0")
    assert "Datenlizenz Deutschland" in title
    assert url == "https://www.govdata.de/dl-de/by-2-0"


def test_export_supports_numeric_columns_in_csv_parquet_and_datapackage(tmp_path: Path) -> None:
    """PostgreSQL ``numeric(p,s)`` columns map to fixed-point CSV, ``pl.Decimal(p, s)`` and Frictionless ``number``."""
    spec_path = tmp_path / "published.metrics.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "table": "published.metrics",
                "description": "Numeric metrics.",
                "primary_key": ["release_id", "code"],
                "columns": [
                    {"name": "release_id", "type": "integer", "description": "Release id."},
                    {"name": "code", "type": "text", "description": "Metric code."},
                    {"name": "value", "type": "numeric(18,2)", "description": "Metric value."},
                    {
                        "name": "optional_value",
                        "type": "numeric(18,2)",
                        "nullable": True,
                        "description": "Optional value.",
                    },
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    table_spec = load_table_spec(spec_path)
    assert polars_dtype_for_pg_type("numeric(18,2)") == pl.Decimal(precision=18, scale=2)
    assert frictionless_field_from_column(table_spec.columns[1]) == {
        "name": "value",
        "type": "number",
        "title": "Value",
        "description": "Metric value.",
        "constraints": {"required": True},
    }

    rows = [
        ("m1", Decimal("16400000.00"), None),
        ("m2", Decimal("-25.30"), Decimal("0E-2")),
        ("m3", Decimal("10.5"), Decimal("0")),
    ]
    csv_path = tmp_path / "metrics.csv"
    pq_path = tmp_path / "metrics.parquet"
    write_csv(csv_path, ("code", "value", "optional_value"), rows)
    write_parquet(pq_path, table_spec, ("code", "value", "optional_value"), rows)

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        assert list(csv.reader(fh)) == [
            ["code", "value", "optional_value"],
            ["m1", "16400000.00", ""],
            ["m2", "-25.30", "0.00"],
            ["m3", "10.5", "0"],
        ]

    df = pl.read_parquet(pq_path)
    assert dict(df.schema) == {
        "code": pl.String,
        "value": pl.Decimal(18, 2),
        "optional_value": pl.Decimal(18, 2),
    }
    assert df["value"].to_list() == [Decimal("16400000.00"), Decimal("-25.30"), Decimal("10.50")]
    assert df["optional_value"].to_list() == [None, Decimal("0.00"), Decimal("0.00")]

    # Rejects floats, booleans, and values exceeding declared scale or precision.
    for bad_val in (12.34, True, Decimal("1.234"), Decimal("NaN"), Decimal("10000000000000000.00")):
        with pytest.raises(ValueError, match=r"numeric|Decimal|scale|finite|overflows"):
            write_parquet(
                tmp_path / "bad.parquet",
                table_spec,
                ("code", "value", "optional_value"),
                [("m1", bad_val, None)],
            )


def test_contract_validator_checks_iso_date_format(tmp_path: Path) -> None:
    spec_path = tmp_path / "date.openapi.yaml"
    spec_path.write_text(
        yaml.safe_dump(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/v1/dated": {
                        "get": {
                            "operationId": "getDated",
                            "x-frozen": True,
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "required": ["day"],
                                                "properties": {
                                                    "day": {"type": "string", "format": "date"}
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
            }
        ),
        encoding="utf-8",
    )
    validator = load_contract_validator(spec_path)
    validator.validate("getDated", "/v1/dated", {"day": "2025-12-31"})

    for bad_day in ("2025-02-30", "31.12.2025", "20251231", "2025-12-31T00:00:00Z", "not-a-date"):
        with pytest.raises(ContractValidationError, match="day"):
            validator.validate("getDated", "/v1/dated", {"day": bad_day})


def test_load_contract_validator_propagates_yaml_error_on_malformed_yaml(tmp_path: Path) -> None:
    """Malformed YAML in an OpenAPI contract raises ``yaml.YAMLError`` (preserving pre-refactor behaviour)."""
    bad_spec = tmp_path / "broken.openapi.yaml"
    bad_spec.write_text("openapi: [unclosed\n", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        load_contract_validator(bad_spec)


def test_shared_malenter_modules_name_no_application_or_municipality_and_require_register_command(
    tmp_path: Path,
) -> None:
    """Core release/export/freeze/register modules stay application- and municipality-neutral (L2, L4)."""
    src_dir = Path(__file__).resolve().parents[2] / "src" / "malenter"
    forbidden = re.compile(r"\b(malente|haushalt|bevoelkerung|budget|getPlan)\b", re.IGNORECASE)
    for filename in ("register.py", "export.py", "release.py", "freeze.py"):
        text = (src_dir / filename).read_text(encoding="utf-8")
        assert forbidden.search(text) is None, (
            f"{filename} must not name a municipality or application"
        )

    class _DummyCur:
        def execute(self, _q: str, _p: Any = None) -> _DummyCur:
            return self

        def fetchone(self) -> Any:
            return None

    with pytest.raises(TypeError):
        fetch_dataset_licence(_DummyCur(), "sample", tmp_path)  # type: ignore[arg-type,missing-argument]


def test_published_source_release_write_and_freeze_read_helpers() -> None:
    """Shared ``malenter`` helpers write and read ``published.source`` rows deterministically (Req 8)."""
    source_row_cls: Any = getattr(release_mod, "SourceRow", None)
    insert_sources: Any = getattr(release_mod, "insert_release_sources", None)
    insert_sources_for_docs: Any = getattr(
        release_mod, "insert_release_sources_for_documents", None
    )
    load_sources: Any = getattr(freeze_mod, "load_published_release_sources", None)
    assert source_row_cls is not None, "malenter.release.SourceRow must exist"
    assert insert_sources is not None, "malenter.release.insert_release_sources must exist"
    assert insert_sources_for_docs is not None, (
        "malenter.release.insert_release_sources_for_documents must exist"
    )
    assert load_sources is not None, "malenter.freeze.load_published_release_sources must exist"

    class _FakeCur:
        def __init__(self) -> None:
            self.executed: list[tuple[str, Any]] = []
            self.executemany_calls: list[tuple[str, list[tuple[Any, ...]]]] = []
            self._all: list[Any] = []

        def execute(self, query: str, params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            self.executed.append((q, params))
            if "FROM published.source" in q:
                self._all = [
                    (
                        "src_a",
                        "Source A",
                        "Publisher A",
                        "https://a.example.invalid",
                        "DL-DE-BY-2.0",
                    ),
                    (
                        "src_b",
                        "Source B",
                        "Publisher B",
                        "https://b.example.invalid",
                        None,
                    ),
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            self.executemany_calls.append((" ".join(query.split()), [tuple(r) for r in params]))

        def fetchall(self) -> list[Any]:
            return self._all

    cur = _FakeCur()
    row_b = source_row_cls(
        source_id="src_b",
        title="Source B",
        publisher="Publisher B",
        address="https://b.example.invalid",
        licence=None,
    )
    row_a = source_row_cls(
        source_id="src_a",
        title="Source A",
        publisher="Publisher A",
        address="https://a.example.invalid",
        licence="DL-DE-BY-2.0",
    )
    # Deduplicates and orders by source_id ascending.
    insert_sources(cur, 7, [row_b, row_a, row_a])
    assert len(cur.executemany_calls) == 1
    sql_text, rows = cur.executemany_calls[0]
    assert sql_text.startswith("INSERT INTO published.source")
    assert rows == [
        (7, "src_a", "Source A", "Publisher A", "https://a.example.invalid", "DL-DE-BY-2.0"),
        (7, "src_b", "Source B", "Publisher B", "https://b.example.invalid", None),
    ]

    # Document-based copy writes INSERT INTO published.source ... SELECT DISTINCT ... FROM core.document.
    insert_sources_for_docs(cur, 7, [12, 5, 12])
    doc_sql, doc_params = cur.executed[-1]
    assert doc_sql.startswith("INSERT INTO published.source")
    assert "FROM core.document" in doc_sql
    assert "JOIN core.source" in doc_sql
    assert doc_params == (7, [5, 12])

    # Reader selects from published.source ordered by source_id.
    loaded = load_sources(cur, 7)
    assert loaded == (row_a, row_b)
    read_sql, read_params = cur.executed[-1]
    assert "FROM published.source" in read_sql
    assert read_params == (7,)


def test_insert_release_sources_for_documents_uses_dataset_document_source() -> None:
    """LOW-3 & LOW-5: execute insert_release_sources_for_documents relationally on SQLite."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ':memory:' AS core")
    conn.execute("ATTACH DATABASE ':memory:' AS published")
    conn.executescript(
        """
        CREATE TABLE core.source (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            publisher TEXT NOT NULL,
            address TEXT NOT NULL,
            licence TEXT
        );
        CREATE TABLE core.document (
            id INTEGER PRIMARY KEY,
            source_id TEXT NOT NULL
        );
        CREATE TABLE core.release (
            id INTEGER PRIMARY KEY,
            dataset_id TEXT NOT NULL
        );
        CREATE TABLE core.dataset_document_source (
            document_id INTEGER NOT NULL,
            dataset_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            PRIMARY KEY (document_id, dataset_id)
        );
        CREATE TABLE published.source (
            release_id INTEGER NOT NULL,
            source_id TEXT NOT NULL,
            title TEXT NOT NULL,
            publisher TEXT NOT NULL,
            address TEXT NOT NULL,
            licence TEXT
        );
        """
    )
    conn.executemany(
        "INSERT INTO core.source VALUES (?, ?, ?, ?, ?)",
        [
            ("src_first", "Holdings Source", "Municipality", "https://example.invalid/h", None),
            (
                "src_second",
                "Budget Source",
                "Municipality",
                "https://example.invalid/b",
                "CC-BY-4.0",
            ),
        ],
    )
    # Document 42 was first loaded under src_first, then also recorded for ds_second under src_second.
    # Document 43 has no dataset_document_source row and exercises the fallback to core.document.source_id.
    conn.executemany(
        "INSERT INTO core.document VALUES (?, ?)",
        [(42, "src_first"), (43, "src_second")],
    )
    conn.executemany(
        "INSERT INTO core.dataset_document_source VALUES (?, ?, ?)",
        [(42, "ds_first", "src_first"), (42, "ds_second", "src_second")],
    )
    conn.executemany(
        "INSERT INTO core.release VALUES (?, ?)",
        [(9, "ds_second"), (10, "ds_first")],
    )

    class _SqlitePsycopgAdapter:
        def execute(self, query: str, params: Any = None) -> _SqlitePsycopgAdapter:
            args = list(params or ())
            # Translate PostgreSQL `= ANY(%s)` and `%s` placeholders for relational SQLite execution
            sql = query
            flat_args: list[Any] = []
            parts = sql.split("%s")
            rebuilt = [parts[0]]
            for part, arg in zip(parts[1:], args, strict=True):
                if rebuilt[-1].rstrip().upper().endswith("= ANY(") and part.lstrip().startswith(
                    ")"
                ):
                    prefix = rebuilt[-1].rstrip()
                    rebuilt[-1] = prefix[: -len("= ANY(")] + "IN ("
                    placeholders = ", ".join("?" for _ in arg)
                    rebuilt.append(placeholders + ")" + part.lstrip()[1:])
                    flat_args.extend(arg)
                else:
                    rebuilt.append("?" + part)
                    flat_args.append(arg)
            conn.execute("".join(rebuilt), flat_args)
            return self

    adapter = _SqlitePsycopgAdapter()
    release_mod.insert_release_sources_for_documents(adapter, 9, [42, 43])  # type: ignore[arg-type]
    release_mod.insert_release_sources_for_documents(adapter, 10, [42])  # type: ignore[arg-type]

    rows_rel9 = conn.execute(
        "SELECT source_id, title FROM published.source WHERE release_id = 9 ORDER BY source_id"
    ).fetchall()
    rows_rel10 = conn.execute(
        "SELECT source_id, title FROM published.source WHERE release_id = 10 ORDER BY source_id"
    ).fetchall()
    assert rows_rel9 == [("src_second", "Budget Source")]
    assert rows_rel10 == [("src_first", "Holdings Source")]
    conn.close()
