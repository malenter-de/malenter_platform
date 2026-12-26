"""Unit tests for population matching, role switching, idempotency, replacement and CLI."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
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

# Every read starts a sandbox with a fresh interpreter; five seconds are too
# short for several of them on a busy machine.
pytestmark = pytest.mark.timeout(60)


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
        doc_titles: dict[int, str] | None = None,
    ) -> None:
        self.statements: list[tuple[str, Any]] = []
        self.doc_titles: dict[int, str] = dict(doc_titles or {})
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
        if "SELECT DISTINCT" in q and "FROM bevoelkerung.population p" in q:
            exclude_source = self._db._last_params[1]
            pairs = sorted(
                {
                    (row[6], self._db.doc_titles.get(row[5]))
                    for row in self._db.existing_by_date.values()
                    if row[6] != exclude_source
                },
                key=lambda item: (item[0], item[1] or ""),
            )
            return pairs
        if (
            "SELECT p.reference_date," in q
            and "p.residents" not in q
            and "FROM bevoelkerung.population p" in q
        ):
            return [
                (ref_date, row[6]) for ref_date, row in sorted(self._db.existing_by_date.items())
            ]
        if "SELECT p.reference_date, p.residents, p.basis FROM bevoelkerung.population p" in q:
            target_source = self._db._last_params[1]
            return [
                (ref_date, row[1], row[4])
                for ref_date, row in sorted(self._db.existing_by_date.items())
                if row[6] == target_source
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
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    fake_db = _FakePopulationDb(
        existing_pop={
            date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 10, "musterland_population"),
            date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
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
        (date(2021, 12, 31), "verified", 490, 510, "Zensus 2011", 10),
        (date(2022, 12, 31), "verified", 495, 525, "Zensus 2022", 12),
        (date(2025, 12, 31), "verified", 500, 550, "Zensus 2022", 11),
    ]
    # Workbook row was NOT overwritten.
    assert not any(
        stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in fake_db.statements
    )

    # Disagreement on overlapping workbook row raises LoadError.
    bad_db = _FakePopulationDb(
        existing_pop={
            date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 10, "musterland_population"),
            date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
            date(2025, 12, 31): (
                88,
                1051,
                501,
                550,
                "Zensus 2022",
                11,
                "musterland_population",
            ),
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
        figures=(
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2011"),
        ),
    )
    db_with_wb = _FakePopulationDb(
        existing_pop={
            date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 10, "musterland_population"),
            date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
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
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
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


@pytest.mark.unit
def test_review2_m1_timeline_csv_requires_all_declared_workbook_years_in_csv_and_db(
    musterstadt_dir: Path,
) -> None:
    """Review 2 M1: CSV must cover every declared workbook year and every declared workbook must be in DB."""
    instance = load_instance(musterstadt_dir)
    hist_source = load_source(musterstadt_dir, "population_history")

    # musterstadt_dir declares workbook years 2021, 2022, 2025.
    all_workbooks_in_db = {
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
    }

    # Case 1a: CSV omits declared workbook year 2022.
    tl_missing_2022 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2022-12-31"):
        load_timeline(
            _FakePopulationDb(existing_pop=all_workbooks_in_db),  # type: ignore[arg-type]
            tl_missing_2022,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Case 1b: older CSV ends at 2022 (omits declared workbook year 2025).
    tl_missing_2025 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2025-12-31"):
        load_timeline(
            _FakePopulationDb(existing_pop=all_workbooks_in_db),  # type: ignore[arg-type]
            tl_missing_2025,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Case 2: CSV stops at 2017 (zero overlap with declared workbooks).
    tl_only_history = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2010, 12, 31), 980, "Volkszählung 1987"),
            TimelineFigure(date(2017, 12, 31), 995, "Zensus 2011"),
        ),
    )
    with pytest.raises(LoadError, match=r"2021-12-31.*2022-12-31.*2025-12-31"):
        load_timeline(
            _FakePopulationDb(existing_pop=all_workbooks_in_db),  # type: ignore[arg-type]
            tl_only_history,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Case 3: 2025 workbook forgotten in DB AND CSV ends at 2022.
    db_missing_2025 = {
        date(2021, 12, 31): all_workbooks_in_db[date(2021, 12, 31)],
        date(2022, 12, 31): all_workbooks_in_db[date(2022, 12, 31)],
    }
    with pytest.raises(LoadError, match=r"2025-12-31"):
        load_timeline(
            _FakePopulationDb(existing_pop=db_missing_2025),  # type: ignore[arg-type]
            tl_missing_2025,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )


@pytest.mark.unit
def test_review2_l1_coordinated_revision_of_history_and_workbook_year_succeeds(
    musterstadt_dir: Path,
) -> None:
    """Review 2 L1: revising both a historical year and a workbook year works via --verify-timeline."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    existing_state = {
        date(2015, 12, 31): (
            75,
            990,
            None,
            None,
            "Zensus 2011",
            41,
            "musterland_population_timeline",
        ),
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
    }
    # Office revises both 2015 (990 -> 995) and 2025 (1050 -> 1060) consistently.
    wb_2025_revised = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    csv_revised = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2015, 12, 31), 995, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )

    # Step 1: load corrected workbook with --verify-timeline (stored 2015 timeline row must not block it).
    wb_db = _FakePopulationDb(existing_pop=existing_state)
    res_wb = load_population(
        wb_db,  # type: ignore[arg-type]
        wb_2025_revised,
        instance=instance,
        source=wb_source,
        filename="pop_2025_korr.xlsx",
        sha256="e" * 64,
        file_bytes=1250,
        fetched_at="2026-12-23",
        verify_timeline=csv_revised,
    )
    assert res_wb.action == "updated"
    assert res_wb.residents == 1060

    # Step 2: load revised CSV afterwards -> updates 2015 and verifies 2021, 2022, 2025.
    after_wb_state = dict(existing_state)
    after_wb_state[date(2025, 12, 31)] = (
        85,
        1060,
        505,
        555,
        "Zensus 2022",
        42,
        "musterland_population",
    )
    csv_db = _FakePopulationDb(existing_pop=after_wb_state)
    res_csv = load_timeline(
        csv_db,  # type: ignore[arg-type]
        csv_revised,
        instance=instance,
        source=hist_source,
        filename="770_rev",
        sha256="f" * 64,
        file_bytes=3100,
        fetched_at="2026-12-23",
    )
    assert [(r.reference_date, r.action, r.residents) for r in res_csv] == [
        (date(2015, 12, 31), "updated", 995),
        (date(2021, 12, 31), "verified", 1000),
        (date(2022, 12, 31), "verified", 1020),
        (date(2025, 12, 31), "verified", 1060),
    ]


