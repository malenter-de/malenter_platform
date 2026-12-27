"""Unit tests for area matching, stateful transactional load behaviour and CLI."""

from __future__ import annotations

import csv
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
    match_real_tax_record,
    match_wegweiser_area,
    parse_fetched_at,
    prepare_files,
)
from finanzstatistik.realsteuer_reader import MunicipalityRealTax, RealTaxWorkbook
from finanzstatistik.wegweiser_reader import WegweiserExport, WegweiserObservation

# Every read starts a sandbox with a fresh interpreter; five seconds are too
# short for several of them on a busy machine.
pytestmark = pytest.mark.timeout(60)


@pytest.fixture(autouse=True)
def _use_real_sandbox_worker(sandbox_worker_without_bwrap: None) -> None:
    """Run unit load tests through the shared real sandbox worker fixture (no bwrap required)."""
    _ = sandbox_worker_without_bwrap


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
    page: int | None
    loaded_at_tick: int


_WHERE_COL_RE = re.compile(r"\b([a-z_]+)\s*=\s*%s")


class _InMemoryFinanceDb:
    """Stateful in-memory database fake enforcing role switches, keys and WHERE filters (L4)."""

    def __init__(self) -> None:
        self.active_role: str = "superuser"
        self.areas: dict[str, tuple[int, str, str]] = {}
        self.sources: dict[str, tuple[Any, ...]] = {}
        self.documents: dict[str, tuple[int, str, str, str]] = {}
        self.dataset_document_sources: dict[tuple[int, str], str] = {}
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
            level, _key_scheme, _key, ars, name = params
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
                doc_id, src_id, _, official_url = self._db.documents[sha]
                self._rows = [(doc_id, src_id, official_url)]
            return self

        if upper.startswith("UPDATE CORE.DOCUMENT"):
            self._db._require_loader_role("UPDATE core.document")
            new_url, target_id = params
            for sha, (doc_id, src_id, kind, _old_url) in list(self._db.documents.items()):
                if doc_id == target_id:
                    self._db.documents[sha] = (doc_id, src_id, kind, new_url)
                    break
            return self

        if upper.startswith("INSERT INTO CORE.DATASET_DOCUMENT_SOURCE"):
            self._db._require_loader_role("INSERT core.dataset_document_source")
            doc_id, dataset_id, source_id = params
            self._db.dataset_document_sources[(int(doc_id), str(dataset_id))] = str(source_id)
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
            if upper.startswith("SELECT VALUE, SOURCE_ID"):
                where_part = compact.split("WHERE", 1)[1]
                where_cols = _WHERE_COL_RE.findall(where_part)
                self._rows = [
                    (row.value, row.source_id)
                    for row in self._db.indicators.values()
                    if self._db._matches_where(row, where_cols, params)
                ]
                return self

            if upper.startswith("SELECT"):
                where_part = compact.split("WHERE", 1)[1]
                where_cols = _WHERE_COL_RE.findall(where_part)
                self._rows = [
                    (row.row_id, row.indicator, row.document_id, row.page, row.unit, row.value)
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
                area_id, fiscal_year, indicator, value, unit, source_id, document_id, page = params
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
                    page=None if page is None else int(page),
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
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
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
    assert len(debt_rows_before) == 8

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

    summary_blank = cli_mod.format_summary(
        FileLoadResult(
            area_id=7,
            source_id="musterland_core_budget_debt",
            document_id=43,
            filename="debt_2010.pdf",
            years=(
                YearLoadResult(
                    fiscal_year=2010,
                    rows_written=2,
                    action="inserted",
                    missing_columns=("cash_credits",),
                ),
            ),
        )
    )
    assert "cash_credits" in summary_blank


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_match_real_tax_record_and_prepare_transcription_and_debt_table(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_real_tax_workbook: Any,
) -> None:
    rec = MunicipalityRealTax(
        key="995028",
        name="Musterstadt",
        ga_revenue_eur=Decimal("60000"),
        ga_rate_pct=Decimal("300.00"),
        ga_base_eur=Decimal("20000"),
        gb_revenue_eur=Decimal("1200000"),
        gb_rate_pct=Decimal("400.00"),
        gb_base_eur=Decimal("300000"),
        gw_revenue_eur=Decimal("1470000"),
        gw_rate_pct=Decimal("350.00"),
        gw_base_eur=Decimal("420000"),
        real_total_eur=Decimal("2730000"),
        capacity_total_eur=Decimal("2850000"),
        capacity_trade_eur=Decimal("1600000"),
        shared_taxes_share_eur=Decimal("2660000"),
        income_tax_share_eur=Decimal("2500000"),
        turnover_tax_share_eur=Decimal("160000"),
        trade_tax_levy_eur=Decimal("200000"),
        tax_strength_total_eur=Decimal("5310000"),
        per_res_total_eur=Decimal("273.00"),
        per_res_capacity_eur=Decimal("285.00"),
        tax_strength_per_resident_eur=Decimal("531.00"),
        residents=10000,
    )
    wb = RealTaxWorkbook(fiscal_year=2022, key_kind="district_mun", records=(rec,))
    matched = match_real_tax_record(wb, ars="999950028028", state_code="99")
    assert matched.key == "995028"
    with pytest.raises(LoadError, match=r"state_code"):
        match_real_tax_record(wb, ars="999950028028", state_code=None)

    # Declare realsteuer_table source in musterstadt_dir and prepare both CSV + XLSX.
    (musterstadt_dir / "sources" / "real_tax_comparison.toml").write_text(
        'id = "musterland_real_tax"\nformat = "realsteuer_table"\n'
        'title = "Realsteuervergleich Musterland"\npublisher = "Landesamt"\n'
        'address = "https://opendata.example.invalid"\nlicence = "DL-DE-BY-2.0"\n'
        'state_code = "99"\n[files]\n'
        '"2008" = "https://stats.example.invalid/rt_2008.pdf"\n'
        '"2022" = "https://stats.example.invalid/rt_2022.xlsx"\n',
        encoding="utf-8",
    )
    csv_path = tmp_path / "rt_2008.csv"
    csv_path.write_text(
        "year,ars,name,document_filename,document_sha256,document_bytes,pages,"
        "ga,ga_rate,ga_base,gb,gb_rate,gb_base,gw,gw_rate,gw_base,"
        "real_total,shares,levy,capacity_total,capacity_trade,strength,"
        "per_res_total,per_res_capacity,per_res_strength,residents\n"
        f"2008,999950028028,Musterstadt,rt_2008.pdf,{'e' * 64},999999,24-25,"
        "60000,300,20000,1200000,400,300000,1470000,350,420000,"
        "2730000,2660000,200000,2850000,1600000,5310000,273.00,285.00,531.00,10000\n",
        encoding="utf-8",
    )
    district_key = "".join(("9", "9", "5"))
    xlsx_path = build_real_tax_workbook(
        tmp_path / "rt_2022.xlsx",
        year=2022,
        rows=[
            (district_key, "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                1200000,
                400,
                300000,
                1470000,
                350,
                420000,
                2730000,
                2850000,
                1600000,
                2500000,
                160000,
                200000,
                5310000,
                273.0,
                285.0,
                531.0,
                10000,
            ),
        ],
    )
    inst = load_instance(musterstadt_dir)
    rt_src = load_source(musterstadt_dir, "real_tax_comparison")
    prepared = prepare_files([csv_path, xlsx_path], instance=inst, source=rt_src)
    assert len(prepared) == 2
    assert prepared[0].filename == "rt_2008.pdf"
    assert prepared[0].sha256 == "e" * 64
    assert prepared[0].official_url == "https://stats.example.invalid/rt_2008.pdf"
    assert prepared[1].filename == "rt_2022.xlsx"
    assert prepared[1].official_url == "https://stats.example.invalid/rt_2022.xlsx"

    # A transcribed row with a foreign regional key (ars) must be refused (L4).
    foreign_csv = tmp_path / "rt_2008_foreign.csv"
    foreign_csv.write_text(
        csv_path.read_text(encoding="utf-8").replace("999950028028", "999950099099"),
        encoding="utf-8",
    )
    with pytest.raises(LoadError, match=r"999950099099|999950028028|ARS"):
        prepare_files([foreign_csv], instance=inst, source=rt_src)


@pytest.mark.unit
def test_corrected_transcription_replaces_the_year_although_its_document_is_the_same(
    tmp_path: Path,
) -> None:
    """A transcription carries its PDF's SHA-256, so only the values show that it was corrected."""
    instances = Path(__file__).resolve().parents[4] / "instances"
    transcription = min(instances.glob("*/sources/real_tax_comparison_*.csv"))
    instance_dir = transcription.parents[1]
    with transcription.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    misread = [dict(row) for row in rows]
    right = int(rows[0]["ga_base"])
    misread[0]["ga_base"] = str(right + 1)

    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "real_tax_comparison")
    db = _InMemoryFinanceDb()
    actions = []
    for name, content in (("a.csv", misread), ("b.csv", rows), ("c.csv", rows)):
        path = tmp_path / name
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, list(content[0]))
            writer.writeheader()
            writer.writerows(content)
        results = load_prepared(
            db,  # type: ignore[arg-type]
            prepare_files([path], instance=instance, source=source),
            instance=instance,
            source=source,
            fetched_at="2026-12-22",
        )
        actions.append({year.fiscal_year: year.action for r in results for year in r.years})

    year = int(min(actions[0]))
    stored = [
        row.value
        for row in db.indicators.values()
        if row.indicator == "property_tax_a_base" and row.fiscal_year == year
    ]
    assert stored == [Decimal(right)]
    assert actions[1][year] == "updated"
    assert {action for y, action in actions[1].items() if y != year} == {"unchanged"}
    assert set(actions[2].values()) == {"unchanged"}


