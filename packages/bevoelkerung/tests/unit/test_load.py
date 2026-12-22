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
    load_timeline,
    match_area_record,
    parse_fetched_at,
    sha256_file,
    verify_overlap,
)
from bevoelkerung.reader import (
    MunicipalityPopulation,
    PopulationTimeline,
    PopulationWorkbook,
    TimelineFigure,
)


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
        self,
        *,
        existing_pop: dict[date, tuple[int, int, int | None, int | None, str | None, int, str]]
        | tuple[int, int]
        | None = None,
        existing_doc_id: int | None = None,
        existing_source_id: str = "musterland_population",
    ) -> None:
        self.statements: list[tuple[str, Any]] = []
        if isinstance(existing_pop, dict):
            self.existing_by_date = dict(existing_pop)
        elif existing_pop is not None:
            row_id, doc_id = existing_pop
            self.existing_by_date = {
                date(2025, 12, 31): (
                    row_id,
                    1050,
                    500,
                    550,
                    "Zensus 2022",
                    doc_id,
                    existing_source_id,
                )
            }
        else:
            self.existing_by_date = {}
        self.existing_doc_id = existing_doc_id
        self._last_sql = ""
        self._last_params: Any = None
        self._next_row_id = 101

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
        self._db._last_params = params
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        q = self._db._last_sql
        if q.startswith("SELECT id FROM core.area"):
            return (7,)
        if q.startswith("SELECT id FROM core.document"):
            return (self._db.existing_doc_id,) if self._db.existing_doc_id is not None else None
        if q.startswith("INSERT INTO core.document"):
            return (42,)
        if "FROM bevoelkerung.population p JOIN core.document d" in q and "DISTINCT" not in q:
            ref_date = self._db._last_params[1]
            return self._db.existing_by_date.get(ref_date)
        if q.startswith("INSERT INTO bevoelkerung.population"):
            rid = self._db._next_row_id
            self._db._next_row_id += 1
            return (rid,)
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        q = self._db._last_sql
        if "SELECT DISTINCT d.source_id FROM bevoelkerung.population p" in q:
            exclude_source = self._db._last_params[1]
            others = sorted(
                {row[6] for row in self._db.existing_by_date.values() if row[6] != exclude_source}
            )
            return [(sid,) for sid in others]
        if "SELECT p.reference_date, p.residents, p.basis FROM bevoelkerung.population p" in q:
            return [
                (ref_date, row[1], row[4])
                for ref_date, row in sorted(self._db.existing_by_date.items())
            ]
        return []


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


