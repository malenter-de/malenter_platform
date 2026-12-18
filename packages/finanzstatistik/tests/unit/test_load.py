"""Unit tests for area matching, role switching, idempotency, replacement and CLI."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik import __main__ as cli_mod
from finanzstatistik.debt_reader import DebtWorkbook, MunicipalityDebt
from finanzstatistik.instance import load_instance, load_source
from finanzstatistik.load import (
    FileLoadResult,
    LoadError,
    YearLoadResult,
    load_prepared,
    match_debt_record,
    match_wegweiser_area,
    parse_fetched_at,
    prepare_files,
)
from finanzstatistik.wegweiser_reader import WegweiserExport, WegweiserObservation


@pytest.mark.unit
def test_match_debt_record_matches_gem_gv_and_ags_and_refuses_missing() -> None:
    wb_gv = DebtWorkbook(
        reference_date=date(2024, 12, 31),
        fiscal_year=2024,
        key_kind="gem_gv",
        unit_multiplier=1,
        records=(
            MunicipalityDebt(
                key="05502849",
                name="Musterstadt",
                total_eur=Decimal("1000"),
                per_resident_eur=Decimal("10.00"),
                yoy_change_pct=None,
                non_public_total_eur=Decimal("1000"),
                investment_credits_eur=Decimal("1000"),
                cash_credits_eur=Decimal("0"),
                public_sector_total_eur=Decimal("0"),
            ),
        ),
    )
    matched = match_debt_record(
        wb_gv, ars="990550028028", state_code="99", filename="debt_2024.xlsx"
    )
    assert matched.key == "05502849"

    with pytest.raises(LoadError, match=r"99055099|055099"):
        match_debt_record(wb_gv, ars="990550099099", state_code="99", filename="debt_2024.xlsx")

    # Cross-state mismatch or missing state_code must be refused for Gem./Gv. workbooks (L5).
    with pytest.raises(LoadError, match=r"state_code|state"):
        match_debt_record(wb_gv, ars="980550028028", state_code="99", filename="debt_2024.xlsx")

    with pytest.raises(LoadError, match=r"state_code"):
        match_debt_record(wb_gv, ars="990550028028", state_code=None, filename="debt_2024.xlsx")


@pytest.mark.unit
def test_match_wegweiser_area_accepts_declared_name_and_refuses_other_municipality() -> None:
    export = WegweiserExport(
        municipality="Musterstadt (im Landkreis Musterkreis)",
        years=(2024,),
        records=(
            WegweiserObservation(
                "grundsteuer_b_per_resident", "EUR_per_resident", 2024, Decimal("168")
            ),
        ),
    )
    match_wegweiser_area(
        export,
        expected_area_name="Musterstadt (im Landkreis Musterkreis)",
        filename="ww.csv",
    )
    with pytest.raises(LoadError, match=r"Nachbarstadt.*Musterstadt"):
        match_wegweiser_area(
            WegweiserExport(
                municipality="Nachbarstadt (im Landkreis Musterkreis)",
                years=(2024,),
                records=export.records,
            ),
            expected_area_name="Musterstadt (im Landkreis Musterkreis)",
            filename="ww.csv",
        )


@pytest.mark.unit
def test_parse_fetched_at() -> None:
    assert parse_fetched_at("2026-12-18") == datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    assert parse_fetched_at("2026-12-18T09:15:00Z") == datetime(2026, 12, 18, 9, 15, tzinfo=UTC)
    with pytest.raises(LoadError, match=r"fetched_at"):
        parse_fetched_at("not-a-date")


class _FakeFinanceDb:
    """In-memory fake psycopg connection simulating finanzstatistik.indicator upsert/replace."""

    def __init__(
        self,
        *,
        existing_rows: dict[int, list[tuple[int, str, int]]] | None = None,
        existing_doc: tuple[int, str] | None = None,
    ) -> None:
        self.statements: list[tuple[str, Any]] = []
        self.existing_rows = existing_rows or {}
        self.existing_doc = existing_doc
        self._last_sql = ""
        self._last_params: Any = None

    @contextmanager
    def transaction(self) -> Any:
        yield None

    def cursor(self) -> _FakeFinanceCursor:
        return _FakeFinanceCursor(self)


class _FakeFinanceCursor:
    def __init__(self, db: _FakeFinanceDb) -> None:
        self._db = db

    def __enter__(self) -> _FakeFinanceCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Any = None) -> _FakeFinanceCursor:
        compact = " ".join(query.split())
        self._db.statements.append((compact, params))
        self._db._last_sql = compact
        self._db._last_params = params
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        q = self._db._last_sql
        if q.startswith("SELECT id FROM core.area"):
            return (7,)
        if q.startswith("SELECT id, source_id FROM core.document"):
            return self._db.existing_doc
        if q.startswith("INSERT INTO core.document"):
            return (42,)
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        q = self._db._last_sql
        if q.startswith("SELECT id, indicator, document_id FROM finanzstatistik.indicator"):
            year = int(self._db._last_params[2])
            return list(self._db.existing_rows.get(year, []))
        return []


@pytest.mark.unit
def test_load_prepared_switches_to_loader_role_and_handles_insert_unchanged_replace(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_wegweiser_csv: Any,
) -> None:
    """Loader sets ``malenter_loader``, skips identical checksums, and replaces on new checksum."""
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "wegweiser_finances")
    csv_path = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Grundsteuer B (Euro je Einwohner:in)", ("173", "168")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "425")),
        ],
    )
    prepared = prepare_files([csv_path], instance=instance, source=source)

    # 1. Fresh insert (2023 has 1 non-null row, 2024 has 2 non-null rows)
    db_ins = _FakeFinanceDb()
    res_ins = load_prepared(
        db_ins,  # type: ignore[arg-type]
        prepared,
        instance=instance,
        source=source,
        fetched_at="2026-12-18",
    )
    assert db_ins.statements[0][0] == "SET LOCAL ROLE malenter_loader"
    assert res_ins[0].years == (
        YearLoadResult(fiscal_year=2023, rows_written=1, action="inserted"),
        YearLoadResult(fiscal_year=2024, rows_written=2, action="inserted"),
    )

    # 2. Same file again -> unchanged (no DELETE / INSERT on finanzstatistik.indicator)
    db_same = _FakeFinanceDb(
        existing_doc=(42, "wegweiser_finances"),
        existing_rows={
            2023: [(1, "grundsteuer_b_per_resident", 42)],
            2024: [(2, "grundsteuer_b_per_resident", 42), (3, "hebesatz_grundsteuer_b", 42)],
        },
    )
    res_same = load_prepared(
        db_same,  # type: ignore[arg-type]
        prepared,
        instance=instance,
        source=source,
        fetched_at="2026-12-18",
    )
    assert [y.action for y in res_same[0].years] == ["unchanged", "unchanged"]
    assert not any(
        stmt.startswith(
            ("DELETE FROM finanzstatistik.indicator", "INSERT INTO finanzstatistik.indicator")
        )
        for stmt, _ in db_same.statements
    )

    # 3. New checksum for already-loaded years -> deletes old rows for that source/year and inserts new
    db_upd = _FakeFinanceDb(
        existing_doc=None,
        existing_rows={
            2023: [(1, "grundsteuer_b_per_resident", 11)],
            2024: [(2, "grundsteuer_b_per_resident", 11), (3, "hebesatz_grundsteuer_b", 11)],
        },
    )
    res_upd = load_prepared(
        db_upd,  # type: ignore[arg-type]
        prepared,
        instance=instance,
        source=source,
        fetched_at="2026-12-18",
    )
    assert [y.action for y in res_upd[0].years] == ["updated", "updated"]
    assert any(
        stmt.startswith("DELETE FROM finanzstatistik.indicator") for stmt, _ in db_upd.statements
    )
    assert any(
        stmt.startswith("INSERT INTO finanzstatistik.indicator") for stmt, _ in db_upd.statements
    )


@pytest.mark.unit
def test_prepare_files_refuses_duplicate_fiscal_year_in_single_batch(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
) -> None:
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "core_budget_debt")
    row = (
        "05502849",
        "Musterstadt",
        10000,
        1000000,
        5.0,
        100.0,
        1000000,
        5.0,
        100.0,
        1000000,
        "–",
        "–",
        "–",
    )
    f1 = build_debt_workbook(tmp_path / "a_2024.xlsx", year=2024, rows=[row])
    f2 = build_debt_workbook(tmp_path / "b_2024.xlsx", year=2024, rows=[row])
    with pytest.raises(LoadError, match=r"2024.*multiple files|duplicate"):
        prepare_files([f1, f2], instance=instance, source=source)


@pytest.mark.unit
def test_cli_reports_errors_and_formats_summary(
    tmp_path: Path,
    musterstadt_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = cli_mod.main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            str(tmp_path / "missing.xlsx"),
        ]
    )
    assert code == 1
    assert "error:" in capsys.readouterr().err

    dummy = tmp_path / "dummy.xlsx"
    dummy.write_bytes(b"placeholder")
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    code2 = cli_mod.main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            str(dummy),
        ]
    )
    assert code2 == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    summary = cli_mod.format_summary(
        FileLoadResult(
            area_id=7,
            source_id="musterland_core_budget_debt",
            document_id=42,
            filename="debt_2024.xlsx",
            years=(YearLoadResult(fiscal_year=2024, rows_written=7, action="inserted"),),
        )
    )
    assert "2024" in summary
    assert "inserted" in summary
    assert "document 42" in summary
