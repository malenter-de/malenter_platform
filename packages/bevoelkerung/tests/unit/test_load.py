"""Unit tests for population matching, role switching, idempotency, replacement and CLI."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung import __main__ as cli_mod
from bevoelkerung.instance import load_instance, load_source
from bevoelkerung.load import (
    LoadError,
    PopulationLoadResult,
    load_population,
    match_area_record,
    parse_fetched_at,
    sha256_file,
)
from bevoelkerung.reader import MunicipalityPopulation, PopulationWorkbook


@pytest.mark.unit
def test_match_area_record_matches_unique_and_refuses_zero_or_multiple() -> None:
    wb = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(
            MunicipalityPopulation("99055001", "Altdorf", 100, 110, 210),
            MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),
        ),
    )
    matched = match_area_record(wb, ars="990550028028", filename="pop_2025.xlsx")
    assert matched == MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050)

    with pytest.raises(LoadError, match=r"99055099.*no record"):
        match_area_record(wb, ars="990550099099", filename="pop_2025.xlsx")

    dup_wb = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(
            MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),
            MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),
        ),
    )
    with pytest.raises(LoadError, match=r"99055028.*2 records"):
        match_area_record(dup_wb, ars="990550028028", filename="pop_2025.xlsx")


@pytest.mark.unit
def test_parse_fetched_at_and_sha256_file(tmp_path: Path) -> None:
    assert parse_fetched_at("2026-12-17") == datetime(2026, 12, 17, 0, 0, tzinfo=UTC)
    assert parse_fetched_at("2026-12-17T10:30:00Z") == datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
    with pytest.raises(LoadError, match=r"fetched_at"):
        parse_fetched_at("not-a-date")

    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello")
    assert len(sha256_file(sample)) == 64


class _FakePopulationDb:
    """In-memory fake psycopg connection recording SQL statements and simulating upsert state."""

    def __init__(
        self, *, existing_pop: tuple[int, int] | None = None, existing_doc_id: int | None = None
    ) -> None:
        self.statements: list[tuple[str, Any]] = []
        self.existing_pop = existing_pop
        self.existing_doc_id = existing_doc_id
        self._last_sql = ""

    @contextmanager
    def transaction(self) -> Any:
        yield None

    def cursor(self) -> _FakePopulationCursor:
        return _FakePopulationCursor(self)


class _FakePopulationCursor:
    def __init__(self, db: _FakePopulationDb) -> None:
        self._db = db

    def __enter__(self) -> _FakePopulationCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Any = None) -> _FakePopulationCursor:
        compact = " ".join(query.split())
        self._db.statements.append((compact, params))
        self._db._last_sql = compact
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        q = self._db._last_sql
        if q.startswith("SELECT id FROM core.area"):
            return (7,)
        if q.startswith("SELECT id FROM core.document"):
            return (self._db.existing_doc_id,) if self._db.existing_doc_id is not None else None
        if q.startswith("INSERT INTO core.document"):
            return (42,)
        if q.startswith("SELECT id, document_id FROM bevoelkerung.population"):
            return self._db.existing_pop
        if q.startswith("INSERT INTO bevoelkerung.population"):
            return (101,)
        return None


@pytest.mark.unit
def test_load_population_switches_to_loader_role_and_handles_insert_unchanged_update(
    musterstadt_dir: Path,
) -> None:
    """Loader sets ``malenter_loader`` first, skips writes on identical file, updates on new checksum."""
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "population")
    wb = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )

    # 1. Fresh insert
    fake_insert = _FakePopulationDb(existing_pop=None, existing_doc_id=None)
    res_ins = load_population(
        fake_insert,  # type: ignore[arg-type]
        wb,
        instance=instance,
        source=source,
        filename="pop_2025.xlsx",
        sha256="a" * 64,
        file_bytes=1234,
        fetched_at="2026-12-17",
    )
    assert fake_insert.statements[0][0] == "SET LOCAL ROLE malenter_loader"
    assert res_ins == PopulationLoadResult(
        row_id=101,
        area_id=7,
        source_id="musterland_population",
        document_id=42,
        reference_date=date(2025, 12, 31),
        residents=1050,
        male=500,
        female=550,
        basis="Zensus 2022",
        action="inserted",
    )

    # 2. Same file again (same document_id) -> changes nothing (no INSERT/UPDATE on bevoelkerung.population)
    fake_same = _FakePopulationDb(existing_pop=(101, 42), existing_doc_id=42)
    res_same = load_population(
        fake_same,  # type: ignore[arg-type]
        wb,
        instance=instance,
        source=source,
        filename="pop_2025.xlsx",
        sha256="a" * 64,
        file_bytes=1234,
        fetched_at="2026-12-17",
    )
    assert fake_same.statements[0][0] == "SET LOCAL ROLE malenter_loader"
    assert res_same.action == "unchanged"
    assert res_same.row_id == 101
    assert not any(
        stmt.startswith(("INSERT INTO bevoelkerung.population", "UPDATE bevoelkerung.population"))
        for stmt, _ in fake_same.statements
    )

    # 3. Different file checksum for the same date -> replaces the row and names the new document
    fake_upd = _FakePopulationDb(existing_pop=(101, 11), existing_doc_id=None)
    res_upd = load_population(
        fake_upd,  # type: ignore[arg-type]
        wb,
        instance=instance,
        source=source,
        filename="pop_2025_korr.xlsx",
        sha256="b" * 64,
        file_bytes=1250,
        fetched_at="2026-12-18",
    )
    assert fake_upd.statements[0][0] == "SET LOCAL ROLE malenter_loader"
    assert res_upd.action == "updated"
    assert res_upd.document_id == 42
    assert any(stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in fake_upd.statements)


@pytest.mark.unit
def test_cli_reports_errors_cleanly_and_formats_summary(
    tmp_path: Path,
    musterstadt_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI exits 1 with stderr on missing file or missing MALENTER_DATABASE_URL."""
    code = cli_mod.main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(tmp_path / "missing.xlsx"),
        ]
    )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err

    dummy = tmp_path / "dummy.xlsx"
    dummy.write_bytes(b"placeholder")
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    code2 = cli_mod.main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(dummy),
        ]
    )
    assert code2 == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    summary = cli_mod.format_summary(
        PopulationLoadResult(
            row_id=1,
            area_id=2,
            source_id="src",
            document_id=3,
            reference_date=date(2025, 12, 31),
            residents=1050,
            male=500,
            female=550,
            basis="Zensus 2022",
            action="inserted",
        )
    )
    assert summary == "2025-12-31: inserted (1050 residents, Zensus 2022, document 3)"