@pytest.mark.unit
def test_review2_l2_verify_timeline_honours_declared_area_name_and_reports_filename(
    tmp_path: Path,
    build_timeline_csv: Any,
) -> None:
    """Review 2 L2: --verify-timeline uses the timeline source's area_name and reports the file name."""
    from bevoelkerung.reader import read_timeline_csv

    inst = tmp_path / "inst"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt, Gemeinde"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (sources / "population.toml").write_text(
        'id = "musterland_population"\n'
        'title = "Bevölkerung"\n'
        'publisher = "Amt"\n'
        'address = "https://example.invalid"\n'
        'licence = "DL-DE-BY-2.0"\n'
        '[files]\n"2025-12-31" = "https://example.invalid/2025.xlsx"\n',
        encoding="utf-8",
    )
    (sources / "population_history.toml").write_text(
        'id = "musterland_population_timeline"\n'
        'format = "timeline_csv"\n'
        'workbook_source = "population"\n'
        'area_name = "Musterstadt"\n'
        'title = "Zeitreihe"\n'
        'publisher = "Amt"\n'
        'address = "https://example.invalid"\n'
        'licence = "DL-DE-BY-2.0"\n'
        '[files]\nexport = "https://example.invalid/770"\n',
        encoding="utf-8",
    )

    instance = load_instance(inst)
    wb_source = load_source(inst, "population")

    existing_state = {
        date(2024, 12, 31): (
            74,
            1040,
            None,
            None,
            "Zensus 2022",
            42,
            "musterland_population_timeline",
        ),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
    }
    wb_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt, Gemeinde", 505, 555, 1060),),
    )

    ok_csv = build_timeline_csv(
        tmp_path / "770_ok",
        area_name="Musterstadt",
        rows=[
            (2024, [145, 55, 45, 220, 260, 315], 1040),
            (2025, [140, 60, 45, 225, 260, 330], 1060),
        ],
    )
    res = load_population(
        _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
        wb_corrected,
        instance=instance,
        source=wb_source,
        filename="pop_2025_korr.xlsx",
        sha256="e" * 64,
        file_bytes=1250,
        fetched_at="2026-12-23",
        verify_timeline=read_timeline_csv(ok_csv),
    )
    assert res.action == "updated"
    assert res.residents == 1060

    wrong_area_csv = build_timeline_csv(
        tmp_path / "770_wrong_area",
        area_name="Nachbardorf",
        rows=[
            (2024, [145, 55, 45, 220, 260, 315], 1040),
            (2025, [140, 60, 45, 225, 260, 330], 1060),
        ],
    )
    with pytest.raises(LoadError, match=r"770_wrong_area:.*Nachbardorf.*Musterstadt"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=read_timeline_csv(wrong_area_csv),
        )


