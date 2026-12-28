"""Regression tests reproducing every code finding from review_1.md (C1, H1-H4, M1-M2, L1)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    get_accounts,
)
from haushalt.instance import (
    AreaConfig,
    DatasetConfig,
    InstanceConfig,
    ZeroTable,
)
from haushalt.load import (
    MappedAmount,
    MappedLine,
    MappedReading,
    MappedTable,
    MappedTaxOverviewTable,
    MappedUnit,
)
from haushalt.release import (
    format_release_summary,
    release,
)
from haushalt.statement_checks import (
    compute_accounts_column_checks,
    compute_cash_checks,
)
from haushalt.structure import (
    CorrectionsError,
    PlanTree,
    PlanUnit,
    TableAmount,
    TableLine,
    prove_and_zero_table,
)
from haushalt.supplement import (
    LoadedSupplement,
    PlanCell,
    PlanLineState,
    PlanTableState,
    SupplementCell,
    SupplementLine,
    SupplementTable,
    _recompute_upper_tables,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
MANIFEST_SCHEMA_PATH = (
    Path(__file__).resolve().parents[4] / "spec/release/haushalt/manifest.schema.json"
)


class _MiniReleaseDB:
    """Minimal psycopg double for unit-testing ``release()`` end-to-end."""

    def __init__(
        self,
        *,
        area_name: str,
        loads: list[
            tuple[int, int, str, str, str, int, date | None, int | None, int | None, MappedReading]
        ],
    ) -> None:
        self._area_name = area_name
        self._load_meta: list[tuple[Any, ...]] = []
        self._units: dict[int, list[tuple[Any, ...]]] = {}
        self._tables: dict[int, list[tuple[Any, ...]]] = {}
        self._lines: dict[int, list[tuple[Any, ...]]] = {}
        self._figures: dict[int, list[tuple[Any, ...]]] = {}
        self._tax_overviews: dict[int, list[tuple[Any, ...]]] = {}
        self.published_documents: list[tuple[Any, ...]] = []
        self._rows: list[tuple[Any, ...]] = []

        next_uid = 1
        next_tid = 1
        next_lid = 1
        for (
            load_id,
            plan_year,
            kind,
            title,
            sha256,
            pages,
            source_date,
            supplement,
            amends_load_id,
            mapped,
        ) in loads:
            self._load_meta.append(
                (
                    load_id,
                    load_id,
                    1,
                    plan_year,
                    kind,
                    title,
                    f"https://example.invalid/{sha256[:8]}.pdf",
                    sha256,
                    pages,
                    NOW,
                    "0.2.0",
                    supplement,
                    amends_load_id,
                    source_date,
                    json.dumps([{"page": p, "reason": r} for p, r in mapped.skipped_pages]),
                    list(mapped.outlined_pages),
                    json.dumps(
                        [{"page": p, "reason": r} for p, r in mapped.tax_overview_unreadable]
                    ),
                )
            )
            uid_by_idx: dict[int, int] = {}
            unit_rows: list[tuple[Any, ...]] = []
            for idx, u in enumerate(mapped.units):
                uid = next_uid
                next_uid += 1
                uid_by_idx[idx] = uid
                parent_id = None if u.parent_index is None else uid_by_idx[u.parent_index]
                unit_rows.append((uid, u.slug, u.level, u.key, u.code, u.name, parent_id))
            self._units[load_id] = unit_rows

            table_rows: list[tuple[Any, ...]] = []
            for t in mapped.tables:
                tid = next_tid
                next_tid += 1
                uid = uid_by_idx[t.unit_index]
                table_rows.append(
                    (tid, uid, t.statement, t.part, t.check_status, t.check_notes, list(t.pages))
                )
                lrows: list[tuple[Any, ...]] = []
                frows: list[tuple[Any, ...]] = []
                for ln in t.lines:
                    lid = next_lid
                    next_lid += 1
                    for a in ln.amounts:
                        lrows.append(
                            (
                                tid,
                                lid,
                                ln.position,
                                ln.row_no,
                                ln.item_no,
                                ln.breakdown,
                                ln.is_total,
                                list(ln.account_groups),
                                ln.label,
                                ln.page,
                                a.column_no,
                                a.kind,
                                a.fiscal_year,
                                a.amount_eur,
                                a.supplement_part,
                            )
                        )
                        if t.statement == "result" and ln.item_no is None:
                            frows.append((tid, ln.row_no, a.kind, a.fiscal_year, a.amount_eur))
                self._lines[tid] = lrows
                self._figures[tid] = frows
            self._tables[load_id] = table_rows

            to_rows: list[tuple[Any, ...]] = []
            for idx, to_tbl in enumerate(mapped.tax_overviews, start=1):
                to_rows.append(
                    (
                        load_id * 100 + idx,
                        load_id,
                        to_tbl.page,
                        to_tbl.unit_eur,
                        to_tbl.check_status,
                        to_tbl.check_notes,
                        to_tbl.footnotes_json,
                    )
                )
            self._tax_overviews[load_id] = to_rows

    def transaction(self) -> Any:
        class _Tx:
            def __enter__(self) -> None:
                return None

            def __exit__(self, *_a: object) -> bool:
                return False

        return _Tx()

    def cursor(self) -> Any:
        db = self

        class _Cur:
            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *_a: object) -> bool:
                return False

            def execute(self, sql: str, params: Any = None) -> _Cur:
                db._rows = []
                if "FROM core.dataset" in sql:
                    db._rows = [("CC-BY-4.0",)]
                elif "FROM core.area" in sql:
                    db._rows = [(db._area_name,)]
                elif "DISTINCT ON (pt.statement" in sql:
                    db._rows = []  # no budget-portal answers are loaded
                elif "FROM haushalt.current_load" in sql and "supplement IS NOT NULL" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is not None]
                elif "FROM haushalt.current_load" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is None]
                elif "FROM haushalt.unit" in sql:
                    db._rows = list(db._units.get(int(params[0]), ()))
                elif "FROM haushalt.plan_table" in sql:
                    db._rows = list(db._tables.get(int(params[0]), ()))
                elif "FROM haushalt.tax_overview_table" in sql:
                    lids = set(params[0]) if params else set()
                    rows: list[tuple[Any, ...]] = []
                    for lid in sorted(lids):
                        rows.extend(db._tax_overviews.get(lid, ()))
                    db._rows = rows
                elif "FROM haushalt.tax_overview_amount" in sql:
                    db._rows = []
                elif "FROM haushalt.line" in sql and "supplement_part" in sql:
                    tids = list(params[0])
                    rows = []
                    for tid in tids:
                        rows.extend(db._lines.get(tid, ()))
                    db._rows = rows
                elif "FROM haushalt.line" in sql and "l.row_no = ANY" in sql:
                    tids = list(params[0])
                    wanted_rows = set(params[1])
                    rows = []
                    for tid in tids:
                        for f in db._figures.get(tid, ()):
                            if f[1] in wanted_rows:
                                rows.append(f)
                    db._rows = rows
                elif "FROM haushalt.line" in sql:
                    tids = list(params[0])
                    rows = []
                    for tid in tids:
                        for row in db._lines.get(tid, ()):
                            rows.append(row[:14])
                    db._rows = rows
                elif "FROM core.release" in sql and "LIKE" in sql:
                    db._rows = []
                elif "INSERT INTO core.release" in sql:
                    db._rows = [(1,)]
                elif "INSERT INTO published.haushalt_document" in sql:
                    db.published_documents.append(tuple(params))
                return self

            def executemany(self, _sql: str, _params_seq: Any) -> None:
                return None

            def fetchall(self) -> list[tuple[Any, ...]]:
                return list(db._rows)

            def fetchone(self) -> tuple[Any, ...] | None:
                return db._rows[0] if db._rows else None

        return _Cur()


def _make_instance(tmp_path: Path) -> InstanceConfig:
    return InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000011", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )


def _overall_res_lines(page: int, income: int, expenses: int) -> tuple[MappedLine, ...]:
    result = income - expenses
    specs = (
        (1, False, "Steuern", income),
        (10, True, "Ordentliche Erträge", income),
        (11, False, "Personal", expenses),
        (17, True, "Ordentliche Aufwendungen", expenses),
        (18, True, "Ergebnis lfd", result),
        (22, True, "Jahresergebnis", result),
    )
    return tuple(
        MappedLine(
            position=idx,
            row_no=rn,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=(),
            label=lbl,
            page=page,
            amounts=(MappedAmount(6, "plan", 2025, amt),),
        )
        for idx, (rn, is_tot, lbl, amt) in enumerate(specs, start=1)
    )


def _partial_res_lines(page: int, income: int, expenses: int) -> tuple[MappedLine, ...]:
    result = income - expenses
    specs = (
        (1, False, "Steuern", income),
        (10, True, "Ordentliche Erträge", income),
        (11, False, "Personal", expenses),
        (18, True, "Ordentliche Aufwendungen", expenses),
        (19, True, "Ergebnis lfd", result),
        (23, True, "Teilergebnis vor ILB", result),
        (26, True, "Teilergebnis", result),
    )
    return tuple(
        MappedLine(
            position=idx,
            row_no=rn,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=(),
            label=lbl,
            page=page,
            amounts=(MappedAmount(6, "plan", 2025, amt),),
        )
        for idx, (rn, is_tot, lbl, amt) in enumerate(specs, start=1)
    )


def test_c1_zero_table_resolves_derived_parent_without_printed_parent_id(tmp_path: Path) -> None:
    """C1: release() must resolve a zero_table unit's parent via derived hierarchy when parent_id is None."""
    # Like Plan 2025, every unit has parent_index=None; Sachbereich 3 is derived as parent of 3101 & 3103.
    mapped = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            MappedUnit("sachbereich-3", "Sachbereich", "3", None, "Ordnung", None),
            MappedUnit("budgetgruppe-3101", "Budgetgruppe", "3101", "1.2.1", "Ordnungsamt", None),
            MappedUnit("budgetgruppe-3103", "Budgetgruppe", "3103", "1.2.6", "Brandschutz", None),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (94,), "exact", None, _overall_res_lines(94, 500, 300)
            ),
            MappedTable(
                1, "result", 1, False, (95,), "exact", None, _partial_res_lines(95, 500, 300)
            ),
            MappedTable(
                2, "result", 1, False, (176,), "exact", None, _partial_res_lines(176, 500, 300)
            ),
            MappedTable(
                3, "result", 1, False, (177,), "exact", None, _partial_res_lines(177, 500, 300)
            ),
            # BG 3103 erroneously prints the whole budget's totals (500 / 300) on page 179.
            MappedTable(
                4, "result", 1, False, (179,), "exact", None, _partial_res_lines(179, 500, 300)
            ),
        ),
    )
    zt = ZeroTable(
        plan_year=2025,
        statement="result",
        level="Budgetgruppe",
        key="3103",
        slug=None,
        pages=(179,),
        printed_source="overall",
        evidence_pages=(77,),
        overview_pages=(77,),
        reason="Printed overall plan under BG 3103",
        note="Der Plan druckt hier den gesamten Haushalt; tatsächlich gilt 0 €.",
        note_en="The plan prints the whole budget here; actual budget is €0.",
    )
    db = _MiniReleaseDB(
        area_name="Musterdorf",
        loads=[
            (
                1,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                "a" * 64,
                200,
                date(2025, 1, 1),
                None,
                None,
                mapped,
            )
        ],
    )
    res = release(
        db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="test",
        out_dir=tmp_path / "rel",
        corrections=(zt,),
        topics=(),
    )
    assert res.released is True, format_release_summary(res)
    assert len(res.plans[0].zeroed_tables) == 1
    assert res.plans[0].zeroed_tables[0].unit_slug == "budgetgruppe-3103"