def test_upsert_year_writes_year_when_indicator_added_for_same_document() -> None:
    """Reloading the same document after an indicator was added rewrites the year (L3)."""
    from finanzstatistik.load import _PreparedYear, _upsert_year

    class _ReloadCur:
        def __init__(self) -> None:
            self.deleted = False
            self.inserted: list[tuple[Any, ...]] = []
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, query: str, params: Any = None) -> _ReloadCur:
            q = " ".join(query.split())
            if q.startswith("SELECT id, indicator, document_id"):
                self._rows = [
                    (10, "debt_core_total", 42, None, "EUR", Decimal("1000.00")),
                    (11, "debt_non_public_total", 42, None, "EUR", Decimal("900.00")),
                ]
            elif q.startswith("DELETE FROM finanzstatistik.indicator"):
                self.deleted = True
            elif q.startswith("INSERT INTO finanzstatistik.indicator"):
                self.inserted.append(tuple(params))
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    cur: Any = _ReloadCur()
    prepared = _PreparedYear(
        fiscal_year=2024,
        indicators=(
            ("debt_core_total", "EUR", Decimal("1000.00")),
            ("debt_non_public_total", "EUR", Decimal("900.00")),
            ("debt_cash_credits_total", "EUR", Decimal("100.00")),
        ),
    )
    result = _upsert_year(
        cur,
        area_id=7,
        source_id="musterland_core_budget_debt",
        document_id=42,
        prepared_year=prepared,
    )
    assert result.action == "updated"
    assert result.rows_written == 3
    assert cur.deleted is True
    assert [row[2] for row in cur.inserted] == [
        "debt_core_total",
        "debt_non_public_total",
        "debt_cash_credits_total",
    ]


