"""Regression tests reproducing review_1 (round 3) findings L1, L3, L4 and L6."""

from __future__ import annotations

import importlib
import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from haushalt.__main__ import format_summary
from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    UnitRow,
    get_accounts,
    get_budget,
    get_plan,
    get_unit,
    list_documents,
)
from haushalt.instance import (
    CorrectionsError,
    InstanceConfig,
    ZeroTable,
)
from haushalt.load import LoadResult
from haushalt.release import (
    _build_loaded_supplement,
    _evaluate_plans,
    _LoadedPlan,
    _row_to_loaded_plan,
)
from haushalt.statement_checks import AccountsColumnCheckRow, CashCheckRow
from haushalt.structure import (
    TableAmount,
    TableLine,
    prove_and_zero_table,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN as SH
from malenter.freeze import ReleaseRow
from malenter.instance import AreaConfig

pytestmark = pytest.mark.unit

_COL = (6, "plan", 2025)
_NOW = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
_REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_line(
    row_no: int,
    values: dict[tuple[int, str, int | None], int],
    *,
    is_total: bool = False,
) -> TableLine:
    return TableLine(
        line_id=row_no * 100,
        position=row_no,
        row_no=row_no,
        item_no=None,
        breakdown=None,
        is_total=is_total,
        account_groups=(),
        label=f"Row {row_no}",
        page=100,
        amounts=tuple(
            TableAmount(column_no=col_no, kind=kind, fiscal_year=fy, amount_eur=val)
            for (col_no, kind, fy), val in sorted(values.items())
        ),
    )


def _sample_zero_entry(statement: str = "financial") -> ZeroTable:
    return ZeroTable(
        plan_year=2025,
        statement=statement,
        level="Budgetgruppe",
        key="3103",
        pages=(210, 211) if statement == "financial" else (179,),
        printed_source="overall",
        evidence_pages=(77, 81, 375),
        overview_pages=(),
        reason="Test zero table",
        note="Test",
        note_en="Test",
        slug=None,
        group="test-zero",
    )


def test_l1_zero_table_refuses_missing_nonzero_financial_row() -> None:
    """L1: a target financial table lacking non-zero rows from the overall plan must fail proof."""
    overall = (
        _make_line(1, {_COL: 2000}),
        _make_line(9, {_COL: 2000}, is_total=True),
        _make_line(17, {_COL: 2000}, is_total=True),
    )
    zero = tuple(_make_line(r, {_COL: 0}) for r in (1, 9, 17))
    with pytest.raises(CorrectionsError):
        prove_and_zero_table(
            entry=_sample_zero_entry("financial"),
            target_lines=(_make_line(1, {_COL: 2000}),),
            overall_lines=overall,
            parent_lines=zero,
            sibling_lines_list=(zero,),
            profile=SH,
        )

    # Full matching table is accepted.
    res = prove_and_zero_table(
        entry=_sample_zero_entry("financial"),
        target_lines=overall,
        overall_lines=overall,
        parent_lines=zero,
        sibling_lines_list=(zero,),
        profile=SH,
    )
    assert res.check_status == "exact"


def test_l1_zero_table_refuses_missing_nonzero_result_row() -> None:
    """L1: a target result table lacking a mapped non-zero row from the overall plan must fail."""
    overall = (
        _make_line(1, {_COL: 5000}),
        _make_line(10, {_COL: 5000}, is_total=True),
        _make_line(24, {_COL: 5000}, is_total=True),
    )
    zero = (
        _make_line(1, {_COL: 0}),
        _make_line(10, {_COL: 0}, is_total=True),
        _make_line(26, {_COL: 0}, is_total=True),
    )
    with pytest.raises(CorrectionsError):
        prove_and_zero_table(
            entry=_sample_zero_entry("result"),
            target_lines=(_make_line(1, {_COL: 5000}),),
            overall_lines=overall,
            parent_lines=zero,
            sibling_lines_list=(zero,),
            profile=SH,
        )


def test_zero_table_refuses_a_printed_table_that_lacks_a_whole_year() -> None:
    """A year the overall plan prints and the table does not is a gap, never "the overall plan"."""
    next_col = (7, "plan", 2026)
    overall = tuple(_make_line(r, {_COL: 2000, next_col: 9999}) for r in (1, 9, 17))
    zero = tuple(_make_line(r, {_COL: 0, next_col: 0}) for r in (1, 9, 17))
    with pytest.raises(CorrectionsError, match="2026"):
        prove_and_zero_table(
            entry=_sample_zero_entry("financial"),
            target_lines=tuple(_make_line(r, {_COL: 2000}) for r in (1, 9, 17)),
            overall_lines=overall,
            parent_lines=zero,
            sibling_lines_list=(zero,),
            profile=SH,
        )


def test_l3_migration_0029_and_specs_cite_0029_not_0028() -> None:
    """L3: migration 0029 SQL comments, docstrings and specs must cite migration 0029, not 0028."""
    mig = importlib.import_module(
        "malenter.migrations.versions.0029_add_all_statements_checks_and_load_diagnostics"
    )
    for stmt in mig.UPGRADE_STATEMENTS:
        assert "migration 0028" not in stmt, f"stale migration 0028 in UPGRADE_STATEMENTS: {stmt}"
    assert "0029" in (mig.upgrade.__doc__ or "")
    assert "0029" in (mig.downgrade.__doc__ or "")

    load_spec = yaml.safe_load(
        (_REPO_ROOT / "spec/tables/haushalt.load.yaml").read_text(encoding="utf-8")
    )
    for col in load_spec["columns"]:
        desc = str(col.get("description", ""))
        assert "migration 0028" not in desc, f"stale migration 0028 in haushalt.load.yaml: {col}"

    readme = (_REPO_ROOT / "spec/release/haushalt/README.md").read_text(encoding="utf-8")
    assert "published.haushalt_cash_check` (migration `0029`)" in readme


class _StubCursor:
    """Minimal cursor stub returning queued rows for _build_loaded_supplement / _evaluate_plans."""

    def __init__(self, rows_by_call: list[list[tuple[Any, ...]]] | None = None) -> None:
        self._queue = list(rows_by_call or [])

    def execute(self, _sql: str, _params: Any = None) -> _StubCursor:
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        if self._queue:
            return self._queue.pop(0)
        return []


def test_l4_pre_migration_supplement_preserves_flag_and_warns_on_release(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """L4: a pre-0029 supplement load (NULL diagnostics) keeps diagnostics_recorded=False and warns."""
    supp_row = (
        2,
        2,
        1,
        2025,
        "supplementary_budget",
        "1. Nachtrag 2025",
        "https://example.invalid/n2025.pdf",
        "b" * 64,
        40,
        _NOW,
        "0.2.0",
        1,
        1,
        date(2025, 6, 1),
        None,
        None,
        None,
    )
    supp_plan = _row_to_loaded_plan(supp_row)
    assert supp_plan.diagnostics_recorded is False

    loaded_supp = _build_loaded_supplement(_StubCursor(), supp_plan)  # type: ignore[arg-type]
    assert getattr(loaded_supp, "diagnostics_recorded", True) is False

    # Also verify _evaluate_plans warns when a supplement has diagnostics_recorded=False even
    # when the base plan itself has diagnostics_recorded=True.
    base_plan = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/p2025.pdf",
        sha256="a" * 64,
        pages=200,
        fetched_at=_NOW,
        parser_version="0.2.0",
        diagnostics_recorded=True,
    )
    inst = InstanceConfig(
        root=_REPO_ROOT,
        area=AreaConfig(ars="999990000000", name="Muster", level="municipality"),
        root_levels=("Gesamthaushalt",),
        state="SH",
        profile=SH,
    )
    cur = _StubCursor(
        rows_by_call=[
            [(10, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None)],
            [(100, 10, "result", 1, "exact", None, [10])],
            [(100, 10, "plan", 2025, 1000)],
            [],
            [],
        ]
    )
    with caplog.at_level(logging.WARNING, logger="haushalt.release"):
        evaluated = _evaluate_plans(
            cur,  # type: ignore[arg-type]
            plans=(base_plan,),
            instance=inst,
            hold_backs=(),
            supplements=(supp_plan,),
        )
    assert len(evaluated) == 1
    assert any("supplement" in w.lower() and "0029" in w for w in evaluated[0].summary.warnings), (
        f"Expected pre-0029 supplement diagnostics warning, got: {evaluated[0].summary.warnings}"
    )


def test_l6_load_summary_groups_many_skipped_pages_concisely() -> None:
    """L6: load summary stays one concise line by grouping >5 skipped pages by reason."""
    many_skipped = tuple(
        (100 + i, "Teilfinanzplan B (project investment list; not yet read)") for i in range(85)
    )
    res = LoadResult(
        load_id=7,
        area_id=1,
        source_id="haushaltsplan_2025",
        document_id=7,
        units=68,
        tables=140,
        lines=4000,
        amounts=24000,
        statuses={"exact": 140},
        skipped_pages=many_skipped,
    )
    summary = format_summary(res)
    assert len(summary) < 350, f"load summary too long ({len(summary)} chars): {summary[:200]}"
    assert "85" in summary
    assert summary.count("Teilfinanzplan B") == 1


def test_l6_plan_and_unit_answers_omit_redundant_skipped_pages_while_documents_keeps_them() -> None:
    """L6: list_documents keeps skipped/outlined/unreadable pages; plan/unit/budget/accounts omit them."""
    ars = "999990000000"
    sha_plan = "a" * 64
    sha_acc = "b" * 64
    skipped = ({"page": 119, "reason": "Teilfinanzplan B (project investment list; not yet read)"},)
    outlined = (427, 428)
    unreadable = (
        {"page": 15, "reason": "§ 6 Abs. 1 Nr. 1 GemHVO heading without readable table text"},
    )

    doc_plan = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/p25.pdf",
        sha256=sha_plan,
        pages=580,
        fetched_at=_NOW,
        tables=2,
        held_back=0,
        tax_overview_unreadable=unreadable,
        skipped_pages=skipped,
        outlined_pages=outlined,
    )
    doc_acc = DocumentRow(
        plan_year=2024,
        kind="annual_accounts",
        title="Jahresabschluss 2024",
        official_url="https://example.invalid/ja24.pdf",
        sha256=sha_acc,
        pages=100,
        fetched_at=_NOW,
        tables=1,
        held_back=0,
        skipped_pages=({"page": 76, "reason": "memo page (nachrichtlich)"},),
        outlined_pages=(39,),
    )
    unit = UnitRow(
        plan_year=2025,
        slug="produktgruppe-111",
        level="Produktgruppe",
        key="111",
        code="1.1.1",
        name="Steuerung",
        parent_slug=None,
    )
    amounts = (
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktgruppe-111",
            part=1,
            position=1,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=(),
            label="Steuern",
            column_no=6,
            kind="plan",
            fiscal_year=2025,
            amount_eur=1000,
            check_status="exact",
            document_sha256=sha_plan,
            page=10,
        ),
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktgruppe-111",
            part=1,
            position=2,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Ordentliche Erträge",
            column_no=6,
            kind="plan",
            fiscal_year=2025,
            amount_eur=1000,
            check_status="exact",
            document_sha256=sha_plan,
            page=10,
        ),
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug="gesamthaushalt",
            part=1,
            position=1,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=(),
            label="Steuern",
            column_no=6,
            kind="result",
            fiscal_year=2024,
            amount_eur=1000,
            check_status="exact",
            document_sha256=sha_acc,
            page=5,
        ),
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug="gesamthaushalt",
            part=1,
            position=2,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Ordentliche Erträge",
            column_no=6,
            kind="result",
            fiscal_year=2024,
            amount_eur=1000,
            check_status="exact",
            document_sha256=sha_acc,
            page=5,
        ),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-26.1", _NOW, "CC-BY-4.0", ars, "Muster", None),
        documents=(doc_plan, doc_acc),
        units=(unit,),
        amounts=amounts,
        cash_checks=(
            CashCheckRow(sha_plan, "budget_plan", 2025, "absent", True, False, (), ()),
            CashCheckRow(sha_acc, "annual_accounts", 2024, "absent", True, False, (), ()),
        ),
        accounts_column_checks=(AccountsColumnCheckRow(2024, 6, 2024, "actual", 2, 2, True, None),),
        profile=SH,
    )

    # list_documents carries the full diagnostics (used by /daten/).
    docs_by_sha = {d["sha256"]: d for d in list_documents(rel, ars)["documents"]}
    assert docs_by_sha[sha_plan]["skipped_pages"] == list(skipped)
    assert docs_by_sha[sha_plan]["outlined_pages"] == list(outlined)
    assert docs_by_sha[sha_plan]["tax_overview_unreadable"] == list(unreadable)
    assert docs_by_sha[sha_acc]["skipped_pages"] == [
        {"page": 76, "reason": "memo page (nachrichtlich)"}
    ]

    # Plan, unit, budget, and accounts answers omit the redundant page lists.
    for payload_name, doc_dict in [
        ("get_plan", get_plan(rel, ars, 2025)["document"]),
        ("get_unit", get_unit(rel, ars, 2025, "produktgruppe-111")["document"]),
        ("get_budget", get_budget(rel, ars)["plans"][0]["document"]),
        ("get_accounts", get_accounts(rel, ars, 2024)["document"]),
    ]:
        assert "skipped_pages" not in doc_dict, f"{payload_name} should omit skipped_pages"
        assert "outlined_pages" not in doc_dict, f"{payload_name} should omit outlined_pages"
        assert "tax_overview_unreadable" not in doc_dict, (
            f"{payload_name} should omit tax_overview_unreadable"
        )
