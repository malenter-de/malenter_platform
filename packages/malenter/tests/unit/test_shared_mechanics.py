"""Unit tests for shared dataset mechanics in ``malenter``."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from malenter import config
from malenter.cli import DatasetCliSpec, ExtraCommand, build_dataset_parser, run_dataset_cli
from malenter.freeze import (
    FreezeSpec,
    FrozenOperation,
    ReleaseRow,
    build_frozen_answers,
    freeze_dataset_release,
    group_rows_by_area,
    load_contract_validator,
    load_validated_published_sources,
    resolve_published_release,
)
from malenter.instance import (
    AreaConfig,
    InstanceConfig,
    InstanceConfigError,
    ars_to_ags,
    is_valid_uri,
    load_instance,
    open_source_toml,
    optional_non_empty_str,
    parse_source_header,
    read_toml,
    require_non_empty_str,
    resolve_source_toml,
    validate_url,
)
from malenter.load import (
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    sha256_file,
    validate_file_meta,
)
from malenter.release import (
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    format_dataset_release_summary,
    load_published_table_spec,
    release_dataset,
    validate_source_row,
    write_dataset_release_files,
)

pytestmark = pytest.mark.unit


def test_instance_helpers_read_validate_and_resolve_sources(tmp_path: Path) -> None:
    inst = tmp_path / "musterstadt"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        (
            "[area]\n"
            'ars = "990550028028"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[project]\n"
            'name = "Musterstadt Open Data"\n'
        ),
        encoding="utf-8",
    )
    (sources / "custom_file.toml").write_text(
        (
            'id = "declared_src"\n'
            'dataset = "demo"\n'
            'title = "Demo Source"\n'
            'publisher = "Demo Office"\n'
            'address = "https://example.invalid/demo"\n'
            'licence = "CC-BY-4.0"\n'
        ),
        encoding="utf-8",
    )

    loaded = load_instance(inst)
    assert loaded == InstanceConfig(
        root=inst,
        area=AreaConfig(ars="990550028028", name="Musterstadt", level="municipality"),
        project_name="Musterstadt Open Data",
        datasets=(),
    )
    assert ars_to_ags("990550028028") == "99055028"
    with pytest.raises(ValueError, match="12 digits"):
        ars_to_ags("12345")

    assert resolve_source_toml(inst, "declared_src") == sources / "custom_file.toml"
    toml_path, raw = open_source_toml(inst, "declared_src")
    assert toml_path == sources / "custom_file.toml"
    header = parse_source_header(raw, toml_path, dataset_id="demo")
    assert header.id == "declared_src"
    assert header.address == "https://example.invalid/demo"
    assert header.licence == "CC-BY-4.0"

    with pytest.raises(InstanceConfigError, match="belongs to dataset"):
        parse_source_header(raw, toml_path, dataset_id="other")
    with pytest.raises(InstanceConfigError, match="http:// or https://"):
        validate_url("ftp://example.invalid", toml_path, "files.a")
    assert is_valid_uri("https://example.invalid/a")
    assert not is_valid_uri("not a uri")

    assert require_non_empty_str({"k": " v "}, "k", toml_path, "k") == "v"
    assert optional_non_empty_str({}, "k", toml_path, "k") is None
    with pytest.raises(InstanceConfigError, match="not found"):
        read_toml(tmp_path / "missing.toml")


def test_load_helpers_hash_dates_and_core_upserts(tmp_path: Path) -> None:
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello world")
    expected_sha = hashlib.sha256(b"hello world").hexdigest()
    assert sha256_file(sample) == expected_sha
    assert validate_file_meta(" sample.bin ", expected_sha, 11) == "sample.bin"

    with pytest.raises(LoadError, match="64 lower-case hex"):
        validate_file_meta("a.bin", "bad", 1)
    with pytest.raises(LoadError, match="non-negative integer"):
        validate_file_meta("a.bin", expected_sha, -1)

    assert parse_fetched_at("2026-12-20") == datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    assert parse_fetched_at(date(2026, 12, 20)) == datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    cet = timezone(timedelta(hours=1))
    assert parse_fetched_at(datetime(2026, 12, 20, 12, 0, tzinfo=cet)).tzinfo == cet
    with pytest.raises(LoadError, match="Invalid ISO"):
        parse_fetched_at("not-a-date")

    @dataclass(frozen=True)
    class _Src:
        id: str = "src1"
        title: str = "Title"
        publisher: str = "Pub"
        address: str = "https://example.invalid"
        licence: str | None = "CC-BY-4.0"
        terms: str | None = None

    class _Cur:
        def __init__(self) -> None:
            self.queries: list[str] = []
            self.params: list[Any] = []
            self._one: Any = None

        def execute(self, query: str, params: Any = None) -> _Cur:
            q = " ".join(query.split())
            self.queries.append(q)
            self.params.append(params)
            if q.startswith("SELECT id FROM core.area"):
                self._one = None
            elif q.startswith("INSERT INTO core.area"):
                self._one = (7,)
            elif q.startswith("SELECT id, source_id, official_url FROM core.document"):
                self._one = (11, "src1", "https://example.invalid/old")
            elif q.startswith("SELECT id FROM core.document"):
                self._one = None
            elif q.startswith("INSERT INTO core.document"):
                self._one = (12,)
            return self

        def fetchone(self) -> Any:
            return self._one

    cur: Any = _Cur()
    assert ensure_area(cur, AreaConfig("990550028028", "Musterstadt", "municipality")) == 7
    assert (
        "municipality",
        "ars",
        "990550028028",
        "990550028028",
        "Musterstadt",
    ) in cur.params
    assert ensure_source(cur, _Src()) == "src1"
    assert (
        ensure_document(
            cur,
            source_id="src1",
            kind="demo",
            title="Doc",
            official_url="https://example.invalid/new",
            filename="doc.csv",
            sha256=expected_sha,
            file_bytes=11,
            fetched_at=datetime(2026, 12, 20, tzinfo=UTC),
            update_official_url=True,
            validate_sha256=True,
        )
        == 11
    )
    assert any(q.startswith("UPDATE core.document SET official_url") for q in cur.queries)
    assert (
        ensure_document(
            cur,
            source_id="src1",
            kind="demo",
            title="Doc",
            official_url="https://example.invalid/new",
            filename="doc.csv",
            sha256=expected_sha,
            file_bytes=11,
            fetched_at=datetime(2026, 12, 20, tzinfo=UTC),
        )
        == 12
    )


def test_release_dataset_helpers_validate_export_and_release(tmp_path: Path) -> None:
    row = validate_source_row(
        source_id="s1",
        title="Source",
        publisher="Office",
        address="https://example.invalid",
        licence="DL-DE-BY-2.0",
    )
    assert row.source_id == "s1"
    with pytest.raises(ReleaseError, match="no licence"):
        validate_source_row(
            source_id="s1",
            title="Source",
            publisher="Office",
            address="https://example.invalid",
            licence=None,
        )

    columns = (
        "ars",
        "area_name",
        "reference_date",
        "residents",
        "male",
        "female",
        "basis",
        "official_url",
        "sha256",
        "source_id",
    )
    spec = load_published_table_spec("published.bevoelkerung_population.yaml", columns)
    assert tuple(c.name for c in spec.columns) == columns

    export_spec = ReleaseTableExport(
        name="population",
        table_spec_file="published.bevoelkerung_population.yaml",
        file="population.csv",
        columns=columns,
        key=("ars", "reference_date"),
        normalize_row=lambda r: tuple(r),
        sort_key=lambda r: (str(r[0]), r[2]),
        parquet=True,
    )
    sample_row = (
        "990550028028",
        "Musterstadt",
        date(2025, 12, 31),
        1050,
        500,
        550,
        "Zensus 2022",
        "https://example.invalid/pop.xlsx",
        "a" * 64,
        "s1",
    )
    written = write_dataset_release_files(
        tmp_path,
        dataset_id="bevoelkerung",
        exports=(export_spec,),
        label="2026-12-20.1",
        released_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        licence="DL-DE-BY-2.0",
        ars="990550028028",
        area_name="Musterstadt",
        note=None,
        rows_by_table={"population": [sample_row]},
        license_text="Licence text for population.csv and population.parquet\n",
        manifest_extra={"sources": []},
    )
    assert (written / "population.csv").is_file()
    assert (written / "population.parquet").is_file()
    assert (written / "manifest.json").is_file()

    class _RelCur:
        def __init__(self) -> None:
            self.inserted: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _RelCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _RelCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM demo.rows" in q:
                self._all = [sample_row]
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif "FROM published.demo_rows" in q:
                self._all = [sample_row]
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "INSERT INTO published.demo_rows" in query:
                self.inserted = list(params)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _RelConn:
        def __init__(self) -> None:
            self.cur = _RelCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _RelCur:
            return self.cur

    rel_spec: DatasetReleaseSpec[None, str, dict[str, Any]] = DatasetReleaseSpec(
        dataset_id="bevoelkerung",
        tables=(
            ReleaseTableSpec(
                export=export_spec,
                select_loaded_sql="SELECT * FROM demo.rows WHERE ars = %s",
                insert_published_sql="INSERT INTO published.demo_rows VALUES (%s)",
                select_published_sql="SELECT * FROM published.demo_rows WHERE release_id = %s",
                to_published_row=lambda rel_id, r: (rel_id, *r),
                empty_rows_message=lambda ars, name: f"empty {ars} {name}",
            ),
        ),
        prepare=lambda _rows, _pre: PreparedDatasetRelease(
            source_rows=(row,),
            manifest_extra={"sources": []},
            context="ctx",
        ),
        render_license=lambda **_kw: "Licence text for population.csv and population.parquet\n",
        build_result=lambda **kw: kw,
    )
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig("990550028028", "Musterstadt", "municipality"),
    )
    conn: Any = _RelConn()
    res = release_dataset(
        conn,
        inst,
        rel_spec,
        released_by="  tester  ",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
    )
    assert res["label"] == "2026-12-20.1"
    assert res["released_by"] == "tester"
    assert res["row_counts"] == {"population": 1}
    assert res["context"] == "ctx"
    assert conn.cur.inserted == [(1, *sample_row)]

    # If the DB transaction fails on commit after staging files, staging dir is cleaned up.
    class _FailingCommitConn:
        def __init__(self) -> None:
            self.cur = _RelCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None
            msg = "commit failed"
            raise RuntimeError(msg)

        def cursor(self) -> _RelCur:
            return self.cur

    fail_out = tmp_path / "fail_out"
    fail_conn: Any = _FailingCommitConn()
    with pytest.raises(RuntimeError, match="commit failed"):
        release_dataset(
            fail_conn,
            inst,
            rel_spec,
            released_by="tester",
            out_dir=fail_out,
            released_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        )
    dataset_dir = fail_out / "bevoelkerung"
    assert not dataset_dir.exists() or list(dataset_dir.iterdir()) == []
    assert "2026-12-20.1" in format_dataset_release_summary(
        label="2026-12-20.1",
        release_id=1,
        rows=1,
        span_start="2025",
        span_end="2025",
        source_count=1,
        area_name="Musterstadt",
        ars="990550028028",
        out_dir=res["out_dir"],
    )


def test_freeze_helpers_group_validate_and_write(tmp_path: Path) -> None:
    rel = ReleaseRow(
        release_id=1,
        dataset_id="bevoelkerung",
        label="2026-12-20.1",
        released_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        licence="DL-DE-BY-2.0",
        ars="990550028028",
        area_name="Musterstadt",
    )

    class _SrcCur:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def execute(self, _q: str, _p: Any = None) -> _SrcCur:
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self._rows

    cur: Any = _SrcCur([("s1", "Title", "Pub", "https://example.invalid", "DL-DE-BY-2.0")])
    sources = load_validated_published_sources(cur, rel, ["s1"])
    assert len(sources) == 1
    with pytest.raises(ValueError, match=r"missing from published\.source"):
        load_validated_published_sources(cur, rel, ["missing"])

    @dataclass(frozen=True)
    class _Row:
        ars: str
        year: int

    grouped = group_rows_by_area(
        [_Row("990550028028", 2025), _Row("990550028028", 2021)],
        get_ars=lambda r: r.ars,
        sort_key=lambda r: r.year,
    )
    assert [r.year for r in grouped["990550028028"]] == [2021, 2025]

    @dataclass(frozen=True)
    class _Snap:
        release: ReleaseRow

    snap = _Snap(release=rel)
    assert resolve_published_release(snap, _Snap, lambda _c, _r: snap, "latest") is snap

    spec_path = Path(__file__).resolve().parents[4] / "spec/api/bevoelkerung.openapi.yaml"
    freeze_spec: FreezeSpec[_Snap] = FreezeSpec(
        default_spec_path=spec_path,
        prune_subdir=Path("v1/population"),
        release_type=_Snap,
        load_release=lambda _c, _r: snap,
        operations={
            "listPopulationAreas": FrozenOperation(
                list_params=lambda _d: ({},),
                build_answer=lambda _d, _p: {
                    "release": {
                        "label": "2026-12-20.1",
                        "released_at": "2026-12-20T10:00:00Z",
                        "licence": "DL-DE-BY-2.0",
                    },
                    "source": {
                        "title": "Title",
                        "publisher": "Pub",
                        "address": "https://example.invalid",
                        "licence": "DL-DE-BY-2.0",
                    },
                    "areas": [
                        {
                            "ars": "990550028028",
                            "name": "Musterstadt",
                            "first_date": "2025-12-31",
                            "last_date": "2025-12-31",
                        }
                    ],
                },
            ),
            "getPopulation": FrozenOperation(
                list_params=lambda _d: ({"ars": "990550028028"},),
                build_answer=lambda _d, params: {
                    "release": {
                        "label": "2026-12-20.1",
                        "released_at": "2026-12-20T10:00:00Z",
                        "licence": "DL-DE-BY-2.0",
                    },
                    "source": {
                        "title": "Title",
                        "publisher": "Pub",
                        "address": "https://example.invalid",
                        "licence": "DL-DE-BY-2.0",
                    },
                    "area": {"ars": str(params["ars"]), "name": "Musterstadt"},
                    "figures": [
                        {
                            "reference_date": "2025-12-31",
                            "residents": 1000,
                            "male": None,
                            "female": None,
                            "basis": "Zensus 2022",
                            "official_url": "https://example.invalid/pop.xlsx",
                            "sha256": "a" * 64,
                        }
                    ],
                },
            ),
        },
    )
    validator = load_contract_validator(spec_path)
    answers = build_frozen_answers(snap, freeze_spec, validator=validator)
    assert [addr for _, addr, _ in answers] == ["/v1/population", "/v1/population/990550028028"]
    written = freeze_dataset_release(snap, tmp_path / "api", freeze_spec)
    assert len(written) == 2
    assert json.loads((tmp_path / "api/v1/population.json").read_text("utf-8"))["areas"][0][
        "ars"
    ] == ("990550028028")


def test_dataset_cli_parses_subcommands_and_handles_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spec_path = Path(__file__).resolve().parents[4] / "spec/api/bevoelkerung.openapi.yaml"
    cli_spec = DatasetCliSpec(
        prog="python -m demo",
        description="Demo CLI.",
        dataset_id="demo",
        default_spec_path=spec_path,
        load_help="Load demo files.",
        load_files_help="Demo files.",
        missing_file_label="Demo file",
        release_help="Release demo.",
        freeze_help="Freeze demo.",
        freeze_release_example="2026-12-20.1",
        load_source=lambda _d, _s: None,
        prepare_files=lambda _f, **_kw: (),
        load_prepared=lambda _c, _p, **_kw: (),
        format_load_summary=str,
        release_fn=lambda _c, _i, **_kw: None,
        format_release_summary=str,
        freeze_release_fn=lambda _c, _o, **_kw: [],
        extra_commands={
            "ping": ExtraCommand(
                help="Ping command.",
                configure=lambda p: p.add_argument("--msg", default="pong"),
                run=lambda a: str(a.msg),
            )
        },
    )
    parser = build_dataset_parser(cli_spec)
    parsed = parser.parse_args(["ping", "--msg", "hello"])
    assert parsed.command == "ping"
    assert parsed.msg == "hello"

    assert run_dataset_cli(cli_spec, ["ping", "--msg", "ok"]) == 0
    assert capsys.readouterr().out.strip() == "ok"

    def _no_db() -> str:
        msg = "MALENTER_DATABASE_URL is not set"
        raise config.ConfigError(msg)

    monkeypatch.setattr(config, "database_url", _no_db)
    rc = run_dataset_cli(
        cli_spec,
        ["freeze", "--release", "latest", "--out", str(tmp_path / "api"), "--spec", str(spec_path)],
    )
    assert rc == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    # Release subcommand forwards --note and trimmed --released-by to release_fn.
    import psycopg

    inst_dir = tmp_path / "cli_inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    captured_release: dict[str, Any] = {}

    def _capture_release(_conn: Any, _inst: Any, **kw: Any) -> str:
        captured_release.update(kw)
        return "released-ok"

    release_cli_spec = DatasetCliSpec(
        prog="python -m demo",
        description="Demo CLI.",
        dataset_id="demo",
        default_spec_path=spec_path,
        load_help="Load.",
        load_files_help="Files.",
        missing_file_label="Demo file",
        release_help="Release.",
        freeze_help="Freeze.",
        freeze_release_example="2026-12-20.1",
        load_source=lambda _d, _s: None,
        prepare_files=lambda _f, **_kw: (),
        load_prepared=lambda _c, _p, **_kw: (),
        format_load_summary=str,
        release_fn=_capture_release,
        format_release_summary=str,
        freeze_release_fn=lambda _c, _o, **_kw: [],
    )
    monkeypatch.setattr(config, "database_url", lambda: "postgresql+psycopg://u:p@localhost/db")

    @contextmanager
    def _dummy_connect(_url: str) -> Any:
        yield object()

    monkeypatch.setattr(psycopg, "connect", _dummy_connect)
    rc_rel = run_dataset_cli(
        release_cli_spec,
        [
            "release",
            "--instance",
            str(inst_dir),
            "--out",
            str(tmp_path / "rel_out"),
            "--released-by",
            "  Alice  ",
            "--note",
            "Updated figures",
        ],
    )
    assert rc_rel == 0
    assert captured_release["released_by"] == "Alice"
    assert captured_release["note"] == "Updated figures"


def test_ensure_document_updates_source_date_on_existing_document() -> None:
    executed: list[tuple[str, Any]] = []

    class _UpdateCur:
        def execute(self, query: str, params: Any = None) -> _UpdateCur:
            q = " ".join(query.split())
            executed.append((q, params))
            return self

        def fetchone(self) -> Any:
            if executed[-1][0].startswith("SELECT id, title, source_date FROM core.document"):
                return (42, "Haushaltsplan 2026", date(2026, 1, 1))
            return None

    cur: Any = _UpdateCur()
    doc_id = ensure_document(
        cur,
        source_id="src1",
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan.pdf",
        filename="plan.pdf",
        sha256="a" * 64,
        file_bytes=100,
        pages=10,
        fetched_at=datetime(2026, 12, 20, tzinfo=UTC),
        source_date=date(2026, 2, 15),
        update_title=True,
    )
    assert doc_id == 42
    assert any(
        q == "UPDATE core.document SET source_date = %s WHERE id = %s"
        and p == (date(2026, 2, 15), 42)
        for q, p in executed
    )


def test_iso_date_pattern_is_defined_once_in_malenter() -> None:
    import ast

    core_src = Path(__file__).resolve().parents[2] / "src" / "malenter"
    definers: list[str] = []
    for py_file in sorted(core_src.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "ISO_DATE_PATTERN" for t in node.targets
            ):
                definers.append(py_file.name)
    assert definers == ["instance.py"]


def test_holdings_fact_accepts_unstated_basis_and_footnote() -> None:
    """HoldingsFact supports basis='unstated' and optional verbatim footnote text."""
    from decimal import Decimal

    from malenter.holdings_reading import HOLDINGS_BASES, HoldingsFact

    assert "unstated" in HOLDINGS_BASES
    fact_cls: Any = HoldingsFact
    fact = fact_cls(
        printed_name="Musterbetrieb",
        section="I. Sondervermögen",
        fiscal_year=2021,
        metric="equity",
        basis="unstated",
        value=Decimal("-784000"),
        unit="EUR",
        precision_eur=1000,
        overview="nr14_financial_position",
        page=66,
        footnote="Der Jahresabschluss 2021 liegt noch nicht vor, daher handelt es sich um vorläufige Werte",
    )
    assert fact.basis == "unstated"
    assert fact.footnote is not None and "vorläufige Werte" in fact.footnote


def test_ensure_document_records_per_dataset_source_on_insert_and_reuse() -> None:
    """LOW-3: ensure_document records (document_id, dataset_id, source_id) regardless of load order."""
    executed: list[tuple[str, Any]] = []
    docs: dict[str, int] = {}

    class _DocSourceCur:
        def __init__(self) -> None:
            self._one: Any = None

        def execute(self, query: str, params: Any = None) -> _DocSourceCur:
            q = " ".join(query.split())
            executed.append((q, params))
            if q.startswith("SELECT id FROM core.document WHERE sha256"):
                sha = str(params[0])
                self._one = (docs[sha],) if sha in docs else None
            elif q.startswith("SELECT id, title, source_date FROM core.document WHERE sha256"):
                sha = str(params[0])
                self._one = (docs[sha], "Plan 2025", None) if sha in docs else None
            elif q.startswith("INSERT INTO core.document "):
                docs[str(params[5])] = 77
                self._one = (77,)
            else:
                self._one = None
            return self

        def fetchone(self) -> Any:
            return self._one

    cur: Any = _DocSourceCur()
    ensure_doc: Any = ensure_document
    sha = "c" * 64
    # First dataset inserts the document
    doc_id_1 = ensure_doc(
        cur,
        source_id="src_holdings",
        kind="budget_plan",
        title="Plan 2025",
        official_url="https://example.invalid/plan.pdf",
        filename="plan.pdf",
        sha256=sha,
        file_bytes=500,
        pages=10,
        fetched_at=datetime(2026, 12, 26, tzinfo=UTC),
        dataset_id="beteiligungen",
    )
    # Second dataset reuses the same document with its own source_id
    doc_id_2 = ensure_doc(
        cur,
        source_id="src_budget",
        kind="budget_plan",
        title="Plan 2025",
        official_url="https://example.invalid/plan.pdf",
        filename="plan.pdf",
        sha256=sha,
        file_bytes=500,
        pages=10,
        fetched_at=datetime(2026, 12, 26, tzinfo=UTC),
        update_title=True,
        dataset_id="haushalt",
    )
    assert doc_id_1 == 77
    assert doc_id_2 == 77
    ds_writes = [p for q, p in executed if q.startswith("INSERT INTO core.dataset_document_source")]
    assert (77, "beteiligungen", "src_holdings") in ds_writes
    assert (77, "haushalt", "src_budget") in ds_writes