@pytest.mark.unit
def test_verify_overlap_checks_residents_and_basis_and_refuses_mismatch() -> None:
    wb_2021 = PopulationWorkbook(
        reference_date=date(2021, 12, 31),
        basis="Zensus 2011",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 490, 510, 1000),),
    )
    wb_2022 = PopulationWorkbook(
        reference_date=date(2022, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 520, 1020),),
    )
    tl_ok = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
        ),
    )
    verified = verify_overlap(
        [wb_2021, wb_2022], tl_ok, ars="990550028028", expected_area_name="Musterstadt"
    )
    assert verified == (date(2021, 12, 31), date(2022, 12, 31))

    # Count mismatch fails.
    tl_bad_count = PopulationTimeline(
        area_name="Musterstadt",
        figures=(TimelineFigure(date(2021, 12, 31), 1001, "Zensus 2011"),),
    )
    with pytest.raises(LoadError, match=r"2021-12-31.*1000.*1001"):
        verify_overlap([wb_2021], tl_bad_count, ars="990550028028")

    # Basis mismatch fails.
    tl_bad_basis = PopulationTimeline(
        area_name="Musterstadt",
        figures=(TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2022"),),
    )
    with pytest.raises(LoadError, match=r"2021-12-31.*Zensus 2011.*Zensus 2022"):
        verify_overlap([wb_2021], tl_bad_basis, ars="990550028028")

    # Area name mismatch fails.
    with pytest.raises(LoadError, match=r"Musterstadt.*Nachbardorf"):
        verify_overlap([wb_2021], tl_ok, ars="990550028028", expected_area_name="Nachbardorf")


@pytest.mark.unit
def test_load_timeline_inserts_new_years_verifies_workbook_overlap_and_fails_on_mismatch(
    musterstadt_dir: Path,
) -> None:
    """Timeline inserts non-overlapping years with null male/female and verifies workbook overlap."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    timeline = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2017, 12, 31), 995, "Zensus 2011"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    fake_db = _FakePopulationDb(
        existing_pop={
            date(2025, 12, 31): (
                88,
                1050,
                500,
                550,
                "Zensus 2022",
                11,
                "musterland_population",
            )
        }
    )

    results = load_timeline(
        fake_db,  # type: ignore[arg-type]
        timeline,
        instance=instance,
        source=hist_source,
        filename="770",
        sha256="d" * 64,
        file_bytes=3000,
        fetched_at="2026-12-22",
    )
    assert [
        (r.reference_date, r.action, r.male, r.female, r.basis, r.document_id) for r in results
    ] == [
        (date(2010, 12, 31), "inserted", None, None, "Volkszählung 1987", 42),
        (date(2017, 12, 31), "inserted", None, None, "Zensus 2011", 42),
        (date(2025, 12, 31), "verified", 500, 550, "Zensus 2022", 11),
    ]
    # Workbook row was NOT overwritten.
    assert not any(
        stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in fake_db.statements
    )

    # Disagreement on overlapping workbook row raises LoadError.
    bad_db = _FakePopulationDb(
        existing_pop={
            date(2025, 12, 31): (
                88,
                1051,
                501,
                550,
                "Zensus 2022",
                11,
                "musterland_population",
            )
        }
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*1051.*1050"):
        load_timeline(
            bad_db,  # type: ignore[arg-type]
            timeline,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Reverse load order: workbook upgrades an agreeing timeline row to keep male/female.
    wb = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )
    rev_db = _FakePopulationDb(
        existing_pop={
            date(2025, 12, 31): (
                99,
                1050,
                None,
                None,
                "Zensus 2022",
                42,
                "musterland_population_timeline",
            )
        }
    )
    res_upgrade = load_population(
        rev_db,  # type: ignore[arg-type]
        wb,
        instance=instance,
        source=wb_source,
        filename="pop_2025.xlsx",
        sha256="a" * 64,
        file_bytes=1234,
        fetched_at="2026-12-22",
    )
    assert res_upgrade.action == "updated"
    assert res_upgrade.male == 500
    assert res_upgrade.female == 550
    assert any(stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in rev_db.statements)


@pytest.mark.unit
def test_load_timeline_and_workbook_refuse_basis_mismatch_with_equal_total(
    musterstadt_dir: Path,
) -> None:
    """L1: loader rejects cross-source basis mismatch even when resident counts agree."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    # Timeline over stored workbook: equal total (1050), wrong basis (Zensus 2011 vs Zensus 2022).
    tl_wrong_basis = PopulationTimeline(
        area_name="Musterstadt",
        figures=(TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2011"),),
    )
    db_with_wb = _FakePopulationDb(
        existing_pop={
            date(2025, 12, 31): (
                88,
                1050,
                500,
                550,
                "Zensus 2022",
                11,
                "musterland_population",
            )
        }
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*Zensus 2022.*Zensus 2011"):
        load_timeline(
            db_with_wb,  # type: ignore[arg-type]
            tl_wrong_basis,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Reverse load order: workbook over stored timeline with equal total (1050) and wrong basis.
    wb_wrong_basis = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )
    db_with_tl = _FakePopulationDb(
        existing_pop={
            date(2025, 12, 31): (
                99,
                1050,
                None,
                None,
                "Zensus 2011",
                42,
                "musterland_population_timeline",
            )
        }
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*Zensus 2011.*Zensus 2022"):
        load_population(
            db_with_tl,  # type: ignore[arg-type]
            wb_wrong_basis,
            instance=instance,
            source=wb_source,
            filename="pop_2025.xlsx",
            sha256="a" * 64,
            file_bytes=1234,
            fetched_at="2026-12-22",
        )


@pytest.mark.unit
def test_m1_corrected_workbook_refused_without_timeline_reverification(
    musterstadt_dir: Path,
) -> None:
    """M1 case 1: corrected workbook cannot silently contradict a loaded timeline CSV."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")

    # Case 1: Both sources are loaded; a corrected 2025 workbook changes total 1050 -> 1060.
    # Without supplying an updated timeline CSV proving agreement, loading must fail.
    db_both_loaded = _FakePopulationDb(
        existing_pop={
            date(2010, 12, 31): (
                77,
                980,
                None,
                None,
                "Volkszählung 1987",
                42,
                "musterland_population_timeline",
            ),
            date(2025, 12, 31): (
                88,
                1050,
                500,
                550,
                "Zensus 2022",
                11,
                "musterland_population",
            ),
        }
    )
    wb_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*musterland_population_timeline"):
        load_population(
            db_both_loaded,  # type: ignore[arg-type]
            wb_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
        )


@pytest.mark.unit
def test_m1_timeline_csv_requires_declared_workbooks_to_be_loaded(
    musterstadt_dir: Path,
) -> None:
    """M1 case 2: timeline CSV must not insert declared workbook years when workbooks are absent."""
    instance = load_instance(musterstadt_dir)
    hist_source = load_source(musterstadt_dir, "population_history")

    timeline = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    empty_db = _FakePopulationDb(existing_pop={})
    with pytest.raises(LoadError, match=r"2025-12-31.*musterland_population"):
        load_timeline(
            empty_db,  # type: ignore[arg-type]
            timeline,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )


@pytest.mark.unit
def test_m1_corrected_workbook_succeeds_with_matching_verify_timeline_and_fails_on_stale_timeline(
    musterstadt_dir: Path,
) -> None:
    """Passing ``verify_timeline`` lets a corrected workbook update only when the timeline agrees."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")

    existing_state = {
        date(2010, 12, 31): (
            77,
            980,
            None,
            None,
            "Volkszählung 1987",
            42,
            "musterland_population_timeline",
        ),
        date(2025, 12, 31): (
            88,
            1050,
            500,
            550,
            "Zensus 2022",
            11,
            "musterland_population",
        ),
    }
    wb_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )

    # Stale timeline still has 1050 -> fails via verify_overlap before writing.
    stale_tl = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*1060.*1050"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=stale_tl,
        )

    # Updated timeline matches 1060 -> succeeds cleanly.
    updated_tl = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )
    ok_db = _FakePopulationDb(existing_pop=existing_state)
    res = load_population(
        ok_db,  # type: ignore[arg-type]
        wb_corrected,
        instance=instance,
        source=wb_source,
        filename="pop_2025_korr.xlsx",
        sha256="e" * 64,
        file_bytes=1250,
        fetched_at="2026-12-23",
        verify_timeline=updated_tl,
    )
    assert res.action == "updated"
    assert res.residents == 1060
    assert any(stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in ok_db.statements)

    # Workbook re-exported with identical total and basis (e.g. sex breakdown fixed) succeeds without timeline.
    wb_same_total = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 501, 549, 1050),),
    )
    same_db = _FakePopulationDb(existing_pop=existing_state)
    res_same = load_population(
        same_db,  # type: ignore[arg-type]
        wb_same_total,
        instance=instance,
        source=wb_source,
        filename="pop_2025_sex_fix.xlsx",
        sha256="f" * 64,
        file_bytes=1250,
        fetched_at="2026-12-23",
    )
    assert res_same.action == "updated"
    assert res_same.male == 501