@pytest.mark.unit
def test_prepare_debt_pdf_refuses_differing_urls_for_same_multi_year_pdf(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
) -> None:
    """Two different declared URLs for one combined multi-year debt PDF are refused (L3)."""
    (musterstadt_dir / "sources" / "core_budget_debt.toml").write_text(
        (
            'id = "musterland_core_budget_debt"\n'
            'dataset = "finanzstatistik"\n'
            'format = "debt_table"\n'
            'title = "Schulden der kommunalen Kernhaushalte im Musterland"\n'
            'publisher = "Statistisches Landesamt Musterland"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2009" = "https://stats.example.invalid/debt_2009.pdf"\n'
            '"2010" = "https://stats.example.invalid/debt_2010.pdf"\n'
        ),
        encoding="utf-8",
    )
    pdf_path = build_text_pdf(
        tmp_path / "debt_2009_2010.pdf",
        pages=[
            [
                (40.5, 560.5, "Schulden der kommunalen Kernhaushalte in Musterland"),
                (40.5, 520.5, "Schlüssel"),
                (40.5, 510.5, "für Gem./Gv."),
                (110.5, 520.5, "Gebietskörperschaft"),
                (280.5, 535.5, "Schulden am 31.12.2010"),
                (260.5, 515.5, "insgesamt"),
                (260.5, 505.5, "1 000 Euro"),
                (335.5, 515.5, "darunter"),
                (335.5, 505.5, "Kassenkredite"),
                (335.5, 495.5, "1 000 Euro"),
                (415.5, 515.5, "je Einwohner"),
                (415.5, 505.5, "Euro"),
                (520.5, 535.5, "Schulden am 31.12.2009"),
                (505.5, 515.5, "insgesamt"),
                (505.5, 505.5, "1 000 Euro"),
                (585.5, 515.5, "je Einwohner"),
                (585.5, 505.5, "Euro"),
                (40.5, 470.5, "99502849 Musterstadt"),
                (260.5, 470.5, "3 500"),
                (335.5, 470.5, "500"),
                (415.5, 470.5, "350"),
                (505.5, 470.5, "3 000"),
                (585.5, 470.5, "300"),
            ],
        ],
    )
    inst = load_instance(musterstadt_dir)
    src = load_source(musterstadt_dir, "core_budget_debt")
    with pytest.raises(LoadError, match=r"differing \[files\] URLs"):
        prepare_files([pdf_path], instance=inst, source=src)


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_bylaw_prepare_load_and_overlap_agreement_check(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
    build_real_tax_workbook: Any,
) -> None:
    """Budget bylaws prepare with page, check municipality name, and enforce overlap agreement."""
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            '"2024" = "https://musterstadt.example.invalid/satzung_2024.pdf"\n'
            '"2025" = "https://musterstadt.example.invalid/satzung_2025.pdf"\n'
        ),
        encoding="utf-8",
    )
    (musterstadt_dir / "sources" / "real_tax_comparison.toml").write_text(
        (
            'id = "musterland_real_tax"\n'
            'dataset = "finanzstatistik"\n'
            'format = "realsteuer_table"\n'
            'title = "Realsteuervergleich Musterland"\n'
            'publisher = "Landesamt"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2024" = "https://stats.example.invalid/rt_2024.xlsx"\n'
        ),
        encoding="utf-8",
    )

    bylaw_2024 = build_text_pdf(
        tmp_path / "satzung_2024.pdf",
        pages=[
            [
                (250.5, 560.5, "Haushaltssatzung"),
                (190.5, 545.5, "der Gemeinde Musterstadt für das Haushaltsjahr 2024"),
                (260.5, 400.5, "§ 3"),
                (50.5, 380.5, "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:"),
                (
                    65.5,
                    345.5,
                    "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                ),
                (460.5, 345.5, "300 %"),
                (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                (460.5, 330.5, "400 %"),
                (50.5, 315.5, "2. Gewerbesteuer"),
                (460.5, 315.5, "350 %"),
            ]
        ],
    )
    bylaw_wrong_area = build_text_pdf(
        tmp_path / "satzung_other.pdf",
        pages=[
            [
                (250.5, 560.5, "Haushaltssatzung"),
                (190.5, 545.5, "der Gemeinde Nachbardorf für das Haushaltsjahr 2024"),
                (260.5, 400.5, "§ 3"),
                (50.5, 380.5, "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:"),
                (
                    65.5,
                    345.5,
                    "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                ),
                (460.5, 345.5, "300 %"),
                (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                (460.5, 330.5, "400 %"),
                (50.5, 315.5, "2. Gewerbesteuer"),
                (460.5, 315.5, "350 %"),
            ]
        ],
    )
    bylaw_2025_csv = tmp_path / "bylaw_2025.csv"
    bylaw_2025_csv.write_text(
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
        f"2025,999950028028,Musterstadt,plan_2025.pdf,{'d' * 64},120000,4,"
        f"515,575,325,plan_2025.pdf,{'d' * 64},60\n",
        encoding="utf-8",
    )
    district_key = "".join(("9", "9", "5"))
    rt_2024_ok = build_real_tax_workbook(
        tmp_path / "rt_2024_ok.xlsx",
        year=2024,
        rows=[
            (district_key, "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                1200000,
                400,
                300000,
                1470000,
                350,
                420000,
                2730000,
                2850000,
                1600000,
                2500000,
                160000,
                200000,
                5310000,
                273.0,
                285.0,
                531.0,
                10000,
            ),
        ],
    )
    rt_2024_mismatch = build_real_tax_workbook(
        tmp_path / "rt_2024_mismatch.xlsx",
        year=2024,
        rows=[
            (district_key, "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                1260000,
                420,
                300000,
                1470000,
                350,
                420000,
                2790000,
                2850000,
                1600000,
                2500000,
                160000,
                200000,
                5310000,
                279.0,
                285.0,
                531.0,
                10000,
            ),
        ],
    )

    inst = load_instance(musterstadt_dir)
    bylaw_src = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    rt_src = load_source(musterstadt_dir, "real_tax_comparison")

    with pytest.raises(LoadError, match=r"Nachbardorf"):
        prepare_files([bylaw_wrong_area], instance=inst, source=bylaw_src)

    prep_bylaw = prepare_files([bylaw_2024, bylaw_2025_csv], instance=inst, source=bylaw_src)
    assert prep_bylaw[0].years[0].page == 1
    assert prep_bylaw[1].years[0].page == 4
    assert prep_bylaw[1].sha256 == "d" * 64

    db = _InMemoryFinanceDb()
    load_prepared(db, prep_bylaw, instance=inst, source=bylaw_src, fetched_at="2026-12-22")  # type: ignore[arg-type]
    assert db.indicators[(1, 2024, "bylaw_property_tax_b_rate", bylaw_src.id)].page == 1
    assert db.indicators[(1, 2025, "bylaw_property_tax_b_rate", bylaw_src.id)].page == 4

    # Agreeing Realsteuer workbook for 2024 loads cleanly with no overlap warnings.
    prep_rt_ok = prepare_files([rt_2024_ok], instance=inst, source=rt_src)
    rt_ok_res = load_prepared(db, prep_rt_ok, instance=inst, source=rt_src, fetched_at="2026-12-22")  # type: ignore[arg-type]
    assert rt_ok_res[0].years[0].overlap_warnings == ()

    # Disagreeing Realsteuer workbook for 2024 (420 vs 400) reports an overlap warning during
    # staging (so joint corrections never deadlock) while release refuses to publish it.
    prep_rt_bad = prepare_files([rt_2024_mismatch], instance=inst, source=rt_src)
    rt_bad_res = load_prepared(
        db,  # type: ignore[arg-type]
        prep_rt_bad,
        instance=inst,
        source=rt_src,
        fetched_at="2026-12-22",
    )
    assert len(rt_bad_res[0].years[0].overlap_warnings) == 1
    assert (
        "Tax-rate disagreement for fiscal year 2024" in rt_bad_res[0].years[0].overlap_warnings[0]
    )


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_bylaw_reuses_plan_document_already_registered_by_budget_source(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """M1: a scanned/embedded plan bylaw reuses the plan's core.document row from another source."""
    plan_url = "https://musterstadt.example.invalid/plan_2025.pdf"
    plan_sha = "d" * 64
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            f'"2025" = "{plan_url}"\n'
        ),
        encoding="utf-8",
    )
    csv_path = tmp_path / "bylaw_2025.csv"
    csv_path.write_text(
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
        f"2025,999950028028,Musterstadt,plan_2025.pdf,{plan_sha},120000,4,"
        f"515,575,325,plan_2025.pdf,{plan_sha},60\n",
        encoding="utf-8",
    )

    inst = load_instance(musterstadt_dir)
    bylaw_src = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    prepared = prepare_files([csv_path], instance=inst, source=bylaw_src)

    # Simulate haushalt having already registered the budget plan PDF in core.document.
    db = _InMemoryFinanceDb()
    db.documents[plan_sha] = (99, "musterstadt_budget_documents", "budget_plan", plan_url)

    results = load_prepared(db, prepared, instance=inst, source=bylaw_src, fetched_at="2026-12-22")  # type: ignore[arg-type]
    assert len(results) == 1
    assert results[0].document_id == 99
    assert results[0].years[0].action == "inserted"
    stored = db.indicators[(1, 2025, "bylaw_property_tax_b_rate", bylaw_src.id)]
    assert stored.document_id == 99
    assert stored.page == 4
    # Foreign document ownership in core.document remains untouched.
    assert db.documents[plan_sha][1] == "musterstadt_budget_documents"

    # A conflicting official_url for an already-registered SHA-256 is still refused.
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            '"2025" = "https://musterstadt.example.invalid/different_address.pdf"\n'
        ),
        encoding="utf-8",
    )
    bylaw_src_wrong_url = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    prepared_wrong_url = prepare_files([csv_path], instance=inst, source=bylaw_src_wrong_url)
    with pytest.raises(LoadError, match=r"official_url"):
        load_prepared(
            db,  # type: ignore[arg-type]
            prepared_wrong_url,
            instance=inst,
            source=bylaw_src_wrong_url,
            fetched_at="2026-12-22",
        )


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_corrected_transcription_replaces_stored_value_with_same_document_sha(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """M2: reloading a corrected transcription (same PDF SHA-256 and page) writes the new value."""
    plan_url = "https://musterstadt.example.invalid/plan_2025.pdf"
    plan_sha = "d" * 64
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            f'"2025" = "{plan_url}"\n'
        ),
        encoding="utf-8",
    )
    csv_path = tmp_path / "bylaw_2025.csv"
    header = (
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
    )
    csv_path.write_text(
        header
        + f"2025,999950028028,Musterstadt,plan_2025.pdf,{plan_sha},120000,4,"
        + f"515,557,325,plan_2025.pdf,{plan_sha},60\n",
        encoding="utf-8",
    )

    inst = load_instance(musterstadt_dir)
    bylaw_src = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    db = _InMemoryFinanceDb()

    r1 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([csv_path], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-22",
    )
    assert r1[0].years[0].action == "inserted"
    assert db.indicators[(1, 2025, "bylaw_property_tax_b_rate", bylaw_src.id)].value == Decimal(
        "557.00"
    )

    # Identical reload stays unchanged.
    r2 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([csv_path], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-22",
    )
    assert r2[0].years[0].action == "unchanged"

    # Correct the typo 557 -> 575 while keeping the same scanned PDF SHA-256 and page.
    csv_path.write_text(
        header
        + f"2025,999950028028,Musterstadt,plan_2025.pdf,{plan_sha},120000,4,"
        + f"515,575,325,plan_2025.pdf,{plan_sha},60\n",
        encoding="utf-8",
    )
    r3 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([csv_path], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-22",
    )
    assert r3[0].years[0].action == "updated"
    assert r3[0].years[0].rows_written == 3
    assert db.indicators[(1, 2025, "bylaw_property_tax_b_rate", bylaw_src.id)].value == Decimal(
        "575.00"
    )

    # L1: changing only the page number on reload (same SHA-256 and values) updates stored page.
    csv_path.write_text(
        header
        + f"2025,999950028028,Musterstadt,plan_2025.pdf,{plan_sha},120000,5,"
        + f"515,575,325,plan_2025.pdf,{plan_sha},60\n",
        encoding="utf-8",
    )
    r4 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([csv_path], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-22",
    )
    assert r4[0].years[0].action == "updated"
    assert db.indicators[(1, 2025, "bylaw_property_tax_b_rate", bylaw_src.id)].page == 5

    # L2: a transcribed bylaw row with a foreign regional key (ARS) is refused.
    foreign_csv = tmp_path / "bylaw_foreign_ars.csv"
    foreign_csv.write_text(
        header
        + f"2025,999950099999,Musterstadt,plan_2025.pdf,{plan_sha},120000,4,"
        + f"515,575,325,plan_2025.pdf,{plan_sha},60\n",
        encoding="utf-8",
    )
    with pytest.raises(LoadError, match=r"999950099999.*999950028028"):
        prepare_files([foreign_csv], instance=inst, source=bylaw_src)


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_same_source_reload_updates_moved_official_url(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
) -> None:
    """L1 (review 2): moving a file's official_url under the same source updates core.document."""
    old_url = "https://musterstadt.example.invalid/old/satzung_2025.pdf"
    new_url = "https://musterstadt.example.invalid/new/satzung_2025.pdf"
    source_toml = musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml"
    source_toml.write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            f'"2025" = "{old_url}"\n'
        ),
        encoding="utf-8",
    )
    pdf_path = build_text_pdf(
        tmp_path / "satzung_2025.pdf",
        pages=[
            [
                (250.5, 560.5, "Haushaltssatzung"),
                (190.5, 545.5, "der Gemeinde Musterstadt für das Haushaltsjahr 2025"),
                (260.5, 400.5, "§ 3"),
                (50.5, 380.5, "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:"),
                (
                    65.5,
                    345.5,
                    "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                ),
                (460.5, 345.5, "515 %"),
                (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                (460.5, 330.5, "575 %"),
                (50.5, 315.5, "2. Gewerbesteuer"),
                (460.5, 315.5, "325 %"),
            ]
        ],
    )
    inst = load_instance(musterstadt_dir)
    src_old = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    db = _InMemoryFinanceDb()

    first = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([pdf_path], instance=inst, source=src_old),
        instance=inst,
        source=src_old,
        fetched_at="2026-12-22",
    )
    assert first[0].years[0].action == "inserted"
    doc_sha = next(iter(db.documents))
    assert db.documents[doc_sha][3] == old_url

    # Publisher moves the unchanged file to new_url; reloading under the same source updates it.
    source_toml.write_text(
        source_toml.read_text(encoding="utf-8").replace(old_url, new_url),
        encoding="utf-8",
    )
    src_new = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    second = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([pdf_path], instance=inst, source=src_new),
        instance=inst,
        source=src_new,
        fetched_at="2026-12-23",
    )
    assert second[0].document_id == first[0].document_id
    assert second[0].years[0].action == "unchanged"
    assert db.documents[doc_sha][3] == new_url


