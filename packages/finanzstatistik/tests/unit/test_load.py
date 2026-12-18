"""Unit tests for area matching, stateful transactional load behaviour and CLI."""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass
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
                key="99502849",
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
        wb_gv, ars="999950028028", state_code="99", filename="debt_2024.xlsx"
    )
    assert matched.key == "99502849"

    with pytest.raises(LoadError, match=r"99995099|995099"):
        match_debt_record(wb_gv, ars="999950099099", state_code="99", filename="debt_2024.xlsx")

    # Cross-state mismatch or missing state_code must be refused for Gem./Gv. workbooks (L5).
    with pytest.raises(LoadError, match=r"state_code|state"):
        match_debt_record(wb_gv, ars="989950028028", state_code="99", filename="debt_2024.xlsx")

    with pytest.raises(LoadError, match=r"state_code"):
        match_debt_record(wb_gv, ars="999950028028", state_code=None, filename="debt_2024.xlsx")


@pytest.mark.unit
def test_match_wegweiser_area_accepts_declared_name_and_refuses_other_municipality() -> None:
    export = WegweiserExport(
        municipality="Musterstadt (im Landkreis Musterkreis)",
        years=(2024,),
        records=(
            WegweiserObservation(
                "grundsteuer_b_per_resident", "EUR_per_resident", 2024, Decimal("225")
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


@dataclass
class _StoredIndicatorRow:
    row_id: int
    area_id: int
    fiscal_year: int
    indicator: str
    value: Decimal
    unit: str
    source_id: str
    document_id: int
    loaded_at_tick: int


_WHERE_COL_RE = re.compile(r"\b([a-z_]+)\s*=\s*%s")


class _InMemoryFinanceDb:
    """Stateful in-memory database fake enforcing role switches, keys and WHERE filters (L4)."""

    def __init__(self) -> None:
        self.active_role: str = "superuser"
        self.areas: dict[str, tuple[int, str, str]] = {}
        self.sources: dict[str, tuple[Any, ...]] = {}
        self.documents: dict[str, tuple[int, str, str, str]] = {}
        self.indicators: dict[tuple[int, int, str, str], _StoredIndicatorRow] = {}
        self._next_area_id = 1
        self._next_doc_id = 1
        self._next_row_id = 1
        self._clock = 0

    @contextmanager
    def transaction(self) -> Any:
        try:
            yield None
        finally:
            self.active_role = "superuser"

    def cursor(self) -> _InMemoryFinanceCursor:
        return _InMemoryFinanceCursor(self)

    def _require_loader_role(self, action: str) -> None:
        if self.active_role != "malenter_loader":
            msg = f"Write ({action}) attempted under role {self.active_role!r}, expected 'malenter_loader'"
            raise PermissionError(msg)

    def _matches_where(
        self,
        row: _StoredIndicatorRow,
        where_cols: list[str],
        params: Sequence[Any],
    ) -> bool:
        return all(getattr(row, col) == val for col, val in zip(where_cols, params, strict=True))


class _InMemoryFinanceCursor:
    def __init__(self, db: _InMemoryFinanceDb) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _InMemoryFinanceCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Any = None) -> _InMemoryFinanceCursor:
        compact = " ".join(query.split())
        upper = compact.upper()
        self._rows = []

        if upper == "SET LOCAL ROLE MALENTER_LOADER":
            self._db.active_role = "malenter_loader"
            return self

        if "FROM CORE.AREA" in upper and upper.startswith("SELECT"):
            ars = params[0]
            if ars in self._db.areas:
                self._rows = [(self._db.areas[ars][0],)]
            return self

        if upper.startswith("INSERT INTO CORE.AREA"):
            self._db._require_loader_role("INSERT core.area")
            level, ars, name = params
            area_id = self._db._next_area_id
            self._db._next_area_id += 1
            self._db.areas[ars] = (area_id, level, name)
            self._rows = [(area_id,)]
            return self

        if upper.startswith("INSERT INTO CORE.SOURCE"):
            self._db._require_loader_role("INSERT core.source")
            self._db.sources[params[0]] = tuple(params)
            return self

        if "FROM CORE.DOCUMENT" in upper and upper.startswith("SELECT"):
            sha = params[0]
            if sha in self._db.documents:
                doc_id, src_id, _, _ = self._db.documents[sha]
                self._rows = [(doc_id, src_id)]
            return self

        if upper.startswith("INSERT INTO CORE.DOCUMENT"):
            self._db._require_loader_role("INSERT core.document")
            source_id, kind, _title, official_url, _filename, sha, _bytes, _fetched = params
            if sha in self._db.documents:
                msg = f"duplicate sha256 {sha}"
                raise ValueError(msg)
            doc_id = self._db._next_doc_id
            self._db._next_doc_id += 1
            self._db.documents[sha] = (doc_id, source_id, kind, official_url)
            self._rows = [(doc_id,)]
            return self

        if "FINANZSTATISTIK.INDICATOR" in upper:
            if upper.startswith("SELECT"):
                where_part = compact.split("WHERE", 1)[1]
                where_cols = _WHERE_COL_RE.findall(where_part)
                self._rows = [
                    (row.row_id, row.indicator, row.document_id)
                    for row in self._db.indicators.values()
                    if self._db._matches_where(row, where_cols, params)
                ]
                return self

            if upper.startswith("DELETE"):
                self._db._require_loader_role("DELETE finanzstatistik.indicator")
                where_part = compact.split("WHERE", 1)[1]
                where_cols = _WHERE_COL_RE.findall(where_part)
                to_delete = [
                    key
                    for key, row in self._db.indicators.items()
                    if self._db._matches_where(row, where_cols, params)
                ]
                for key in to_delete:
                    del self._db.indicators[key]
                return self

            if upper.startswith("INSERT"):
                self._db._require_loader_role("INSERT finanzstatistik.indicator")
                area_id, fiscal_year, indicator, value, unit, source_id, document_id = params
                key = (int(area_id), int(fiscal_year), str(indicator), str(source_id))
                if key in self._db.indicators:
                    msg = f"duplicate key {key}"
                    raise ValueError(msg)
                self._db._clock += 1
                row_id = self._db._next_row_id
                self._db._next_row_id += 1
                self._db.indicators[key] = _StoredIndicatorRow(
                    row_id=row_id,
                    area_id=int(area_id),
                    fiscal_year=int(fiscal_year),
                    indicator=str(indicator),
                    value=Decimal(value),
                    unit=str(unit),
                    source_id=str(source_id),
                    document_id=int(document_id),
                    loaded_at_tick=self._db._clock,
                )
                return self

        msg = f"Unhandled SQL in in-memory fake: {compact}"
        raise AssertionError(msg)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


@pytest.mark.unit
def test_load_prepared_enforces_loader_role_idempotency_replacement_and_source_isolation(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
    build_wegweiser_csv: Any,
) -> None:
    """Behavioral verification of insert, idempotent reload, replacement and source isolation (L4)."""
    instance = load_instance(musterstadt_dir)
    ww_source = load_source(musterstadt_dir, "wegweiser_finances")
    debt_source = load_source(musterstadt_dir, "core_budget_debt")

    ww_v1 = build_wegweiser_csv(
        tmp_path / "ww_v1.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Grundsteuer B (Euro je Einwohner:in)", ("215", "225")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "444")),
        ],
    )
    ww_v2 = build_wegweiser_csv(
        tmp_path / "ww_v2.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Grundsteuer B (Euro je Einwohner:in)", ("215", "235")),
            # Turned into k.A. in 2024: replacement must drop the stale row.
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "k.A.")),
        ],
    )
    debt_2024 = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                7700000,
                5.0,
                770.0,
                7700000,
                5.0,
                770.0,
                7700000,
                "–",
                "–",
                "–",
            )
        ],
    )

    db = _InMemoryFinanceDb()
    prep_ww_v1 = prepare_files([ww_v1], instance=instance, source=ww_source)
    prep_ww_v2 = prepare_files([ww_v2], instance=instance, source=ww_source)
    prep_debt = prepare_files([debt_2024], instance=instance, source=debt_source)

    # 1. Fresh insert writes only non-null rows under malenter_loader.
    res_1 = load_prepared(
        db,  # type: ignore[arg-type]
        prep_ww_v1,
        instance=instance,
        source=ww_source,
        fetched_at="2026-12-18",
    )
    assert res_1[0].years == (
        YearLoadResult(fiscal_year=2023, rows_written=1, action="inserted"),
        YearLoadResult(fiscal_year=2024, rows_written=2, action="inserted"),
    )
    assert len(db.documents) == 1
    assert len(db.indicators) == 3
    ticks_after_v1 = {k: r.loaded_at_tick for k, r in db.indicators.items()}

    # 2. Load a second source for overlapping year 2024.
    load_prepared(
        db,  # type: ignore[arg-type]
        prep_debt,
        instance=instance,
        source=debt_source,
        fetched_at="2026-12-18",
    )
    debt_rows_before = {
        k: (r.value, r.document_id, r.loaded_at_tick)
        for k, r in db.indicators.items()
        if r.source_id == debt_source.id
    }
    assert len(debt_rows_before) == 7

    # 3. Re-loading identical ww_v1 leaves every row and loaded_at tick untouched.
    res_same = load_prepared(
        db,  # type: ignore[arg-type]
        prep_ww_v1,
        instance=instance,
        source=ww_source,
        fetched_at="2026-12-19",
    )
    assert [y.action for y in res_same[0].years] == ["unchanged", "unchanged"]
    assert {
        k: r.loaded_at_tick for k, r in db.indicators.items() if r.source_id == ww_source.id
    } == ticks_after_v1
    assert len(db.documents) == 2

    # 4. Loading revised ww_v2 replaces ww rows (removing stale hebesatz 2024) without touching debt.
    res_upd = load_prepared(
        db,  # type: ignore[arg-type]
        prep_ww_v2,
        instance=instance,
        source=ww_source,
        fetched_at="2026-12-19",
    )
    assert [y.action for y in res_upd[0].years] == ["updated", "updated"]
    assert len(db.documents) == 3
    ww_after = {
        (r.fiscal_year, r.indicator): r.value
        for r in db.indicators.values()
        if r.source_id == ww_source.id
    }
    assert ww_after == {
        (2023, "grundsteuer_b_per_resident"): Decimal("215"),
        (2024, "grundsteuer_b_per_resident"): Decimal("235"),
    }
    # Debt rows for 2024 must be completely untouched.
    debt_rows_after = {
        k: (r.value, r.document_id, r.loaded_at_tick)
        for k, r in db.indicators.items()
        if r.source_id == debt_source.id
    }
    assert debt_rows_after == debt_rows_before


@pytest.mark.unit
def test_prepare_files_refuses_duplicate_fiscal_year_in_single_batch(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
) -> None:
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "core_budget_debt")
    row = (
        "99502849",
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