@pytest.mark.unit
def test_review2_l3_guards_for_stored_workbook_check_wrong_source_and_basis_only_change(
    musterstadt_dir: Path,
) -> None:
    """Review 2 L3: cover stored-workbook verification, wrong-source guard, and basis-only correction."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    existing_state = {
        date(2015, 12, 31): (
            75,
            990,
            None,
            None,
            "Zensus 2011",
            41,
            "musterland_population_timeline",
        ),
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
    }
    wb_2025_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )

    # Guard 1a: verify_timeline agrees on incoming 2025 (passes verify_overlap) but disagrees on stored 2021.
    tl_bad_2021 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2015, 12, 31), 990, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 999, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2021-12-31.*1000.*999"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_2025_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=tl_bad_2021,
        )

    # Guard 1b: verify_timeline agrees on incoming 2025 but omits stored workbook row 2021.
    tl_omits_2021 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2021-12-31"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_2025_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=tl_omits_2021,
        )

    # Guard 2: CSV load refuses when a declared workbook date exists in DB under a non-workbook source.
    wrong_owner_db = _FakePopulationDb(
        existing_pop={
            date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
            date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
            date(2025, 12, 31): (
                85,
                1050,
                None,
                None,
                "Zensus 2022",
                42,
                "musterland_population_timeline",
            ),
        }
    )
    tl_full = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*musterland_population_timeline"):
        load_timeline(
            wrong_owner_db,  # type: ignore[arg-type]
            tl_full,
            instance=instance,
            source=hist_source,
            filename="770",
            sha256="d" * 64,
            file_bytes=3000,
            fetched_at="2026-12-22",
        )

    # Guard 3: corrected workbook keeping identical residents (1050) but changing basis is refused.
    wb_basis_changed = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2011",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*Zensus 2022.*Zensus 2011"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_basis_changed,
            instance=instance,
            source=wb_source,
            filename="pop_2025_basis_fix.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
        )


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_cli_verify_timeline_option_reads_csv_and_passes_filename(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_without_bwrap: None,
) -> None:
    """Review 2 L3: ``python -m bevoelkerung load --verify-timeline`` wires CSV parsing and filename."""
    _ = sandbox_worker_without_bwrap
    wb_2025 = build_workbook(
        tmp_path / "pop_2025_korr.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 505, 555, 1060)],
    )
    csv_ok = build_timeline_csv(
        tmp_path / "770_updated",
        area_name="Musterstadt",
        rows=[
            (2021, [150, 60, 40, 215, 250, 285], 1000),
            (2022, [145, 55, 45, 220, 255, 300], 1020),
            (2023, [145, 55, 45, 225, 260, 300], 1030),
            (2024, [145, 55, 45, 225, 260, 310], 1040),
            (2025, [140, 60, 45, 225, 260, 330], 1060),
        ],
    )

    fake_db = _FakePopulationDb(
        existing_pop={
            date(2020, 12, 31): (
                70,
                990,
                None,
                None,
                "Zensus 2011",
                40,
                "musterland_population_timeline",
            ),
            date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
            date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
            date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
        }
    )

    @contextmanager
    def _fake_connect(_conninfo: str) -> Any:
        yield fake_db

    import psycopg

    from malenter import config

    monkeypatch.setattr(config, "database_url", lambda: "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setattr(psycopg, "connect", _fake_connect)

    exit_code = cli_mod.main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-23",
            "--verify-timeline",
            str(csv_ok),
            str(wb_2025),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert "2025-12-31: updated (1060 residents, Zensus 2022" in captured.out


@pytest.mark.unit
def test_l1_corrected_workbook_after_timeline_end_is_loadable(
    tmp_path: Path,
) -> None:
    """L1 (test 1): a corrected workbook for a year after the loaded timeline CSV end is loadable."""
    inst = tmp_path / "inst"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (sources / "population.toml").write_text(
        'id = "musterland_population"\n'
        'title = "Bevölkerung"\n'
        'publisher = "Amt"\n'
        'address = "https://example.invalid"\n'
        'licence = "DL-DE-BY-2.0"\n'
        "[files]\n"
        '"2025-12-31" = "https://example.invalid/2025.xlsx"\n'
        '"2026-12-31" = "https://example.invalid/2026.xlsx"\n',
        encoding="utf-8",
    )
    instance = load_instance(inst)
    wb_source = load_source(inst, "population")

    existing_state = {
        date(2015, 12, 31): (
            75,
            990,
            None,
            None,
            "Zensus 2011",
            41,
            "musterland_population_timeline",
        ),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
        date(2026, 12, 31): (86, 1060, 510, 550, "Zensus 2022", 16, "musterland_population"),
    }
    doc_titles = {41: "Bevölkerungsstand in Musterstadt (2000-2025)"}

    # Corrected 2026 workbook (strictly after the 2000-2025 timeline CSV end) updates cleanly.
    wb_2026_corrected = PopulationWorkbook(
        reference_date=date(2026, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 515, 555, 1070),),
    )
    db_2026 = _FakePopulationDb(existing_pop=existing_state, doc_titles=doc_titles)
    res = load_population(
        db_2026,  # type: ignore[arg-type]
        wb_2026_corrected,
        instance=instance,
        source=wb_source,
        filename="pop_2026_korr.xlsx",
        sha256="e" * 64,
        file_bytes=1250,
        fetched_at="2027-07-01",
    )
    assert res.action == "updated"
    assert res.residents == 1070
    assert any(stmt.startswith("UPDATE bevoelkerung.population") for stmt, _ in db_2026.statements)

    # A corrected 2025 workbook (within 2000-2025) is still refused without --verify-timeline.
    wb_2025_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*musterland_population_timeline"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state, doc_titles=doc_titles),  # type: ignore[arg-type]
            wb_2025_corrected,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="f" * 64,
            file_bytes=1250,
            fetched_at="2027-07-01",
        )


@pytest.mark.unit
def test_l1_stored_workbook_after_timeline_end_does_not_block_verify_timeline(
    musterstadt_dir: Path,
) -> None:
    """L1 (test 2): a stored workbook after the timeline CSV end does not block --verify-timeline."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")

    existing_state = {
        date(2015, 12, 31): (
            75,
            990,
            None,
            None,
            "Zensus 2011",
            41,
            "musterland_population_timeline",
        ),
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
        date(2026, 12, 31): (86, 1070, 515, 555, "Zensus 2022", 16, "musterland_population"),
    }
    wb_2025_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    tl_through_2025 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2015, 12, 31), 990, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )

    res = load_population(
        _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
        wb_2025_corrected,
        instance=instance,
        source=wb_source,
        filename="pop_2025_korr.xlsx",
        sha256="e" * 64,
        file_bytes=1250,
        fetched_at="2027-07-01",
        verify_timeline=tl_through_2025,
    )
    assert res.action == "updated"
    assert res.residents == 1060