@pytest.mark.unit
# Multiple fresh worker interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_joint_correction_of_both_tax_rate_sources_reports_warning_then_clears(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
    build_real_tax_workbook: Any,
) -> None:
    """L2 (review 2): load reports overlap discrepancies without deadlocking joint corrections."""
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        (
            'id = "musterstadt_budget_bylaw_tax_rates"\n'
            'dataset = "finanzstatistik"\n'
            'format = "bylaw_table"\n'
            'title = "Haushaltssatzungen der Gemeinde Musterstadt"\n'
            'publisher = "Gemeinde Musterstadt"\n'
            'address = "https://musterstadt.example.invalid/finanzen"\n'
            'licence = "CC-PDM-1.0"\n\n'
            "[files]\n"
            '"2024" = "https://musterstadt.example.invalid/satzung_2024.pdf"\n'
        ),
        encoding="utf-8",
    )
    (musterstadt_dir / "sources" / "real_tax_comparison.toml").write_text(
        (
            'id = "musterland_real_tax"\n'
            'dataset = "finanzstatistik"\n'
            'format = "realsteuer_table"\n'
            'title = "Realsteuervergleich Musterland"\n'
            'publisher = "Landesamt"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2024" = "https://stats.example.invalid/rt_2024.xlsx"\n'
        ),
        encoding="utf-8",
    )

    def _make_bylaw(name: str, gb_rate: int) -> Path:
        return build_text_pdf(
            tmp_path / name,
            pages=[
                [
                    (250.5, 560.5, "Haushaltssatzung"),
                    (190.5, 545.5, "der Gemeinde Musterstadt für das Haushaltsjahr 2024"),
                    (260.5, 400.5, "§ 3"),
                    (
                        50.5,
                        380.5,
                        "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:",
                    ),
                    (
                        65.5,
                        345.5,
                        "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                    ),
                    (460.5, 345.5, "300 %"),
                    (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                    (460.5, 330.5, f"{gb_rate} %"),
                    (50.5, 315.5, "2. Gewerbesteuer"),
                    (460.5, 315.5, "350 %"),
                ]
            ],
        )

    def _make_rt(name: str, gb_rate: int) -> Path:
        district_key = "".join(("9", "9", "5"))
        gb_rev = 3000 * gb_rate
        real_total = 60000 + gb_rev + 1470000
        return build_real_tax_workbook(
            tmp_path / name,
            year=2024,
            rows=[
                (district_key, "Kreis Musterkreis", *(None,) * 20),
                (
                    "028",
                    "Musterstadt",
                    60000,
                    300,
                    20000,
                    gb_rev,
                    gb_rate,
                    300000,
                    1470000,
                    350,
                    420000,
                    real_total,
                    2850000,
                    1600000,
                    2500000,
                    160000,
                    200000,
                    5310000,
                    real_total / 10000,
                    285.0,
                    531.0,
                    10000,
                ),
            ],
        )

    inst = load_instance(musterstadt_dir)
    bylaw_src = load_source(musterstadt_dir, "budget_bylaw_tax_rates")
    rt_src = load_source(musterstadt_dir, "real_tax_comparison")
    db = _InMemoryFinanceDb()

    # Initial load of both sources at 400 % succeeds.
    r_bylaw_1 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([_make_bylaw("s_400.pdf", 400)], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-22",
    )
    r_rt_1 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([_make_rt("rt_400.xlsx", 400)], instance=inst, source=rt_src),
        instance=inst,
        source=rt_src,
        fetched_at="2026-12-22",
    )

    # Joint correction to 420 %: updating Realsteuer first succeeds with an overlap warning
    # (release still refuses until the bylaw is updated as well).
    r_rt_2 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([_make_rt("rt_420.xlsx", 420)], instance=inst, source=rt_src),
        instance=inst,
        source=rt_src,
        fetched_at="2026-12-23",
    )
    assert r_bylaw_1[0].years[0].overlap_warnings == ()
    assert r_rt_1[0].years[0].overlap_warnings == ()
    assert r_rt_2[0].years[0].action == "updated"
    assert len(r_rt_2[0].years[0].overlap_warnings) == 1
    assert "Tax-rate disagreement for fiscal year 2024" in r_rt_2[0].years[0].overlap_warnings[0]
    summary_warn = cli_mod.format_summary(r_rt_2[0])
    assert "overlap warning" in summary_warn
    assert "2024" in summary_warn

    # Updating the bylaw to 420 % completes the joint correction and clears the warning.
    r_bylaw_2 = load_prepared(
        db,  # type: ignore[arg-type]
        prepare_files([_make_bylaw("s_420.pdf", 420)], instance=inst, source=bylaw_src),
        instance=inst,
        source=bylaw_src,
        fetched_at="2026-12-23",
    )
    assert r_bylaw_2[0].years[0].action == "updated"
    assert r_bylaw_2[0].years[0].overlap_warnings == ()
    assert db.indicators[(1, 2024, "property_tax_b_rate", rt_src.id)].value == Decimal("420.00")
    assert db.indicators[(1, 2024, "bylaw_property_tax_b_rate", bylaw_src.id)].value == Decimal(
        "420.00"
    )


