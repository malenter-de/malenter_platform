"""Unit tests for all-statements coverage: zero_table, cash/column checks, subrows and load diagnostics."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from budget_pdf.plans import Reading
from haushalt.__main__ import format_summary
from haushalt.answers import (
    AmountRow,
    CorrectionRow,
    DocumentRow,
    PublishedRelease,
    UnitRow,
    get_accounts,
    get_lens,
    list_documents,
)
from haushalt.caveats import build_caveats_answer, compute_caveat_checks
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import (
    CorrectionsError,
    ZeroTable,
    parse_corrections,
)
from haushalt.load import LoadResult, map_reading
from haushalt.proof.outcome import Outcome
from haushalt.proof.release import Release as ProofRelease
from haushalt.proof.release import Statement as ProofStatement
from haushalt.proof.release import Unit as ProofUnit
from haushalt.proof.release import Value as ProofValue
from haushalt.proof.units import UnitCheck
from haushalt.release import (
    PlanReleaseSummary,
    ReleaseResult,
    ZeroedTable,
    format_release_summary,
)
from haushalt.statement_checks import (
    compute_accounts_column_checks,
    compute_cash_checks,
)
from haushalt.structure import (
    PlanTree,
    PlanUnit,
    TableAmount,
    TableLine,
    TableRef,
    match_zero_tables,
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
from malenter.freeze import ProblemError, ReleaseRow

pytestmark = pytest.mark.unit


def _make_line(
    row_no: int,
    values: dict[tuple[int, str, int | None], int],
    *,
    item_no: str | None = None,
    page: int = 10,
    is_total: bool = False,
) -> TableLine:
    return TableLine(
        line_id=row_no * 100,
        position=row_no,
        row_no=row_no,
        item_no=item_no,
        breakdown=False if item_no is not None else None,
        is_total=is_total,
        account_groups=(),
        label=f"Zeile {item_no or row_no}",
        page=page,
        amounts=tuple(
            TableAmount(column_no=col_no, kind=kind, fiscal_year=fy, amount_eur=val)
            for (col_no, kind, fy), val in sorted(values.items())
        ),
    )


def _sample_zero_entry(
    *,
    statement: str = "financial",
    overview_pages: tuple[int, ...] = (77, 81),
) -> ZeroTable:
    return ZeroTable(
        plan_year=2025,
        statement=statement,
        level="Budgetgruppe",
        key="3103",
        pages=(210, 211) if statement == "financial" else (179,),
        printed_source="overall",
        evidence_pages=(77, 81, 375),
        overview_pages=overview_pages,
        reason="Plan prints the whole budget under 3103.",
        note="Der Plan druckt hier den ganzen Haushalt; die Feuerwehr steht in Budgetgruppe 8101.",
        note_en="The plan prints the whole budget here; the fire brigade is in budget group 8101.",
        slug=None,
        group="plan-2025-zero",
    )


def test_parse_corrections_zero_table_and_validation() -> None:
    """parse_corrections parses [[zero_table]] entries and rejects invalid fields."""
    raw = {
        "correction_group": [
            {
                "id": "plan-2025-zero",
                "plan_year": 2025,
                "title": "Gesamthaushalt in 3103",
                "title_en": "Whole budget in 3103",
                "reason": "Gesamthaushalt statt 0 EUR.",
                "reason_en": "Whole budget instead of 0 EUR.",
            }
        ],
        "zero_table": [
            {
                "plan_year": 2025,
                "statement": "financial",
                "level": "Budgetgruppe",
                "key": "3103",
                "pages": [210, 211],
                "printed_source": "overall",
                "evidence_pages": [77, 81, 375],
                "overview_pages": [77, 81],
                "reason": "Whole budget printed under 3103.",
                "note": "Der Plan druckt hier den ganzen Haushalt.",
                "note_en": "The plan prints the whole budget here.",
                "group": "plan-2025-zero",
            }
        ],
    }
    parsed = parse_corrections(raw, Path("corrections.toml"), profile=SCHLESWIG_HOLSTEIN)
    zero_tables = [e for e in parsed if isinstance(e, ZeroTable)]
    assert len(zero_tables) == 1
    zt = zero_tables[0]
    assert zt.pages == (210, 211)
    assert zt.overview_pages == (77, 81)
    assert zt.group == "plan-2025-zero"

    bad = dict(raw)
    bad["zero_table"] = [{**raw["zero_table"][0], "printed_source": "unknown"}]
    with pytest.raises(CorrectionsError, match="printed_source"):
        parse_corrections(bad, Path("corrections.toml"), profile=SCHLESWIG_HOLSTEIN)


def test_prove_and_zero_table_proves_both_halves_and_catches_failures() -> None:
    """prove_and_zero_table enforces both overall match (incl. 35c) and parent residual."""
    c_2023 = (4, "result", 2023)
    c_2025 = (6, "plan", 2025)
    c_ve = (7, "commitment", None)

    overall_lines = (
        _make_line(1, {c_2023: 1000, c_2025: 2000}),
        _make_line(9, {c_2023: 1000, c_2025: 2000}, is_total=True),
        _make_line(17, {c_2023: 1000, c_2025: 2000}, is_total=True),
        _make_line(35, {c_2023: -200, c_2025: -500}, is_total=True),
        _make_line(35, {c_2023: 50, c_2025: 0}, item_no="35c"),
        _make_line(36, {c_2023: 850, c_2025: 1500}, is_total=True),
    )
    # Partial financial omits 35c, so printed row 36 == 850 - 50 == 800 in 2023.
    target_lines = (
        _make_line(1, {c_2023: 1000, c_2025: 2000, c_ve: 0}),
        _make_line(9, {c_2023: 1000, c_2025: 2000, c_ve: 0}, is_total=True),
        _make_line(17, {c_2023: 1000, c_2025: 2000, c_ve: 0}, is_total=True),
        _make_line(35, {c_2023: -200, c_2025: -500, c_ve: -300}, is_total=True),
        _make_line(36, {c_2023: 800, c_2025: 1500, c_ve: -300}, is_total=True),
    )
    # Parent == sibling in 2025 and VE, but differs in historical 2023 result col.
    parent_lines = (
        _make_line(1, {c_2023: 120, c_2025: 100, c_ve: 0}),
        _make_line(9, {c_2023: 120, c_2025: 100, c_ve: 0}, is_total=True),
        _make_line(17, {c_2023: 120, c_2025: 100, c_ve: 0}, is_total=True),
        _make_line(35, {c_2023: 0, c_2025: 0, c_ve: 0}, is_total=True),
        _make_line(36, {c_2023: 120, c_2025: 100, c_ve: 0}, is_total=True),
    )
    sibling_lines = (
        _make_line(1, {c_2023: 100, c_2025: 100, c_ve: 0}),
        _make_line(9, {c_2023: 100, c_2025: 100, c_ve: 0}, is_total=True),
        _make_line(17, {c_2023: 100, c_2025: 100, c_ve: 0}, is_total=True),
        _make_line(35, {c_2023: 0, c_2025: 0, c_ve: 0}, is_total=True),
        _make_line(36, {c_2023: 100, c_2025: 100, c_ve: 0}, is_total=True),
    )

    # Succeeds when overview_pages covers the historical 2023 residual.
    entry = _sample_zero_entry(overview_pages=(77, 81))
    result = prove_and_zero_table(
        entry=entry,
        target_lines=target_lines,
        overall_lines=overall_lines,
        parent_lines=parent_lines,
        sibling_lines_list=(sibling_lines,),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert result.check_status == "exact"
    assert result.overview_proved_columns == (2023,)
    assert all(amt.amount_eur == 0 for ln in result.lines for amt in ln.amounts)
    tot_2025 = next(t for t in result.printed_totals if t["fiscal_year"] == 2025)
    assert tot_2025["operating_in_eur"] == 2000
    assert tot_2025["balance_eur"] == 1500

    # Fails when historical residual exists but overview_pages is empty.
    with pytest.raises(CorrectionsError, match="overview_pages"):
        prove_and_zero_table(
            entry=_sample_zero_entry(overview_pages=()),
            target_lines=target_lines,
            overall_lines=overall_lines,
            parent_lines=parent_lines,
            sibling_lines_list=(sibling_lines,),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # Fails when printed target does not match overall plan.
    tampered_target = (
        _make_line(1, {c_2023: 1000, c_2025: 9999, c_ve: 0}),
        *target_lines[1:],
    )
    with pytest.raises(CorrectionsError, match="does not match overall"):
        prove_and_zero_table(
            entry=entry,
            target_lines=tampered_target,
            overall_lines=overall_lines,
            parent_lines=parent_lines,
            sibling_lines_list=(sibling_lines,),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # Fails when parent minus siblings has a non-zero residual in a plan column.
    bad_sibling = (_make_line(1, {c_2023: 100, c_2025: 90, c_ve: 0}),)
    with pytest.raises(CorrectionsError, match="non-zero residual"):
        prove_and_zero_table(
            entry=entry,
            target_lines=target_lines,
            overall_lines=overall_lines,
            parent_lines=parent_lines,
            sibling_lines_list=(bad_sibling,),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # match_zero_tables checks page span match.
    ref = TableRef(
        load_id=1,
        kind="budget_plan",
        plan_year=2025,
        statement="financial",
        slug="budgetgruppe-3103",
        level="Budgetgruppe",
        key="3103",
        pages=(210, 211),
    )
    matched = match_zero_tables([ref], [entry])
    assert matched == {0: entry}


def test_supplement_opening_cash_guard_preserves_plan_opening_cash() -> None:
    """An unpopulated supplement opening cash (previous=0, new=0) never overwrites base opening cash."""
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    base_sha = "1" * 64
    supp_sha = "f" * 64
    tree = PlanTree(
        units={
            "gesamthaushalt": PlanUnit(
                "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None
            ),
            "leaf-1": PlanUnit("leaf-1", "Produktbudget", "1", None, "Amt", "gesamthaushalt"),
        },
        parent={"gesamthaushalt": None, "leaf-1": "gesamthaushalt"},
        children={"gesamthaushalt": ("leaf-1",), "leaf-1": ()},
        top_level=("gesamthaushalt",),
        root_slug="gesamthaushalt",
        has_figures=frozenset({"gesamthaushalt", "leaf-1"}),
        leaves_by_unit={"gesamthaushalt": ("leaf-1",), "leaf-1": ("leaf-1",)},
        leaves=("leaf-1",),
    )
    overall_tbl = PlanTableState(
        table_id=1,
        unit_slug="gesamthaushalt",
        statement="financial",
        part=1,
        check_status="exact",
        lines=(
            PlanLineState(
                1,
                1,
                None,
                None,
                False,
                (),
                "Steuern",
                96,
                (PlanCell(6, "plan", 2025, 100_000, base_sha, 96),),
            ),
            PlanLineState(
                2,
                9,
                None,
                None,
                True,
                (),
                "Einzahlungen",
                96,
                (PlanCell(6, "plan", 2025, 100_000, base_sha, 96),),
            ),
            PlanLineState(
                3,
                17,
                None,
                None,
                True,
                (),
                "Saldo lfd",
                96,
                (PlanCell(6, "plan", 2025, 100_000, base_sha, 96),),
            ),
            PlanLineState(
                4,
                36,
                None,
                None,
                True,
                (),
                "Saldo",
                97,
                (PlanCell(6, "plan", 2025, 100_000, base_sha, 97),),
            ),
            PlanLineState(
                5,
                44,
                None,
                None,
                True,
                (),
                "Aenderung Finanzmittelbestand",
                97,
                (PlanCell(6, "plan", 2025, -2_162_060, base_sha, 97),),
            ),
            PlanLineState(
                6,
                45,
                None,
                None,
                False,
                (),
                "Finanzmittelbestand Anfang",
                97,
                (PlanCell(6, "plan", 2025, -895_417, base_sha, 97),),
            ),
            PlanLineState(
                7,
                48,
                None,
                None,
                True,
                (),
                "Finanzmittelbestand Ende",
                97,
                (PlanCell(6, "plan", 2025, -3_057_477, base_sha, 97),),
            ),
        ),
    )
    leaf_tbl = PlanTableState(
        table_id=2,
        unit_slug="leaf-1",
        statement="financial",
        part=1,
        check_status="exact",
        lines=(
            PlanLineState(
                1,
                1,
                None,
                None,
                False,
                (),
                "Steuern",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        200_000,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=100_000,
                        replaced_document_sha256=base_sha,
                        replaced_page=101,
                    ),
                ),
            ),
            PlanLineState(
                2,
                9,
                None,
                None,
                True,
                (),
                "Einzahlungen",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        200_000,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=100_000,
                        replaced_document_sha256=base_sha,
                        replaced_page=101,
                    ),
                ),
            ),
            PlanLineState(
                3,
                17,
                None,
                None,
                True,
                (),
                "Saldo lfd",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        200_000,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=100_000,
                        replaced_document_sha256=base_sha,
                        replaced_page=101,
                    ),
                ),
            ),
            PlanLineState(
                4,
                36,
                None,
                None,
                True,
                (),
                "Saldo",
                101,
                (
                    PlanCell(
                        6,
                        "plan",
                        2025,
                        200_000,
                        supp_sha,
                        10,
                        supplement=1,
                        replaced_amount_eur=100_000,
                        replaced_document_sha256=base_sha,
                        replaced_page=101,
                    ),
                ),
            ),
        ),
    )
    supp_overall_tbl = SupplementTable(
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
        pages=(21,),
        lines=(
            SupplementLine(
                1,
                44,
                None,
                None,
                True,
                (),
                "Aenderung Finanzmittelbestand",
                21,
                (
                    SupplementCell(4, "plan", 2025, -2_162_060, "previous"),
                    SupplementCell(7, "plan", 2025, -2_062_060, "new"),
                ),
            ),
            SupplementLine(
                2,
                45,
                None,
                None,
                False,
                (),
                "Finanzmittelbestand Anfang",
                21,
                (
                    SupplementCell(4, "plan", 2025, 0, "previous"),
                    SupplementCell(7, "plan", 2025, 0, "new"),
                ),
            ),
            SupplementLine(
                3,
                48,
                None,
                None,
                True,
                (),
                "Finanzmittelbestand Ende",
                21,
                (
                    SupplementCell(4, "plan", 2025, -2_162_060, "previous"),
                    SupplementCell(7, "plan", 2025, -2_062_060, "new"),
                ),
            ),
        ),
    )
    supp = LoadedSupplement(
        load_id=2,
        document_id=2,
        plan_year=2025,
        supplement=1,
        title="1. Nachtrag 2025",
        official_url="https://example.invalid/n25.pdf",
        sha256=supp_sha,
        pages=30,
        fetched_at=now,
        source_date=None,
        tables=(supp_overall_tbl,),
    )
    updated, _, _, _ = _recompute_upper_tables(
        tree=tree,
        tables=[overall_tbl, leaf_tbl],
        fin_leaves={"leaf-1"},
        supplemented_cols_by_stmt={"financial": {("plan", 2025)}},
        supp=supp,
        overall_tables=(supp_overall_tbl,),
        overall_supp_pages={("financial", 44): 21, ("financial", 45): 21, ("financial", 48): 21},
        original_row_by_key={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    ov_after = next(t for t in updated if t.unit_slug == "gesamthaushalt")
    by_row = {ln.row_no: ln.cells[0] for ln in ov_after.lines}
    # Row 45 must keep base plan's -895_417 (never overwritten to 0)!
    assert by_row[45].amount_eur == -895_417
    assert by_row[45].supplement is None
    # Row 48 must equal new r44 (-2_062_060) + preserved r45 (-895_417) = -2_957_477!
    assert by_row[48].amount_eur == -2_957_477
    assert by_row[48].supplement == 1


def test_cash_checks_cover_ok_unpopulated_partial_original_basis_and_absent() -> None:
    """compute_cash_checks classifies ok, not_comparable, partial_original_basis and absent."""
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    ars = "999990000000"

    def _cash_amt(
        py: int,
        row: int,
        col: int,
        fy: int,
        val: int,
        sha: str,
        *,
        supp: int | None = None,
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=py,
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
            kind="result" if fy < py - 1 else "plan",
            fiscal_year=fy,
            amount_eur=val,
            check_status="exact",
            document_sha256=sha,
            page=10,
            supplement=supp,
        )

    docs = (
        DocumentRow(
            2021, "budget_plan", "P21", "https://example.invalid/21.pdf", "1" * 64, 10, now, 1, 0
        ),
        DocumentRow(
            2023, "budget_plan", "P23", "https://example.invalid/23.pdf", "3" * 64, 10, now, 1, 0
        ),
        DocumentRow(
            2026, "budget_plan", "P26", "https://example.invalid/26.pdf", "6" * 64, 10, now, 1, 0
        ),
        DocumentRow(
            2020, "budget_plan", "P20", "https://example.invalid/20.pdf", "0" * 64, 10, now, 1, 0
        ),
    )
    units = tuple(
        UnitRow(py, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None)
        for py in (2020, 2021, 2023, 2026)
    )
    amounts = (
        # 2021: opening cash unpopulated (all 0 beside non-zero closing).
        _cash_amt(2021, 44, 5, 2020, -100, "1" * 64),
        _cash_amt(2021, 45, 5, 2020, 0, "1" * 64),
        _cash_amt(2021, 48, 5, 2020, -100, "1" * 64),
        _cash_amt(2021, 44, 6, 2021, -200, "1" * 64),
        _cash_amt(2021, 45, 6, 2021, 0, "1" * 64),
        _cash_amt(2021, 48, 6, 2021, -200, "1" * 64),
        # 2023: rolls forward cleanly within 1 EUR.
        _cash_amt(2023, 45, 5, 2022, 1000, "3" * 64),
        _cash_amt(2023, 48, 5, 2022, 800, "3" * 64),
        _cash_amt(2023, 45, 6, 2023, 801, "3" * 64),
        _cash_amt(2023, 48, 6, 2023, 500, "3" * 64),
        # 2026: supplemented in 2026, unsupplemented 2027 stays original_plan basis.
        _cash_amt(2026, 45, 6, 2026, 1_610_968, "s" * 64, supp=1),
        _cash_amt(2026, 48, 6, 2026, 489_768, "s" * 64, supp=1),
        _cash_amt(2026, 45, 7, 2027, -1_106_015, "6" * 64),
        _cash_amt(2026, 48, 7, 2027, -5_903_515, "6" * 64),
    )

    checks = compute_cash_checks(
        documents=docs, units=units, amounts=amounts, profile=SCHLESWIG_HOLSTEIN
    )
    by_year = {c.plan_year: c for c in checks}
    assert by_year[2020].status == "absent"
    assert by_year[2021].status == "not_comparable"
    assert by_year[2021].opening_unpopulated is True
    assert all(col["basis"] == "unpopulated" for col in by_year[2021].columns)
    assert by_year[2023].status == "ok"
    assert by_year[2023].rolls_forward is True
    assert by_year[2026].status == "partial_original_basis"
    cols_2026 = {c["fiscal_year"]: c for c in by_year[2026].columns}
    assert cols_2026[2026]["basis"] == "in_force"
    assert cols_2026[2027]["basis"] == "original_plan"
    assert by_year[2026].breaks[0]["kind"] == "post_supplement_original_basis"


def test_accounts_column_checks_subrows_35a_35c_and_unfilled_flag(
    haushalt_openapi_spec: Path,
) -> None:
    """Unfilled prior actual column is flagged; carryover stays filled; 35a-35c appear with 35b positive."""
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    ars = "999990000000"
    sha = "a" * 64
    doc = DocumentRow(
        plan_year=2019,
        kind="annual_accounts",
        title="Jahresabschluss 2019",
        official_url="https://example.invalid/ja-2019.pdf",
        sha256=sha,
        pages=110,
        fetched_at=now,
        tables=2,
        held_back=0,
    )
    unit = UnitRow(2019, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None)

    def _acc(
        stmt: str,
        row: int,
        col: int,
        kind: str,
        fy: int | None,
        eur: int,
        *,
        item_no: str | None = None,
        breakdown: bool | None = None,
        is_total: bool = False,
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2019,
            statement=stmt,
            unit_slug="jahresabschluss",
            part=1,
            position=row * 10,
            row_no=row,
            item_no=item_no,
            breakdown=breakdown,
            is_total=is_total,
            account_groups=(),
            label=f"Zeile {item_no or row}",
            column_no=col,
            kind=kind,
            fiscal_year=fy,
            amount_eur=eur,
            check_status="exact",
            document_sha256=sha,
            page=107,
        )

    amounts = (
        # Result statement: col 4 (2018 actual) all zero -> unfilled; col 6 (2019 actual) non-zero;
        # col 8 (carryover) all zero -> stays filled!
        _acc("result", 1, 4, "result", 2018, 0),
        _acc("result", 1, 5, "plan", 2019, 1000),
        _acc("result", 1, 6, "result", 2019, 1200),
        _acc("result", 1, 8, "carryover", 2020, 0),
        _acc("result", 10, 4, "result", 2018, 0, is_total=True),
        _acc("result", 10, 5, "plan", 2019, 1000, is_total=True),
        _acc("result", 10, 6, "result", 2019, 1200, is_total=True),
        _acc("result", 10, 8, "carryover", 2020, 0, is_total=True),
        _acc("result", 17, 4, "result", 2018, 0, is_total=True),
        _acc("result", 17, 5, "plan", 2019, 900, is_total=True),
        _acc("result", 17, 6, "result", 2019, 950, is_total=True),
        _acc("result", 17, 8, "carryover", 2020, 0, is_total=True),
        _acc("result", 22, 4, "result", 2018, 0, is_total=True),
        _acc("result", 22, 5, "plan", 2019, 100, is_total=True),
        _acc("result", 22, 6, "result", 2019, 250, is_total=True),
        _acc("result", 22, 8, "carryover", 2020, 0, is_total=True),
        # Financial statement with subrows 35a, 35b (signed negative -400 -> +400!), 35c.
        _acc("financial", 35, 4, "result", 2018, 0, item_no="35a", breakdown=False),
        _acc("financial", 35, 5, "plan", 2019, 0, item_no="35a", breakdown=False),
        _acc("financial", 35, 6, "result", 2019, 600, item_no="35a", breakdown=False),
        _acc("financial", 35, 8, "carryover", 2020, 0, item_no="35a", breakdown=False),
        _acc("financial", 35, 4, "result", 2018, 0, item_no="35b", breakdown=False),
        _acc("financial", 35, 5, "plan", 2019, 0, item_no="35b", breakdown=False),
        _acc("financial", 35, 6, "result", 2019, -400, item_no="35b", breakdown=False),
        _acc("financial", 35, 8, "carryover", 2020, 0, item_no="35b", breakdown=False),
        _acc("financial", 35, 4, "result", 2018, 0, item_no="35c", breakdown=False, is_total=True),
        _acc("financial", 35, 5, "plan", 2019, 0, item_no="35c", breakdown=False, is_total=True),
        _acc(
            "financial", 35, 6, "result", 2019, 200, item_no="35c", breakdown=False, is_total=True
        ),
        _acc(
            "financial", 35, 8, "carryover", 2020, 0, item_no="35c", breakdown=False, is_total=True
        ),
        _acc("financial", 36, 4, "result", 2018, 0, is_total=True),
        _acc("financial", 36, 5, "plan", 2019, 100, is_total=True),
        _acc("financial", 36, 6, "result", 2019, 200, is_total=True),
        _acc("financial", 36, 8, "carryover", 2020, 0, is_total=True),
    )
    col_checks = compute_accounts_column_checks(documents=(doc,), amounts=amounts)
    by_col = {c.column_no: c for c in col_checks}
    assert by_col[4].filled is False
    assert by_col[5].filled is True
    assert by_col[6].filled is True
    assert by_col[8].filled is True  # all-zero carryover is NOT unfilled!

    cash_checks = compute_cash_checks(
        documents=(doc,),
        units=(unit,),
        amounts=amounts,
        accounts_column_checks=col_checks,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-25.1", now, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc,),
        units=(unit,),
        amounts=amounts,
        cash_checks=cash_checks,
        accounts_column_checks=col_checks,
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc = get_accounts(rel, ars, 2019)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2019", acc)

    col_2018 = next(c for c in acc["columns"] if c["fiscal_year"] == 2018)
    assert col_2018.get("unfilled") is True
    col_carry = next(c for c in acc["columns"] if c["role"] == "carryover")
    assert not col_carry.get("unfilled")
    assert len(acc["checks"]["column_checks"]) == 4

    fin_by_subrow = {k.get("subrow"): k for k in acc["financial"] if k.get("subrow")}
    assert set(fin_by_subrow) == {"35a", "35b", "35c"}
    assert fin_by_subrow["35a"]["block"] == "third_party_funds"
    assert fin_by_subrow["35a"]["amounts"][2] == 600
    assert fin_by_subrow["35b"]["sign"] == -1
    assert fin_by_subrow["35b"]["amounts"][2] == 400  # negated from -400!
    assert fin_by_subrow["35c"]["amounts"][2] == 200


def test_freeze_aborts_when_statement_checks_missing(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """freeze_release aborts with refreeze hint when cash_checks are absent."""
    without_cash = replace(sample_release, cash_checks=())
    with pytest.raises(ProblemError) as exc_info:
        freeze_release(without_cash, tmp_path / "out", spec_path=haushalt_openapi_spec)
    assert exc_info.value.code == "missing_cash_check"
    assert "just budget-release" in exc_info.value.detail


def test_load_diagnostics_persist_through_map_reading_documents_and_summaries() -> None:
    """tax_overview_unreadable, skipped_pages and outlined_pages flow from reading to API and summaries."""
    reading = Reading(
        tables=[],
        pages=50,
        skipped=[(19, "no column numbers")],
        outlined=[3, 7],
        tax_overview_unreadable=[(15, "no_text_layer")],
    )
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    assert mapped.skipped_pages == ((19, "no column numbers"),)
    assert mapped.outlined_pages == (3, 7)
    assert mapped.tax_overview_unreadable == ((15, "no_text_layer"),)

    load_res = LoadResult(
        load_id=1,
        area_id=1,
        source_id="src-1",
        document_id=1,
        units=0,
        tables=0,
        lines=0,
        amounts=0,
        statuses={},
        tax_overview_unreadable=mapped.tax_overview_unreadable,
        skipped_pages=mapped.skipped_pages,
        outlined_pages=mapped.outlined_pages,
    )
    summary = format_summary(load_res)
    assert "unreadable tax overview: page 15" in summary
    assert "skipped statement pages: page 19" in summary
    assert "2 outlined page(s)" in summary

    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    ars = "999990000000"
    doc = DocumentRow(
        plan_year=2022,
        kind="budget_plan",
        title="Haushaltsplan 2022",
        official_url="https://example.invalid/p22.pdf",
        sha256="a" * 64,
        pages=50,
        fetched_at=now,
        tables=1,
        held_back=0,
        tax_overview_unreadable=({"page": 15, "reason": "no_text_layer"},),
        skipped_pages=({"page": 19, "reason": "no column numbers"},),
        outlined_pages=(3, 7),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-25.1", now, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc,),
        units=(),
        amounts=(),
        profile=SCHLESWIG_HOLSTEIN,
    )
    docs_payload = list_documents(rel, ars)
    d0 = docs_payload["documents"][0]
    assert d0["tax_overview_unreadable"] == [{"page": 15, "reason": "no_text_layer"}]
    assert d0["skipped_pages"] == [{"page": 19, "reason": "no column numbers"}]
    assert d0["outlined_pages"] == [3, 7]

    plan_sum = PlanReleaseSummary(
        plan_year=2022,
        load_id=1,
        document_sha256="a" * 64,
        released=True,
        units=1,
        tables_released=1,
        held_back_tables=(),
        structure_mismatches=(),
        totals={},
        plan_year_totals=None,
        zeroed_tables=(
            ZeroedTable(
                plan_year=2022,
                document_sha256="a" * 64,
                unit_slug="budgetgruppe-3103",
                unit_level="Budgetgruppe",
                unit_key="3103",
                unit_name="Brandschutz",
                statement="result",
                part=1,
                pages=(179,),
                printed_source="overall",
                evidence_pages=(77, 81),
                reason="Printed whole budget",
                note="Der Plan druckt hier den ganzen Haushalt.",
                note_en="The plan prints the whole budget here.",
                group_id="plan-2025-zero",
            ),
        ),
        tax_overview_unreadable=({"page": 15, "reason": "no_text_layer"},),
        skipped_pages=({"page": 19, "reason": "no column numbers"},),
        outlined_pages=(3, 7),
    )
    rel_res = ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-25.1",
        released_at=now,
        released_by="tester",
        licence="CC-BY-4.0",
        note=None,
        out_dir=None,
        plans=(plan_sum,),
    )
    rel_summary = format_release_summary(rel_res)
    assert "zeroed" in rel_summary.lower()
    assert "15" in rel_summary
    assert "19" in rel_summary
    assert "outlined" in rel_summary.lower()


def test_overall_financial_subrows_35a_35f_in_root_financial_kinds(
    haushalt_openapi_spec: Path,
) -> None:
    """Overall financial plan subrows 35a-35f appear in root Node.financial_kinds."""
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    ars = "999990000000"
    sha = "b" * 64
    doc = DocumentRow(
        2025, "budget_plan", "P25", "https://example.invalid/p25.pdf", sha, 100, now, 3, 0
    )
    units = (
        UnitRow(2025, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
        UnitRow(2025, "produktbudget-11101", "Produktbudget", "11101", "1.1.1.01", "Amt", None),
    )

    def _amt(
        slug: str, stmt: str, row: int, val: int, *, item_no: str | None = None, total: bool = False
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2025,
            statement=stmt,
            unit_slug=slug,
            part=1,
            position=row * 10,
            row_no=row,
            item_no=item_no,
            breakdown=False if item_no is not None else None,
            is_total=total,
            account_groups=(),
            label=f"Zeile {item_no or row}",
            column_no=6,
            kind="plan",
            fiscal_year=2025,
            amount_eur=val,
            check_status="exact",
            document_sha256=sha,
            page=96,
        )

    amounts = (
        _amt("produktbudget-11101", "result", 1, 100),
        _amt("produktbudget-11101", "result", 10, 100, total=True),
        _amt("produktbudget-11101", "result", 11, 80),
        _amt("produktbudget-11101", "result", 18, 80, total=True),
        _amt("produktbudget-11101", "result", 26, 20, total=True),
        _amt("produktbudget-11101", "financial", 1, 100),
        _amt("produktbudget-11101", "financial", 9, 100, total=True),
        _amt("produktbudget-11101", "financial", 17, 100, total=True),
        _amt("produktbudget-11101", "financial", 36, 100, total=True),
        _amt("gesamthaushalt", "financial", 1, 100),
        _amt("gesamthaushalt", "financial", 9, 100, total=True),
        _amt("gesamthaushalt", "financial", 17, 100, total=True),
        _amt("gesamthaushalt", "financial", 35, 300, item_no="35a"),
        _amt("gesamthaushalt", "financial", 35, 250, item_no="35b"),
        _amt("gesamthaushalt", "financial", 35, 50, item_no="35c", total=True),
        _amt("gesamthaushalt", "financial", 35, 10, item_no="35d"),
        _amt("gesamthaushalt", "financial", 35, -10, item_no="35e", total=True),
        _amt("gesamthaushalt", "financial", 35, 40, item_no="35f", total=True),
        _amt("gesamthaushalt", "financial", 36, 140, total=True),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-25.1", now, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc,),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    lens = get_lens(rel, ars, 2025, "task")
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2025/lenses/task", lens)
    root = next(n for n in lens["nodes"] if n["id"] == "root")
    subrows = {k["subrow"]: k for k in root["financial_kinds"] if k.get("subrow")}
    assert set(subrows) == {"35a", "35b", "35c", "35d", "35e", "35f"}
    assert all(k["block"] == "third_party_funds" for k in subrows.values())
    assert subrows["35c"]["amounts"] == [50]


def test_caveats_zero_table_stays_on_unit_and_does_not_propagate_to_root() -> None:
    """zero_table caveats appear on the zeroed unit without altering parent or root totals."""
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    ars = "999990000000"
    sha = "c" * 64
    doc = DocumentRow(
        2025, "budget_plan", "P25", "https://example.invalid/p25.pdf", sha, 100, now, 2, 0
    )
    units = (
        UnitRow(2025, "sachbereich-3", "Sachbereich", "3", None, "Buergerservice", None),
        UnitRow(
            2025,
            "budgetgruppe-3103",
            "Budgetgruppe",
            "3103",
            "1.2.6",
            "Brandschutz",
            "sachbereich-3",
        ),
    )
    amounts = (
        AmountRow(
            ars,
            2025,
            "result",
            "budgetgruppe-3103",
            1,
            1,
            10,
            None,
            None,
            True,
            (),
            "Ertraege",
            6,
            "plan",
            2025,
            0,
            "exact",
            sha,
            179,
        ),
        AmountRow(
            ars,
            2025,
            "result",
            "budgetgruppe-3103",
            1,
            2,
            18,
            None,
            None,
            True,
            (),
            "Aufwendungen",
            6,
            "plan",
            2025,
            0,
            "exact",
            sha,
            179,
        ),
        AmountRow(
            ars,
            2025,
            "result",
            "budgetgruppe-3103",
            1,
            3,
            26,
            None,
            None,
            True,
            (),
            "Ergebnis",
            6,
            "plan",
            2025,
            0,
            "exact",
            sha,
            179,
        ),
    )
    zero_corr = CorrectionRow(
        kind="zero_table",
        unit_slug="budgetgruppe-3103",
        unit_level="Budgetgruppe",
        unit_key="3103",
        unit_name="Brandschutz",
        statement="result",
        part=1,
        page=179,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Der Plan druckt hier den ganzen Haushalt; die Feuerwehr steht in Budgetgruppe 8101.",
        note_en="The plan prints the whole budget here; the fire brigade is in budget group 8101.",
        group_id="plan-2025-bg3103-3104-overall-print",
        printed_pages=(179,),
        evidence_pages=(77, 81, 375),
        printed_source="overall",
        printed_totals=(
            {
                "column": 6,
                "kind": "plan",
                "fiscal_year": 2025,
                "income_eur": 29_735_450,
                "expenses_eur": 31_872_800,
                "result_eur": -2_137_350,
            },
        ),
    )
    doc = replace(doc, corrections=(zero_corr,))
    base = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-25.1", now, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc,),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    checked = replace(
        base,
        caveat_checks=compute_caveat_checks(base),
        cash_checks=compute_cash_checks(base),
    )
    caveats = build_caveats_answer(checked, ars, require_stored_checks=True)
    doc_entry = caveats["documents"][0]
    assert doc_entry["cash_check"]["status"] == "absent"
    assert doc_entry["groups"][0]["corrections"][0]["kind"] == "zero_table"
    assert doc_entry["groups"][0]["corrections"][0]["printed_totals"][0]["income_eur"] == 29_735_450

    plan_entry = caveats["plans"][0]
    u_3103 = next(u for u in plan_entry["units"] if u["slug"] == "budgetgruppe-3103")
    assert len(u_3103["tables"]) == 1
    assert u_3103["tables"][0]["corrections"][0]["kind"] == "zero_table"
    # Root node must NOT inherit zero_table as a descendant correction.
    assert not any(n["id"] == "root" for n in plan_entry["lenses"]["task"])


def test_proof_units_accepts_zero_table_when_released_zero_and_fails_otherwise() -> None:
    """haushalt.proof.units verifies zeroed tables are 0 EUR and fails if non-zero."""
    zt = _sample_zero_entry(statement="result")

    def _run_with_values(v10: int, v18: int) -> Outcome:
        stmt = ProofStatement(
            rows={
                "10": {6: ProofValue(v10, v10, 179, "", 179)},
                "18": {6: ProofValue(v18, v18, 179, "", 179)},
            },
            labels={"10": "Ertraege", "18": "Aufwendungen"},
            periods={6: 2025},
        )
        rel = ProofRelease(
            documents=[],
            units={
                (2025, "budgetgruppe-3103"): ProofUnit(
                    plan_year=2025,
                    slug="budgetgruppe-3103",
                    level="Budgetgruppe",
                    key="3103",
                    code="1.2.6",
                    parent="sachbereich-3",
                )
            },
            statements={(2025, False, "budgetgruppe-3103", "result"): {1: stmt}},
        )
        outcome = Outcome()
        checker = UnitCheck(
            rel,
            amends=(),
            outcome=outcome,
            year=2025,
            pages=[],
            profile=SCHLESWIG_HOLSTEIN,
            zero_tables=(zt,),
        )
        checker._table("budgetgruppe-3103", "result", {1: stmt}, negative=False)
        return outcome

    ok_outcome = _run_with_values(0, 0)
    assert ok_outcome.passed is True
    assert ok_outcome.unexplained == []
    assert len(ok_outcome.differences) == 2
    assert all(d.cause == "known correction" for d in ok_outcome.differences)

    bad_outcome = _run_with_values(100, 0)
    assert bad_outcome.passed is False
    assert len(bad_outcome.unexplained) == 1
    assert bad_outcome.unexplained[0].released == 100