@pytest.mark.unit
def test_l2_verify_timeline_fails_when_csv_lacks_incoming_year(
    musterstadt_dir: Path,
) -> None:
    """L2: ``--verify-timeline`` fails when the verification CSV lacks the incoming workbook year."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")

    existing_state = {
        date(2015, 12, 31): (
            75,
            990,
            None,
            None,
            "Zensus 2011",
            41,
            "musterland_population_timeline",
        ),
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
    }
    tl_missing_2025 = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2015, 12, 31), 990, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
        ),
    )

    # Fresh insert of 2025 with a CSV ending at 2022 must fail (never silently skip verification).
    wb_2025 = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )
    with pytest.raises(LoadError, match=r"770_old\.csv.*2025-12-31"):
        load_population(
            _FakePopulationDb(existing_pop=existing_state),  # type: ignore[arg-type]
            wb_2025,
            instance=instance,
            source=wb_source,
            filename="pop_2025.xlsx",
            sha256="e" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=tl_missing_2025,
            verify_timeline_name="770_old.csv",
        )

    # Corrected 2025 workbook with a CSV missing 2025 also fails naming the CSV and missing date.
    existing_with_2025 = dict(existing_state)
    existing_with_2025[date(2025, 12, 31)] = (
        85,
        1050,
        500,
        550,
        "Zensus 2022",
        15,
        "musterland_population",
    )
    wb_2025_korr = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    with pytest.raises(LoadError, match=r"770_old\.csv.*2025-12-31"):
        load_population(
            _FakePopulationDb(existing_pop=existing_with_2025),  # type: ignore[arg-type]
            wb_2025_korr,
            instance=instance,
            source=wb_source,
            filename="pop_2025_korr.xlsx",
            sha256="f" * 64,
            file_bytes=1250,
            fetched_at="2026-12-23",
            verify_timeline=tl_missing_2025,
            verify_timeline_name="770_old.csv",
        )


@pytest.mark.unit
def test_f7_l1_ties_real_timeline_title_writer_to_end_year_parser(
    musterstadt_dir: Path,
) -> None:
    """F7: L1 end-year parsing matches the exact document title written by load_timeline()."""
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    existing_workbooks = {
        date(2021, 12, 31): (81, 1000, 490, 510, "Zensus 2011", 11, "musterland_population"),
        date(2022, 12, 31): (82, 1020, 495, 525, "Zensus 2022", 12, "musterland_population"),
        date(2025, 12, 31): (85, 1050, 500, 550, "Zensus 2022", 15, "musterland_population"),
    }
    tl = PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2015, 12, 31), 990, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 1000, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1020, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1050, "Zensus 2022"),
        ),
    )
    tl_db = _FakePopulationDb(existing_pop=existing_workbooks)
    load_timeline(
        tl_db,  # type: ignore[arg-type]
        tl,
        instance=instance,
        source=hist_source,
        filename="770",
        sha256="a" * 64,
        file_bytes=3000,
        fetched_at="2026-12-22",
    )
    doc_inserts = [p for sql, p in tl_db.statements if sql.startswith("INSERT INTO core.document")]
    assert len(doc_inserts) == 1
    written_timeline_title = str(doc_inserts[0][2])

    # Feed that exact generated title into the L1 post-timeline correction check.
    post_tl_state = dict(existing_workbooks)
    post_tl_state[date(2015, 12, 31)] = (
        75,
        990,
        None,
        None,
        "Zensus 2011",
        42,
        "musterland_population_timeline",
    )
    post_tl_state[date(2026, 12, 31)] = (
        86,
        1060,
        505,
        555,
        "Zensus 2022",
        16,
        "musterland_population",
    )
    wb_2026_corrected = PopulationWorkbook(
        reference_date=date(2026, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 510, 560, 1070),),
    )
    wb_source_2026 = replace(
        wb_source,
        files={**wb_source.files, date(2026, 12, 31): "https://example.invalid/2026.xlsx"},
    )
    res = load_population(
        _FakePopulationDb(
            existing_pop=post_tl_state,
            doc_titles={42: written_timeline_title},
        ),  # type: ignore[arg-type]
        wb_2026_corrected,
        instance=instance,
        source=wb_source_2026,
        filename="pop_2026_korr.xlsx",
        sha256="b" * 64,
        file_bytes=1250,
        fetched_at="2027-07-01",
    )
    assert res.action == "updated"
    assert res.residents == 1070

    # A 2025 correction (inside the same generated title's range) is still refused.
    wb_2025_corrected = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 505, 555, 1060),),
    )
    with pytest.raises(LoadError, match=r"2025-12-31.*musterland_population_timeline"):
        load_population(
            _FakePopulationDb(
                existing_pop=post_tl_state,
                doc_titles={42: written_timeline_title},
            ),  # type: ignore[arg-type]
            wb_2025_corrected,
            instance=instance,
            source=wb_source_2026,
            filename="pop_2025_korr.xlsx",
            sha256="c" * 64,
            file_bytes=1250,
            fetched_at="2027-07-01",
        )


@pytest.mark.unit
def test_rv2_low5_load_records_dataset_document_source(musterstadt_dir: Path) -> None:
    """RV2 LOW-5: bevoelkerung passes dataset_id='bevoelkerung' to ensure_document."""
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "population")
    wb = PopulationWorkbook(
        reference_date=date(2025, 12, 31),
        basis="Zensus 2022",
        records=(MunicipalityPopulation("99055028", "Musterstadt", 500, 550, 1050),),
    )
    db = _FakePopulationDb()
    load_population(
        db,  # type: ignore[arg-type]
        wb,
        instance=instance,
        source=source,
        filename="pop_2025.xlsx",
        sha256="a" * 64,
        file_bytes=1024,
        fetched_at="2026-12-17",
    )
    ds_inserts = [
        (sql, params)
        for sql, params in db.statements
        if sql.startswith("INSERT INTO core.dataset_document_source")
    ]
    assert len(ds_inserts) == 1
    assert ds_inserts[0][1] == (42, "bevoelkerung", source.id)


@pytest.mark.unit
def test_rv3_low4_loader_queries_use_dataset_document_source_mapping() -> None:
    """RV3 LOW-4: population loader verification queries read core.dataset_document_source."""
    import sqlite3

    from bevoelkerung.load import (
        _query_other_loaded_sources,
        _verify_required_workbooks_loaded,
        _verify_stored_rows_against_timeline,
    )

    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ':memory:' AS core")
    conn.execute("ATTACH DATABASE ':memory:' AS bevoelkerung")
    conn.executescript(
        """
        CREATE TABLE core.document (
            id INTEGER PRIMARY KEY,
            source_id TEXT NOT NULL,
            title TEXT NOT NULL
        );
        CREATE TABLE core.dataset_document_source (
            document_id INTEGER NOT NULL,
            dataset_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            PRIMARY KEY (document_id, dataset_id)
        );
        CREATE TABLE bevoelkerung.population (
            area_id INTEGER NOT NULL,
            reference_date TEXT NOT NULL,
            residents INTEGER NOT NULL,
            basis TEXT,
            document_id INTEGER NOT NULL
        );

        INSERT INTO core.document VALUES (10, 'other_dataset_source', 'Pop 2024');
        INSERT INTO core.dataset_document_source VALUES
            (10, 'bevoelkerung', 'musterland_population'),
            (10, 'other_dataset', 'other_dataset_source');
        INSERT INTO bevoelkerung.population VALUES (1, '2024-12-31', 1000, 'Zensus 2022', 10);
        """
    )

    class _SqliteCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, sql: str, params: Any = ()) -> _SqliteCur:
            cur = conn.execute(sql.replace("%s", "?"), tuple(params))
            raw_rows = cur.fetchall()
            converted: list[tuple[Any, ...]] = []
            for row in raw_rows:
                items = list(row)
                if (
                    items
                    and isinstance(items[0], str)
                    and len(items[0]) == 10
                    and items[0][4] == "-"
                ):
                    items[0] = date.fromisoformat(items[0])
                converted.append(tuple(items))
            self._rows = converted
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    cur: Any = _SqliteCur()
    try:
        # 1. _verify_required_workbooks_loaded sees 'musterland_population', not 'other_dataset_source'.
        _verify_required_workbooks_loaded(
            cur,
            area_id=1,
            required_workbook_source_id="musterland_population",
            required_workbook_dates=frozenset({date(2024, 12, 31)}),
        )
        # 2. _query_other_loaded_sources does not mistake the same source for an "other" source.
        assert _query_other_loaded_sources(cur, area_id=1, source_id="musterland_population") == {}
        # 3. _verify_stored_rows_against_timeline finds the stored row under 'musterland_population'.
        mismatched_timeline = PopulationTimeline(
            area_name="Musterstadt",
            figures=(TimelineFigure(date(2024, 12, 31), 9999, "Zensus 2022"),),
        )
        with pytest.raises(LoadError, match=r"2024-12-31.*1000.*9999"):
            _verify_stored_rows_against_timeline(
                cur,
                area_id=1,
                workbook_source_id="musterland_population",
                timeline=mismatched_timeline,
                skip_dates=frozenset(),
            )
    finally:
        conn.close()