@pytest.mark.unit
def test_load_prepared_rejects_invalid_sha256(musterstadt_dir: Path) -> None:
    from finanzstatistik.load import _PreparedFile, _PreparedYear

    inst = load_instance(musterstadt_dir)
    src = load_source(musterstadt_dir, "core_budget_debt")
    db = _InMemoryFinanceDb()
    bad_item = _PreparedFile(
        filename="debt_2024.xlsx",
        sha256="not-a-valid-sha256",
        file_bytes=10,
        official_url="https://stats.example.invalid/debt_2024.xlsx",
        document_title="Debt 2024",
        years=(
            _PreparedYear(fiscal_year=2024, indicators=(("debt_core_total", "EUR", Decimal("1")),)),
        ),
    )
    with pytest.raises(LoadError, match="64 lower-case hex"):
        load_prepared(
            db,  # type: ignore[arg-type]
            (bad_item,),
            instance=inst,
            source=src,
            fetched_at="2026-12-22",
        )


@pytest.mark.unit
def test_rv2_low5_load_records_dataset_document_source(musterstadt_dir: Path) -> None:
    """RV2 LOW-5: finanzstatistik passes dataset_id='finanzstatistik' to ensure_document."""
    from finanzstatistik.load import _PreparedFile, _PreparedYear

    inst = load_instance(musterstadt_dir)
    src = load_source(musterstadt_dir, "core_budget_debt")
    db = _InMemoryFinanceDb()
    item = _PreparedFile(
        filename="debt_2024.xlsx",
        sha256="a" * 64,
        file_bytes=10,
        official_url="https://stats.example.invalid/debt_2024.xlsx",
        document_title="Debt 2024",
        years=(
            _PreparedYear(fiscal_year=2024, indicators=(("debt_core_total", "EUR", Decimal("1")),)),
        ),
    )
    res = load_prepared(
        db,  # type: ignore[arg-type]
        (item,),
        instance=inst,
        source=src,
        fetched_at="2026-12-22",
    )
    assert db.dataset_document_sources == {(res[0].document_id, "finanzstatistik"): src.id}