def test_h1_cash_check_keeps_supplemented_2026_comparable() -> None:
    """H1: Plan 2026 + 1. Nachtrag 2026 (opening cash updated 1,735,485 -> 1,610,968) stays partial_original_basis."""
    ars = "999990000000"
    base_sha = "a" * 64
    supp_sha = "b" * 64
    doc = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/p26.pdf",
        sha256=base_sha,
        pages=102,
        fetched_at=NOW,
        tables=2,
        held_back=0,
    )
    unit = UnitRow(2026, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None)

    def _c(
        col: int, kind: str, fy: int, row: int, eur: int, *, supp: int | None = None
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=1,
            position=row,
            row_no=row,
            item_no=None,
            breakdown=None,
            is_total=row in (44, 48),
            account_groups=(),
            label=f"Row {row}",
            column_no=col,
            kind=kind,
            fiscal_year=fy,
            amount_eur=eur,
            check_status="exact",
            document_sha256=supp_sha if supp else base_sha,
            page=101,
            supplement=supp,
        )

    # Exact 6-column real cash figures of Plan 2026 + 1. Nachtrag 2026.
    cols = [
        (4, "result", 2024, 2_611_983, -376_498, 2_235_485, None),
        (5, "plan", 2025, 2_235_485, -500_000, 1_735_485, None),
        (6, "plan", 2026, 1_610_968, -1_121_200, 489_768, 1),
        (7, "plan", 2027, -1_106_015, -4_797_500, -5_903_515, None),
        (8, "plan", 2028, -5_903_515, -5_582_800, -11_486_315, None),
        (9, "plan", 2029, -11_486_315, -6_247_000, -17_733_315, None),
    ]
    amounts: list[AmountRow] = []
    for col, kind, fy, open_v, chg_v, close_v, supp in cols:
        amounts.extend(
            [
                _c(col, kind, fy, 44, chg_v, supp=supp),
                _c(col, kind, fy, 45, open_v, supp=supp),
                _c(col, kind, fy, 48, close_v, supp=supp),
            ]
        )

    [chk] = compute_cash_checks(
        documents=(doc,),
        units=(unit,),
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert chk.status == "partial_original_basis"
    assert chk.rolls_forward is True
    assert all(c["comparable"] is True for c in chk.columns)
    by_fy = {c["fiscal_year"]: c for c in chk.columns}
    assert by_fy[2024]["basis"] == "in_force"
    assert by_fy[2025]["basis"] == "in_force"
    assert by_fy[2026]["basis"] == "in_force"
    assert by_fy[2027]["basis"] == "original_plan"
    assert by_fy[2028]["basis"] == "original_plan"
    assert by_fy[2029]["basis"] == "original_plan"
    assert [b["kind"] for b in chk.breaks] == [
        "pre_supplement_opening_update",
        "post_supplement_original_basis",
    ]


def test_h2_and_h3_supplement_keeps_future_cash_rows_and_preserves_subrows_35a_35f() -> None:
    """H2 & H3: unsupplemented future cash rows (2026+) are never recomputed, and sub-rows 35a-35f are never dropped."""
    base_sha = "a" * 64
    supp_sha = "b" * 64
    tree = PlanTree(
        units={
            "gesamthaushalt": PlanUnit(
                "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None
            ),
            "leaf-1": PlanUnit(
                "leaf-1", "Budgetgruppe", "1101", "1.1.1", "Verwaltung", "gesamthaushalt"
            ),
        },
        parent={"gesamthaushalt": None, "leaf-1": "gesamthaushalt"},
        children={"gesamthaushalt": ("leaf-1",), "leaf-1": ()},
        top_level=("gesamthaushalt",),
        root_slug="gesamthaushalt",
        has_figures=frozenset({"gesamthaushalt", "leaf-1"}),
        leaves_by_unit={"gesamthaushalt": ("leaf-1",), "leaf-1": ("leaf-1",)},
        leaves=("leaf-1",),
    )

    def _plan_line(
        pos: int,
        row: int,
        label: str,
        v25: int,
        v26: int,
        *,
        item: str | None = None,
        is_tot: bool = False,
    ) -> PlanLineState:
        return PlanLineState(
            pos,
            row,
            item,
            False if item else None,
            is_tot,
            (),
            label,
            97,
            (
                PlanCell(6, "plan", 2025, v25, base_sha, 97),
                PlanCell(7, "plan", 2026, v26, base_sha, 97),
            ),
        )

    overall_tbl = PlanTableState(
        table_id=1,
        unit_slug="gesamthaushalt",
        statement="financial",
        part=1,
        check_status="exact",
        lines=(
            _plan_line(1, 35, "Saldo Inv", -100, -200, is_tot=True),
            _plan_line(2, 35, "35a Fremdmittel Ein", 0, 0, item="35a"),
            _plan_line(3, 35, "35b Fremdmittel Aus", 0, 0, item="35b"),
            _plan_line(4, 35, "35c Fremdmittel Saldo", 0, 0, item="35c", is_tot=True),
            _plan_line(5, 35, "35d Amt Ein", 0, 0, item="35d"),
            _plan_line(6, 35, "35e Amt Saldo", 0, 0, item="35e", is_tot=True),
            _plan_line(7, 35, "35f Amt Aus", 0, 0, item="35f"),
            _plan_line(8, 36, "Finanzmittelsaldo", -100, -200, is_tot=True),
            _plan_line(9, 43, "Finanzierungssaldo", 0, 0, is_tot=True),
            _plan_line(10, 44, "Aenderung", -2_162_060, -2_474_210, is_tot=True),
            _plan_line(11, 45, "Anfang", -895_417, -3_057_477),
            _plan_line(12, 48, "Ende", -3_057_477, -5_531_687, is_tot=True),
        ),
    )
    # Leaf changed in BOTH 2025 (-100 -> -2_162_060) and 2026 (-200 -> -2_879_410).
    leaf_tbl = PlanTableState(
        table_id=2,
        unit_slug="leaf-1",
        statement="financial",
        part=1,
        check_status="exact",
        lines=(
            PlanLineState(
                1,
                35,
                None,
                None,
                True,
                (),
                "Saldo Inv",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        -2_162_060,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=-100,
                    ),
                    PlanCell(
                        7,
                        "plan",
                        2026,
                        -2_879_410,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=-200,
                    ),
                ),
            ),
            PlanLineState(
                2,
                36,
                None,
                None,
                True,
                (),
                "Finanzmittelsaldo",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        -2_162_060,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=-100,
                    ),
                    PlanCell(
                        7,
                        "plan",
                        2026,
                        -2_879_410,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=-200,
                    ),
                ),
            ),
            PlanLineState(
                3,
                43,
                None,
                None,
                True,
                (),
                "Finanzierungssaldo",
                101,
                (
                    PlanCell(6, "plan", 2025, 0, base_sha, 101),
                    PlanCell(7, "plan", 2026, 0, base_sha, 101),
                ),
            ),
        ),
    )
    # Supplement overall financial table prints cash rows ONLY for 2025 (not 2026!).
    supp = LoadedSupplement(
        load_id=2,
        document_id=2,
        plan_year=2025,
        supplement=1,
        amends_load_id=1,
        title="1. Nachtrag 2025",
        official_url="https://example.invalid/n25.pdf",
        sha256=supp_sha,
        pages=40,
        fetched_at=NOW,
        source_date=None,
        tables=(
            SupplementTable(
                table_id=10,
                unit_slug="gesamthaushalt",
                unit_level="Gesamthaushalt",
                unit_key=None,
                unit_code=None,
                unit_name="Gesamthaushalt",
                statement="financial",
                part=1,
                check_status="exact",
                check_notes=None,
                pages=(20, 21),
                lines=(
                    SupplementLine(
                        1,
                        35,
                        None,
                        None,
                        True,
                        (),
                        "Saldo Inv",
                        20,
                        (
                            SupplementCell(1, "plan", 2025, -100, "previous"),
                            SupplementCell(4, "plan", 2025, -2_162_060, "new"),
                        ),
                    ),
                    SupplementLine(
                        2,
                        36,
                        None,
                        None,
                        True,
                        (),
                        "Finanzmittelsaldo",
                        21,
                        (
                            SupplementCell(1, "plan", 2025, -100, "previous"),
                            SupplementCell(4, "plan", 2025, -2_162_060, "new"),
                        ),
                    ),
                    SupplementLine(
                        3,
                        44,
                        None,
                        None,
                        True,
                        (),
                        "Aenderung",
                        21,
                        (
                            SupplementCell(1, "plan", 2025, -100, "previous"),
                            SupplementCell(4, "plan", 2025, -2_162_060, "new"),
                        ),
                    ),
                    SupplementLine(
                        4,
                        45,
                        None,
                        None,
                        False,
                        (),
                        "Anfang",
                        21,
                        (
                            SupplementCell(1, "plan", 2025, 0, "previous"),
                            SupplementCell(4, "plan", 2025, 0, "new"),
                        ),
                    ),
                    SupplementLine(
                        5,
                        48,
                        None,
                        None,
                        True,
                        (),
                        "Ende",
                        21,
                        (
                            SupplementCell(1, "plan", 2025, -100, "previous"),
                            SupplementCell(4, "plan", 2025, -2_162_060, "new"),
                        ),
                    ),
                ),
            ),
        ),
    )

    updated, dropped_items, dropped_cells, overall_errors = _recompute_upper_tables(
        tree=tree,
        tables=[overall_tbl, leaf_tbl],
        fin_leaves={"leaf-1"},
        supplemented_cols_by_stmt={"financial": {("plan", 2025), ("plan", 2026)}},
        supp=supp,
        overall_tables=supp.tables,
        overall_supp_pages={("financial", 44): 21, ("financial", 45): 21, ("financial", 48): 21},
        original_row_by_key={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert overall_errors == []
    ov_after = next(t for t in updated if t.unit_slug == "gesamthaushalt")

    # H2: 2026 cash rows (44, 45, 48) must stay on Plan 2025's exact printed figures, never recomputed!
    cash_2026 = {
        ln.row_no: next(c for c in ln.cells if c.fiscal_year == 2026)
        for ln in ov_after.lines
        if ln.item_no is None and ln.row_no in (44, 45, 48)
    }
    assert cash_2026[44].amount_eur == -2_474_210
    assert cash_2026[44].supplement is None
    assert cash_2026[44].document_sha256 == base_sha
    assert cash_2026[48].amount_eur == -5_531_687
    assert cash_2026[48].supplement is None
    assert cash_2026[48].document_sha256 == base_sha

    # H3: sub-rows 35a-35f must NOT be dropped in 2025 or 2026!
    assert dropped_items == 0
    assert list(dropped_cells) == []
    subrow_lines = {ln.item_no: ln for ln in ov_after.lines if ln.item_no is not None}
    assert set(subrow_lines) == {"35a", "35b", "35c", "35d", "35e", "35f"}
    for code, ln in subrow_lines.items():
        years = {c.fiscal_year for c in ln.cells}
        assert years == {2025, 2026}, f"subrow {code} lost columns: {years}"


def test_h4_accounts_column_check_handles_differing_column_numbers_like_ja_2019() -> None:
    """H4: JA 2019 numbers Plan 2019 as col 4 in result part 1 and Result 2018 as col 4 in financial part 1."""
    ars = "999990000000"
    sha = "c" * 64
    doc = DocumentRow(
        plan_year=2019,
        kind="annual_accounts",
        title="Jahresabschluss 2019",
        official_url="https://example.invalid/ja-2019.pdf",
        sha256=sha,
        pages=113,
        fetched_at=NOW,
        tables=3,
        held_back=0,
    )
    unit = UnitRow(2019, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None)

    def _row(
        stmt: str,
        part: int,
        row: int,
        col: int,
        kind: str,
        fy: int,
        eur: int,
        *,
        is_tot: bool = False,
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2019,
            statement=stmt,
            unit_slug="jahresabschluss",
            part=part,
            position=row,
            row_no=row,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=(),
            label=f"Zeile {row}",
            column_no=col,
            kind=kind,
            fiscal_year=fy,
            amount_eur=eur,
            check_status="exact",
            document_sha256=sha,
            page=93 if part == 1 and stmt == "result" else 107,
        )

    amounts = (
        # Result part 1 (p. 93): NO 2018 column! col 4 = updated_plan 2019 (non-zero!), col 5 = actual 2019!
        _row("result", 1, 1, 4, "plan", 2019, 1_000),
        _row("result", 1, 1, 5, "result", 2019, 1_200),
        _row("result", 1, 10, 4, "plan", 2019, 1_000, is_tot=True),
        _row("result", 1, 10, 5, "result", 2019, 1_200, is_tot=True),
        _row("result", 1, 17, 4, "plan", 2019, 900, is_tot=True),
        _row("result", 1, 17, 5, "result", 2019, 950, is_tot=True),
        _row("result", 1, 22, 4, "plan", 2019, 100, is_tot=True),
        _row("result", 1, 22, 5, "result", 2019, 250, is_tot=True),
        # Financial part 1 (p. 107): col 4 = actual 2018 (all 0!), col 5 = updated_plan 2019, col 6 = actual 2019.
        _row("financial", 1, 1, 4, "result", 2018, 0),
        _row("financial", 1, 1, 5, "plan", 2019, 1_000),
        _row("financial", 1, 1, 6, "result", 2019, 1_200),
        _row("financial", 1, 9, 4, "result", 2018, 0, is_tot=True),
        _row("financial", 1, 9, 5, "plan", 2019, 1_000, is_tot=True),
        _row("financial", 1, 9, 6, "result", 2019, 1_200, is_tot=True),
    )
    col_checks = compute_accounts_column_checks(documents=(doc,), amounts=amounts)
    by_sem = {(c.column_fiscal_year, c.role): c for c in col_checks}
    assert (2018, "actual") in by_sem
    assert by_sem[(2018, "actual")].filled is False
    assert by_sem[(2018, "actual")].nonzero_count == 0
    assert by_sem[(2019, "updated_plan")].filled is True
    assert by_sem[(2019, "actual")].filled is True

    cash_checks = compute_cash_checks(
        documents=(doc,),
        units=(unit,),
        amounts=amounts,
        accounts_column_checks=col_checks,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc,),
        units=(unit,),
        amounts=amounts,
        cash_checks=cash_checks,
        accounts_column_checks=col_checks,
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc = get_accounts(rel, ars, 2019)
    col_2018 = next(c for c in acc["columns"] if c["fiscal_year"] == 2018)
    assert col_2018.get("unfilled") is True


def test_m1_zero_table_proof_rejects_uncompared_rows_and_columns() -> None:
    """M1: prove_and_zero_table must reject non-zero rows/columns missing from parent or overall."""
    zt = ZeroTable(
        plan_year=2025,
        statement="financial",
        level="Budgetgruppe",
        key="3103",
        slug=None,
        pages=(210,),
        printed_source="overall",
        evidence_pages=(81,),
        overview_pages=(81,),
        reason="Test M1",
        note="Hinweis",
        note_en="Note",
    )

    def _ln(pos: int, row: int, cols: list[tuple[int, str, int | None, int]]) -> TableLine:
        return TableLine(
            line_id=pos,
            position=pos,
            row_no=row,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=(),
            label=f"Zeile {row}",
            page=210,
            amounts=tuple(TableAmount(c, k, fy, eur) for c, k, fy, eur in cols),
        )

    # Case 1: target & overall print row 12 = 5,000, but parent does NOT print row 12 at all!
    with pytest.raises(CorrectionsError):
        prove_and_zero_table(
            entry=zt,
            target_lines=(
                _ln(1, 1, [(6, "plan", 2025, 100)]),
                _ln(2, 12, [(6, "plan", 2025, 5_000)]),
            ),
            overall_lines=(
                _ln(1, 1, [(6, "plan", 2025, 100)]),
                _ln(2, 12, [(6, "plan", 2025, 5_000)]),
            ),
            parent_lines=(_ln(1, 1, [(6, "plan", 2025, 100)]),),
            sibling_lines_list=((_ln(1, 1, [(6, "plan", 2025, 100)]),),),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # Case 2: target prints a commitment column with 7,000 that neither overall nor parent has!
    with pytest.raises(CorrectionsError):
        prove_and_zero_table(
            entry=zt,
            target_lines=(_ln(1, 1, [(6, "plan", 2025, 100), (10, "commitment", None, 7_000)]),),
            overall_lines=(_ln(1, 1, [(6, "plan", 2025, 100)]),),
            parent_lines=(_ln(1, 1, [(6, "plan", 2025, 100)]),),
            sibling_lines_list=((_ln(1, 1, [(6, "plan", 2025, 100)]),),),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # Case 3: target prints row 29 = 4,000 that only target has (absent from overall)!
    with pytest.raises(CorrectionsError):
        prove_and_zero_table(
            entry=zt,
            target_lines=(
                _ln(1, 1, [(6, "plan", 2025, 100)]),
                _ln(2, 29, [(6, "plan", 2025, 4_000)]),
            ),
            overall_lines=(_ln(1, 1, [(6, "plan", 2025, 100)]),),
            parent_lines=(_ln(1, 1, [(6, "plan", 2025, 100)]), _ln(2, 29, [(6, "plan", 2025, 0)])),
            sibling_lines_list=(
                (_ln(1, 1, [(6, "plan", 2025, 100)]), _ln(2, 29, [(6, "plan", 2025, 0)])),
            ),
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_m2_supplement_load_diagnostics_persisted_and_in_manifest(tmp_path: Path) -> None:
    """M2: supplement skipped_pages, outlined_pages and tax_overview_unreadable reach DB and manifest."""
    base_mapped = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            MappedUnit("budgetgruppe-1101", "Budgetgruppe", "1101", "1.1.1", "Verwaltung", 1),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (94,), "exact", None, _overall_res_lines(94, 500, 300)
            ),
            MappedTable(
                1, "result", 1, False, (95,), "exact", None, _partial_res_lines(95, 500, 300)
            ),
            MappedTable(
                2, "result", 1, False, (101,), "exact", None, _partial_res_lines(101, 500, 300)
            ),
        ),
    )

    def _supp_res_lines(page: int, overall: bool) -> tuple[MappedLine, ...]:
        specs = (
            (
                (1, False, "Steuern", 500, 600),
                (10, True, "Erträge", 500, 600),
                (11, False, "Personal", 300, 300),
                (17, True, "Aufw", 300, 300),
                (18, True, "Lfd", 200, 300),
                (22, True, "Erg", 200, 300),
            )
            if overall
            else (
                (1, False, "Steuern", 500, 600),
                (10, True, "Erträge", 500, 600),
                (11, False, "Personal", 300, 300),
                (18, True, "Aufw", 300, 300),
                (19, True, "Lfd", 200, 300),
                (23, True, "Vor", 200, 300),
                (26, True, "Erg", 200, 300),
            )
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=rn,
                item_no=None,
                breakdown=None,
                is_total=is_tot,
                account_groups=(),
                label=lbl,
                page=page,
                amounts=(
                    MappedAmount(1, "plan", 2025, prev, supplement_part="previous"),
                    MappedAmount(4, "plan", 2025, new, supplement_part="new"),
                ),
            )
            for idx, (rn, is_tot, lbl, prev, new) in enumerate(specs, start=1)
        )

    def _supp_fin_lines(page: int) -> tuple[MappedLine, ...]:
        specs = (
            (1, False, "Steuern", 500, 600),
            (9, True, "Einz", 500, 600),
            (10, False, "Pers", 300, 300),
            (16, True, "Ausz", 300, 300),
            (17, True, "Saldo lfd", 200, 300),
            (36, True, "Saldo", 200, 300),
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=rn,
                item_no=None,
                breakdown=None,
                is_total=is_tot,
                account_groups=(),
                label=lbl,
                page=page,
                amounts=(
                    MappedAmount(1, "plan", 2025, prev, supplement_part="previous"),
                    MappedAmount(4, "plan", 2025, new, supplement_part="new"),
                ),
            )
            for idx, (rn, is_tot, lbl, prev, new) in enumerate(specs, start=1)
        )

    supp_mapped = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("budgetgruppe-1101", "Budgetgruppe", "1101", "1.1.1", "Verwaltung", None),
        ),
        tables=(
            MappedTable(0, "result", 1, False, (10,), "exact", None, _supp_res_lines(10, True)),
            MappedTable(0, "financial", 1, False, (11,), "exact", None, _supp_fin_lines(11)),
            MappedTable(1, "result", 1, False, (12,), "exact", None, _supp_res_lines(12, False)),
            MappedTable(1, "financial", 1, False, (13,), "exact", None, _supp_fin_lines(13)),
        ),
        supplement=1,
        skipped_pages=((19, "no column numbers"),),
        outlined_pages=(4, 5),
        tax_overview_unreadable=((8, "scan"),),
    )
    base_mapped_with_fin = MappedReading(
        units=base_mapped.units,
        tables=(
            *base_mapped.tables,
            MappedTable(
                0,
                "financial",
                1,
                False,
                (96,),
                "exact",
                None,
                tuple(
                    MappedLine(
                        idx,
                        rn,
                        None,
                        None,
                        is_tot,
                        (),
                        lbl,
                        96,
                        (MappedAmount(6, "plan", 2025, v),),
                    )
                    for idx, (rn, is_tot, lbl, v) in enumerate(
                        (
                            (1, False, "Steuern", 500),
                            (9, True, "Einz", 500),
                            (10, False, "Pers", 300),
                            (16, True, "Ausz", 300),
                            (17, True, "Saldo lfd", 200),
                            (36, True, "Saldo", 200),
                        ),
                        start=1,
                    )
                ),
            ),
            MappedTable(
                1,
                "financial",
                1,
                False,
                (97,),
                "exact",
                None,
                tuple(
                    MappedLine(
                        idx,
                        rn,
                        None,
                        None,
                        is_tot,
                        (),
                        lbl,
                        97,
                        (MappedAmount(6, "plan", 2025, v),),
                    )
                    for idx, (rn, is_tot, lbl, v) in enumerate(
                        (
                            (1, False, "Steuern", 500),
                            (9, True, "Einz", 500),
                            (10, False, "Pers", 300),
                            (16, True, "Ausz", 300),
                            (17, True, "Saldo lfd", 200),
                            (36, True, "Saldo", 200),
                        ),
                        start=1,
                    )
                ),
            ),
            MappedTable(
                2,
                "financial",
                1,
                False,
                (102,),
                "exact",
                None,
                tuple(
                    MappedLine(
                        idx,
                        rn,
                        None,
                        None,
                        is_tot,
                        (),
                        lbl,
                        102,
                        (MappedAmount(6, "plan", 2025, v),),
                    )
                    for idx, (rn, is_tot, lbl, v) in enumerate(
                        (
                            (1, False, "Steuern", 500),
                            (9, True, "Einz", 500),
                            (10, False, "Pers", 300),
                            (16, True, "Ausz", 300),
                            (17, True, "Saldo lfd", 200),
                            (36, True, "Saldo", 200),
                        ),
                        start=1,
                    )
                ),
            ),
        ),
    )
    db = _MiniReleaseDB(
        area_name="Musterdorf",
        loads=[
            (
                1,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                "a" * 64,
                200,
                date(2025, 1, 1),
                None,
                None,
                base_mapped_with_fin,
            ),
            (
                2,
                2025,
                "supplementary_budget",
                "1. Nachtrag 2025",
                "b" * 64,
                40,
                date(2025, 7, 1),
                1,
                1,
                supp_mapped,
            ),
        ],
    )
    res = release(
        db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="test",
        out_dir=tmp_path / "rel",
        topics=(),
    )
    assert res.released is True, format_release_summary(res)
    assert len(res.plans[0].applied_supplements) == 1, format_release_summary(res)
    supp_doc_row = next(r for r in db.published_documents if r[2] == "supplementary_budget")
    assert json.loads(supp_doc_row[12]) == [{"page": 8, "reason": "scan"}]
    assert json.loads(supp_doc_row[13]) == [{"page": 19, "reason": "no column numbers"}]
    assert list(supp_doc_row[14]) == [4, 5]

    assert res.out_dir is not None
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.validate(manifest, json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8")))
    assert any(
        e["document"] == "b" * 64 and e["page"] == 8
        for e in manifest.get("tax_overview_unreadable", [])
    )
    assert any(
        e["document"] == "b" * 64 and e["page"] == 19 for e in manifest.get("skipped_pages", [])
    )
    assert any(
        e["document"] == "b" * 64 and e["pages"] == [4, 5]
        for e in manifest.get("outlined_pages", [])
    )


def test_l1_and_failed_plan_tables_named_in_summary_and_manifest(tmp_path: Path) -> None:
    """L1 & Req 9: omitted failed/incomplete tax overviews and plan tables appear in summary and manifest."""
    mapped = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            MappedUnit("budgetgruppe-1101", "Budgetgruppe", "1101", "1.1.1", "Verwaltung", 1),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (94,), "exact", None, _overall_res_lines(94, 500, 300)
            ),
            MappedTable(
                1, "result", 1, False, (95,), "exact", None, _partial_res_lines(95, 500, 300)
            ),
            MappedTable(
                2, "result", 1, False, (101,), "exact", None, _partial_res_lines(101, 500, 300)
            ),
            # A failed financial detail table on BG 1101 that release() must omit and name!
            MappedTable(2, "financial", 2, True, (102,), "failed", "sum off by 10 EUR", ()),
        ),
        tax_overviews=(
            MappedTaxOverviewTable(
                page=22,
                unit_eur=1000,
                check_status="failed",
                check_notes="total mismatch",
                footnotes_json=None,
                amounts=(),
            ),
        ),
    )
    db = _MiniReleaseDB(
        area_name="Musterdorf",
        loads=[
            (
                1,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                "a" * 64,
                200,
                date(2025, 1, 1),
                None,
                None,
                mapped,
            )
        ],
    )
    res = release(
        db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="test",
        out_dir=tmp_path / "rel",
        topics=(),
    )
    assert res.released is True, format_release_summary(res)
    summary = format_release_summary(res)
    assert "check failed (sum off by 10 EUR)" in summary
    assert "skipped tax overview plan 2025 p.22" in summary

    assert res.out_dir is not None
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.validate(manifest, json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8")))
    assert any(
        h["unit"]["slug"] == "budgetgruppe-1101" and "check failed" in h["reason"]
        for h in manifest["held_back"]
    )
    assert manifest.get("tax_overview_omitted") == [
        {"plan_year": 2025, "supplement": None, "page": 22, "reason": "total mismatch"}
    ]


def test_l2_pre_migration_null_diagnostics_flags_missing_and_warns() -> None:
    """L2: NULL diagnostic columns from pre-0028 loads are flagged as unrecorded, not clean empty lists."""
    from haushalt.release import _row_to_loaded_plan

    pre_0028_row = (
        1,
        1,
        1,
        2025,
        "budget_plan",
        "Haushaltsplan 2025",
        "https://example.invalid/2025.pdf",
        "a" * 64,
        200,
        NOW,
        "0.2.0",
        None,
        None,
        date(2025, 1, 1),
        None,
        None,
        None,
    )
    post_0028_empty_row = (*pre_0028_row[:14], [], [], [])
    pre_plan = _row_to_loaded_plan(pre_0028_row)
    post_plan = _row_to_loaded_plan(post_0028_empty_row)
    assert pre_plan.diagnostics_recorded is False
    assert post_plan.diagnostics_recorded is True
