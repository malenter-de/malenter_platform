"""Build the frozen read-API answers for ``haushalt`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/haushalt.openapi.yaml`` has a
corresponding function here (:func:`list_budgets`, :func:`get_budget`,
:func:`list_documents`, :func:`get_plan`, :func:`get_lens`, :func:`get_unit`).
Every function accepts either a live ``psycopg`` connection (reading only
``published.*`` with ``malenter_api`` privileges) or an in-memory
:class:`PublishedRelease`, and returns plain JSON-serialisable Python data
matching the OpenAPI contract.
"""

from __future__ import annotations

import json
import logging
import weakref
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import psycopg

from haushalt.caveats import figure_kind_for_column
from haushalt.kinds import (
    _insert_subrows_before_balance,
    attach_kinds,
    financial_subrow_kinds,
    form_kinds,
    resolve_statement_leaves,
    supplemental_financing_rows,
)
from haushalt.load import ACCOUNTS_UNIT, OVERALL_PLAN_UNIT
from haushalt.schedules import (
    PublishedScheduleAmountRow,
    PublishedScheduleCheckRow,
    PublishedScheduleRowMeta,
    PublishedScheduleTableRow,
)
from haushalt.statement_checks import (
    AccountsColumnCheckRow,
    CashCheckRow,
    cash_check_basis_by_key,
    compute_cash_checks,
)
from haushalt.tax_overview import TaxOverviewSourceRef, parse_calculated_sources
from haushalt.years import fiscal_years
from haushaltsrecht import StateProfile
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    format_iso_utc,
    load_published_release_row,
    release_dict,
)

DATASET_ID = "haushalt"
LENSES: tuple[str, ...] = ("task", "department")
_DEFAULT_WHOLE_BUDGET_LEVELS = frozenset((OVERALL_PLAN_UNIT.level, ACCOUNTS_UNIT.level))

ACCOUNTS_UNIT_SLUG = "jahresabschluss"

ROOT_NODE_ID = "root"
UNASSIGNED_NODE_ID = "unassigned"
# German display label beside "Produktbereich <digit>" and "Produktgruppe <code>" in the task lens.
UNASSIGNED_LABEL = "Nicht zugeordnet"

_STATEMENT_ORDER = {"result": 0, "financial": 1}
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountsItemsMismatch:
    """One annual accounts breakdown anomaly reported during freeze."""

    fiscal_year: int
    statement: str
    row: int
    column: int
    fiscal_year_column: int | None
    role: str
    row_amount: int | None
    items_sum: int
    item_count: int
    difference: int
    reason: str | None = None

    def format_warning(self) -> str:
        """Format a single-line diagnostic naming the row, column and difference."""
        col_desc = (
            f"{self.role} {self.fiscal_year_column}"
            if self.fiscal_year_column is not None
            else self.role
        )
        if self.reason is not None:
            return (
                f"accounts {self.fiscal_year} {self.statement} row {self.row} "
                f"column {self.column} ({col_desc}): {self.reason} "
                f"(sum {self.items_sum} EUR across {self.item_count} items)"
            )
        row_str = "null" if self.row_amount is None else str(self.row_amount)
        return (
            f"accounts {self.fiscal_year} {self.statement} row {self.row} "
            f"column {self.column} ({col_desc}): "
            f"items sum {self.items_sum} != row {row_str} "
            f"(diff {self.difference:+d} EUR across {self.item_count} items); "
            f"omitting items for row {self.row}"
        )


@dataclass(frozen=True)
class HeldBackRow:
    """One row of ``published.haushalt_held_back``: a table read but not released."""

    unit_slug: str
    level: str
    key: str | None
    unit_name: str
    statement: str
    part: int
    reason: str
    note_en: str | None = None


@dataclass(frozen=True)
class CorrectionRow:
    """One row of ``published.haushalt_correction``: an applied amend or refile."""

    kind: str
    unit_slug: str
    unit_level: str
    unit_key: str | None
    unit_name: str
    statement: str
    part: int
    page: int | None
    printed_level: str | None
    printed_key: str | None
    printed_name: str | None
    row_no: int | None
    item_no: str | None
    label: str | None
    column_no: int | None
    fiscal_year: int | None
    column_kind: str | None
    printed_eur: int | None
    corrected_eur: int | None
    note: str
    note_en: str | None = None
    unit_is_whole_budget: bool = False
    printed_code: str | None = None
    printed_unit_slug: str | None = None
    group_id: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None
    printed_pages: tuple[int, ...] = ()
    evidence_pages: tuple[int, ...] = ()
    printed_source: str | None = None
    printed_totals: tuple[dict[str, Any], ...] = ()
    source_line: int | None = None


@dataclass(frozen=True)
class DocumentRow:
    """One row of ``published.haushalt_document``."""

    plan_year: int
    kind: str
    title: str
    official_url: str
    sha256: str
    pages: int
    fetched_at: datetime | str
    tables: int
    held_back: int
    held_back_tables: tuple[HeldBackRow, ...] = ()
    corrections: tuple[CorrectionRow, ...] = ()
    supplement: int | None = None
    source_date: date | str | None = None
    skipped_pages: tuple[dict[str, Any], ...] = ()
    outlined_pages: tuple[int, ...] = ()
    tax_overview_unreadable: tuple[dict[str, Any], ...] = ()
    schedules_unreadable: tuple[dict[str, Any], ...] = ()
    source_lines: int | None = None


@dataclass(frozen=True)
class UnitRow:
    """One row of ``published.haushalt_unit``."""

    plan_year: int
    slug: str
    level: str
    key: str | None
    code: str | None
    name: str
    parent_slug: str | None
    is_whole_budget: bool = False
    moved_to_year: int | None = None
    moved_to_key: str | None = None
    building_for_slug: str | None = None


@dataclass(frozen=True)
class AmountRow:
    """One row of ``published.haushalt_amount``."""

    ars: str
    plan_year: int
    statement: str
    unit_slug: str
    part: int
    position: int
    row_no: int | None
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    check_status: str
    document_sha256: str
    page: int | None
    supplement: int | None = None
    replaced_amount_eur: int | None = None
    replaced_document_sha256: str | None = None
    replaced_page: int | None = None
    supplement_derived: str | None = None
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None
    replaced_source_line: int | None = None


@dataclass(frozen=True)
class AccountsCheckRow:
    """One row of ``published.haushalt_accounts_check``."""

    fiscal_year: int
    check_kind: str
    other_year: int
    other_sha256: str
    income_diff: int
    expenses_diff: int
    result_diff: int
    unit: str


@dataclass(frozen=True)
class DroppedItemRow:
    """One row of ``published.haushalt_dropped_item``."""

    ars: str
    plan_year: int
    statement: str
    unit_slug: str
    part: int
    position: int
    row_no: int
    item_no: str
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    check_status: str
    document_sha256: str
    page: int | None
    supplement: int
    supplement_document_sha256: str
    supplement_page: int | None
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None
    supplement_source_line: int | None = None


@dataclass(frozen=True)
class SupplementOverallRow:
    """One row of ``published.haushalt_supplement_overall``."""

    ars: str
    plan_year: int
    statement: str
    supplement: int
    row_no: int
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    document_sha256: str
    page: int | None
    source_line: int | None = None


@dataclass(frozen=True)
class TaxOverviewRow:
    """One row of ``published.haushalt_tax_overview``."""

    ars: str
    line_code: str
    section: str
    is_total: bool
    label: str
    fiscal_year: int
    kind: str
    amount_eur: int
    precision_eur: int
    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str | None
    page: int | None
    selected: bool
    footnote: str | None = None
    calculated_sources: tuple[TaxOverviewSourceRef, ...] = ()


@dataclass(frozen=True)
class TaxOverviewCorrectionRow:
    """One row of ``published.haushalt_tax_overview_correction``."""

    ars: str
    position: int
    kind: str
    fiscal_year: int
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    page: int
    printed_head: str | None
    resolved_kind: str
    line_code: str | None
    printed_eur: int | None
    accounts_eur: int | None
    note: str
    note_en: str | None = None


@dataclass(frozen=True)
class IncomeCheckRow:
    """One row of ``published.haushalt_income_check``."""

    ars: str
    fiscal_year: int
    view_basis: str
    section: str
    slug_en: str
    status: str
    accounts_sum_eur: int | None
    printed_row_eur: int | None
    gap_eur: int | None
    unreported_count: int


@dataclass(frozen=True)
class FlowCheckRow:
    """One row of ``published.haushalt_flow_check``."""

    ars: str
    fiscal_year: int
    view_basis: str
    source_kind: str
    source_plan_year: int
    column_role: str
    status: str
    root_income_eur: int | None
    income_sum_eur: int | None
    income_gap_eur: int | None
    income_tolerance_eur: int
    root_expenses_eur: int | None
    expenses_sum_eur: int | None
    expenses_gap_eur: int | None
    expenses_tolerance_eur: int


@dataclass(frozen=True)
class InvestmentCheckRow:
    """One row of ``published.haushalt_investment_check``."""

    ars: str
    fiscal_year: int
    view_basis: str
    source_kind: str
    source_plan_year: int | None
    column_role: str | None
    is_accounts_fallback: bool
    status: str
    units_sum_eur: int | None
    root_total_eur: int | None
    undistributed_eur: int | None
    gap_eur: int | None
    unit_count: int
    whole_budget_diffs: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class ResultCheckRow:
    """One row of ``published.haushalt_result_check``."""

    ars: str
    fiscal_year: int
    view_basis: str
    source_plan_year: int
    column_role: str
    whole_budget_diffs: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class SupplementCheckRow:
    """One row of ``published.haushalt_supplement_check``."""

    ars: str
    plan_year: int
    supplement_count: int
    status: str
    result_overall_status: str
    financial_overall_status: str
    commitment_status: str
    changed_units_count: int
    derived_units_count: int
    changed_tables_count: int
    dropped_items_count: int
    tax_overview_changed_count: int
    tax_overview_unchanged_count: int
    tax_overview_verdicts: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class CaveatCheckRow:
    """One row of ``published.haushalt_caveat_check``."""

    ars: str
    sha256: str
    doc_kind: str
    plan_year: int
    status: str
    total_corrections_count: int
    group_count: int
    root_result_affected_count: int
    root_result_short_changed_count: int
    root_financial_affected_count: int
    root_financial_short_changed_count: int
    unused_row_corrections_count: int
    held_back_result_count: int
    held_back_financial_count: int
    confirmed_complete_columns: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class LensUnitCheckRow:
    """One row of ``published.haushalt_lens_unit_check``."""

    ars: str
    plan_year: int
    status: str
    shared_unit_count: int
    financial_unit_count: int
    view: str = "in_force"

    def to_dict(self) -> dict[str, Any]:
        """Serialise for the read-API ``LensUnitCheck`` schema."""
        return {
            "plan_year": self.plan_year,
            "status": self.status,
            "shared_unit_count": self.shared_unit_count,
            "financial_unit_count": self.financial_unit_count,
        }


@dataclass(frozen=True)
class PublishedTopicRow:
    """One row of ``published.haushalt_topic``."""

    ars: str
    topic_id: str
    position: int
    name_de: str
    name_en: str
    description_de: str
    description_en: str
    measure: str
    featured: bool
    link_development: bool
    synonyms_de: tuple[str, ...]
    synonyms_en: tuple[str, ...]
    codes: tuple[str, ...]
    unit_names: tuple[str, ...]
    items: tuple[str, ...]
    items_group_rest: bool


@dataclass(frozen=True)
class PublishedQuestionSlotRow:
    """One row of ``published.haushalt_question_slot``."""

    ars: str
    slot: str
    topic_id: str | None
    codes: tuple[str, ...]


@dataclass(frozen=True)
class PublishedRelease:
    """In-memory snapshot of one release read from ``published.*``."""

    release: ReleaseRow
    documents: tuple[DocumentRow, ...]
    units: tuple[UnitRow, ...]
    amounts: tuple[AmountRow, ...]
    profile: StateProfile = field(kw_only=True)
    accounts_checks: tuple[AccountsCheckRow, ...] = ()
    dropped_items: tuple[DroppedItemRow, ...] = ()
    supplement_overall: tuple[SupplementOverallRow, ...] = ()
    tax_overview: tuple[TaxOverviewRow, ...] = ()
    tax_overview_corrections: tuple[TaxOverviewCorrectionRow, ...] = ()
    income_checks: tuple[IncomeCheckRow, ...] = ()
    flow_checks: tuple[FlowCheckRow, ...] = ()
    investment_checks: tuple[InvestmentCheckRow, ...] = ()
    result_checks: tuple[ResultCheckRow, ...] = ()
    supplement_checks: tuple[SupplementCheckRow, ...] = ()
    caveat_checks: tuple[CaveatCheckRow, ...] = ()
    lens_unit_checks: tuple[LensUnitCheckRow, ...] = ()
    cash_checks: tuple[CashCheckRow, ...] = ()
    accounts_column_checks: tuple[AccountsColumnCheckRow, ...] = ()
    schedule_tables: tuple[PublishedScheduleTableRow, ...] = ()
    schedule_rows: tuple[PublishedScheduleRowMeta, ...] = ()
    schedule_amounts: tuple[PublishedScheduleAmountRow, ...] = ()
    schedule_checks: tuple[PublishedScheduleCheckRow, ...] = ()
    topics: tuple[PublishedTopicRow, ...] = ()
    question_slots: tuple[PublishedQuestionSlotRow, ...] = ()
    topics_released: bool = True
    extended_result_tables: frozenset[tuple[int, str, int]] = frozenset()
    extended_overall_result_tables: frozenset[tuple[int, str, int]] = frozenset()
    table_row_headers: Mapping[tuple[int, str, str, int, int], tuple[str, tuple[str, ...]]] = field(
        default_factory=dict
    )
    published_unit_slugs: frozenset[tuple[int, str]] | None = None


@dataclass(frozen=True)
class _ColumnSpec:
    column_no: int
    kind: str
    fiscal_year: int | None
    role: str

    def to_dict(
        self,
        *,
        doc_kind: str = "budget_plan",
        unfilled: bool = False,
        basis: str | None = None,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "column": self.column_no,
            "kind": self.kind,
            "role": self.role,
            "figure_kind": figure_kind_for_column(doc_kind, self.role),
            "fiscal_year": self.fiscal_year,
        }
        if unfilled:
            out["unfilled"] = True
        if basis is not None:
            out["basis"] = basis
        return out


@dataclass(frozen=True)
class _StatementFigures:
    """Summary totals for one column of either a result plan or a financial plan."""

    fiscal_year: int | None
    role: str
    values: tuple[tuple[str, int | None], ...]
    replaced: Mapping[str, Any] | None = None

    def get(self, field: str) -> int | None:
        for name, value in self.values:
            if name == field:
                return value
        return None

    def to_dict(self, *, doc_kind: str = "budget_plan") -> dict[str, Any]:
        out: dict[str, Any] = {
            "fiscal_year": self.fiscal_year,
            "role": self.role,
            "figure_kind": figure_kind_for_column(doc_kind, self.role),
        }
        for name, value in self.values:
            out[name] = value
        if self.replaced is not None:
            out["replaced"] = dict(self.replaced)
        return out


def _figures_to_dicts(figures: Sequence[_StatementFigures]) -> list[dict[str, Any]]:
    return [entry.to_dict() for entry in figures]


@dataclass(frozen=True)
class _PlanContext:
    plan_year: int
    document: DocumentRow
    supplements: tuple[DocumentRow, ...]
    documents_by_sha: Mapping[str, DocumentRow]
    units_by_slug: Mapping[str, UnitRow]
    children_by_parent: Mapping[str | None, tuple[UnitRow, ...]]
    amounts_by_unit: Mapping[str, tuple[AmountRow, ...]]
    plan_columns: tuple[_ColumnSpec, ...]
    figure_column_keys: tuple[tuple[int | None, str], ...]
    unit_figures: Mapping[str, tuple[_StatementFigures, ...]]
    is_leaf: Mapping[str, bool]
    totals: tuple[_StatementFigures, ...]
    financial_column_keys: tuple[tuple[int | None, str], ...]
    own_financial: Mapping[str, tuple[_StatementFigures, ...]]
    financial_leaves: frozenset[str]
    group_names: Mapping[str, str]
    overall_orig_rows: Mapping[
        tuple[str, tuple[int | None, str]], Mapping[int, tuple[int, str, int | None, int | None]]
    ]
    overall_supp_rows: Mapping[
        tuple[str, int, str, tuple[int | None, str]],
        Mapping[int, tuple[int, int | None, int | None]],
    ]


@dataclass
class _ReleaseIndex:
    documents_by_sha: dict[str, DocumentRow]
    units_by_year: dict[int, tuple[UnitRow, ...]]
    amounts_by_year_unit: dict[int, dict[str, tuple[AmountRow, ...]]]
    group_names: dict[str, str]
    plan_contexts: dict[int, _PlanContext]


_RELEASE_INDEX_CACHE: dict[int, tuple[weakref.ref[PublishedRelease], _ReleaseIndex]] = {}


def _get_release_index(data: PublishedRelease) -> _ReleaseIndex:
    obj_id = id(data)
    cached = _RELEASE_INDEX_CACHE.get(obj_id)
    if cached is not None and cached[0]() is data:
        return cached[1]

    documents_by_sha = {doc.sha256: doc for doc in data.documents}

    units_tmp: dict[int, list[UnitRow]] = defaultdict(list)
    for unit in data.units:
        units_tmp[unit.plan_year].append(unit)
    units_by_year = {year: tuple(rows) for year, rows in units_tmp.items()}

    amounts_tmp: dict[int, dict[str, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
    ars = data.release.ars
    for amount in data.amounts:
        if amount.ars == ars:
            amounts_tmp[amount.plan_year][amount.unit_slug].append(amount)
    amounts_by_year_unit = {
        year: {slug: tuple(rows) for slug, rows in by_unit.items()}
        for year, by_unit in amounts_tmp.items()
    }

    index = _ReleaseIndex(
        documents_by_sha=documents_by_sha,
        units_by_year=units_by_year,
        amounts_by_year_unit=amounts_by_year_unit,
        group_names=_release_group_names(data),
        plan_contexts={},
    )
    _RELEASE_INDEX_CACHE[obj_id] = (weakref.ref(data), index)
    weakref.finalize(data, _RELEASE_INDEX_CACHE.pop, obj_id, None)
    return index


def _load_release_scoped(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    profile: StateProfile,
    dataset_id: str = DATASET_ID,
    include_units: bool = True,
    include_amounts: bool = True,
    include_tax_overview: bool = False,
    include_income_checks: bool = False,
    include_flow_checks: bool = False,
    include_investment_checks: bool = False,
    include_result_checks: bool = False,
    include_supplement_checks: bool = False,
    include_caveat_checks: bool = False,
    include_lens_unit_checks: bool = False,
    include_cash_checks: bool = False,
    include_accounts_column_checks: bool = False,
    include_schedules: bool = False,
    include_topics: bool = False,
    plan_year: int | None = None,
) -> PublishedRelease:
    with connection.cursor() as cur:
        release_obj = load_published_release_row(cur, dataset_id, release)

        doc_rows = cur.execute(
            """
            SELECT plan_year, kind, title, official_url, sha256, pages, fetched_at, tables,
                   held_back, supplement, source_date,
                   tax_overview_unreadable, skipped_pages, outlined_pages, source_lines,
                   schedules_unreadable
            FROM published.haushalt_document
            WHERE release_id = %s
            ORDER BY plan_year DESC, fetched_at DESC, sha256 ASC
            """,
            (release_obj.release_id,),
        ).fetchall()
        held_rows = cur.execute(
            """
            SELECT plan_year, sha256, unit_slug, level, key, unit_name, statement, part, reason,
                   note_en
            FROM published.haushalt_held_back
            WHERE release_id = %s
            ORDER BY plan_year DESC, sha256 ASC, unit_slug ASC, statement ASC, part ASC
            """,
            (release_obj.release_id,),
        ).fetchall()
        held_by_doc: dict[tuple[int, str], list[HeldBackRow]] = {}
        for h in held_rows:
            held_by_doc.setdefault((int(h[0]), str(h[1]).strip()), []).append(
                HeldBackRow(
                    unit_slug=str(h[2]),
                    level=str(h[3]),
                    key=None if h[4] is None else str(h[4]),
                    unit_name=str(h[5]),
                    statement=str(h[6]),
                    part=int(h[7]),
                    reason=str(h[8]),
                    note_en=None if h[9] is None else str(h[9]),
                )
            )
        corr_rows = cur.execute(
            """
            SELECT plan_year, sha256, kind,
                   unit_slug, unit_level, unit_key, unit_name,
                   statement, part, page,
                   printed_level, printed_key, printed_name,
                   row_no, item_no, label, column_no, fiscal_year, column_kind,
                   printed_eur, corrected_eur, note, note_en,
                   unit_is_whole_budget, printed_code, printed_unit_slug,
                   group_id, group_title, group_title_en, group_reason, group_reason_en,
                   printed_pages, evidence_pages, printed_source, printed_totals,
                   source_line
            FROM published.haushalt_correction
            WHERE release_id = %s
            ORDER BY plan_year DESC, sha256 ASC, position ASC
            """,
            (release_obj.release_id,),
        ).fetchall()
        corr_by_doc: dict[tuple[int, str], list[CorrectionRow]] = {}
        for c in corr_rows:
            raw_pt = None if len(c) <= 34 else c[34]
            if isinstance(raw_pt, str):
                raw_pt = json.loads(raw_pt)
            corr_by_doc.setdefault((int(c[0]), str(c[1]).strip()), []).append(
                CorrectionRow(
                    kind=str(c[2]),
                    unit_slug=str(c[3]),
                    unit_level=str(c[4]),
                    unit_key=None if c[5] is None else str(c[5]),
                    unit_name=str(c[6]),
                    statement=str(c[7]),
                    part=int(c[8]),
                    page=None if c[9] is None else int(c[9]),
                    printed_level=None if c[10] is None else str(c[10]),
                    printed_key=None if c[11] is None else str(c[11]),
                    printed_name=None if c[12] is None else str(c[12]),
                    row_no=None if c[13] is None else int(c[13]),
                    item_no=None if c[14] is None else str(c[14]),
                    label=None if c[15] is None else str(c[15]),
                    column_no=None if c[16] is None else int(c[16]),
                    fiscal_year=None if c[17] is None else int(c[17]),
                    column_kind=None if c[18] is None else str(c[18]),
                    printed_eur=None if c[19] is None else int(c[19]),
                    corrected_eur=None if c[20] is None else int(c[20]),
                    note=str(c[21]),
                    note_en=None if c[22] is None else str(c[22]),
                    unit_is_whole_budget=bool(c[23]),
                    printed_code=None if c[24] is None else str(c[24]),
                    printed_unit_slug=(None if len(c) <= 25 or c[25] is None else str(c[25])),
                    group_id=(None if len(c) <= 26 or c[26] is None else str(c[26])),
                    group_title=(None if len(c) <= 27 or c[27] is None else str(c[27])),
                    group_title_en=(None if len(c) <= 28 or c[28] is None else str(c[28])),
                    group_reason=(None if len(c) <= 29 or c[29] is None else str(c[29])),
                    group_reason_en=(None if len(c) <= 30 or c[30] is None else str(c[30])),
                    printed_pages=(tuple(int(p) for p in c[31]) if len(c) > 31 and c[31] else ()),
                    evidence_pages=(tuple(int(p) for p in c[32]) if len(c) > 32 and c[32] else ()),
                    printed_source=(None if len(c) <= 33 or c[33] is None else str(c[33])),
                    printed_totals=(
                        tuple(dict(item) for item in raw_pt) if isinstance(raw_pt, list) else ()
                    ),
                    source_line=(None if len(c) <= 35 or c[35] is None else int(c[35])),
                )
            )

        def _parse_json_page_list(raw_val: Any) -> tuple[dict[str, Any], ...]:
            if raw_val is None:
                return ()
            parsed = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
            if not isinstance(parsed, list):
                return ()
            return tuple(dict(item) for item in parsed if isinstance(item, Mapping))

        documents = tuple(
            DocumentRow(
                plan_year=int(r[0]),
                kind=str(r[1]),
                title=str(r[2]),
                official_url=str(r[3]),
                sha256=str(r[4]).strip(),
                pages=int(r[5]),
                fetched_at=r[6],
                tables=int(r[7]),
                held_back=int(r[8]),
                held_back_tables=tuple(held_by_doc.get((int(r[0]), str(r[4]).strip()), ())),
                corrections=tuple(corr_by_doc.get((int(r[0]), str(r[4]).strip()), ())),
                supplement=None if len(r) <= 9 or r[9] is None else int(r[9]),
                source_date=None if len(r) <= 10 else r[10],
                tax_overview_unreadable=_parse_json_page_list(r[11]) if len(r) > 11 else (),
                schedules_unreadable=_parse_json_page_list(r[15]) if len(r) > 15 else (),
                skipped_pages=_parse_json_page_list(r[12]) if len(r) > 12 else (),
                outlined_pages=(tuple(int(p) for p in r[13]) if len(r) > 13 and r[13] else ()),
                source_lines=None if len(r) <= 14 or r[14] is None else int(r[14]),
            )
            for r in doc_rows
        )

        units: tuple[UnitRow, ...] = ()
        if include_units:
            unit_rows = cur.execute(
                """
                SELECT plan_year, slug, level, key, code, name, parent_slug,
                       is_whole_budget, moved_to_year, moved_to_key, building_for_slug
                FROM published.haushalt_unit
                WHERE release_id = %s
                ORDER BY plan_year DESC, slug ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            units = tuple(
                UnitRow(
                    plan_year=int(r[0]),
                    slug=str(r[1]),
                    level=str(r[2]),
                    key=None if r[3] is None else str(r[3]),
                    code=None if r[4] is None else str(r[4]),
                    name=str(r[5]),
                    parent_slug=None if r[6] is None else str(r[6]),
                    is_whole_budget=bool(r[7]),
                    moved_to_year=None if r[8] is None else int(r[8]),
                    moved_to_key=None if r[9] is None else str(r[9]),
                    building_for_slug=None if r[10] is None else str(r[10]),
                )
                for r in unit_rows
            )

        amounts: tuple[AmountRow, ...] = ()
        if include_amounts:
            if plan_year is None:
                amount_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page,
                           supplement, replaced_amount_eur, replaced_document_sha256,
                           replaced_page, supplement_derived,
                           item_kind, account, product, source_line, replaced_source_line
                    FROM published.haushalt_amount
                    WHERE release_id = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                amount_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page,
                           supplement, replaced_amount_eur, replaced_document_sha256,
                           replaced_page, supplement_derived,
                           item_kind, account, product, source_line, replaced_source_line
                    FROM published.haushalt_amount
                    WHERE release_id = %s AND plan_year = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            amounts = tuple(
                AmountRow(
                    ars=str(r[0]).strip(),
                    plan_year=int(r[1]),
                    statement=str(r[2]),
                    unit_slug=str(r[3]),
                    part=int(r[4]),
                    position=int(r[5]),
                    row_no=None if r[6] is None else int(r[6]),
                    item_no=None if r[7] is None else str(r[7]),
                    breakdown=None if r[8] is None else bool(r[8]),
                    is_total=bool(r[9]),
                    account_groups=tuple(str(g) for g in r[10]),
                    label=str(r[11]),
                    column_no=int(r[12]),
                    kind=str(r[13]),
                    fiscal_year=None if r[14] is None else int(r[14]),
                    amount_eur=int(r[15]),
                    check_status=str(r[16]),
                    document_sha256=str(r[17]).strip(),
                    page=None if r[18] is None else int(r[18]),
                    supplement=None if len(r) <= 19 or r[19] is None else int(r[19]),
                    replaced_amount_eur=None if len(r) <= 20 or r[20] is None else int(r[20]),
                    replaced_document_sha256=(
                        None if len(r) <= 21 or r[21] is None else str(r[21]).strip()
                    ),
                    replaced_page=None if len(r) <= 22 or r[22] is None else int(r[22]),
                    supplement_derived=None if len(r) <= 23 or r[23] is None else str(r[23]),
                    item_kind=None if len(r) <= 24 or r[24] is None else str(r[24]),
                    account=None if len(r) <= 25 or r[25] is None else str(r[25]),
                    product=None if len(r) <= 26 or r[26] is None else str(r[26]),
                    source_line=None if len(r) <= 27 or r[27] is None else int(r[27]),
                    replaced_source_line=None if len(r) <= 28 or r[28] is None else int(r[28]),
                )
                for r in amount_rows
            )

        dropped_items: tuple[DroppedItemRow, ...] = ()
        if include_amounts and any(doc.supplement is not None for doc in documents):
            if plan_year is None:
                dropped_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page,
                           supplement, supplement_document_sha256, supplement_page,
                           item_kind, account, product, source_line, supplement_source_line
                    FROM published.haushalt_dropped_item
                    WHERE release_id = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                dropped_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page,
                           supplement, supplement_document_sha256, supplement_page,
                           item_kind, account, product, source_line, supplement_source_line
                    FROM published.haushalt_dropped_item
                    WHERE release_id = %s AND plan_year = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            dropped_items = tuple(
                DroppedItemRow(
                    ars=str(r[0]).strip(),
                    plan_year=int(r[1]),
                    statement=str(r[2]),
                    unit_slug=str(r[3]),
                    part=int(r[4]),
                    position=int(r[5]),
                    row_no=int(r[6]),
                    item_no=str(r[7]),
                    breakdown=None if r[8] is None else bool(r[8]),
                    is_total=bool(r[9]),
                    account_groups=tuple(str(g) for g in r[10]),
                    label=str(r[11]),
                    column_no=int(r[12]),
                    kind=str(r[13]),
                    fiscal_year=None if r[14] is None else int(r[14]),
                    amount_eur=int(r[15]),
                    check_status=str(r[16]),
                    document_sha256=str(r[17]).strip(),
                    page=None if r[18] is None else int(r[18]),
                    supplement=int(r[19]),
                    supplement_document_sha256=str(r[20]).strip(),
                    supplement_page=None if r[21] is None else int(r[21]),
                    item_kind=None if len(r) <= 22 or r[22] is None else str(r[22]),
                    account=None if len(r) <= 23 or r[23] is None else str(r[23]),
                    product=None if len(r) <= 24 or r[24] is None else str(r[24]),
                    source_line=None if len(r) <= 25 or r[25] is None else int(r[25]),
                    supplement_source_line=None if len(r) <= 26 or r[26] is None else int(r[26]),
                )
                for r in dropped_rows
            )

        supplement_overall: tuple[SupplementOverallRow, ...] = ()
        if include_amounts and any(doc.supplement is not None for doc in documents):
            if plan_year is None:
                overall_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, supplement, row_no, column_no, kind,
                           fiscal_year, amount_eur, document_sha256, page, source_line
                    FROM published.haushalt_supplement_overall
                    WHERE release_id = %s
                    ORDER BY plan_year DESC, statement ASC, supplement ASC, row_no ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                overall_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, supplement, row_no, column_no, kind,
                           fiscal_year, amount_eur, document_sha256, page, source_line
                    FROM published.haushalt_supplement_overall
                    WHERE release_id = %s AND plan_year = %s
                    ORDER BY plan_year DESC, statement ASC, supplement ASC, row_no ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            supplement_overall = tuple(
                SupplementOverallRow(
                    ars=str(r[0]).strip(),
                    plan_year=int(r[1]),
                    statement=str(r[2]),
                    supplement=int(r[3]),
                    row_no=int(r[4]),
                    column_no=int(r[5]),
                    kind=str(r[6]),
                    fiscal_year=None if r[7] is None else int(r[7]),
                    amount_eur=int(r[8]),
                    document_sha256=str(r[9]).strip(),
                    page=None if r[10] is None else int(r[10]),
                    source_line=None if len(r) <= 11 or r[11] is None else int(r[11]),
                )
                for r in overall_rows
            )

        accounts_checks: tuple[AccountsCheckRow, ...] = ()
        if any(doc.kind == "annual_accounts" for doc in documents):
            check_rows = cur.execute(
                """
                SELECT fiscal_year, check_kind, other_year, other_sha256,
                       income_diff, expenses_diff, result_diff, unit
                FROM published.haushalt_accounts_check
                WHERE release_id = %s
                ORDER BY fiscal_year DESC, check_kind ASC, other_year DESC, other_sha256 ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            accounts_checks = tuple(
                AccountsCheckRow(
                    fiscal_year=int(r[0]),
                    check_kind=str(r[1]),
                    other_year=int(r[2]),
                    other_sha256=str(r[3]).strip(),
                    income_diff=int(r[4]),
                    expenses_diff=int(r[5]),
                    result_diff=int(r[6]),
                    unit=str(r[7]),
                )
                for r in check_rows
            )

        tax_overview: tuple[TaxOverviewRow, ...] = ()
        tax_overview_corrections: tuple[TaxOverviewCorrectionRow, ...] = ()
        if include_tax_overview:
            to_rows = cur.execute(
                """
                SELECT ars, line_code, section, is_total, label, fiscal_year, kind,
                       amount_eur, precision_eur, source_kind, source_plan_year,
                       source_supplement, document_sha256, page, selected, footnote,
                       calculated_sources
                FROM published.haushalt_tax_overview
                WHERE release_id = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            tax_overview = tuple(
                TaxOverviewRow(
                    ars=str(r[0]).strip(),
                    line_code=str(r[1]),
                    section=str(r[2]),
                    is_total=bool(r[3]),
                    label=str(r[4]),
                    fiscal_year=int(r[5]),
                    kind=str(r[6]),
                    amount_eur=int(r[7]),
                    precision_eur=int(r[8]),
                    source_kind=str(r[9]),
                    source_plan_year=int(r[10]),
                    source_supplement=None if r[11] is None else int(r[11]),
                    document_sha256=None if r[12] is None else str(r[12]).strip(),
                    page=None if r[13] is None else int(r[13]),
                    selected=bool(r[14]),
                    footnote=None if r[15] is None else str(r[15]),
                    calculated_sources=parse_calculated_sources(
                        None if r[16] is None else str(r[16])
                    ),
                )
                for r in to_rows
            )
            toc_rows = cur.execute(
                """
                SELECT ars, position, kind, fiscal_year, source_plan_year,
                       source_supplement, document_sha256, page, printed_head,
                       resolved_kind, line_code, printed_eur, accounts_eur,
                       note, note_en
                FROM published.haushalt_tax_overview_correction
                WHERE release_id = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            tax_overview_corrections = tuple(
                TaxOverviewCorrectionRow(
                    ars=str(r[0]).strip(),
                    position=int(r[1]),
                    kind=str(r[2]),
                    fiscal_year=int(r[3]),
                    source_plan_year=int(r[4]),
                    source_supplement=None if r[5] is None else int(r[5]),
                    document_sha256=str(r[6]).strip(),
                    page=int(r[7]),
                    printed_head=None if r[8] is None else str(r[8]),
                    resolved_kind=str(r[9]),
                    line_code=None if r[10] is None else str(r[10]),
                    printed_eur=None if r[11] is None else int(r[11]),
                    accounts_eur=None if r[12] is None else int(r[12]),
                    note=str(r[13]),
                    note_en=None if r[14] is None else str(r[14]),
                )
                for r in toc_rows
            )

        extended_result_tables: frozenset[tuple[int, str, int]] = frozenset()
        extended_overall_result_tables: frozenset[tuple[int, str, int]] = frozenset()
        table_row_headers: dict[tuple[int, str, str, int, int], tuple[str, tuple[str, ...]]] = {}
        if not include_amounts and any(
            corr.kind == "amend" and corr.statement == "result" and corr.row_no is not None
            for doc in documents
            for corr in doc.corrections
        ):
            ext_rows = cur.execute(
                """
                SELECT DISTINCT plan_year, unit_slug, part, row_no
                FROM published.haushalt_amount
                WHERE release_id = %s
                  AND statement = 'result'
                  AND item_no IS NULL
                  AND row_no IN (%s, %s)
                """,
                (
                    release_obj.release_id,
                    profile.partial_result_27.last_row,
                    profile.overall_result.extended_closing_last_row,
                ),
            ).fetchall()
            partial_ext: set[tuple[int, str, int]] = set()
            overall_ext: set[tuple[int, str, int]] = set()
            for r in ext_rows:
                key = (int(r[0]), str(r[1]), int(r[2]))
                rno = int(r[3])
                if rno == profile.partial_result_27.last_row:
                    partial_ext.add(key)
                elif rno == profile.overall_result.extended_closing_last_row:
                    overall_ext.add(key)
            extended_result_tables = frozenset(partial_ext)
            extended_overall_result_tables = frozenset(overall_ext)
            header_rows = cur.execute(
                """
                SELECT DISTINCT plan_year, unit_slug, statement, part, row_no, label, account_groups
                FROM published.haushalt_amount
                WHERE release_id = %s
                  AND statement = 'result'
                  AND item_no IS NULL
                  AND row_no >= %s
                """,
                (release_obj.release_id, profile.overall_result.closing_start_row),
            ).fetchall()
            for hr in header_rows:
                hkey = (int(hr[0]), str(hr[1]), str(hr[2]), int(hr[3]), int(hr[4]))
                if hkey not in table_row_headers:
                    raw_groups = hr[6] or ()
                    table_row_headers[hkey] = (
                        str(hr[5]),
                        tuple(str(g) for g in raw_groups),
                    )

        published_unit_slugs: frozenset[tuple[int, str]] | None = None
        if not include_units and any(
            corr.kind == "refile" and corr.printed_unit_slug is not None
            for doc in documents
            for corr in doc.corrections
        ):
            slug_rows = cur.execute(
                """
                SELECT plan_year, slug
                FROM published.haushalt_unit
                WHERE release_id = %s
                """,
                (release_obj.release_id,),
            ).fetchall()
            published_unit_slugs = frozenset((int(r[0]), str(r[1])) for r in slug_rows)

        income_checks: tuple[IncomeCheckRow, ...] = ()
        if include_income_checks:
            ic_rows = cur.execute(
                """
                SELECT ars, fiscal_year, view_basis, section, slug_en,
                       status, accounts_sum_eur, printed_row_eur, gap_eur, unreported_count
                FROM published.haushalt_income_check
                WHERE release_id = %s
                ORDER BY fiscal_year ASC, view_basis ASC, section ASC, slug_en ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            income_checks = tuple(
                IncomeCheckRow(
                    ars=str(r[0]).strip(),
                    fiscal_year=int(r[1]),
                    view_basis=str(r[2]),
                    section=str(r[3]),
                    slug_en=str(r[4]),
                    status=str(r[5]),
                    accounts_sum_eur=None if r[6] is None else int(r[6]),
                    printed_row_eur=None if r[7] is None else int(r[7]),
                    gap_eur=None if r[8] is None else int(r[8]),
                    unreported_count=int(r[9]),
                )
                for r in ic_rows
            )

        flow_checks: tuple[FlowCheckRow, ...] = ()
        if include_flow_checks:
            fc_rows = cur.execute(
                """
                SELECT ars, fiscal_year, view_basis, source_kind, source_plan_year,
                       column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
                       income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
                       expenses_tolerance_eur
                FROM published.haushalt_flow_check
                WHERE release_id = %s
                ORDER BY fiscal_year ASC, view_basis ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            flow_checks = tuple(
                FlowCheckRow(
                    ars=str(r[0]).strip(),
                    fiscal_year=int(r[1]),
                    view_basis=str(r[2]),
                    source_kind=str(r[3]),
                    source_plan_year=int(r[4]),
                    column_role=str(r[5]),
                    status=str(r[6]),
                    root_income_eur=None if r[7] is None else int(r[7]),
                    income_sum_eur=None if r[8] is None else int(r[8]),
                    income_gap_eur=None if r[9] is None else int(r[9]),
                    income_tolerance_eur=int(r[10]),
                    root_expenses_eur=None if r[11] is None else int(r[11]),
                    expenses_sum_eur=None if r[12] is None else int(r[12]),
                    expenses_gap_eur=None if r[13] is None else int(r[13]),
                    expenses_tolerance_eur=int(r[14]),
                )
                for r in fc_rows
            )

        investment_checks: tuple[InvestmentCheckRow, ...] = ()
        if include_investment_checks:
            inv_rows = cur.execute(
                """
                SELECT ars, fiscal_year, view_basis, source_kind, source_plan_year,
                       column_role, is_accounts_fallback, status, units_sum_eur,
                       root_total_eur, undistributed_eur, gap_eur, unit_count,
                       whole_budget_diffs
                FROM published.haushalt_investment_check
                WHERE release_id = %s
                ORDER BY fiscal_year ASC, view_basis ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            parsed_inv: list[InvestmentCheckRow] = []
            for r in inv_rows:
                raw_diffs = r[13] if len(r) > 13 and r[13] is not None else ()
                if isinstance(raw_diffs, str):
                    raw_diffs = json.loads(raw_diffs)
                parsed_diffs = tuple(dict(d) for d in raw_diffs)
                parsed_inv.append(
                    InvestmentCheckRow(
                        ars=str(r[0]).strip(),
                        fiscal_year=int(r[1]),
                        view_basis=str(r[2]),
                        source_kind=str(r[3]),
                        source_plan_year=None if r[4] is None else int(r[4]),
                        column_role=None if r[5] is None else str(r[5]),
                        is_accounts_fallback=bool(r[6]),
                        status=str(r[7]),
                        units_sum_eur=None if r[8] is None else int(r[8]),
                        root_total_eur=None if r[9] is None else int(r[9]),
                        undistributed_eur=None if r[10] is None else int(r[10]),
                        gap_eur=None if r[11] is None else int(r[11]),
                        unit_count=int(r[12]),
                        whole_budget_diffs=parsed_diffs,
                    )
                )
            investment_checks = tuple(parsed_inv)

        result_checks: tuple[ResultCheckRow, ...] = ()
        if include_result_checks:
            res_rows = cur.execute(
                """
                SELECT ars, fiscal_year, view_basis, source_plan_year,
                       column_role, whole_budget_diffs
                FROM published.haushalt_result_check
                WHERE release_id = %s
                ORDER BY fiscal_year ASC, view_basis ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            parsed_res: list[ResultCheckRow] = []
            for r in res_rows:
                raw_diffs = r[5] if len(r) > 5 and r[5] is not None else ()
                if isinstance(raw_diffs, str):
                    raw_diffs = json.loads(raw_diffs)
                parsed_diffs = tuple(dict(d) for d in raw_diffs)
                parsed_res.append(
                    ResultCheckRow(
                        ars=str(r[0]).strip(),
                        fiscal_year=int(r[1]),
                        view_basis=str(r[2]),
                        source_plan_year=int(r[3]),
                        column_role=str(r[4]),
                        whole_budget_diffs=parsed_diffs,
                    )
                )
            result_checks = tuple(parsed_res)

        supplement_checks: tuple[SupplementCheckRow, ...] = ()
        if include_supplement_checks:
            supp_rows = cur.execute(
                """
                SELECT ars, plan_year, supplement_count, status,
                       result_overall_status, financial_overall_status,
                       commitment_status, changed_units_count,
                       derived_units_count, changed_tables_count,
                       dropped_items_count, tax_overview_changed_count,
                       tax_overview_unchanged_count, tax_overview_verdicts
                FROM published.haushalt_supplement_check
                WHERE release_id = %s
                ORDER BY plan_year DESC
                """,
                (release_obj.release_id,),
            ).fetchall()
            parsed_supp: list[SupplementCheckRow] = []
            for r in supp_rows:
                raw_verdicts = r[13] if len(r) > 13 and r[13] is not None else ()
                if isinstance(raw_verdicts, str):
                    raw_verdicts = json.loads(raw_verdicts)
                parsed_verdicts = tuple(dict(v) for v in raw_verdicts)
                parsed_supp.append(
                    SupplementCheckRow(
                        ars=str(r[0]).strip(),
                        plan_year=int(r[1]),
                        supplement_count=int(r[2]),
                        status=str(r[3]),
                        result_overall_status=str(r[4]),
                        financial_overall_status=str(r[5]),
                        commitment_status=str(r[6]),
                        changed_units_count=int(r[7]),
                        derived_units_count=int(r[8]),
                        changed_tables_count=int(r[9]),
                        dropped_items_count=int(r[10]),
                        tax_overview_changed_count=int(r[11]),
                        tax_overview_unchanged_count=int(r[12]),
                        tax_overview_verdicts=parsed_verdicts,
                    )
                )
            supplement_checks = tuple(parsed_supp)

        caveat_checks: tuple[CaveatCheckRow, ...] = ()
        if include_caveat_checks:
            cav_rows = cur.execute(
                """
                SELECT ars, sha256, doc_kind, plan_year, status,
                       total_corrections_count, group_count,
                       root_result_affected_count, root_result_short_changed_count,
                       root_financial_affected_count, root_financial_short_changed_count,
                       unused_row_corrections_count,
                       held_back_result_count, held_back_financial_count,
                       confirmed_complete_columns
                FROM published.haushalt_caveat_check
                WHERE release_id = %s
                ORDER BY doc_kind ASC, plan_year DESC, sha256 ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            parsed_cav: list[CaveatCheckRow] = []
            for r in cav_rows:
                raw_cols = r[14] if len(r) > 14 and r[14] is not None else ()
                if isinstance(raw_cols, str):
                    raw_cols = json.loads(raw_cols)
                parsed_cav.append(
                    CaveatCheckRow(
                        ars=str(r[0]).strip(),
                        sha256=str(r[1]).strip(),
                        doc_kind=str(r[2]),
                        plan_year=int(r[3]),
                        status=str(r[4]),
                        total_corrections_count=int(r[5]),
                        group_count=int(r[6]),
                        root_result_affected_count=int(r[7]),
                        root_result_short_changed_count=int(r[8]),
                        root_financial_affected_count=int(r[9]),
                        root_financial_short_changed_count=int(r[10]),
                        unused_row_corrections_count=int(r[11]),
                        held_back_result_count=int(r[12]),
                        held_back_financial_count=int(r[13]),
                        confirmed_complete_columns=tuple(dict(c) for c in raw_cols),
                    )
                )
            caveat_checks = tuple(parsed_cav)

        lens_unit_checks: tuple[LensUnitCheckRow, ...] = ()
        if include_lens_unit_checks:
            if plan_year is None:
                lu_rows = cur.execute(
                    """
                    SELECT ars, plan_year, view, status, shared_unit_count, financial_unit_count
                    FROM published.haushalt_lens_unit_check
                    WHERE release_id = %s
                    ORDER BY plan_year DESC, view ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                lu_rows = cur.execute(
                    """
                    SELECT ars, plan_year, view, status, shared_unit_count, financial_unit_count
                    FROM published.haushalt_lens_unit_check
                    WHERE release_id = %s AND plan_year = %s
                    ORDER BY plan_year DESC, view ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            lens_unit_checks = tuple(
                LensUnitCheckRow(
                    ars=str(r[0]).strip(),
                    plan_year=int(r[1]),
                    view=str(r[2]),
                    status=str(r[3]),
                    shared_unit_count=int(r[4]),
                    financial_unit_count=int(r[5]),
                )
                for r in lu_rows
            )

        cash_checks: tuple[CashCheckRow, ...] = ()
        if include_cash_checks:
            cc_rows = cur.execute(
                """
                SELECT sha256, doc_kind, plan_year, status, rolls_forward,
                       opening_unpopulated, columns, breaks
                FROM published.haushalt_cash_check
                WHERE release_id = %s
                ORDER BY plan_year DESC, doc_kind ASC, sha256 ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            cash_checks = tuple(
                CashCheckRow(
                    sha256=str(r[0]).strip(),
                    doc_kind=str(r[1]),
                    plan_year=int(r[2]),
                    status=str(r[3]),
                    rolls_forward=bool(r[4]),
                    opening_unpopulated=bool(r[5]),
                    columns=tuple(
                        dict(c)
                        for c in (json.loads(r[6]) if isinstance(r[6], str) else (r[6] or ()))
                    ),
                    breaks=tuple(
                        dict(b)
                        for b in (json.loads(r[7]) if isinstance(r[7], str) else (r[7] or ()))
                    ),
                )
                for r in cc_rows
            )

        accounts_column_checks: tuple[AccountsColumnCheckRow, ...] = ()
        if include_accounts_column_checks:
            if plan_year is None:
                acc_col_rows = cur.execute(
                    """
                    SELECT fiscal_year, column_no, column_fiscal_year, role,
                           cell_count, nonzero_count, filled, reason
                    FROM published.haushalt_accounts_column_check
                    WHERE release_id = %s
                    ORDER BY fiscal_year DESC, column_no ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                acc_col_rows = cur.execute(
                    """
                    SELECT fiscal_year, column_no, column_fiscal_year, role,
                           cell_count, nonzero_count, filled, reason
                    FROM published.haushalt_accounts_column_check
                    WHERE release_id = %s AND fiscal_year = %s
                    ORDER BY fiscal_year DESC, column_no ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            accounts_column_checks = tuple(
                AccountsColumnCheckRow(
                    fiscal_year=int(r[0]),
                    column_no=int(r[1]),
                    column_fiscal_year=None if r[2] is None else int(r[2]),
                    role=str(r[3]),
                    cell_count=int(r[4]),
                    nonzero_count=int(r[5]),
                    filled=bool(r[6]),
                    reason=None if r[7] is None else str(r[7]),
                )
                for r in acc_col_rows
            )

        topics: tuple[PublishedTopicRow, ...] = ()
        question_slots: tuple[PublishedQuestionSlotRow, ...] = ()
        topics_released = True
        if include_topics:
            tr_row = cur.execute(
                """
                SELECT topic_count
                FROM published.haushalt_topic_release
                WHERE release_id = %s AND ars = %s
                """,
                (release_obj.release_id, release_obj.ars),
            ).fetchone()
            topics_released = tr_row is not None
            if topics_released:
                topic_rows = cur.execute(
                    """
                    SELECT ars, topic_id, position, name_de, name_en,
                           description_de, description_en, measure,
                           featured, link_development,
                           synonyms_de, synonyms_en, codes, unit_names,
                           items, items_group_rest
                    FROM published.haushalt_topic
                    WHERE release_id = %s AND ars = %s
                    ORDER BY position ASC, topic_id ASC
                    """,
                    (release_obj.release_id, release_obj.ars),
                ).fetchall()
                topics = tuple(
                    PublishedTopicRow(
                        ars=str(r[0]).strip(),
                        topic_id=str(r[1]),
                        position=int(r[2]),
                        name_de=str(r[3]),
                        name_en=str(r[4]),
                        description_de=str(r[5]),
                        description_en=str(r[6]),
                        measure=str(r[7]),
                        featured=bool(r[8]),
                        link_development=bool(r[9]),
                        synonyms_de=tuple(str(s) for s in (r[10] or ())),
                        synonyms_en=tuple(str(s) for s in (r[11] or ())),
                        codes=tuple(str(s) for s in (r[12] or ())),
                        unit_names=tuple(str(s) for s in (r[13] or ())),
                        items=tuple(str(s) for s in (r[14] or ())),
                        items_group_rest=bool(r[15]),
                    )
                    for r in topic_rows
                )
                slot_rows = cur.execute(
                    """
                    SELECT ars, slot, topic_id, codes
                    FROM published.haushalt_question_slot
                    WHERE release_id = %s AND ars = %s
                    ORDER BY slot ASC
                    """,
                    (release_obj.release_id, release_obj.ars),
                ).fetchall()
                question_slots = tuple(
                    PublishedQuestionSlotRow(
                        ars=str(r[0]).strip(),
                        slot=str(r[1]),
                        topic_id=None if r[2] is None else str(r[2]),
                        codes=tuple(str(c) for c in (r[3] or ())),
                    )
                    for r in slot_rows
                )

        schedule_tables: tuple[PublishedScheduleTableRow, ...] = ()
        schedule_rows: tuple[PublishedScheduleRowMeta, ...] = ()
        schedule_amounts: tuple[PublishedScheduleAmountRow, ...] = ()
        schedule_checks: tuple[PublishedScheduleCheckRow, ...] = ()
        if include_schedules:
            from decimal import Decimal as _Decimal

            st_rows = cur.execute(
                """
                SELECT position, schedule, legal_reference, title, source_kind,
                       source_plan_year, source_supplement, document_sha256,
                       pages, source_lines, unit_eur, is_empty_notice,
                       empty_notice_text, check_status, check_notes, footnotes
                FROM published.haushalt_schedule
                WHERE release_id = %s AND ars = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id, release_obj.ars),
            ).fetchall()
            schedule_tables = tuple(
                PublishedScheduleTableRow(
                    position=int(r[0]),
                    schedule=str(r[1]),
                    legal_reference=str(r[2]),
                    title=str(r[3]),
                    source_kind=str(r[4]),
                    source_plan_year=int(r[5]),
                    source_supplement=None if r[6] is None else int(r[6]),
                    document_sha256=str(r[7]).strip(),
                    pages=tuple(int(p) for p in (r[8] or ())),
                    source_lines=tuple(int(ln) for ln in (r[9] or ())),
                    unit_eur=None if r[10] is None else int(r[10]),
                    is_empty_notice=bool(r[11]),
                    empty_notice_text=None if r[12] is None else str(r[12]),
                    check_status=str(r[13]),
                    check_notes=None if r[14] is None else str(r[14]),
                    footnotes=(
                        json.loads(r[15])
                        if isinstance(r[15], str)
                        else (dict(r[15]) if isinstance(r[15], Mapping) else {})
                    ),
                )
                for r in st_rows
            )
            sr_rows = cur.execute(
                """
                SELECT position, schedule, source_kind, source_plan_year, source_supplement,
                       document_sha256, row_order, row_key, printed_label, section,
                       is_total, page, source_line
                FROM published.haushalt_schedule_row
                WHERE release_id = %s AND ars = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id, release_obj.ars),
            ).fetchall()
            schedule_rows = tuple(
                PublishedScheduleRowMeta(
                    position=int(r[0]),
                    schedule=str(r[1]),
                    source_kind=str(r[2]),
                    source_plan_year=int(r[3]),
                    source_supplement=None if r[4] is None else int(r[4]),
                    document_sha256=str(r[5]).strip(),
                    row_order=int(r[6]),
                    row_key=str(r[7]),
                    printed_label=None if r[8] is None else str(r[8]),
                    section=None if r[9] is None else str(r[9]),
                    is_total=bool(r[10]),
                    page=None if r[11] is None else int(r[11]),
                    source_line=None if r[12] is None else int(r[12]),
                )
                for r in sr_rows
            )
            sa_rows = cur.execute(
                """
                SELECT position, schedule, row_key, printed_label, section, is_total,
                       column_meaning, basis, basis_inferred, fiscal_year, as_of_date,
                       maturity_year, maturity_open_ended, amount, unit, precision_eur,
                       source_kind, source_plan_year, source_supplement, document_sha256,
                       page, source_line, selected, footnote
                FROM published.haushalt_schedule_amount
                WHERE release_id = %s AND ars = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id, release_obj.ars),
            ).fetchall()
            schedule_amounts = tuple(
                PublishedScheduleAmountRow(
                    position=int(r[0]),
                    schedule=str(r[1]),
                    row_key=str(r[2]),
                    printed_label=None if r[3] is None else str(r[3]),
                    section=None if r[4] is None else str(r[4]),
                    is_total=bool(r[5]),
                    column_meaning=str(r[6]),
                    basis=None if r[7] is None else str(r[7]),
                    basis_inferred=bool(r[8]),
                    fiscal_year=None if r[9] is None else int(r[9]),
                    as_of_date=r[10],
                    maturity_year=None if r[11] is None else int(r[11]),
                    maturity_open_ended=bool(r[12]),
                    amount=_Decimal(r[13]),
                    unit=str(r[14]),
                    precision_eur=None if r[15] is None else int(r[15]),
                    source_kind=str(r[16]),
                    source_plan_year=int(r[17]),
                    source_supplement=None if r[18] is None else int(r[18]),
                    document_sha256=str(r[19]).strip(),
                    page=None if r[20] is None else int(r[20]),
                    source_line=None if r[21] is None else int(r[21]),
                    selected=bool(r[22]),
                    footnote=None if r[23] is None else str(r[23]),
                )
                for r in sa_rows
            )
            sc_rows = cur.execute(
                """
                SELECT position, schedule, check_kind, subject, fiscal_year, as_of_date,
                       status, expected_amount, observed_amount, diff_amount, tolerance,
                       unit, source_kind, source_plan_year, source_supplement,
                       document_sha256, page, source_line, other_schedule,
                       other_document_sha256, other_page, observed_basis, expected_basis,
                       note, note_en
                FROM published.haushalt_schedule_check
                WHERE release_id = %s AND ars = %s
                ORDER BY position ASC
                """,
                (release_obj.release_id, release_obj.ars),
            ).fetchall()
            schedule_checks = tuple(
                PublishedScheduleCheckRow(
                    position=int(r[0]),
                    schedule=str(r[1]),
                    check_kind=str(r[2]),
                    subject=str(r[3]),
                    fiscal_year=None if r[4] is None else int(r[4]),
                    as_of_date=r[5],
                    status=str(r[6]),
                    expected_amount=None if r[7] is None else _Decimal(r[7]),
                    observed_amount=None if r[8] is None else _Decimal(r[8]),
                    diff_amount=None if r[9] is None else _Decimal(r[9]),
                    tolerance=None if r[10] is None else _Decimal(r[10]),
                    unit=None if r[11] is None else str(r[11]),
                    source_kind=None if r[12] is None else str(r[12]),
                    source_plan_year=None if r[13] is None else int(r[13]),
                    source_supplement=None if r[14] is None else int(r[14]),
                    document_sha256=None if r[15] is None else str(r[15]).strip(),
                    page=None if r[16] is None else int(r[16]),
                    source_line=None if r[17] is None else int(r[17]),
                    other_schedule=None if r[18] is None else str(r[18]),
                    other_document_sha256=None if r[19] is None else str(r[19]).strip(),
                    other_page=None if r[20] is None else int(r[20]),
                    observed_basis=None if r[21] is None else str(r[21]),
                    expected_basis=None if r[22] is None else str(r[22]),
                    note=None if r[23] is None else str(r[23]),
                    note_en=None if r[24] is None else str(r[24]),
                )
                for r in sc_rows
            )

    return PublishedRelease(
        release=release_obj,
        documents=documents,
        units=units,
        amounts=amounts,
        profile=profile,
        accounts_checks=accounts_checks,
        dropped_items=dropped_items,
        supplement_overall=supplement_overall,
        tax_overview=tax_overview,
        tax_overview_corrections=tax_overview_corrections,
        income_checks=income_checks,
        flow_checks=flow_checks,
        investment_checks=investment_checks,
        result_checks=result_checks,
        supplement_checks=supplement_checks,
        caveat_checks=caveat_checks,
        lens_unit_checks=lens_unit_checks,
        cash_checks=cash_checks,
        accounts_column_checks=accounts_column_checks,
        schedule_tables=schedule_tables,
        schedule_rows=schedule_rows,
        schedule_amounts=schedule_amounts,
        schedule_checks=schedule_checks,
        topics=topics,
        question_slots=question_slots,
        topics_released=topics_released,
        extended_result_tables=extended_result_tables,
        extended_overall_result_tables=extended_overall_result_tables,
        table_row_headers=table_row_headers,
        published_unit_slugs=published_unit_slugs,
    )


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    profile: StateProfile,
    dataset_id: str = DATASET_ID,
) -> PublishedRelease:
    """Read one released budget snapshot from ``published.*``.

    Uses only ``SELECT`` statements against ``published.release``,
    ``published.haushalt_document``, ``published.haushalt_unit`` and
    ``published.haushalt_amount``, so it works under ``malenter_api``.

    Args:
        connection: Open ``psycopg`` connection.
        release: Release label (for example ``"2026-12-17.1"``) or ``"latest"``.
        profile: Statutory state budget profile attached to the snapshot.
        dataset_id: Dataset identifier in ``published.release`` (default ``"haushalt"``).

    Returns:
        A :class:`PublishedRelease` holding every row of that release.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
    """
    return _load_release_scoped(
        connection,
        release=release,
        profile=profile,
        dataset_id=dataset_id,
        include_units=True,
        include_amounts=True,
        include_tax_overview=True,
        include_income_checks=True,
        include_flow_checks=True,
        include_investment_checks=True,
        include_result_checks=True,
        include_supplement_checks=True,
        include_caveat_checks=True,
        include_lens_unit_checks=True,
        include_cash_checks=True,
        include_accounts_column_checks=True,
        include_schedules=True,
        include_topics=True,
        plan_year=None,
    )


def column_role(kind: str, fiscal_year: int | None, plan_year: int) -> str:
    """Map a table column's ``(kind, fiscal_year)`` to the contract's ``Role``.

    Args:
        kind: One of ``"result"``, ``"plan"``, ``"commitment"``, ``"carryover"``.
        fiscal_year: Year the column applies to, or ``None`` for commitments.
        plan_year: Budget year of the plan.

    Returns:
        One of ``"actual"``, ``"previous_plan"``, ``"plan"``, ``"planning"``,
        ``"commitment"``, ``"carryover"``.
    """
    if kind == "commitment":
        return "commitment"
    if kind == "carryover":
        return "carryover"
    if kind == "result":
        return "actual"
    if kind == "plan":
        if fiscal_year is None:
            msg = "Planned column is missing a fiscal_year"
            raise ValueError(msg)
        if fiscal_year < plan_year:
            return "previous_plan"
        if fiscal_year == plan_year:
            return "plan"
        return "planning"
    msg = f"Unsupported column kind {kind!r}"
    raise ValueError(msg)


def accounts_column_role(kind: str, fiscal_year: int | None, closing_year: int) -> str:
    """Map an annual accounts column's ``(kind, fiscal_year)`` to its contract ``Role``."""
    if kind == "result":
        return "actual"
    if kind == "plan":
        if fiscal_year is None:
            msg = "Updated plan column is missing a fiscal_year"
            raise ValueError(msg)
        return (
            "updated_plan"
            if fiscal_year == closing_year
            else column_role(kind, fiscal_year, closing_year)
        )
    if kind == "carryover":
        return "carryover"
    if kind == "commitment":
        return "commitment"
    msg = f"Unsupported annual accounts column kind {kind!r}"
    raise ValueError(msg)


def _resolve_release(
    source: PublishedRelease | psycopg.Connection[Any],
    release: str,
    *,
    profile: StateProfile | None = None,
    include_units: bool = True,
    include_amounts: bool = True,
    include_tax_overview: bool = False,
    include_income_checks: bool = False,
    include_flow_checks: bool = False,
    include_investment_checks: bool = False,
    include_result_checks: bool = False,
    include_supplement_checks: bool = False,
    include_caveat_checks: bool = False,
    include_lens_unit_checks: bool = False,
    include_cash_checks: bool = False,
    include_accounts_column_checks: bool = False,
    include_topics: bool = False,
    plan_year: int | None = None,
) -> PublishedRelease:
    if isinstance(source, PublishedRelease):
        return source
    if profile is None:
        msg = "profile is required when reading a release from a database connection"
        raise ValueError(msg)
    return _load_release_scoped(
        source,
        release=release,
        profile=profile,
        include_units=include_units,
        include_amounts=include_amounts,
        include_tax_overview=include_tax_overview,
        include_income_checks=include_income_checks,
        include_flow_checks=include_flow_checks,
        include_investment_checks=include_investment_checks,
        include_result_checks=include_result_checks,
        include_supplement_checks=include_supplement_checks,
        include_caveat_checks=include_caveat_checks,
        include_lens_unit_checks=include_lens_unit_checks,
        include_cash_checks=include_cash_checks,
        include_accounts_column_checks=include_accounts_column_checks,
        include_topics=include_topics,
        plan_year=plan_year,
    )


def _format_datetime(value: datetime | str) -> str:
    return format_iso_utc(value)


def _release_dict(rel: ReleaseRow) -> dict[str, Any]:
    return release_dict(rel)


def _area_dict(rel: ReleaseRow) -> dict[str, Any]:
    return area_dict(rel.ars, rel.area_name)


@dataclass(frozen=True)
class _TableLayoutInfo:
    """Table-level form-layout facts shared between unit tables and amend corrections."""

    extended_partial: frozenset[tuple[int, str, int]] = frozenset()
    extended_overall: frozenset[tuple[int, str, int]] = frozenset()
    row_headers: Mapping[tuple[int, str, str, int, int], tuple[str, tuple[str, ...]]] = field(
        default_factory=dict
    )
    published_unit_slugs: frozenset[tuple[int, str]] | None = None


def _table_layout_info(data: PublishedRelease) -> _TableLayoutInfo:
    """Detect partial 27-row and overall 25-row result layouts and row headers across ``data``."""
    rows_by_table: dict[tuple[int, str, int], set[int]] = defaultdict(set)
    headers: dict[tuple[int, str, str, int, int], tuple[str, tuple[str, ...]]] = dict(
        data.table_row_headers
    )
    for row in data.amounts:
        if row.item_no is None and row.row_no is not None:
            if row.statement == "result":
                rows_by_table[(row.plan_year, row.unit_slug, row.part)].add(row.row_no)
            hkey = (row.plan_year, row.unit_slug, row.statement, row.part, row.row_no)
            if hkey not in headers:
                headers[hkey] = (row.label, tuple(row.account_groups))
    for drow in data.dropped_items:
        if drow.item_no is None:
            if drow.statement == "result":
                rows_by_table[(drow.plan_year, drow.unit_slug, drow.part)].add(drow.row_no)
            hkey = (drow.plan_year, drow.unit_slug, drow.statement, drow.part, drow.row_no)
            if hkey not in headers:
                headers[hkey] = (drow.label, tuple(drow.account_groups))
    detected_partial = {
        key
        for key, row_nos in rows_by_table.items()
        if data.profile.is_extended_partial_result(row_nos)
    }
    detected_overall = {
        key
        for key, row_nos in rows_by_table.items()
        if data.profile.has_extended_overall_result_closing(row_nos)
    }
    pub_slugs: frozenset[tuple[int, str]] | None = (
        frozenset((u.plan_year, u.slug) for u in data.units)
        if data.units
        else data.published_unit_slugs
    )
    return _TableLayoutInfo(
        extended_partial=frozenset(detected_partial | data.extended_result_tables),
        extended_overall=frozenset(detected_overall | data.extended_overall_result_tables),
        row_headers=headers,
        published_unit_slugs=pub_slugs,
    )


def _table_uses_overall_form(unit_level: str) -> bool:
    """Return whether tables of ``unit_level`` use the Muster 1/2 overall model form.

    Instance ``root_levels`` (such as ``Gesamtbudget``) set ``is_whole_budget``
    but print partial 26/27-row tables, so form selection checks only the
    statutory overall levels (``Gesamthaushalt``, ``Jahresabschluss``).
    """
    return unit_level in _DEFAULT_WHOLE_BUDGET_LEVELS


def correction_figure_kind(
    doc_kind: str,
    column_kind: str | None,
    fiscal_year: int | None,
    plan_year: int | None,
) -> str | None:
    """Return canonical ``FigureKind`` for a ``Correction`` from doc kind and column kind."""
    if column_kind is None:
        return None
    if column_kind == "result":
        role = "actual"
    elif column_kind == "commitment":
        role = "commitment"
    elif column_kind == "plan":
        if doc_kind == "annual_accounts":
            role = "updated_plan"
        elif plan_year is not None and fiscal_year is not None and fiscal_year > plan_year:
            role = "planning"
        else:
            role = "plan"
    else:
        return None
    return figure_kind_for_column(doc_kind, role)


def _correction_dict(
    corr: CorrectionRow,
    *,
    profile: StateProfile,
    doc_kind: str = "budget_plan",
    plan_year: int | None = None,
    layout: _TableLayoutInfo | None = None,
) -> dict[str, Any]:
    corr_block: str | None = None
    corr_total: bool | None = None
    if corr.kind == "amend" and corr.row_no is not None:
        is_overall = _table_uses_overall_form(corr.unit_level)
        if corr.statement == "result" and not is_overall:
            if (
                layout is not None
                and plan_year is not None
                and (plan_year, corr.unit_slug, corr.part) in layout.extended_partial
            ):
                is_extended = True
            else:
                is_extended = corr.row_no == profile.partial_result_27.last_row
        elif corr.statement == "result" and is_overall:
            if (
                layout is not None
                and plan_year is not None
                and (plan_year, corr.unit_slug, corr.part) in layout.extended_overall
            ):
                is_extended = True
            else:
                is_extended = corr.row_no == profile.overall_result.extended_closing_last_row
        else:
            is_extended = False
        header_label = corr.label or ""
        header_groups: tuple[str, ...] = ()
        if layout is not None and plan_year is not None:
            hdr = layout.row_headers.get(
                (plan_year, corr.unit_slug, corr.statement, corr.part, corr.row_no)
            )
            if hdr is not None:
                header_label, header_groups = hdr
        spec = profile.require_row_spec(
            corr.statement,
            corr.row_no,
            overall=is_overall,
            extended=is_extended,
            label=header_label,
            account_groups=header_groups,
            item=corr.item_no,
        )
        corr_block = spec.block
        corr_total = spec.is_total
    published_printed_slug = corr.printed_unit_slug
    if (
        published_printed_slug is not None
        and plan_year is not None
        and layout is not None
        and layout.published_unit_slugs is not None
        and (plan_year, published_printed_slug) not in layout.published_unit_slugs
    ):
        published_printed_slug = None
    out: dict[str, Any] = {
        "kind": corr.kind,
        "unit": {
            "slug": corr.unit_slug,
            "level": corr.unit_level,
            "key": corr.unit_key,
            "name": corr.unit_name,
            "is_whole_budget": corr.unit_is_whole_budget
            or corr.unit_level in _DEFAULT_WHOLE_BUDGET_LEVELS,
        },
        "statement": corr.statement,
        "part": corr.part,
        "page": corr.page,
        "printed_unit": (
            {
                "slug": published_printed_slug,
                "level": corr.printed_level,
                "key": corr.printed_key,
                "code": corr.printed_code,
                "name": corr.printed_name,
            }
            if corr.kind == "refile"
            else None
        ),
        "row": corr.row_no,
        "block": corr_block,
        "total": corr_total,
        "item": corr.item_no,
        "label": corr.label,
        "column": corr.column_no,
        "fiscal_year": corr.fiscal_year,
        "column_kind": corr.column_kind,
        "figure_kind": (
            correction_figure_kind(doc_kind, corr.column_kind, corr.fiscal_year, plan_year)
            if corr.kind == "amend"
            else None
        ),
        "printed_eur": corr.printed_eur,
        "corrected_eur": corr.corrected_eur,
        "note": corr.note,
    }
    if corr.source_line is not None:
        out["source_line"] = corr.source_line
    if corr.note_en is not None:
        out["note_en"] = corr.note_en
    if corr.group_id is not None:
        out["group_id"] = corr.group_id
    if corr.group_title is not None:
        out["group_title"] = corr.group_title
    if corr.group_title_en is not None:
        out["group_title_en"] = corr.group_title_en
    if corr.group_reason is not None:
        out["group_reason"] = corr.group_reason
    if corr.group_reason_en is not None:
        out["group_reason_en"] = corr.group_reason_en
    if corr.kind == "zero_table":
        out["printed_pages"] = list(corr.printed_pages)
        out["evidence_pages"] = list(corr.evidence_pages)
        out["printed_source"] = corr.printed_source
        out["printed_totals"] = [dict(item) for item in corr.printed_totals]
    return out


def _held_back_dict(held: HeldBackRow) -> dict[str, Any]:
    out: dict[str, Any] = {
        "unit": {
            "slug": held.unit_slug,
            "level": held.level,
            "key": held.key,
            "name": held.unit_name,
        },
        "statement": held.statement,
        "part": held.part,
        "reason": held.reason,
    }
    if held.note_en is not None:
        out["note_en"] = held.note_en
    return out


def _format_date(value: date | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    cleaned = str(value).strip()
    return cleaned[:10] if cleaned else None


def _document_dict(
    doc: DocumentRow,
    *,
    profile: StateProfile,
    layout: _TableLayoutInfo | None = None,
    include_page_diagnostics: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "plan_year": doc.plan_year,
        "kind": doc.kind,
        "title": doc.title,
        "official_url": doc.official_url,
        "sha256": doc.sha256,
        "pages": doc.pages,
        "fetched_at": _format_datetime(doc.fetched_at),
        "tables": doc.tables,
        "held_back": doc.held_back,
        "held_back_tables": [_held_back_dict(held) for held in doc.held_back_tables],
        "corrections": [
            _correction_dict(
                corr, profile=profile, doc_kind=doc.kind, plan_year=doc.plan_year, layout=layout
            )
            for corr in doc.corrections
        ],
    }
    if doc.supplement is not None:
        out["supplement"] = doc.supplement
    if doc.source_date is not None:
        out["source_date"] = _format_date(doc.source_date)
    if doc.source_lines is not None:
        out["source_lines"] = doc.source_lines
    if include_page_diagnostics:
        if doc.tax_overview_unreadable:
            out["tax_overview_unreadable"] = [dict(item) for item in doc.tax_overview_unreadable]
        if doc.schedules_unreadable:
            out["schedules_unreadable"] = [dict(item) for item in doc.schedules_unreadable]
        if doc.skipped_pages:
            out["skipped_pages"] = [dict(item) for item in doc.skipped_pages]
        if doc.outlined_pages:
            out["outlined_pages"] = list(doc.outlined_pages)
    return out


CASH_CHECK_REFREEZE_HINT = (
    "This release predates published.haushalt_cash_check. "
    "Re-run `just budget-release` and `just budget-freeze` before freezing or building."
)
ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT = (
    "This release predates published.haushalt_accounts_column_check. "
    "Re-run `just budget-release` and `just budget-freeze` before freezing or building."
)


def _cash_check_for_doc(
    data: PublishedRelease,
    sha256: str,
    *,
    plan_year: int | None = None,
) -> CashCheckRow | None:
    if plan_year is not None:
        exact = next(
            (
                chk
                for chk in data.cash_checks
                if chk.sha256 == sha256 and chk.plan_year == plan_year
            ),
            None,
        )
        if exact is not None:
            return exact
    return next((chk for chk in data.cash_checks if chk.sha256 == sha256), None)


def require_statement_checks(data: PublishedRelease) -> None:
    """Abort freezing when a release predates cash or annual-accounts column checks."""
    cash_by_key = {(chk.plan_year, chk.sha256) for chk in data.cash_checks}
    missing_cash = [
        doc
        for doc in data.documents
        if doc.kind in ("budget_plan", "annual_accounts")
        and (doc.plan_year, doc.sha256) not in cash_by_key
    ]
    if missing_cash:
        raise ProblemError(
            code="missing_cash_check",
            title="Cash checks missing",
            detail=CASH_CHECK_REFREEZE_HINT,
            status=500,
        )
    acc_years = {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"}
    if acc_years:
        checked_years = {chk.fiscal_year for chk in data.accounts_column_checks}
        if not acc_years.issubset(checked_years):
            raise ProblemError(
                code="missing_accounts_column_check",
                title="Annual accounts column checks missing",
                detail=ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT,
                status=500,
            )


def _supplement_ref_dict(doc: DocumentRow) -> dict[str, Any]:
    if doc.supplement is None:
        msg = f"Expected supplementary budget document with non-null supplement, got {doc.sha256}"
        raise ValueError(msg)
    out: dict[str, Any] = {
        "number": doc.supplement,
        "title": doc.title,
        "official_url": doc.official_url,
        "sha256": doc.sha256,
        "pages": doc.pages,
        "source_date": _format_date(doc.source_date),
    }
    if doc.source_lines is not None:
        out["source_lines"] = doc.source_lines
    return out


def _unit_ref_dict(unit: UnitRow) -> dict[str, Any]:
    out: dict[str, Any] = {
        "slug": unit.slug,
        "level": unit.level,
        "key": unit.key,
        "code": unit.code,
        "name": unit.name,
        "is_whole_budget": unit.is_whole_budget or unit.level in _DEFAULT_WHOLE_BUDGET_LEVELS,
    }
    if unit.moved_to_year is not None and unit.moved_to_key is not None:
        out["moved_to"] = {"year": unit.moved_to_year, "key": unit.moved_to_key}
    if unit.building_for_slug is not None:
        out["building_for"] = unit.building_for_slug
    return out


def _node_ref_dict(*, node_id: str, kind: str, label: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": kind,
        "label": label,
    }


def _require_area(data: PublishedRelease, ars: str) -> None:
    if ars != data.release.ars:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"No budget is released for municipality {ars!r}.",
            allowed=(data.release.ars,),
        )


def _available_plan_years(data: PublishedRelease) -> tuple[int, ...]:
    years = {
        doc.plan_year
        for doc in data.documents
        if doc.kind != "annual_accounts" and doc.supplement is None
    }
    return tuple(sorted(years, reverse=True))


def _available_accounts_years(data: PublishedRelease) -> tuple[int, ...]:
    years = {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"}
    return tuple(sorted(years, reverse=True))


def _require_accounts_year(data: PublishedRelease, fiscal_year: int) -> None:
    years = _available_accounts_years(data)
    if fiscal_year not in years:
        raise ProblemError(
            code="unknown_accounts_year",
            title="Unknown fiscal year",
            detail=f"No annual accounts of {fiscal_year} are released for this municipality.",
            allowed=tuple(str(year) for year in years),
        )


def _require_plan_year(data: PublishedRelease, plan_year: int) -> None:
    years = _available_plan_years(data)
    if plan_year not in years:
        raise ProblemError(
            code="unknown_plan_year",
            title="Unknown plan year",
            detail=f"No plan of {plan_year} is released for this municipality.",
            allowed=tuple(str(year) for year in years),
        )


def _area_node_id(area_code: str) -> str:
    return f"area-{area_code.lower()}"


def _group_node_id(group_code: str) -> str:
    return f"group-{'-'.join(part.lower() for part in group_code.split('.'))}"


def _extract_table_columns(rows: Sequence[AmountRow], plan_year: int) -> tuple[_ColumnSpec, ...]:
    by_col: dict[int, tuple[str, int | None]] = {}
    for row in rows:
        existing = by_col.get(row.column_no)
        pair = (row.kind, row.fiscal_year)
        if existing is None:
            by_col[row.column_no] = pair
        elif existing != pair:
            msg = (
                f"Inconsistent column {row.column_no} metadata in table "
                f"{row.unit_slug}/{row.statement}/{row.part}: {existing} vs {pair}"
            )
            raise ValueError(msg)
    return tuple(
        _ColumnSpec(
            column_no=col_no,
            kind=kind,
            fiscal_year=fiscal_year,
            role=column_role(kind, fiscal_year, plan_year),
        )
        for col_no, (kind, fiscal_year) in sorted(by_col.items())
    )


def _sum_optional(values: Sequence[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def _extract_unit_statement_figures(
    first_rows: Sequence[AmountRow],
    plan_year: int,
    row_fields: Sequence[tuple[str, int]],
    *,
    include_commitment: bool,
    supplemental: Mapping[int, tuple[str, Mapping[tuple[str, int | None], int]]] | None = None,
) -> tuple[_StatementFigures, ...]:
    columns = _extract_table_columns(first_rows, plan_year)
    wanted_rows = {row_no for _name, row_no in row_fields}
    summary_amounts: dict[tuple[int, int], int] = {}
    summary_rows: dict[tuple[int, int], AmountRow] = {}
    for row in first_rows:
        if row.item_no is not None:
            continue
        if row.row_no is not None and row.row_no in wanted_rows:
            summary_amounts[(row.row_no, row.column_no)] = row.amount_eur
            summary_rows[(row.row_no, row.column_no)] = row

    if supplemental:
        for col in columns:
            col_key = (col.kind, col.fiscal_year)
            for _field_name, row_no in row_fields:
                if (row_no, col.column_no) in summary_amounts:
                    continue
                supp_entry = supplemental.get(row_no)
                if supp_entry is None:
                    continue
                val = supp_entry[1].get(col_key)
                if val is not None:
                    summary_amounts[(row_no, col.column_no)] = val

    figures: list[_StatementFigures] = []
    for col in columns:
        if not include_commitment and col.fiscal_year is None:
            continue
        changed_rows = [
            summary_rows[(row_no, col.column_no)]
            for _field_name, row_no in row_fields
            if (row_no, col.column_no) in summary_rows
            and summary_rows[(row_no, col.column_no)].supplement is not None
        ]
        replaced: dict[str, Any] | None = None
        if changed_rows:
            top_row = max(changed_rows, key=lambda r: int(r.supplement or 0))
            all_orig_pages = all(r.replaced_page is not None for r in changed_rows)
            orig_pages = {r.replaced_page for r in changed_rows if r.replaced_page is not None}
            any_derived = any(r.supplement_derived is not None for r in changed_rows)
            all_supp_pages = all(r.page is not None for r in changed_rows)
            supp_pages = {
                r.page for r in changed_rows if r.page is not None and r.supplement_derived is None
            }
            rep_dict: dict[str, Any] = {}
            for field_name, row_no in row_fields:
                src_row = summary_rows.get((row_no, col.column_no))
                if src_row is not None and src_row.supplement is not None:
                    rep_dict[field_name] = src_row.replaced_amount_eur
                else:
                    rep_dict[field_name] = summary_amounts.get((row_no, col.column_no))
            if top_row.replaced_document_sha256 is not None and top_row.supplement is not None:
                rep_dict["document_sha256"] = top_row.replaced_document_sha256
                rep_dict["page"] = min(orig_pages) if all_orig_pages and orig_pages else None
                rep_dict["supplement"] = top_row.supplement
                rep_dict["supplement_document_sha256"] = top_row.document_sha256
                rep_dict["supplement_page"] = (
                    min(supp_pages) if not any_derived and all_supp_pages and supp_pages else None
                )
                if any_derived:
                    rep_dict["derived"] = True
                replaced = rep_dict
        figures.append(
            _StatementFigures(
                fiscal_year=col.fiscal_year,
                role=col.role,
                values=tuple(
                    (field_name, summary_amounts.get((row_no, col.column_no)))
                    for field_name, row_no in row_fields
                ),
                replaced=replaced,
            )
        )
    return tuple(figures)


def _sum_statement_figures(
    figure_lists: Sequence[Sequence[_StatementFigures]],
    column_keys: Sequence[tuple[int | None, str]],
    field_names: Sequence[str],
) -> tuple[_StatementFigures, ...]:
    if not figure_lists or not column_keys:
        return ()

    indexed: list[dict[tuple[int | None, str], _StatementFigures]] = [
        {(entry.fiscal_year, entry.role): entry for entry in entries}
        for entries in figure_lists
        if entries
    ]
    if not indexed:
        return ()

    summed: list[_StatementFigures] = []
    for fiscal_year, role in column_keys:
        key = (fiscal_year, role)
        matching = [table[key] for table in indexed if key in table]
        if not matching:
            continue

        cur_values = tuple(
            (field, _sum_optional([entry.get(field) for entry in matching]))
            for field in field_names
        )
        changed = [entry for entry in matching if entry.replaced is not None]
        replaced: dict[str, Any] | None = None
        if changed:
            orig_values: dict[str, int | None] = {
                field: _sum_optional(
                    [
                        (
                            entry.replaced.get(field)
                            if entry.replaced is not None
                            else entry.get(field)
                        )
                        for entry in matching
                    ]
                )
                for field in field_names
            }
            if any(orig_values[field] != cur_val for field, cur_val in cur_values):
                reps = [entry.replaced for entry in changed if entry.replaced is not None]
                top_rep = max(reps, key=lambda r: int(r["supplement"]))
                orig_pages = {r["page"] for r in reps if r.get("page") is not None}
                supp_pages = {
                    r["supplement_page"] for r in reps if r.get("supplement_page") is not None
                }
                single_source = len(matching) == 1 and len(reps) == 1
                any_derived = any(r.get("derived") is True for r in reps)
                replaced = {
                    **orig_values,
                    "document_sha256": str(top_rep["document_sha256"]),
                    "page": next(iter(orig_pages))
                    if single_source and len(orig_pages) == 1
                    else None,
                    "supplement": int(top_rep["supplement"]),
                    "supplement_document_sha256": str(top_rep["supplement_document_sha256"]),
                    "supplement_page": (
                        next(iter(supp_pages))
                        if not any_derived and single_source and len(supp_pages) == 1
                        else None
                    ),
                }
                if any_derived:
                    replaced["derived"] = True

        summed.append(
            _StatementFigures(
                fiscal_year=fiscal_year,
                role=role,
                values=cur_values,
                replaced=replaced,
            )
        )
    return tuple(summed)


def _collect_statement_columns(
    table_columns: Sequence[Sequence[_ColumnSpec]],
    *,
    by_key_max: bool,
) -> tuple[_ColumnSpec, ...]:
    """Collect plan-wide columns across tables in printed order.

    Args:
        table_columns: One sequence of extracted table columns per unit table.
        by_key_max: When ``False`` (result plan), preserve the contract's
            existing first-seen-by-``column_no`` rule so result-plan answers
            stay byte-for-byte identical even on shifted layouts. When ``True``
            (financial plan), key by ``(fiscal_year, role)`` keeping each key's
            widest printed ``column_no`` so commitment columns keep their place
            when some units omit them.
    """
    if not by_key_max:
        by_no: dict[int, _ColumnSpec] = {}
        for columns in table_columns:
            for col in columns:
                if col.column_no not in by_no:
                    by_no[col.column_no] = col
        return tuple(by_no[col_no] for col_no in sorted(by_no))

    by_key: dict[tuple[int | None, str], _ColumnSpec] = {}
    for columns in table_columns:
        for col in columns:
            col_key = (col.fiscal_year, col.role)
            existing = by_key.get(col_key)
            if existing is None or col.column_no > existing.column_no:
                by_key[col_key] = col
    return tuple(
        sorted(
            by_key.values(),
            key=lambda col: (
                col.column_no,
                1 if col.fiscal_year is None else 0,
                col.fiscal_year or 0,
                col.role,
            ),
        )
    )


def _unique_column_keys(
    columns: Sequence[_ColumnSpec],
    *,
    include_commitment: bool,
) -> tuple[tuple[int | None, str], ...]:
    seen: set[tuple[int | None, str]] = set()
    ordered: list[tuple[int | None, str]] = []
    for col in columns:
        if not include_commitment and col.fiscal_year is None:
            continue
        key = (col.fiscal_year, col.role)
        if key not in seen:
            seen.add(key)
            ordered.append(key)
    return tuple(ordered)


def compute_financial_leaves(
    unit_parent_by_slug: Mapping[str, str | None],
    own_financial_slugs: Collection[str],
) -> frozenset[str]:
    """Identify financial leaf units: units with an own financial table and no financial descendant.

    Single shared definition used by both ``_build_plan_context`` (figure attachment)
    and ``haushalt.caveats`` (measure impact scoping) so the two can never drift.
    """
    own_set = frozenset(own_financial_slugs)
    children_map: dict[str | None, list[str]] = defaultdict(list)
    for slug, parent_slug in unit_parent_by_slug.items():
        children_map[parent_slug].append(slug)

    memo: dict[str, bool] = {}
    leaves: set[str] = set()

    def _visit(slug: str, visiting: set[str]) -> bool:
        if slug in memo:
            return memo[slug]
        if slug in visiting:
            return slug in own_set
        visiting.add(slug)
        child_has = False
        for child_slug in children_map.get(slug, ()):
            if _visit(child_slug, visiting):
                child_has = True
        visiting.remove(slug)
        has_own = slug in own_set
        if has_own and not child_has:
            leaves.add(slug)
        result = has_own or child_has
        memo[slug] = result
        return result

    for slug in sorted(unit_parent_by_slug):
        _visit(slug, set())
    for slug in own_set:
        if slug not in unit_parent_by_slug:
            leaves.add(slug)
    return frozenset(leaves)


def extra_financial_leaves_by_node(
    nodes: Sequence[Mapping[str, Any]],
    *,
    unit_parent_by_slug: Mapping[str, str | None],
    unit_code_by_slug: Mapping[str, str | None],
    children_slugs_by_parent: Mapping[str | None, Sequence[str]],
    financial_leaves: Collection[str],
    profile: StateProfile,
) -> dict[str, list[str]]:
    """Map off-tree plan financial leaves to their deepest host node in ``nodes``.

    In the ``department`` lens every unit is already a node so this returns ``{}``.
    In the ``task`` lens, an off-tree plan financial leaf is attributed first to
    its nearest ancestor unit that is already a unit node in ``nodes`` (so a
    branch unit whose child carries the sole financial plan answers the exact
    same financial figures and kinds in both lenses without double counting).
    Otherwise it falls back to its framework group/area, or — when codeless —
    to the lowest common non-unit ancestor of its task-lens descendants (then
    ``unassigned`` or ``root``).
    """
    present_slugs = {
        str(node["unit"]["slug"])
        for node in nodes
        if node["kind"] == "unit" and node["unit"] is not None
    }
    off_tree = [slug for slug in sorted(financial_leaves) if slug not in present_slugs]
    if not off_tree:
        return {}

    nodes_by_id: dict[str, Mapping[str, Any]] = {str(node["id"]): node for node in nodes}
    unit_node_id_by_slug: dict[str, str] = {
        str(node["unit"]["slug"]): str(node["id"])
        for node in nodes
        if node["kind"] == "unit" and node["unit"] is not None
    }

    def _ancestors_from_root(node_id: str) -> list[str]:
        chain: list[str] = []
        current: str | None = node_id
        while current is not None:
            chain.append(current)
            parent = nodes_by_id[current]["parent"]
            current = None if parent is None else str(parent)
        chain.reverse()
        return chain

    def _lca_above_units(node_ids: Sequence[str]) -> str:
        chains = [_ancestors_from_root(nid) for nid in node_ids]
        lca = ROOT_NODE_ID
        for level_ids in zip(*chains, strict=False):
            if len(set(level_ids)) == 1:
                lca = level_ids[0]
            else:
                break
        while nodes_by_id[lca]["kind"] == "unit":
            parent = nodes_by_id[lca]["parent"]
            if parent is None:
                return ROOT_NODE_ID
            lca = str(parent)
        return lca

    def _descendant_task_nodes(unit_slug: str) -> list[str]:
        found: list[str] = []
        stack = list(children_slugs_by_parent.get(unit_slug, ()))
        while stack:
            cur = stack.pop()
            node_id = unit_node_id_by_slug.get(cur)
            if node_id is not None:
                found.append(node_id)
            stack.extend(children_slugs_by_parent.get(cur, ()))
        return found

    def _nearest_present_ancestor_unit(unit_slug: str) -> str | None:
        cur = unit_parent_by_slug.get(unit_slug)
        seen: set[str] = {unit_slug}
        while cur is not None and cur not in seen:
            seen.add(cur)
            node_id = unit_node_id_by_slug.get(cur)
            if node_id is not None:
                return node_id
            cur = unit_parent_by_slug.get(cur)
        return None

    extra_by_node: dict[str, list[str]] = defaultdict(list)
    for slug in off_tree:
        ancestor_host = _nearest_present_ancestor_unit(slug)
        if ancestor_host is not None:
            extra_by_node[ancestor_host].append(slug)
            continue
        parsed = profile.parse_framework_code(
            unit_code_by_slug.get(slug), unit=slug, allow_area_range=True
        )
        if parsed is not None:
            area_code, group_code = parsed
            if group_code is not None and _group_node_id(group_code) in nodes_by_id:
                host = _group_node_id(group_code)
            elif _area_node_id(area_code) in nodes_by_id:
                host = _area_node_id(area_code)
            else:
                host = ROOT_NODE_ID
        else:
            desc_nodes = _descendant_task_nodes(slug)
            if desc_nodes:
                host = _lca_above_units(desc_nodes)
            elif UNASSIGNED_NODE_ID in nodes_by_id:
                host = UNASSIGNED_NODE_ID
            else:
                host = ROOT_NODE_ID
        extra_by_node[host].append(slug)

    return dict(extra_by_node)


def _extra_financial_leaves_by_node(
    nodes: Sequence[Mapping[str, Any]],
    ctx: _PlanContext,
    *,
    profile: StateProfile,
) -> dict[str, list[str]]:
    """Map off-tree plan financial leaves to their deepest host node in ``nodes``."""
    return extra_financial_leaves_by_node(
        nodes,
        unit_parent_by_slug={slug: u.parent_slug for slug, u in ctx.units_by_slug.items()},
        unit_code_by_slug={slug: u.code for slug, u in ctx.units_by_slug.items()},
        children_slugs_by_parent={
            parent: tuple(child.slug for child in children)
            for parent, children in ctx.children_by_parent.items()
        },
        financial_leaves=ctx.financial_leaves,
        profile=profile,
    )


def _index_overall_rows(
    data: PublishedRelease,
    plan_year: int,
    units_by_slug: Mapping[str, UnitRow],
    amounts_by_unit: Mapping[str, tuple[AmountRow, ...]],
) -> tuple[
    dict[tuple[str, tuple[int | None, str]], dict[int, tuple[int, str, int | None, int | None]]],
    dict[
        tuple[str, int, str, tuple[int | None, str]], dict[int, tuple[int, int | None, int | None]]
    ],
]:
    """Index original and supplementary overall-plan printed rows for whole-budget verification."""
    orig_rows: dict[
        tuple[str, tuple[int | None, str]], dict[int, tuple[int, str, int | None, int | None]]
    ] = defaultdict(dict)
    supp_rows: dict[
        tuple[str, int, str, tuple[int | None, str]], dict[int, tuple[int, int | None, int | None]]
    ] = defaultdict(dict)

    ars = data.release.ars
    for ov_row in data.supplement_overall:
        if ov_row.ars != ars or ov_row.plan_year != plan_year:
            continue
        if ov_row.page is None and ov_row.source_line is None:
            continue
        role = column_role(ov_row.kind, ov_row.fiscal_year, plan_year)
        fy = None if ov_row.kind == "commitment" else ov_row.fiscal_year
        col_key = (fy, role)
        supp_rows[(ov_row.statement, ov_row.supplement, ov_row.document_sha256, col_key)][
            ov_row.row_no
        ] = (ov_row.amount_eur, ov_row.page, ov_row.source_line)

    for slug, unit in units_by_slug.items():
        if unit.level != OVERALL_PLAN_UNIT.level:
            continue
        by_stmt_part: dict[str, dict[int, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
        for row in amounts_by_unit.get(slug, ()):
            if row.item_no is None:
                by_stmt_part[row.statement][row.part].append(row)
        for stmt, parts in by_stmt_part.items():
            first_part = min(parts)
            for row in parts[first_part]:
                role = column_role(row.kind, row.fiscal_year, plan_year)
                fy = None if row.kind == "commitment" else row.fiscal_year
                col_key = (fy, role)
                if row.row_no is None:
                    continue
                if row.supplement is not None:
                    if (
                        row.replaced_amount_eur is not None
                        and row.replaced_document_sha256 is not None
                        and (row.replaced_page is not None or row.replaced_source_line is not None)
                    ):
                        orig_rows[(stmt, col_key)][row.row_no] = (
                            row.replaced_amount_eur,
                            row.replaced_document_sha256,
                            row.replaced_page,
                            row.replaced_source_line,
                        )
                elif row.page is not None or row.source_line is not None:
                    orig_rows[(stmt, col_key)][row.row_no] = (
                        row.amount_eur,
                        row.document_sha256,
                        row.page,
                        row.source_line,
                    )

    return dict(orig_rows), dict(supp_rows)


def _apply_overall_provenance(
    figures: Sequence[_StatementFigures],
    *,
    statement: str,
    row_fields: Sequence[tuple[str, int]],
    overall_orig_rows: Mapping[
        tuple[str, tuple[int | None, str]], Mapping[int, tuple[int, str, int | None, int | None]]
    ],
    overall_supp_rows: Mapping[
        tuple[str, int, str, tuple[int | None, str]],
        Mapping[int, tuple[int, int | None, int | None]],
    ],
) -> tuple[_StatementFigures, ...]:
    """Verify whole-budget totals field by field against printed overall-plan rows.

    When every changed figure in a supplemented column matches the corresponding
    printed row of the supplement's overall plan, clears ``derived`` and sets
    ``supplement_page`` / ``supplement_source_line`` to the first evidence among
    those changed rows; otherwise marks ``derived: True`` and clears supplement
    evidence. Sets ``page`` / ``source_line`` by the same field-by-field check
    against the original plan's own overall table.
    """
    verified: list[_StatementFigures] = []
    for entry in figures:
        if entry.replaced is None:
            verified.append(entry)
            continue

        cur_map = dict(entry.values)
        rep = dict(entry.replaced)
        changed_fields = [
            (field_name, row_no)
            for field_name, row_no in row_fields
            if rep.get(field_name) != cur_map.get(field_name)
        ]
        if not changed_fields:
            verified.append(entry)
            continue

        col_key = (entry.fiscal_year, entry.role)
        top_supp = int(rep["supplement"])
        top_supp_sha = str(rep["supplement_document_sha256"])
        supp_map = overall_supp_rows.get((statement, top_supp, top_supp_sha, col_key), {})

        supp_pages: list[int] = []
        supp_lines: list[int] = []
        supp_all_match = True
        for field_name, row_no in changed_fields:
            cur_val = cur_map.get(field_name)
            printed = supp_map.get(row_no)
            if cur_val is None or printed is None or printed[0] != cur_val:
                supp_all_match = False
                break
            if printed[1] is not None:
                supp_pages.append(printed[1])
            if printed[2] is not None:
                supp_lines.append(printed[2])

        if supp_all_match and (supp_pages or supp_lines):
            rep["supplement_page"] = min(supp_pages) if supp_pages else None
            if supp_lines:
                rep["supplement_source_line"] = min(supp_lines)
            else:
                rep.pop("supplement_source_line", None)
            rep.pop("derived", None)
        else:
            rep["supplement_page"] = None
            rep.pop("supplement_source_line", None)
            rep["derived"] = True

        orig_sha = str(rep["document_sha256"])
        orig_map = overall_orig_rows.get((statement, col_key), {})
        orig_pages: list[int] = []
        orig_lines: list[int] = []
        orig_all_match = True
        for field_name, row_no in changed_fields:
            orig_val = rep.get(field_name)
            printed_orig = orig_map.get(row_no)
            if (
                orig_val is None
                or printed_orig is None
                or printed_orig[0] != orig_val
                or printed_orig[1] != orig_sha
            ):
                orig_all_match = False
                break
            if printed_orig[2] is not None:
                orig_pages.append(printed_orig[2])
            if printed_orig[3] is not None:
                orig_lines.append(printed_orig[3])

        rep["page"] = min(orig_pages) if orig_all_match and orig_pages else None
        if orig_all_match and orig_lines:
            rep["source_line"] = min(orig_lines)
        else:
            rep.pop("source_line", None)

        verified.append(
            _StatementFigures(
                fiscal_year=entry.fiscal_year,
                role=entry.role,
                values=entry.values,
                replaced=rep,
            )
        )
    return tuple(verified)


def _is_whole_budget_node(node: Mapping[str, Any]) -> bool:
    """Return whether a lens node represents the whole budget (single rule via ``is_whole_budget``)."""
    if "is_whole_budget" in node:
        return bool(node["is_whole_budget"])
    unit = node.get("unit")
    return str(node["id"]) == ROOT_NODE_ID or (
        node.get("kind") == "unit"
        and isinstance(unit, Mapping)
        and (bool(unit.get("is_whole_budget")) or unit.get("level") in _DEFAULT_WHOLE_BUDGET_LEVELS)
    )


def _apply_overall_kinds_provenance(
    nodes: Sequence[Mapping[str, Any]],
    ctx: _PlanContext,
    *,
    statement: str,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    """Verify each changed whole-budget kind row against the printed overall plan (Req 10).

    Applies to both the lens root and any overall-plan unit node (``Gesamthaushalt``).
    Each kind row is checked on its own against its corresponding row in the supplement's
    overall plan (``published.haushalt_supplement_overall``) and in the original plan's
    overall table (``overall_orig_rows``). A kind whose amount differs from the printed
    row, or has no corresponding overall row (such as internal transfers), stays as today.
    """
    figures_key = "figures" if statement == "result" else "financial"
    kinds_key = "kinds" if statement == "result" else "financial_kinds"
    parent_ids = {str(n["parent"]) for n in nodes if n["parent"] is not None}

    updated_nodes: list[dict[str, Any]] = []
    for node in nodes:
        if not _is_whole_budget_node(node):
            updated_nodes.append(dict(node))
            continue

        kinds = node.get(kinds_key)
        if not kinds:
            updated_nodes.append(dict(node))
            continue

        node_id = str(node["id"])
        uses_partial_result_rows = statement == "result" and (
            node_id == ROOT_NODE_ID or node_id in parent_ids
        )
        col_keys = [
            (
                None if entry["fiscal_year"] is None else int(entry["fiscal_year"]),
                str(entry["role"]),
            )
            for entry in node[figures_key]
        ]

        verified_kinds: list[dict[str, Any]] = []
        for kind_entry in kinds:
            replaced_list = kind_entry.get("replaced")
            if not replaced_list:
                verified_kinds.append(dict(kind_entry))
                continue

            row_no = int(kind_entry["row"])
            overall_row: int | None = (
                profile.partial_to_overall_result_kind_row(row_no)
                if uses_partial_result_rows
                else row_no
            )
            if overall_row is None:
                verified_kinds.append(dict(kind_entry))
                continue

            new_replaced: list[dict[str, Any] | None] = []
            for col_key, cur_amt, rep_entry in zip(
                col_keys, kind_entry["amounts"], replaced_list, strict=True
            ):
                if rep_entry is None:
                    new_replaced.append(None)
                    continue

                rep = dict(rep_entry)
                top_supp = int(rep["supplement"])
                top_supp_sha = str(rep["supplement_document_sha256"])
                printed_supp = ctx.overall_supp_rows.get(
                    (statement, top_supp, top_supp_sha, col_key), {}
                ).get(overall_row)
                supp_matched = (
                    cur_amt is not None and printed_supp is not None and printed_supp[0] == cur_amt
                )
                if supp_matched and printed_supp is not None:
                    rep["supplement_page"] = printed_supp[1]
                    if printed_supp[2] is not None:
                        rep["supplement_source_line"] = printed_supp[2]
                    else:
                        rep.pop("supplement_source_line", None)
                    rep.pop("derived", None)

                orig_sha = str(rep["document_sha256"])
                orig_val = rep.get("amount_eur")
                printed_orig = ctx.overall_orig_rows.get((statement, col_key), {}).get(overall_row)
                orig_matched = (
                    orig_val is not None
                    and printed_orig is not None
                    and printed_orig[0] == orig_val
                    and printed_orig[1] == orig_sha
                )
                if orig_matched and printed_orig is not None:
                    rep["page"] = printed_orig[2]
                    if printed_orig[3] is not None:
                        rep["source_line"] = printed_orig[3]
                    else:
                        rep.pop("source_line", None)
                elif supp_matched:
                    rep["page"] = None
                    rep.pop("source_line", None)

                new_replaced.append(rep)

            verified_kinds.append({**kind_entry, "replaced": new_replaced})

        updated_nodes.append({**node, kinds_key: verified_kinds})

    return updated_nodes


def _attach_financial(
    nodes: Sequence[Mapping[str, Any]],
    ctx: _PlanContext,
    *,
    profile: StateProfile,
    leaf_units: Collection[str] | None = None,
    extra_leaves: Mapping[str, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    tree = resolve_statement_leaves(
        nodes,
        ctx.own_financial,
        leaf_units=leaf_units,
        extra_leaves=extra_leaves,
    )

    attached: list[dict[str, Any]] = []
    for node in nodes:
        node_id = str(node["id"])
        if tree.has_own[node_id]:
            slug = str(node["unit"]["slug"])
            figs = ctx.own_financial[slug]
            # M4: a node with its own printed financial plan (such as Gesamthaushalt,
            # whose Muster 2 table has no commitment column) keeps the commitment
            # column summed from its descendant leaves, marked derived when changed.
            own_keys = {(f.fiscal_year, f.role) for f in figs}
            missing_comm_keys = [
                ck
                for ck in ctx.financial_column_keys
                if ck[1] == "commitment" and ck not in own_keys
            ]
            if missing_comm_keys and tree.descendant_leaves[node_id]:
                comm_figs = _sum_statement_figures(
                    [ctx.own_financial[leaf_slug] for leaf_slug in tree.descendant_leaves[node_id]],
                    missing_comm_keys,
                    profile.financial_summary_field_names,
                )
                if comm_figs:
                    comm_figs = _apply_overall_provenance(
                        comm_figs,
                        statement="financial",
                        row_fields=profile.partial_financial.summary_fields,
                        overall_orig_rows=ctx.overall_orig_rows,
                        overall_supp_rows=ctx.overall_supp_rows,
                    )
                    by_key = {(f.fiscal_year, f.role): f for f in (*figs, *comm_figs)}
                    figs = tuple(by_key[ck] for ck in ctx.financial_column_keys if ck in by_key)
        elif tree.descendant_leaves[node_id]:
            figs = _sum_statement_figures(
                [ctx.own_financial[leaf_slug] for leaf_slug in tree.descendant_leaves[node_id]],
                ctx.financial_column_keys,
                profile.financial_summary_field_names,
            )
            is_whole_budget_fin = node_id == ROOT_NODE_ID or (
                _is_whole_budget_node(node)
                and frozenset(tree.descendant_leaves[node_id]) == ctx.financial_leaves
            )
            if is_whole_budget_fin:
                figs = _apply_overall_provenance(
                    figs,
                    statement="financial",
                    row_fields=profile.partial_financial.summary_fields,
                    overall_orig_rows=ctx.overall_orig_rows,
                    overall_supp_rows=ctx.overall_supp_rows,
                )
        else:
            figs = ()
        attached.append({**node, "financial": _figures_to_dicts(figs)})
    return attached


def _plan_year_expenses(
    figures: Sequence[_StatementFigures | Mapping[str, Any]],
    plan_year: int,
) -> int | None:
    for entry in figures:
        if isinstance(entry, _StatementFigures):
            if entry.role == "plan" and entry.fiscal_year == plan_year:
                return entry.get("expenses")
        elif entry["role"] == "plan" and entry["fiscal_year"] == plan_year:
            value = entry["expenses"]
            return None if value is None else int(value)
    return None


def _sibling_sort_key(
    *,
    figures: Sequence[_StatementFigures | Mapping[str, Any]],
    label: str,
    node_id: str,
    plan_year: int,
) -> tuple[int, int, str, str, str]:
    expenses = _plan_year_expenses(figures, plan_year)
    if expenses is None:
        return (1, 0, label.casefold(), label, node_id)
    return (0, -expenses, label.casefold(), label, node_id)


def _select_plan_document(documents: Sequence[DocumentRow], plan_year: int) -> DocumentRow:
    candidates = [
        doc
        for doc in documents
        if doc.plan_year == plan_year and doc.kind != "annual_accounts" and doc.supplement is None
    ]
    if not candidates:
        msg = f"No document found for plan year {plan_year}"
        raise ValueError(msg)
    candidates.sort(
        key=lambda doc: (
            0 if doc.kind == "budget_plan" else 1,
            -_sort_timestamp(doc.fetched_at),
            doc.sha256,
        )
    )
    return candidates[0]


def _select_plan_supplements(
    documents: Sequence[DocumentRow], plan_year: int
) -> tuple[DocumentRow, ...]:
    supps = [doc for doc in documents if doc.plan_year == plan_year and doc.supplement is not None]
    supps.sort(key=lambda doc: (int(doc.supplement or 0), doc.sha256))
    return tuple(supps)


def _select_accounts_document(documents: Sequence[DocumentRow], fiscal_year: int) -> DocumentRow:
    candidates = [
        doc for doc in documents if doc.plan_year == fiscal_year and doc.kind == "annual_accounts"
    ]
    if not candidates:
        msg = f"No annual accounts document found for fiscal year {fiscal_year}"
        raise ValueError(msg)
    candidates.sort(key=lambda doc: (-_sort_timestamp(doc.fetched_at), doc.sha256))
    return candidates[0]


def _sort_timestamp(value: datetime | str) -> float:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _get_plan_context(data: PublishedRelease, plan_year: int) -> _PlanContext:
    index = _get_release_index(data)
    cached = index.plan_contexts.get(plan_year)
    if cached is not None:
        return cached
    ctx = _build_plan_context(data, plan_year)
    index.plan_contexts[plan_year] = ctx
    return ctx


def _build_plan_context(data: PublishedRelease, plan_year: int) -> _PlanContext:
    index = _get_release_index(data)
    plan_doc = _select_plan_document(data.documents, plan_year)
    plan_supps = _select_plan_supplements(data.documents, plan_year)
    documents_by_sha = index.documents_by_sha

    plan_units = tuple(
        unit for unit in index.units_by_year.get(plan_year, ()) if unit.slug != ACCOUNTS_UNIT_SLUG
    )
    units_by_slug = {unit.slug: unit for unit in plan_units}

    children_map: dict[str | None, list[UnitRow]] = defaultdict(list)
    for unit in plan_units:
        if unit.parent_slug is not None and unit.parent_slug not in units_by_slug:
            msg = (
                f"Unit {unit.slug!r} in plan {plan_year} references unknown parent "
                f"{unit.parent_slug!r}"
            )
            raise ValueError(msg)
        children_map[unit.parent_slug].append(unit)
    children_by_parent = {parent: tuple(children) for parent, children in children_map.items()}

    accounts_shas = {doc.sha256 for doc in data.documents if doc.kind == "annual_accounts"}
    raw_amounts_by_unit = index.amounts_by_year_unit.get(plan_year, {})
    amounts_by_unit = {
        slug: tuple(row for row in rows if row.document_sha256 not in accounts_shas)
        for slug, rows in raw_amounts_by_unit.items()
        if slug != ACCOUNTS_UNIT_SLUG
    }

    # Extract each unit's first result and financial tables (smallest part) and collect columns.
    first_result_by_unit: dict[str, tuple[AmountRow, ...]] = {}
    own_figures: dict[str, tuple[_StatementFigures, ...]] = {}
    result_table_columns: list[tuple[_ColumnSpec, ...]] = []
    own_financial: dict[str, tuple[_StatementFigures, ...]] = {}
    financial_table_columns: list[tuple[_ColumnSpec, ...]] = []

    for slug in units_by_slug:
        unit_amounts = amounts_by_unit.get(slug, ())
        result_parts: dict[int, list[AmountRow]] = defaultdict(list)
        financial_parts: dict[int, list[AmountRow]] = defaultdict(list)
        for row in unit_amounts:
            if row.statement == "result":
                result_parts[row.part].append(row)
            elif row.statement == "financial":
                financial_parts[row.part].append(row)

        if result_parts:
            first_part = min(result_parts)
            first_rows = tuple(result_parts[first_part])
            first_result_by_unit[slug] = first_rows
            result_row_fields = (
                data.profile.overall_result.summary_fields
                if units_by_slug[slug].level == OVERALL_PLAN_UNIT.level
                else data.profile.partial_result.summary_fields
            )
            own_figures[slug] = _extract_unit_statement_figures(
                first_rows, plan_year, result_row_fields, include_commitment=False
            )
            result_table_columns.append(_extract_table_columns(first_rows, plan_year))

        if financial_parts:
            first_fin_part = min(financial_parts)
            first_fin_rows = tuple(financial_parts[first_fin_part])
            all_fin_rows = tuple(row for rows in financial_parts.values() for row in rows)
            own_financial[slug] = _extract_unit_statement_figures(
                first_fin_rows,
                plan_year,
                data.profile.partial_financial.summary_fields,
                include_commitment=True,
                supplemental=supplemental_financing_rows(all_fin_rows, profile=data.profile),
            )
            financial_table_columns.append(_extract_table_columns(first_fin_rows, plan_year))

    plan_columns = _collect_statement_columns(result_table_columns, by_key_max=False)
    figure_column_keys = _unique_column_keys(plan_columns, include_commitment=False)
    financial_column_keys = _unique_column_keys(
        _collect_statement_columns(financial_table_columns, by_key_max=True),
        include_commitment=True,
    )

    # Walk bottom-up to detect cycles, identify result leaves, and compute figures.
    visiting: set[str] = set()
    visited: set[str] = set()
    has_figures: dict[str, bool] = {}
    is_leaf: dict[str, bool] = {}
    descendant_leaves: dict[str, tuple[str, ...]] = {}
    unit_figures: dict[str, tuple[_StatementFigures, ...]] = {}

    def _visit(slug: str) -> None:
        if slug in visited:
            return
        if slug in visiting:
            msg = f"Cycle detected in unit hierarchy involving {slug!r} (plan {plan_year})"
            raise ValueError(msg)
        visiting.add(slug)

        children = children_by_parent.get(slug, ())
        for child in children:
            _visit(child.slug)

        has_own_result = slug in first_result_by_unit
        child_has_figs = any(has_figures[child.slug] for child in children)
        has_figures[slug] = has_own_result or child_has_figs
        leaf = has_own_result and not child_has_figs
        is_leaf[slug] = leaf

        if leaf:
            descendant_leaves[slug] = (slug,)
        else:
            leaves: list[str] = []
            for child in children:
                leaves.extend(descendant_leaves[child.slug])
            descendant_leaves[slug] = tuple(leaves)

        if has_own_result:
            unit_figures[slug] = own_figures[slug]
        elif descendant_leaves[slug]:
            unit_figures[slug] = _sum_statement_figures(
                [own_figures[leaf_slug] for leaf_slug in descendant_leaves[slug]],
                figure_column_keys,
                data.profile.result_summary_field_names,
            )
        else:
            unit_figures[slug] = ()

        visiting.remove(slug)
        visited.add(slug)

    for slug in units_by_slug:
        _visit(slug)

    overall_orig_rows, overall_supp_rows = _index_overall_rows(
        data, plan_year, units_by_slug, amounts_by_unit
    )

    all_result_leaves = frozenset(slug for slug, leaf in is_leaf.items() if leaf)
    for slug, unit in units_by_slug.items():
        if (
            unit.level == OVERALL_PLAN_UNIT.level
            and slug not in own_figures
            and frozenset(descendant_leaves[slug]) == all_result_leaves
        ):
            unit_figures[slug] = _apply_overall_provenance(
                unit_figures[slug],
                statement="result",
                row_fields=data.profile.overall_result.summary_fields,
                overall_orig_rows=overall_orig_rows,
                overall_supp_rows=overall_supp_rows,
            )

    all_leaf_figures = [own_figures[slug] for slug, leaf in is_leaf.items() if leaf]
    raw_totals = _sum_statement_figures(
        all_leaf_figures, figure_column_keys, data.profile.result_summary_field_names
    )
    totals = _apply_overall_provenance(
        raw_totals,
        statement="result",
        row_fields=data.profile.overall_result.summary_fields,
        overall_orig_rows=overall_orig_rows,
        overall_supp_rows=overall_supp_rows,
    )

    financial_leaves = compute_financial_leaves(
        {slug: unit.parent_slug for slug, unit in units_by_slug.items()},
        own_financial,
    )

    return _PlanContext(
        plan_year=plan_year,
        document=plan_doc,
        supplements=plan_supps,
        documents_by_sha=documents_by_sha,
        units_by_slug=units_by_slug,
        children_by_parent=children_by_parent,
        amounts_by_unit=amounts_by_unit,
        plan_columns=plan_columns,
        figure_column_keys=figure_column_keys,
        unit_figures=unit_figures,
        is_leaf=is_leaf,
        totals=totals,
        financial_column_keys=financial_column_keys,
        own_financial=own_financial,
        financial_leaves=financial_leaves,
        group_names=index.group_names,
        overall_orig_rows=overall_orig_rows,
        overall_supp_rows=overall_supp_rows,
    )


def _release_group_names(data: PublishedRelease) -> dict[str, str]:
    """Return, per framework code, the name a plan of the release prints for it.

    A plan that breaks its product groups down into products prints no unit
    for the group itself, and so no name. Another plan of the same release
    may: the newest plan that has exactly one name for a code lends it.
    """
    names: dict[str, str] = {}
    for plan_year in sorted({unit.plan_year for unit in data.units}, reverse=True):
        by_code: dict[str, set[str]] = defaultdict(set)
        for unit in data.units:
            if unit.plan_year == plan_year and unit.code:
                by_code[unit.code].add(unit.name)
        for code, found in by_code.items():
            if code not in names and len(found) == 1:
                names[code] = next(iter(found))
    return names


def _group_label(ctx: _PlanContext, group_code: str) -> str:
    matching_names = {unit.name for unit in ctx.units_by_slug.values() if unit.code == group_code}
    if len(matching_names) == 1:
        return next(iter(matching_names))
    if group_code in ctx.group_names:
        return ctx.group_names[group_code]
    # German domain fallback required by the contract/brief.
    return f"Produktgruppe {group_code}"


def _area_label(area_code: str, product_areas: Mapping[str, str]) -> str:
    name = product_areas.get(area_code, "").strip()
    if name:
        return name
    # German domain fallback required by the contract/brief.
    return f"Produktbereich {area_code}"


def _emit_preorder(
    nodes_by_id: Mapping[str, dict[str, Any]],
    children_by_id: Mapping[str, list[str]],
    plan_year: int,
) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []

    def _walk(node_id: str) -> None:
        ordered.append(nodes_by_id[node_id])
        child_ids = children_by_id.get(node_id, [])
        child_ids_sorted = sorted(
            child_ids,
            key=lambda cid: _sibling_sort_key(
                figures=nodes_by_id[cid]["figures"],
                label=nodes_by_id[cid]["label"],
                node_id=cid,
                plan_year=plan_year,
            ),
        )
        for cid in child_ids_sorted:
            _walk(cid)

    _walk(ROOT_NODE_ID)
    return ordered


def _build_department_nodes(data: PublishedRelease, ctx: _PlanContext) -> list[dict[str, Any]]:
    # Root carries ctx.totals (the sum of the plan's leaves) so Plan.totals, task root and
    # department root agree in every column. Each unit with its own printed result table keeps its
    # printed figures ("for a unit as printed" in the OpenAPI contract); in non-plan-year columns
    # rounding or departmental moves may cause a printed parent to differ slightly from its leaves.
    nodes_by_id: dict[str, dict[str, Any]] = {
        ROOT_NODE_ID: {
            "id": ROOT_NODE_ID,
            "parent": None,
            "kind": "root",
            "label": data.release.area_name,
            "code": None,
            "unit": None,
            "is_whole_budget": True,
            "figures": _figures_to_dicts(ctx.totals),
        }
    }
    children_by_id: dict[str, list[str]] = defaultdict(list)

    for unit in ctx.units_by_slug.values():
        parent_id = ROOT_NODE_ID if unit.parent_slug is None else unit.parent_slug
        unit_ref = _unit_ref_dict(unit)
        nodes_by_id[unit.slug] = {
            "id": unit.slug,
            "parent": parent_id,
            "kind": "unit",
            "label": unit.name,
            "code": unit.code,
            "unit": unit_ref,
            "is_whole_budget": bool(unit_ref["is_whole_budget"]),
            "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
        }
        children_by_id[parent_id].append(unit.slug)

    return _emit_preorder(nodes_by_id, children_by_id, ctx.plan_year)


def _build_task_nodes(
    data: PublishedRelease,
    ctx: _PlanContext,
    product_areas: Mapping[str, str],
) -> list[dict[str, Any]]:
    nodes_by_id: dict[str, dict[str, Any]] = {
        ROOT_NODE_ID: {
            "id": ROOT_NODE_ID,
            "parent": None,
            "kind": "root",
            "label": data.release.area_name,
            "code": None,
            "unit": None,
            "is_whole_budget": True,
            "figures": _figures_to_dicts(ctx.totals),
        }
    }
    children_by_id: dict[str, list[str]] = defaultdict(list)

    leaves_by_area_group: dict[str, dict[str, list[UnitRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    direct_leaves_by_area: dict[str, list[UnitRow]] = defaultdict(list)
    unassigned_leaves: list[UnitRow] = []

    for slug, leaf in ctx.is_leaf.items():
        if not leaf:
            continue
        unit = ctx.units_by_slug[slug]
        parsed = data.profile.parse_framework_code(unit.code, unit=unit.slug, allow_area_range=True)
        if parsed is None:
            unassigned_leaves.append(unit)
        else:
            area_code, group_code = parsed
            if group_code is None:
                direct_leaves_by_area[area_code].append(unit)
            else:
                leaves_by_area_group[area_code][group_code].append(unit)

    all_area_codes = sorted(set(leaves_by_area_group) | set(direct_leaves_by_area))
    for area_code in all_area_codes:
        groups = leaves_by_area_group.get(area_code, {})
        direct_leaves = direct_leaves_by_area.get(area_code, [])
        area_id = _area_node_id(area_code)
        area_leaf_figures: list[tuple[_StatementFigures, ...]] = []

        for group_code, group_leaves in groups.items():
            group_id = _group_node_id(group_code)
            group_leaf_figures = [ctx.unit_figures[unit.slug] for unit in group_leaves]
            area_leaf_figures.extend(group_leaf_figures)

            nodes_by_id[group_id] = {
                "id": group_id,
                "parent": area_id,
                "kind": "group",
                "label": _group_label(ctx, group_code),
                "code": group_code,
                "unit": None,
                "is_whole_budget": False,
                "figures": _figures_to_dicts(
                    _sum_statement_figures(
                        group_leaf_figures,
                        ctx.figure_column_keys,
                        data.profile.result_summary_field_names,
                    )
                ),
            }
            children_by_id[area_id].append(group_id)

            for unit in group_leaves:
                unit_ref = _unit_ref_dict(unit)
                nodes_by_id[unit.slug] = {
                    "id": unit.slug,
                    "parent": group_id,
                    "kind": "unit",
                    "label": unit.name,
                    "code": unit.code,
                    "unit": unit_ref,
                    "is_whole_budget": bool(unit_ref["is_whole_budget"]),
                    "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
                }
                children_by_id[group_id].append(unit.slug)

        for unit in direct_leaves:
            area_leaf_figures.append(ctx.unit_figures[unit.slug])
            unit_ref = _unit_ref_dict(unit)
            nodes_by_id[unit.slug] = {
                "id": unit.slug,
                "parent": area_id,
                "kind": "unit",
                "label": unit.name,
                "code": unit.code,
                "unit": unit_ref,
                "is_whole_budget": bool(unit_ref["is_whole_budget"]),
                "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
            }
            children_by_id[area_id].append(unit.slug)

        nodes_by_id[area_id] = {
            "id": area_id,
            "parent": ROOT_NODE_ID,
            "kind": "area",
            "label": _area_label(area_code, product_areas),
            "code": area_code,
            "unit": None,
            "is_whole_budget": False,
            "figures": _figures_to_dicts(
                _sum_statement_figures(
                    area_leaf_figures,
                    ctx.figure_column_keys,
                    data.profile.result_summary_field_names,
                )
            ),
        }
        children_by_id[ROOT_NODE_ID].append(area_id)

    if unassigned_leaves:
        unassigned_figures = [ctx.unit_figures[unit.slug] for unit in unassigned_leaves]
        nodes_by_id[UNASSIGNED_NODE_ID] = {
            "id": UNASSIGNED_NODE_ID,
            "parent": ROOT_NODE_ID,
            "kind": "unassigned",
            "label": UNASSIGNED_LABEL,
            "code": None,
            "unit": None,
            "is_whole_budget": False,
            "figures": _figures_to_dicts(
                _sum_statement_figures(
                    unassigned_figures,
                    ctx.figure_column_keys,
                    data.profile.result_summary_field_names,
                )
            ),
        }
        children_by_id[ROOT_NODE_ID].append(UNASSIGNED_NODE_ID)

        for unit in unassigned_leaves:
            unit_ref = _unit_ref_dict(unit)
            nodes_by_id[unit.slug] = {
                "id": unit.slug,
                "parent": UNASSIGNED_NODE_ID,
                "kind": "unit",
                "label": unit.name,
                "code": unit.code,
                "unit": unit_ref,
                "is_whole_budget": bool(unit_ref["is_whole_budget"]),
                "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
            }
            children_by_id[UNASSIGNED_NODE_ID].append(unit.slug)

    return _emit_preorder(nodes_by_id, children_by_id, ctx.plan_year)


def _build_unit_tables(
    unit_amounts: Sequence[AmountRow],
    plan_year: int,
    unit_dropped_items: Sequence[DroppedItemRow] = (),
    *,
    profile: StateProfile,
    overall: bool = False,
    cash_check: CashCheckRow | None = None,
) -> list[dict[str, Any]]:
    tables_by_key: dict[tuple[str, int], list[AmountRow]] = defaultdict(list)
    for row in unit_amounts:
        tables_by_key[(row.statement, row.part)].append(row)
    dropped_by_key: dict[tuple[str, int], list[DroppedItemRow]] = defaultdict(list)
    for drow in unit_dropped_items:
        dropped_by_key[(drow.statement, drow.part)].append(drow)

    tables: list[dict[str, Any]] = []
    for statement, part in sorted(
        tables_by_key,
        key=lambda key: (_STATEMENT_ORDER.get(key[0], 99), key[1]),
    ):
        rows = tables_by_key[(statement, part)]
        dropped_rows = dropped_by_key.get((statement, part), ())
        columns = _extract_table_columns(rows, plan_year)
        pages = sorted(
            {
                p
                for p in (
                    *(
                        row.replaced_page
                        if row.supplement is not None and row.replaced_page is not None
                        else row.page
                        for row in rows
                    ),
                    *(drow.page for drow in dropped_rows),
                )
                if p is not None
            }
        )
        source_lines = sorted(
            {
                sl
                for sl in (
                    *(
                        row.replaced_source_line
                        if row.supplement is not None and row.replaced_source_line is not None
                        else row.source_line
                        for row in rows
                    ),
                    *(drow.source_line for drow in dropped_rows),
                )
                if sl is not None
            }
        )
        detailed = any(row.breakdown is True for row in rows) or any(
            drow.breakdown is True for drow in dropped_rows
        )
        check_status = rows[0].check_status

        rows_by_position: dict[int, list[AmountRow]] = defaultdict(list)
        for row in rows:
            rows_by_position[row.position].append(row)
        dropped_by_position: dict[int, list[DroppedItemRow]] = defaultdict(list)
        for drow in dropped_rows:
            dropped_by_position[drow.position].append(drow)

        table_row_nos = {
            row.row_no for row in rows if row.item_no is None and row.row_no is not None
        } | {drow.row_no for drow in dropped_rows if drow.item_no is None}
        table_extended = (
            profile.has_extended_overall_result_closing(table_row_nos)
            if overall
            else profile.is_extended_partial_result(table_row_nos)
        )
        header_meta_by_row: dict[int, tuple[str, tuple[str, ...]]] = {}
        for row in rows:
            if (
                row.item_no is None
                and row.row_no is not None
                and row.row_no not in header_meta_by_row
            ):
                header_meta_by_row[row.row_no] = (row.label, tuple(row.account_groups))
        for drow in dropped_rows:
            if drow.item_no is None and drow.row_no not in header_meta_by_row:
                header_meta_by_row[drow.row_no] = (drow.label, tuple(drow.account_groups))

        lines: list[dict[str, Any]] = []
        for position in sorted(set(rows_by_position) | set(dropped_by_position)):
            pos_rows = rows_by_position.get(position, [])
            pos_dropped = dropped_by_position.get(position, [])
            line_page: int | None
            line_source_line: int | None
            item_kind: str | None
            account: str | None
            product: str | None
            if pos_rows:
                first_row = pos_rows[0]
                plan_cell = next(
                    (r for r in pos_rows if r.supplement is None and r.page is not None), None
                )
                if plan_cell is not None and plan_cell.page is not None:
                    line_page = plan_cell.page
                elif first_row.replaced_page is not None:
                    line_page = first_row.replaced_page
                elif first_row.page is not None:
                    line_page = first_row.page
                elif pages and all(r.source_line is None for r in pos_rows):
                    line_page = pages[0]
                else:
                    line_page = None
                plan_sl_cell = next(
                    (r for r in pos_rows if r.supplement is None and r.source_line is not None),
                    None,
                )
                if plan_sl_cell is not None and plan_sl_cell.source_line is not None:
                    line_source_line = plan_sl_cell.source_line
                elif first_row.replaced_source_line is not None:
                    line_source_line = first_row.replaced_source_line
                elif first_row.source_line is not None:
                    line_source_line = first_row.source_line
                else:
                    line_source_line = None
                row_no = first_row.row_no
                item_no = first_row.item_no
                item_kind = first_row.item_kind
                account = first_row.account
                product = first_row.product
                if item_kind is None and item_no is not None:
                    item_kind, account, derived_product = profile.classify_item_no(item_no)
                    if product is None:
                        product = derived_product
                breakdown = first_row.breakdown
                is_total = first_row.is_total
                account_groups = list(first_row.account_groups)
                label = first_row.label
            else:
                first_drop = pos_dropped[0]
                line_page = first_drop.page
                line_source_line = first_drop.source_line
                row_no = first_drop.row_no
                item_no = first_drop.item_no
                item_kind = first_drop.item_kind
                account = first_drop.account
                product = first_drop.product
                if item_kind is None and item_no is not None:
                    item_kind, account, derived_product = profile.classify_item_no(item_no)
                    if product is None:
                        product = derived_product
                breakdown = first_drop.breakdown
                is_total = first_drop.is_total
                account_groups = list(first_drop.account_groups)
                label = first_drop.label

            amounts_by_col = {r.column_no: r.amount_eur for r in pos_rows}
            replaced_by_col: dict[int, dict[str, Any]] = {}
            for r in pos_rows:
                if r.supplement is not None and r.replaced_document_sha256 is not None:
                    rep_cell: dict[str, Any] = {
                        "amount_eur": r.replaced_amount_eur,
                        "document_sha256": r.replaced_document_sha256,
                        "page": r.replaced_page,
                        "supplement": r.supplement,
                        "supplement_document_sha256": r.document_sha256,
                        "supplement_page": (
                            None
                            if r.supplement_derived in ("upper_sum", "overall_attribution")
                            else r.page
                        ),
                    }
                    if r.supplement_derived is not None:
                        rep_cell["derived"] = True
                    replaced_by_col[r.column_no] = rep_cell
            for drow in pos_dropped:
                if drow.column_no not in amounts_by_col:
                    replaced_by_col[drow.column_no] = {
                        "amount_eur": drow.amount_eur,
                        "document_sha256": drow.document_sha256,
                        "page": drow.page,
                        "supplement": drow.supplement,
                        "supplement_document_sha256": drow.supplement_document_sha256,
                        "supplement_page": drow.supplement_page,
                    }
            chart_fmt = profile.format_account_label(account or item_no, label)
            line_dict: dict[str, Any] = {
                "row": row_no,
                "item": item_no,
                "item_kind": item_kind,
                "account": account,
                "product": product,
                "breakdown": breakdown,
                "total": is_total,
                "groups": account_groups,
                "label": label,
                "display_label": chart_fmt.display_label,
                "label_truncated": chart_fmt.label_truncated,
                "cash_effect": chart_fmt.cash_effect,
                "cash_effect_code": chart_fmt.cash_effect_code,
                "chart_source": chart_fmt.chart_source,
                "page": line_page,
                "source_line": line_source_line,
                "amounts": [amounts_by_col.get(col.column_no) for col in columns],
            }
            if row_no is not None:
                header_label, header_groups = header_meta_by_row.get(
                    row_no, (label, tuple(account_groups))
                )
                row_meta = profile.require_row_spec(
                    statement,
                    row_no,
                    overall=overall,
                    extended=table_extended,
                    label=header_label,
                    account_groups=header_groups,
                    item=item_no,
                )
                line_dict["block"] = row_meta.block
                line_dict["plain_de"] = row_meta.plain_de
                line_dict["plain_en"] = row_meta.plain_en
                line_dict["slug_de"] = row_meta.slug_de
                line_dict["slug_en"] = row_meta.slug_en
            if replaced_by_col:
                line_dict["replaced"] = [replaced_by_col.get(col.column_no) for col in columns]
            lines.append(line_dict)

        basis_by_key = (
            cash_check_basis_by_key(cash_check)
            if overall and statement == "financial" and cash_check is not None
            else {}
        )
        table_dict: dict[str, Any] = {
            "statement": statement,
            "part": part,
            "detailed": detailed,
            "pages": pages,
            "check": check_status,
            "columns": [
                col.to_dict(basis=basis_by_key.get((col.fiscal_year, col.role))) for col in columns
            ],
            "lines": lines,
        }
        if source_lines:
            table_dict["source_lines"] = source_lines
        if (
            overall
            and statement == "financial"
            and cash_check is not None
            and cash_check.status != "absent"
        ):
            table_dict["cash_check"] = cash_check.to_api_dict()
        tables.append(table_dict)
    return tables


def _extract_accounts_columns(
    rows: Sequence[AmountRow],
    closing_year: int,
) -> tuple[_ColumnSpec, ...]:
    by_col: dict[int, tuple[str, int | None]] = {}
    for row in rows:
        existing = by_col.get(row.column_no)
        pair = (row.kind, row.fiscal_year)
        if existing is None:
            by_col[row.column_no] = pair
        elif existing != pair:
            msg = (
                f"Inconsistent column {row.column_no} metadata in accounts table "
                f"{row.statement}/{row.part}: {existing} vs {pair}"
            )
            raise ValueError(msg)
    return tuple(
        _ColumnSpec(
            column_no=col_no,
            kind=kind,
            fiscal_year=fiscal_year,
            role=accounts_column_role(kind, fiscal_year, closing_year),
        )
        for col_no, (kind, fiscal_year) in sorted(by_col.items())
    )


def _accounts_first_statement_rows(
    data: PublishedRelease,
    doc: DocumentRow,
    statement: str,
) -> tuple[AmountRow, ...]:
    ars = data.release.ars
    by_part: dict[int, list[AmountRow]] = defaultdict(list)
    for row in data.amounts:
        if (
            row.ars == ars
            and row.document_sha256 == doc.sha256
            and row.statement == statement
            and row.item_no is None
        ):
            by_part[row.part].append(row)
    if not by_part:
        return ()
    return tuple(by_part[min(by_part)])


def _accounts_first_statement_subrows(
    data: PublishedRelease,
    doc: DocumentRow,
    statement: str,
) -> tuple[AmountRow, ...]:
    """Return statutory financial sub-rows (e.g. ``35a``–``35c``) from part 1 of ``statement``."""
    ars = data.release.ars
    subrow_codes = data.profile.financial_subrow_specs
    by_part: dict[int, list[AmountRow]] = defaultdict(list)
    for row in data.amounts:
        if (
            row.ars == ars
            and row.document_sha256 == doc.sha256
            and row.statement == statement
            and row.item_no is not None
            and row.item_no in subrow_codes
        ):
            by_part[row.part].append(row)
    if not by_part:
        return ()
    return tuple(by_part[min(by_part)])


def _accounts_statement_items(
    data: PublishedRelease,
    doc: DocumentRow,
    statement: str,
    *,
    mismatches: list[AccountsItemsMismatch] | None = None,
) -> tuple[AmountRow, ...]:
    """Return single-account breakdown rows from the first accounts table that prints them.

    Any breakdown items present in another part of the same statement are reported
    into ``mismatches`` rather than silently dropped.
    """
    ars = data.release.ars
    closing_year = doc.plan_year
    subrow_codes = data.profile.financial_subrow_specs
    by_part: dict[int, list[AmountRow]] = defaultdict(list)
    for row in data.amounts:
        if (
            row.ars == ars
            and row.document_sha256 == doc.sha256
            and row.statement == statement
            and row.item_no is not None
            and row.item_no not in subrow_codes
            and row.breakdown is not False
            and not row.is_total
        ):
            by_part[row.part].append(row)
    if not by_part:
        return ()
    chosen_part = min(by_part)
    if mismatches is not None and len(by_part) > 1:
        for extra_part in sorted(by_part):
            if extra_part == chosen_part:
                continue
            by_row_col: dict[tuple[int, int, int | None, str], list[int]] = defaultdict(list)
            for extra in by_part[extra_part]:
                if extra.row_no is None:
                    continue
                role = accounts_column_role(extra.kind, extra.fiscal_year, closing_year)
                by_row_col[(extra.row_no, extra.column_no, extra.fiscal_year, role)].append(
                    extra.amount_eur
                )
            for (row_no, col_no, fy, role), vals in sorted(by_row_col.items()):
                vals_sum = sum(vals)
                mismatches.append(
                    AccountsItemsMismatch(
                        fiscal_year=closing_year,
                        statement=statement,
                        row=row_no,
                        column=col_no,
                        fiscal_year_column=fy,
                        role=role,
                        row_amount=None,
                        items_sum=vals_sum,
                        item_count=len(vals),
                        difference=vals_sum,
                        reason=(
                            f"breakdown items in part {extra_part} ignored "
                            f"(chosen part {chosen_part})"
                        ),
                    )
                )
    return tuple(by_part[chosen_part])


def _accounts_summary_for_doc(data: PublishedRelease, doc: DocumentRow) -> dict[str, Any]:
    profile = data.profile
    closing_year = doc.plan_year
    res_rows = _accounts_first_statement_rows(data, doc, "result")
    res_by_key: dict[tuple[str, int | None, int], int] = {
        (row.kind, row.fiscal_year, row.row_no): row.amount_eur
        for row in res_rows
        if row.row_no is not None
    }

    def _result_figures(kind: str, role: str) -> dict[str, Any]:
        return {
            "fiscal_year": closing_year,
            "role": role,
            "figure_kind": figure_kind_for_column("annual_accounts", role),
            "income": res_by_key.get((kind, closing_year, profile.accounts_result.income)),
            "expenses": res_by_key.get((kind, closing_year, profile.accounts_result.expenses)),
            "result": res_by_key.get((kind, closing_year, profile.accounts_result.result)),
        }

    fin_rows = _accounts_first_statement_rows(data, doc, "financial")
    financial_summary: dict[str, Any] | None = None
    if fin_rows:
        fin_by_key = {(row.kind, row.fiscal_year, row.row_no): row.amount_eur for row in fin_rows}
        raw_repayment = fin_by_key.get(
            ("result", closing_year, profile.accounts_financial.repayment)
        )
        financial_summary = {
            "fiscal_year": closing_year,
            "role": "actual",
            "figure_kind": figure_kind_for_column("annual_accounts", "actual"),
            "operating_in": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.operating_in)
            ),
            "operating_out": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.operating_out)
            ),
            "operating": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.operating)
            ),
            "investing_in": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.investing_in)
            ),
            "investing_out": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.investing_out)
            ),
            "investing": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.investing)
            ),
            "balance": fin_by_key.get(("result", closing_year, profile.accounts_financial.balance)),
            "borrowing": fin_by_key.get(
                ("result", closing_year, profile.accounts_financial.borrowing)
            ),
            "repayment": None if raw_repayment is None else -raw_repayment,
        }

    return {
        "sha256": doc.sha256,
        "totals": _result_figures("result", "actual"),
        "updated_plan": _result_figures("plan", "plan"),
        "financial": financial_summary,
    }


def _accounts_summaries_by_year(data: PublishedRelease) -> dict[int, dict[str, Any]]:
    summaries: dict[int, dict[str, Any]] = {}
    for fy in _available_accounts_years(data):
        doc = _select_accounts_document(data.documents, fy)
        summaries[fy] = _accounts_summary_for_doc(data, doc)
    return summaries


def _verify_accounts_row_items(
    *,
    closing_year: int,
    statement: str,
    row_no: int,
    row_amounts: Sequence[int | None],
    candidate_items: Sequence[dict[str, Any]],
    target_columns: Sequence[_ColumnSpec],
    foreign_columns: Mapping[tuple[int | None, str], tuple[int, Sequence[int]]] | None = None,
) -> list[AccountsItemsMismatch]:
    """Check that ``candidate_items`` sum to ``row_amounts`` within 0.5 EUR per item.

    Also reports any non-zero item amounts in columns absent from ``target_columns``.
    """
    mismatches: list[AccountsItemsMismatch] = []
    if candidate_items:
        for idx, col in enumerate(target_columns):
            row_val = row_amounts[idx]
            non_null_vals = [
                int(val) for item in candidate_items if (val := item["amounts"][idx]) is not None
            ]
            items_sum = sum(non_null_vals)
            count = len(non_null_vals)
            if row_val is None:
                if items_sum != 0:
                    mismatches.append(
                        AccountsItemsMismatch(
                            fiscal_year=closing_year,
                            statement=statement,
                            row=row_no,
                            column=col.column_no,
                            fiscal_year_column=col.fiscal_year,
                            role=col.role,
                            row_amount=None,
                            items_sum=items_sum,
                            item_count=count,
                            difference=items_sum,
                        )
                    )
            else:
                diff = items_sum - row_val
                if abs(diff) * 2 > count:
                    mismatches.append(
                        AccountsItemsMismatch(
                            fiscal_year=closing_year,
                            statement=statement,
                            row=row_no,
                            column=col.column_no,
                            fiscal_year_column=col.fiscal_year,
                            role=col.role,
                            row_amount=row_val,
                            items_sum=items_sum,
                            item_count=count,
                            difference=diff,
                        )
                    )
    if foreign_columns:
        for (fy, role), (col_no, vals) in sorted(
            foreign_columns.items(),
            key=lambda entry: (entry[1][0], entry[0][0] or 0, entry[0][1]),
        ):
            foreign_sum = sum(vals)
            if foreign_sum != 0 or any(v != 0 for v in vals):
                mismatches.append(
                    AccountsItemsMismatch(
                        fiscal_year=closing_year,
                        statement=statement,
                        row=row_no,
                        column=col_no,
                        fiscal_year_column=fy,
                        role=role,
                        row_amount=None,
                        items_sum=foreign_sum,
                        item_count=len(vals),
                        difference=foreign_sum,
                    )
                )
    return mismatches


def _collect_accounts_row_items(
    *,
    closing_year: int,
    statement: str,
    row_no: int,
    row_positions: Mapping[int, Sequence[AmountRow]],
    target_keys: Sequence[tuple[int | None, str]],
    profile: StateProfile,
) -> tuple[list[dict[str, Any]], dict[tuple[int | None, str], tuple[int, list[int]]]]:
    target_key_set = set(target_keys)
    candidate_items: list[dict[str, Any]] = []
    foreign_columns: dict[tuple[int | None, str], tuple[int, list[int]]] = {}

    for position in sorted(row_positions):
        pos_rows = sorted(row_positions[position], key=lambda r: r.column_no)
        first = pos_rows[0]
        if first.item_no is None:
            continue
        item_page = next((r.page for r in pos_rows if r.page is not None), None)
        item_source_line = next(
            (r.source_line for r in pos_rows if r.source_line is not None), None
        )
        if (item_page is None or item_page < 1) and (
            item_source_line is None or item_source_line < 1
        ):
            msg = (
                f"Missing valid page or source_line for accounts {closing_year} {statement} "
                f"row {row_no} item {first.item_no!r}"
            )
            raise ValueError(msg)
        item_col_amounts: dict[tuple[int | None, str], int] = {}
        for r in pos_rows:
            role = accounts_column_role(r.kind, r.fiscal_year, closing_year)
            col_key = (r.fiscal_year, role)
            if col_key in target_key_set:
                item_col_amounts[col_key] = r.amount_eur
            else:
                existing = foreign_columns.get(col_key)
                if existing is None:
                    foreign_columns[col_key] = (r.column_no, [r.amount_eur])
                else:
                    foreign_columns[col_key] = (
                        min(existing[0], r.column_no),
                        [*existing[1], r.amount_eur],
                    )
        aligned_amounts = [item_col_amounts.get(key) for key in target_keys]
        if all(v is None for v in aligned_amounts):
            continue
        chart_fmt = profile.format_account_label(first.item_no, first.label)
        candidate_items.append(
            {
                "item": first.item_no,
                "label": first.label,
                "display_label": chart_fmt.display_label,
                "label_truncated": chart_fmt.label_truncated,
                "cash_effect": chart_fmt.cash_effect,
                "cash_effect_code": chart_fmt.cash_effect_code,
                "chart_source": chart_fmt.chart_source,
                "page": item_page,
                "source_line": item_source_line,
                "amounts": aligned_amounts,
            }
        )
    return candidate_items, foreign_columns


def enrich_accounts_kind_figures(
    kind: dict[str, Any],
    *,
    actual_idx: int,
    updated_plan_idx: int,
) -> dict[str, Any]:
    """Attach backend-computed netted items, dominance verdict, and item sums to ``AccountsKindFigures``."""
    from haushalt.income import compute_cash_effect_dominance, net_account_correction_pairs

    items = kind.get("items") or ()
    amounts = kind.get("amounts") or ()
    if items and actual_idx != -1:
        candidates: list[dict[str, Any]] = []
        for it in items:
            it_amts = it.get("amounts") or ()
            if actual_idx >= len(it_amts) or it_amts[actual_idx] is None:
                continue
            candidates.append(
                {
                    "item": str(it["item"]),
                    "label": str(it["label"]),
                    "display_label": it.get("display_label"),
                    "label_truncated": bool(it.get("label_truncated", False)),
                    "cash_effect": it.get("cash_effect"),
                    "cash_effect_code": it.get("cash_effect_code"),
                    "chart_source": it.get("chart_source"),
                    "amount_eur": int(it_amts[actual_idx]),
                }
            )
        netted = net_account_correction_pairs(candidates)
        row_actual = (
            int(amounts[actual_idx])
            if actual_idx < len(amounts) and amounts[actual_idx] is not None
            else None
        )
        dominance = compute_cash_effect_dominance(netted, row_actual)
        actual_sum = sum(int(c["amount_eur"]) for c in candidates) if candidates else None
        plan_vals = [
            int(it["amounts"][updated_plan_idx])
            for it in items
            if updated_plan_idx != -1
            and updated_plan_idx < len(it.get("amounts") or ())
            and it["amounts"][updated_plan_idx] is not None
        ]
        plan_sum = sum(plan_vals) if plan_vals else None
    else:
        netted = []
        dominance = None
        actual_sum = None
        plan_sum = None

    kind["netted_items"] = netted
    kind["cash_effect_dominance"] = dominance
    kind["items_actual_sum_eur"] = actual_sum
    kind["items_updated_plan_sum_eur"] = plan_sum
    return kind


def _accounts_kinds_for_statement(
    rows: Sequence[AmountRow],
    *,
    profile: StateProfile,
    item_rows: Sequence[AmountRow] = (),
    subrow_rows: Sequence[AmountRow] = (),
    statement: str,
    closing_year: int,
    target_columns: Sequence[_ColumnSpec],
    mismatches: list[AccountsItemsMismatch] | None = None,
) -> list[dict[str, Any]]:
    if not rows or not target_columns:
        return []
    actual_idx = next(
        (
            idx
            for idx, col in enumerate(target_columns)
            if col.fiscal_year == closing_year and col.role == "actual"
        ),
        -1,
    )
    updated_plan_idx = next(
        (
            idx
            for idx, col in enumerate(target_columns)
            if col.fiscal_year == closing_year and col.role == "updated_plan"
        ),
        -1,
    )
    specs = form_kinds(
        profile.overall_result_base_rules
        if statement == "result"
        else profile.form_rules["financial"],
        profile=profile,
        statement="result" if statement == "result" else "financial",
        overall=(statement == "result"),
    )
    specs_by_row = {spec.row: spec for spec in specs}
    negated_rows = profile.accounts_negated_rows(statement)
    extended_closing = statement == "result" and profile.has_extended_overall_result_closing(
        {row.row_no for row in rows if row.item_no is None and row.row_no is not None}
    )

    amounts_by_row: dict[int, dict[tuple[int | None, str], int]] = defaultdict(dict)
    label_by_row: dict[int, str] = {}
    for row in sorted(rows, key=lambda r: (r.position, r.column_no)):
        if row.row_no is None:
            continue
        profile.require_row_spec(
            statement,
            row.row_no,
            overall=(statement == "result"),
            extended=extended_closing,
            label=row.label,
            account_groups=row.account_groups,
        )
        if row.row_no not in specs_by_row:
            continue
        role = accounts_column_role(row.kind, row.fiscal_year, closing_year)
        val = -row.amount_eur if row.row_no in negated_rows else row.amount_eur
        amounts_by_row[row.row_no][(row.fiscal_year, role)] = val
        label_by_row.setdefault(row.row_no, row.label)

    items_by_row_pos: dict[int, dict[int, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
    uncarried_by_row_col: dict[tuple[int, int, int | None, str], list[int]] = defaultdict(list)
    for item_row in item_rows:
        if item_row.item_no is None or item_row.row_no is None:
            continue
        if item_row.row_no not in specs_by_row:
            role = accounts_column_role(item_row.kind, item_row.fiscal_year, closing_year)
            uncarried_by_row_col[
                (item_row.row_no, item_row.column_no, item_row.fiscal_year, role)
            ].append(item_row.amount_eur)
            continue
        items_by_row_pos[item_row.row_no][item_row.position].append(item_row)

    if uncarried_by_row_col and mismatches is not None:
        for (row_no, col_no, fy, role), vals in sorted(uncarried_by_row_col.items()):
            vals_sum = sum(vals)
            mismatches.append(
                AccountsItemsMismatch(
                    fiscal_year=closing_year,
                    statement=statement,
                    row=row_no,
                    column=col_no,
                    fiscal_year_column=fy,
                    role=role,
                    row_amount=None,
                    items_sum=vals_sum,
                    item_count=len(vals),
                    difference=vals_sum,
                    reason=f"breakdown items under uncarried {statement} row {row_no}",
                )
            )

    target_keys = [(col.fiscal_year, col.role) for col in target_columns]
    kinds: list[dict[str, Any]] = []
    for spec in specs:
        col_amounts = amounts_by_row.get(spec.row)
        row_positions = items_by_row_pos.get(spec.row)
        if col_amounts is None:
            if row_positions:
                orphan_items, orphan_foreign = _collect_accounts_row_items(
                    closing_year=closing_year,
                    statement=statement,
                    row_no=spec.row,
                    row_positions=row_positions,
                    target_keys=target_keys,
                    profile=profile,
                )
                orphan_mismatches = _verify_accounts_row_items(
                    closing_year=closing_year,
                    statement=statement,
                    row_no=spec.row,
                    row_amounts=[None] * len(target_columns),
                    candidate_items=orphan_items,
                    target_columns=target_columns,
                    foreign_columns=orphan_foreign,
                )
                if orphan_mismatches and mismatches is not None:
                    mismatches.extend(orphan_mismatches)
            continue

        row_amounts = [col_amounts.get(key) for key in target_keys]
        if row_positions:
            candidate_items, foreign_columns = _collect_accounts_row_items(
                closing_year=closing_year,
                statement=statement,
                row_no=spec.row,
                row_positions=row_positions,
                target_keys=target_keys,
                profile=profile,
            )
        else:
            candidate_items, foreign_columns = [], {}

        row_mismatches = _verify_accounts_row_items(
            closing_year=closing_year,
            statement=statement,
            row_no=spec.row,
            row_amounts=row_amounts,
            candidate_items=candidate_items,
            target_columns=target_columns,
            foreign_columns=foreign_columns,
        )
        if row_mismatches:
            if mismatches is not None:
                mismatches.extend(row_mismatches)
            verified_items: list[dict[str, Any]] = []
        else:
            verified_items = candidate_items

        kinds.append(
            enrich_accounts_kind_figures(
                {
                    "row": spec.row,
                    "label": label_by_row[spec.row],
                    "sign": spec.sign,
                    "feeds": spec.feeds,
                    "block": spec.block,
                    "total": spec.total,
                    "plain_de": spec.plain_de,
                    "plain_en": spec.plain_en,
                    "slug_de": spec.slug_de,
                    "slug_en": spec.slug_en,
                    "amounts": row_amounts,
                    "items": verified_items,
                },
                actual_idx=actual_idx,
                updated_plan_idx=updated_plan_idx,
            )
        )
    if statement == "financial" and subrow_rows:
        sub_entries = [
            enrich_accounts_kind_figures(
                {**entry, "items": []},
                actual_idx=actual_idx,
                updated_plan_idx=updated_plan_idx,
            )
            for entry in financial_subrow_kinds(
                subrow_rows,
                target_columns=target_keys,
                plan_year=closing_year,
                profile=profile,
                accounts=True,
            )
        ]
        kinds = _insert_subrows_before_balance(
            kinds, sub_entries, balance_row=profile.accounts_financial.balance
        )
    return kinds


def get_accounts(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    fiscal_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    mismatches: list[AccountsItemsMismatch] | None = None,
) -> dict[str, Any]:
    """Answer ``getAccounts`` (``GET /v1/budget/{ars}/accounts/{fiscal_year}``)."""
    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=False,
        include_cash_checks=True,
        include_accounts_column_checks=True,
        plan_year=fiscal_year,
    )
    _require_area(data, ars)
    _require_accounts_year(data, fiscal_year)

    found_mismatches: list[AccountsItemsMismatch] = []
    doc = _select_accounts_document(data.documents, fiscal_year)
    res_rows = _accounts_first_statement_rows(data, doc, "result")
    fin_rows = _accounts_first_statement_rows(data, doc, "financial")
    fin_subrows = _accounts_first_statement_subrows(data, doc, "financial")
    res_items = _accounts_statement_items(data, doc, "result", mismatches=found_mismatches)
    fin_items = _accounts_statement_items(data, doc, "financial", mismatches=found_mismatches)

    table_columns: list[tuple[_ColumnSpec, ...]] = []
    if res_rows:
        table_columns.append(_extract_accounts_columns(res_rows, fiscal_year))
    if fin_rows:
        table_columns.append(_extract_accounts_columns(fin_rows, fiscal_year))
    unified_columns = _collect_statement_columns(table_columns, by_key_max=True)

    result_kinds = _accounts_kinds_for_statement(
        res_rows,
        profile=data.profile,
        item_rows=res_items,
        statement="result",
        closing_year=fiscal_year,
        target_columns=unified_columns,
        mismatches=found_mismatches,
    )
    financial_kinds = _accounts_kinds_for_statement(
        fin_rows,
        profile=data.profile,
        item_rows=fin_items,
        subrow_rows=fin_subrows,
        statement="financial",
        closing_year=fiscal_year,
        target_columns=unified_columns,
        mismatches=found_mismatches,
    )
    if mismatches is not None:
        mismatches.extend(found_mismatches)
    else:
        for mismatch in found_mismatches:
            _LOGGER.warning("%s", mismatch.format_warning())

    year_checks = [c for c in data.accounts_checks if c.fiscal_year == fiscal_year]
    prev_row = next((c for c in year_checks if c.check_kind == "previous_year"), None)
    previous_year_check: dict[str, Any] | None = None
    if prev_row is not None:
        previous_year_check = {
            "prior_year": prev_row.other_year,
            "prior_sha256": prev_row.other_sha256,
            "matches": (
                prev_row.income_diff == 0
                and prev_row.expenses_diff == 0
                and prev_row.result_diff == 0
            ),
            "income_diff_cents": prev_row.income_diff,
            "expenses_diff_cents": prev_row.expenses_diff,
            "result_diff_cents": prev_row.result_diff,
        }
    plan_cmp_rows = sorted(
        (c for c in year_checks if c.check_kind == "plan_comparison"),
        key=lambda c: (-c.other_year, c.other_sha256),
    )
    plan_comparisons = [
        {
            "plan_year": row.other_year,
            "plan_sha256": row.other_sha256,
            "income_diff_eur": row.income_diff,
            "expenses_diff_eur": row.expenses_diff,
            "result_diff_eur": row.result_diff,
        }
        for row in plan_cmp_rows
    ]

    col_checks = sorted(
        (c for c in data.accounts_column_checks if c.fiscal_year == fiscal_year),
        key=lambda c: (c.column_no, c.role),
    )
    unfilled_sem_keys = {(c.column_fiscal_year, c.role) for c in col_checks if not c.filled}
    cash_check = _cash_check_for_doc(data, doc.sha256, plan_year=fiscal_year)
    basis_by_key = cash_check_basis_by_key(cash_check)
    checks_obj: dict[str, Any] = {
        "previous_year": previous_year_check,
        "plan_comparisons": plan_comparisons,
    }
    if col_checks:
        checks_obj["column_checks"] = [c.to_api_dict() for c in col_checks]

    layout = _table_layout_info(data)
    out: dict[str, Any] = {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "fiscal_year": fiscal_year,
        "document": _document_dict(doc, profile=data.profile, layout=layout),
        "columns": [
            col.to_dict(
                doc_kind="annual_accounts",
                unfilled=((col.fiscal_year, col.role) in unfilled_sem_keys),
                basis=basis_by_key.get((col.fiscal_year, col.role)),
            )
            for col in unified_columns
        ],
        "result": result_kinds,
        "financial": financial_kinds,
        "checks": checks_obj,
    }
    if cash_check is not None and cash_check.status != "absent":
        out["cash_check"] = cash_check.to_api_dict()
    return out


def list_budgets(
    source: PublishedRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``listBudgets`` (``GET /v1/budget``)."""
    data = _resolve_release(
        source, release, profile=profile, include_units=False, include_amounts=False
    )
    plan_years = list(_available_plan_years(data))
    budgets: list[dict[str, Any]] = [
        {
            "area": _area_dict(data.release),
            "plan_years": plan_years,
        }
    ]
    budgets.sort(key=lambda entry: str(entry["area"]["name"]).casefold())
    return {
        "release": _release_dict(data.release),
        "budgets": budgets,
    }


def get_budget(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``getBudget`` (``GET /v1/budget/{ars}``)."""
    data = _resolve_release(source, release, profile=profile, include_cash_checks=True)
    _require_area(data, ars)

    layout = _table_layout_info(data)
    plans: list[dict[str, Any]] = []
    for plan_year in _available_plan_years(data):
        ctx = _get_plan_context(data, plan_year)
        plan_entry: dict[str, Any] = {
            "plan_year": plan_year,
            "document": _document_dict(ctx.document, profile=data.profile, layout=layout),
            "units": len(ctx.units_by_slug),
            "totals": _figures_to_dicts(ctx.totals),
        }
        if ctx.supplements:
            plan_entry["supplements"] = [_supplement_ref_dict(s) for s in ctx.supplements]
        cash_check = _cash_check_for_doc(data, ctx.document.sha256, plan_year=plan_year)
        if cash_check is not None and cash_check.status != "absent":
            plan_entry["cash_check"] = cash_check.to_api_dict()
        plans.append(plan_entry)
    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plans": plans,
        "years": fiscal_years(plans, accounts=_accounts_summaries_by_year(data)),
    }


def list_documents(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``listDocuments`` (``GET /v1/budget/{ars}/documents``)."""
    data = _resolve_release(
        source, release, profile=profile, include_units=False, include_amounts=False
    )
    _require_area(data, ars)

    layout = _table_layout_info(data)
    ordered_docs = sorted(
        data.documents,
        key=lambda doc: (-doc.plan_year, -_sort_timestamp(doc.fetched_at), doc.sha256),
    )
    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "documents": [
            _document_dict(
                doc,
                profile=data.profile,
                layout=layout,
                include_page_diagnostics=True,
            )
            for doc in ordered_docs
        ],
    }


def get_plan(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``getPlan`` (``GET /v1/budget/{ars}/plans/{plan_year}``)."""
    data = _resolve_release(
        source, release, profile=profile, include_cash_checks=True, plan_year=plan_year
    )
    _require_area(data, ars)
    _require_plan_year(data, plan_year)

    layout = _table_layout_info(data)
    ctx = _get_plan_context(data, plan_year)
    cash_check = _cash_check_for_doc(data, ctx.document.sha256, plan_year=plan_year)
    basis_by_key = cash_check_basis_by_key(cash_check)
    out: dict[str, Any] = {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "document": _document_dict(ctx.document, profile=data.profile, layout=layout),
        "units": len(ctx.units_by_slug),
        "columns": [
            col.to_dict(basis=basis_by_key.get((col.fiscal_year, col.role)))
            for col in ctx.plan_columns
        ],
        "totals": _figures_to_dicts(ctx.totals),
        "lenses": list(LENSES),
    }
    if ctx.supplements:
        out["supplements"] = [_supplement_ref_dict(s) for s in ctx.supplements]
    if cash_check is not None and cash_check.status != "absent":
        out["cash_check"] = cash_check.to_api_dict()
    return out


def _original_release_view(
    data: PublishedRelease,
    plan_year: int,
    *,
    restore_dropped_items: bool = False,
) -> PublishedRelease:
    """Return an in-memory ``PublishedRelease`` view of ``plan_year`` as first decided."""
    supp_shas = {
        doc.sha256
        for doc in data.documents
        if doc.plan_year == plan_year and doc.supplement is not None
    }
    if not supp_shas:
        return data

    filtered_docs = tuple(
        doc
        for doc in data.documents
        if not (doc.plan_year == plan_year and doc.supplement is not None)
    )
    reverted_amounts: list[AmountRow] = []
    for row in data.amounts:
        if row.plan_year != plan_year:
            reverted_amounts.append(row)
            continue
        if row.supplement is not None:
            if (
                row.replaced_amount_eur is None
                or row.replaced_document_sha256 is None
                or (row.replaced_page is None and row.replaced_source_line is None)
            ):
                continue
            reverted_amounts.append(
                AmountRow(
                    ars=row.ars,
                    plan_year=row.plan_year,
                    statement=row.statement,
                    unit_slug=row.unit_slug,
                    part=row.part,
                    position=row.position,
                    row_no=row.row_no,
                    item_no=row.item_no,
                    breakdown=row.breakdown,
                    is_total=row.is_total,
                    account_groups=row.account_groups,
                    label=row.label,
                    column_no=row.column_no,
                    kind=row.kind,
                    fiscal_year=row.fiscal_year,
                    amount_eur=row.replaced_amount_eur,
                    check_status=row.check_status,
                    document_sha256=row.replaced_document_sha256,
                    page=row.replaced_page,
                    item_kind=row.item_kind,
                    account=row.account,
                    product=row.product,
                    source_line=row.replaced_source_line,
                )
            )
        elif row.document_sha256 in supp_shas:
            # Rows appended by a supplement that carried 0 in both original and in-force.
            continue
        else:
            reverted_amounts.append(row)

    if restore_dropped_items:
        for dropped in data.dropped_items:
            if dropped.plan_year != plan_year:
                continue
            reverted_amounts.append(
                AmountRow(
                    ars=dropped.ars,
                    plan_year=dropped.plan_year,
                    statement=dropped.statement,
                    unit_slug=dropped.unit_slug,
                    part=dropped.part,
                    position=dropped.position,
                    row_no=dropped.row_no,
                    item_no=dropped.item_no,
                    breakdown=dropped.breakdown,
                    is_total=dropped.is_total,
                    account_groups=dropped.account_groups,
                    label=dropped.label,
                    column_no=dropped.column_no,
                    kind=dropped.kind,
                    fiscal_year=dropped.fiscal_year,
                    amount_eur=dropped.amount_eur,
                    check_status=dropped.check_status,
                    document_sha256=dropped.document_sha256,
                    page=dropped.page,
                    item_kind=dropped.item_kind,
                    account=dropped.account,
                    product=dropped.product,
                    source_line=dropped.source_line,
                )
            )

    supplement_overall = tuple(row for row in data.supplement_overall if row.plan_year != plan_year)
    # The stored check judges the figures in force; the plan as first decided gets its own.
    # A release without stored checks stays without one.
    cash_checks = (
        compute_cash_checks(
            documents=[
                doc
                for doc in filtered_docs
                if doc.plan_year == plan_year and doc.kind == "budget_plan"
            ],
            units=data.units,
            amounts=reverted_amounts,
            supplement_overall=supplement_overall,
            profile=data.profile,
        )
        if data.cash_checks
        else ()
    )
    return PublishedRelease(
        release=data.release,
        documents=filtered_docs,
        units=data.units,
        amounts=tuple(reverted_amounts),
        profile=data.profile,
        accounts_checks=data.accounts_checks,
        lens_unit_checks=data.lens_unit_checks,
        supplement_overall=supplement_overall,
        cash_checks=cash_checks,
    )


def get_original_plan(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``getOriginalPlan`` (``GET /v1/budget/{ars}/plans/{plan_year}/original``)."""
    data = _resolve_release(
        source, release, profile=profile, plan_year=plan_year, include_cash_checks=True
    )
    _require_area(data, ars)
    _require_plan_year(data, plan_year)
    return get_plan(_original_release_view(data, plan_year), ars, plan_year)


def get_original_lens(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    lens: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getOriginalLens`` (``GET /v1/budget/{ars}/plans/{plan_year}/original/lenses/{lens}``)."""
    data = _resolve_release(
        source,
        release,
        profile=profile,
        plan_year=plan_year,
        include_lens_unit_checks=True,
    )
    _require_area(data, ars)
    _require_plan_year(data, plan_year)
    if lens not in LENSES:
        raise ProblemError(
            code="unknown_lens",
            title="Unknown lens",
            detail=f"Lens {lens!r} is not supported for this plan.",
            allowed=LENSES,
        )
    orig = _original_release_view(data, plan_year)
    return _get_lens_for_view(
        orig,
        ars,
        plan_year,
        lens,
        view="original",
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


_LENS_UNIT_REFREEZE_HINT = (
    "Run `just budget-release` and `just budget-freeze` again "
    "to release and freeze with published.haushalt_lens_unit_check."
)


def verify_plan_lens_unit_agreement(
    task_nodes: Sequence[Mapping[str, Any]],
    dept_nodes: Sequence[Mapping[str, Any]],
    *,
    ars: str,
    plan_year: int,
    view: str = "in_force",
) -> LensUnitCheckRow:
    """Verify every unit node shared by ``task`` and ``department`` lenses carries identical figures.

    Raises:
        ValueError: If any unit present in both lenses disagrees on ``figures``,
            ``financial``, ``kinds`` or ``financial_kinds``.
    """
    task_units = {
        str(n["unit"]["slug"]): n
        for n in task_nodes
        if n.get("kind") == "unit" and isinstance(n.get("unit"), Mapping) and n["unit"].get("slug")
    }
    dept_units = {
        str(n["unit"]["slug"]): n
        for n in dept_nodes
        if n.get("kind") == "unit" and isinstance(n.get("unit"), Mapping) and n["unit"].get("slug")
    }
    shared_slugs = sorted(set(task_units) & set(dept_units))
    mismatches: list[str] = []
    financial_count = 0
    for slug in shared_slugs:
        t_node = task_units[slug]
        d_node = dept_units[slug]
        for field_name in ("figures", "financial", "kinds", "financial_kinds"):
            if t_node.get(field_name) != d_node.get(field_name):
                mismatches.append(f"{slug}.{field_name}")
        if t_node.get("financial"):
            financial_count += 1
    if mismatches:
        joined = ", ".join(mismatches[:10])
        suffix = f" (+{len(mismatches) - 10} more)" if len(mismatches) > 10 else ""
        view_note = " (original view)" if view == "original" else ""
        msg = (
            f"Plan {plan_year}{view_note}: task and department lenses disagree on shared unit "
            f"figures/kinds ({joined}{suffix})."
        )
        raise ValueError(msg)
    return LensUnitCheckRow(
        ars=ars,
        plan_year=plan_year,
        view=view,
        status="ok",
        shared_unit_count=len(shared_slugs),
        financial_unit_count=financial_count,
    )


def _build_lens_nodes_raw(
    data: PublishedRelease,
    plan_year: int,
    lens: str,
    *,
    product_areas: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    ctx = _get_plan_context(data, plan_year)
    if lens == "department":
        nodes = _build_department_nodes(data, ctx)
    else:
        areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
        nodes = _build_task_nodes(data, ctx, areas_table)

    extra_fin_leaves = _extra_financial_leaves_by_node(nodes, ctx, profile=data.profile)
    extra_fin_cols = {
        slug: tuple((entry.fiscal_year, entry.role) for entry in ctx.own_financial[slug])
        for slugs in extra_fin_leaves.values()
        for slug in slugs
    }
    nodes = _attach_financial(
        nodes,
        ctx,
        profile=data.profile,
        leaf_units=ctx.financial_leaves,
        extra_leaves=extra_fin_leaves,
    )
    plan_amounts = tuple(
        row
        for row in data.amounts
        if row.unit_slug != ACCOUNTS_UNIT_SLUG
        and ctx.documents_by_sha.get(row.document_sha256, ctx.document).kind != "annual_accounts"
    )
    nodes = attach_kinds(
        nodes,
        plan_amounts,
        ars=data.release.ars,
        plan_year=plan_year,
        profile=data.profile,
        overall_levels=(OVERALL_PLAN_UNIT.level,),
    )
    nodes = _apply_overall_kinds_provenance(nodes, ctx, statement="result", profile=data.profile)
    nodes = attach_kinds(
        nodes,
        plan_amounts,
        ars=data.release.ars,
        plan_year=plan_year,
        profile=data.profile,
        statement="financial",
        leaf_units=ctx.financial_leaves,
        extra_leaves=extra_fin_leaves,
        extra_leaf_columns=extra_fin_cols,
        overall_levels=(OVERALL_PLAN_UNIT.level,),
    )
    nodes = _apply_overall_kinds_provenance(nodes, ctx, statement="financial", profile=data.profile)
    return nodes


def compute_lens_unit_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
) -> tuple[LensUnitCheckRow, ...]:
    """Verify cross-lens unit agreement for every released budget plan year in ``data``.

    For every supplemented plan year, verifies both the ``in_force`` view and the
    ``original`` ("as first decided") view so release refuses any cross-lens
    disagreement in either view before commit.
    """
    ars = data.release.ars
    plan_years = sorted(
        {
            doc.plan_year
            for doc in data.documents
            if doc.kind != "annual_accounts" and doc.supplement is None
        },
        reverse=True,
    )
    supplemented_years = {
        doc.plan_year
        for doc in data.documents
        if doc.kind != "annual_accounts" and doc.supplement is not None
    }
    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    checks: list[LensUnitCheckRow] = []
    for py in plan_years:
        task_nodes = _build_lens_nodes_raw(data, py, "task", product_areas=areas_table)
        dept_nodes = _build_lens_nodes_raw(data, py, "department", product_areas=areas_table)
        checks.append(
            verify_plan_lens_unit_agreement(
                task_nodes,
                dept_nodes,
                ars=ars,
                plan_year=py,
                view="in_force",
            )
        )
        if py in supplemented_years:
            orig = _original_release_view(data, py)
            orig_task_nodes = _build_lens_nodes_raw(orig, py, "task", product_areas=areas_table)
            orig_dept_nodes = _build_lens_nodes_raw(
                orig, py, "department", product_areas=areas_table
            )
            checks.append(
                verify_plan_lens_unit_agreement(
                    orig_task_nodes,
                    orig_dept_nodes,
                    ars=ars,
                    plan_year=py,
                    view="original",
                )
            )
    return tuple(checks)


def _get_lens_for_view(
    data: PublishedRelease,
    ars: str,
    plan_year: int,
    lens: str,
    *,
    view: str,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    nodes = _build_lens_nodes_raw(data, plan_year, lens, product_areas=areas_table)

    stored = next(
        (
            c
            for c in data.lens_unit_checks
            if c.ars == ars and c.plan_year == plan_year and c.view == view
        ),
        None,
    )
    if require_stored_checks:
        if stored is None:
            raise ProblemError(
                code="missing_lens_unit_checks",
                title="Missing cross-lens unit checks",
                detail=(
                    f"Release {data.release.label!r} lacks published.haushalt_lens_unit_check "
                    f"for plan {plan_year} ({view}). {_LENS_UNIT_REFREEZE_HINT}"
                ),
            )
        other_lens = "department" if lens == "task" else "task"
        other_nodes = _build_lens_nodes_raw(data, plan_year, other_lens, product_areas=areas_table)
        task_nodes = nodes if lens == "task" else other_nodes
        dept_nodes = nodes if lens == "department" else other_nodes
        computed = verify_plan_lens_unit_agreement(
            task_nodes, dept_nodes, ars=ars, plan_year=plan_year, view=view
        )
        if stored != computed:
            raise ProblemError(
                code="stale_lens_unit_checks",
                title="Stale cross-lens unit checks",
                detail=(
                    f"Release {data.release.label!r} stored published.haushalt_lens_unit_check "
                    f"for plan {plan_year} ({view}) differs from current lens answers. "
                    f"{_LENS_UNIT_REFREEZE_HINT}"
                ),
            )

    payload: dict[str, Any] = {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "lens": lens,
        "nodes": nodes,
    }
    if stored is not None:
        payload["unit_agreement_check"] = stored.to_dict()
    return payload


def get_lens(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    lens: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getLens`` (``GET /v1/budget/{ars}/plans/{plan_year}/lenses/{lens}``)."""
    data = _resolve_release(
        source,
        release,
        profile=profile,
        plan_year=plan_year,
        include_lens_unit_checks=True,
    )
    _require_area(data, ars)
    _require_plan_year(data, plan_year)
    if lens not in LENSES:
        raise ProblemError(
            code="unknown_lens",
            title="Unknown lens",
            detail=f"Lens {lens!r} is not supported for this plan.",
            allowed=LENSES,
        )
    return _get_lens_for_view(
        data,
        ars,
        plan_year,
        lens,
        view="in_force",
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_unit(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    slug: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Answer ``getUnit`` (``GET /v1/budget/{ars}/plans/{plan_year}/units/{slug}``)."""
    data = _resolve_release(
        source, release, profile=profile, include_cash_checks=True, plan_year=plan_year
    )
    _require_area(data, ars)
    _require_plan_year(data, plan_year)

    ctx = _get_plan_context(data, plan_year)
    unit = ctx.units_by_slug.get(slug)
    if unit is None:
        raise ProblemError(
            code="unknown_unit",
            title="Unknown unit",
            detail=f"No unit {slug!r} exists in plan {plan_year}.",
            allowed=tuple(sorted(ctx.units_by_slug)),
        )

    root_ref = _node_ref_dict(node_id=ROOT_NODE_ID, kind="root", label=data.release.area_name)
    unit_node_ref = _node_ref_dict(node_id=unit.slug, kind="unit", label=unit.name)

    # Department trail: root -> ancestors -> unit.
    dept_chain: list[dict[str, Any]] = []
    cursor: UnitRow | None = unit
    while cursor is not None:
        dept_chain.append(_node_ref_dict(node_id=cursor.slug, kind="unit", label=cursor.name))
        cursor = None if cursor.parent_slug is None else ctx.units_by_slug[cursor.parent_slug]
    dept_chain.reverse()
    department_trail = [root_ref, *dept_chain]

    # Task trail: root -> area -> group -> unit (or root -> unassigned -> unit) for leaves;
    # root -> unit for non-leaf units.
    if ctx.is_leaf[unit.slug]:
        parsed = data.profile.parse_framework_code(unit.code, unit=unit.slug, allow_area_range=True)
        if parsed is None:
            task_trail = [
                root_ref,
                _node_ref_dict(
                    node_id=UNASSIGNED_NODE_ID,
                    kind="unassigned",
                    label=UNASSIGNED_LABEL,
                ),
                unit_node_ref,
            ]
        else:
            area_code, group_code = parsed
            areas_table = (
                dict(data.profile.product_areas) if product_areas is None else product_areas
            )
            area_ref = _node_ref_dict(
                node_id=_area_node_id(area_code),
                kind="area",
                label=_area_label(area_code, areas_table),
            )
            if group_code is None:
                task_trail = [root_ref, area_ref, unit_node_ref]
            else:
                task_trail = [
                    root_ref,
                    area_ref,
                    _node_ref_dict(
                        node_id=_group_node_id(group_code),
                        kind="group",
                        label=_group_label(ctx, group_code),
                    ),
                    unit_node_ref,
                ]
    else:
        task_trail = [root_ref, unit_node_ref]

    direct_children = sorted(
        ctx.children_by_parent.get(unit.slug, ()),
        key=lambda child: _sibling_sort_key(
            figures=ctx.unit_figures[child.slug],
            label=child.name,
            node_id=child.slug,
            plan_year=plan_year,
        ),
    )

    unit_amounts = ctx.amounts_by_unit.get(unit.slug, ())
    unit_dropped_items = tuple(
        d for d in data.dropped_items if d.plan_year == plan_year and d.unit_slug == unit.slug
    )
    layout = _table_layout_info(data)
    doc = ctx.document

    cash_check = _cash_check_for_doc(data, doc.sha256, plan_year=plan_year)
    out: dict[str, Any] = {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "document": _document_dict(doc, profile=data.profile, layout=layout),
        "unit": _unit_ref_dict(unit),
        "trails": {
            "task": task_trail,
            "department": department_trail,
        },
        "children": [_unit_ref_dict(child) for child in direct_children],
        "tables": _build_unit_tables(
            unit_amounts,
            plan_year,
            unit_dropped_items,
            profile=data.profile,
            overall=_table_uses_overall_form(unit.level),
            cash_check=cash_check,
        ),
    }
    if ctx.supplements:
        out["supplements"] = [_supplement_ref_dict(s) for s in ctx.supplements]
    return out


def _tax_overview_observation_dict(row: TaxOverviewRow) -> dict[str, Any]:
    out: dict[str, Any] = {
        "amount_eur": row.amount_eur,
        "kind": row.kind,
        "precision_eur": row.precision_eur,
        "source_kind": row.source_kind,
        "source_plan_year": row.source_plan_year,
        "supplement": row.source_supplement,
        "document_sha256": row.document_sha256,
        "page": row.page,
        "footnote": row.footnote,
    }
    if row.calculated_sources:
        out["sources"] = [s.to_dict() for s in row.calculated_sources]
    return out


def _tax_overview_other_sort_key(row: TaxOverviewRow) -> tuple[int, int, int, str, int, str]:
    # Newest source document first; calculated / annual accounts alongside or above same-year plans.
    kind_rank = 0 if row.source_kind in ("calculated", "annual_accounts") else 1
    return (
        -row.source_plan_year,
        -(row.source_supplement or 0),
        kind_rank,
        row.document_sha256 or "",
        row.page or 0,
        row.kind,
    )


def _derive_tax_overview_breaks(rows: Sequence[TaxOverviewRow]) -> list[dict[str, Any]]:
    """Derive structural accounting-basis breaks from column footnotes."""
    cameral_years: set[int] = set()
    # Map (document_sha256, page, footnote) -> (source_plan_year, source_supplement, set of years)
    sources: dict[tuple[str, int, str], tuple[int, int | None, set[int]]] = {}
    for row in rows:
        if (
            row.footnote is None
            or "kameral" not in row.footnote.lower()
            or row.document_sha256 is None
            or row.page is None
        ):
            continue
        cameral_years.add(row.fiscal_year)
        key = (row.document_sha256, row.page, row.footnote)
        entry = sources.get(key)
        if entry is None:
            sources[key] = (row.source_plan_year, row.source_supplement, {row.fiscal_year})
        else:
            entry[2].add(row.fiscal_year)

    if not cameral_years:
        return []

    fiscal_year = max(cameral_years) + 1
    # Pick the source document covering the widest span of cameral years (tie-break earliest plan).
    chosen_key = min(
        sources,
        key=lambda k: (
            -len(sources[k][2]),
            sources[k][0],
            sources[k][1] or 0,
            k[0],
            k[1],
        ),
    )
    chosen_sha, chosen_page, chosen_footnote = chosen_key
    # German/English reader labels for the structural accounting-basis break
    # (aligned with finanzstatistik SeriesBreak: fiscal_year, kind, text_de, text_en).
    return [
        {
            "fiscal_year": fiscal_year,
            "kind": "accounting_basis",
            "text_de": (
                f"Umstellung von Kameralistik auf Doppik "
                f"(Zahlen vor {fiscal_year} aus dem kameralen Haushalt)."
            ),
            "text_en": (
                f"Switch from cameral to double-entry accounting "
                f"(figures before {fiscal_year} from cameral budgets)."
            ),
            "footnote": chosen_footnote,
            "document_sha256": chosen_sha,
            "page": chosen_page,
        }
    ]


def get_tax_overview(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Answer ``getTaxOverview`` (``GET /v1/budget/{ars}/tax-overview``)."""
    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=False,
        include_amounts=False,
        include_tax_overview=True,
    )
    _require_area(data, ars)

    rows = [r for r in data.tax_overview if r.ars == ars]
    by_line: dict[str, dict[int, list[TaxOverviewRow]]] = defaultdict(lambda: defaultdict(list))
    all_years: set[int] = set()
    for row in rows:
        by_line[row.line_code][row.fiscal_year].append(row)
        all_years.add(row.fiscal_year)

    ordered_codes = sorted(
        by_line,
        key=lambda code: (data.profile.catalogue_order.get(code, 10_000), code),
    )
    lines: list[dict[str, Any]] = []
    for code in ordered_codes:
        year_map = by_line[code]
        spec = data.profile.catalogue_by_code.get(code)
        sample = next(iter(year_map.values()))[0]
        values: list[dict[str, Any]] = []
        for fy in sorted(year_map):
            obs = year_map[fy]
            selected_list = [r for r in obs if r.selected]
            chosen = (
                selected_list[0]
                if selected_list
                else sorted(obs, key=_tax_overview_other_sort_key)[0]
            )
            others = sorted(
                (r for r in obs if r is not chosen),
                key=_tax_overview_other_sort_key,
            )
            entry: dict[str, Any] = {
                "fiscal_year": fy,
                **_tax_overview_observation_dict(chosen),
                "others": [_tax_overview_observation_dict(o) for o in others],
            }
            values.append(entry)
        lines.append(
            {
                "code": code,
                "section": spec.section if spec is not None else sample.section,
                "total": spec.is_total if spec is not None else sample.is_total,
                "label_de": spec.label_de if spec is not None else sample.label,
                "label_en": spec.label_en if spec is not None else sample.label,
                "budget_row": spec.budget_row if spec is not None else None,
                "account": spec.account if spec is not None else None,
                "values": values,
            }
        )

    corrections = [
        {
            "kind": c.kind,
            "fiscal_year": c.fiscal_year,
            "source_plan_year": c.source_plan_year,
            "supplement": c.source_supplement,
            "document_sha256": c.document_sha256,
            "page": c.page,
            "printed_head": c.printed_head,
            "resolved_kind": c.resolved_kind,
            "line_code": c.line_code,
            "printed_eur": c.printed_eur,
            "accounts_eur": c.accounts_eur,
            "note": c.note,
            "note_en": c.note_en,
        }
        for c in sorted(
            (c for c in data.tax_overview_corrections if c.ars == ars),
            key=lambda c: c.position,
        )
    ]

    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "years": sorted(all_years),
        "lines": lines,
        "breaks": _derive_tax_overview_breaks(rows),
        "corrections": corrections,
    }


def get_income(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    fiscal_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getIncome`` (``GET /v1/budget/{ars}/income/{fiscal_year}``)."""
    from haushalt.income import build_income_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_tax_overview=True,
        include_income_checks=True,
    )
    _require_area(data, ars)
    return build_income_answer(
        data,
        ars,
        fiscal_year,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_topics(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_released: bool = False,
) -> dict[str, Any]:
    """Answer ``getTopics`` (``GET /v1/budget/{ars}/topics``)."""
    from haushalt.topics import build_topics_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_tax_overview=True,
        include_topics=True,
    )
    _require_area(data, ars)
    return build_topics_answer(
        data,
        ars,
        product_areas=product_areas,
        require_released=require_released,
    )


def get_series(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Answer ``getSeries`` (``GET /v1/budget/{ars}/series``)."""
    from haushalt.series import build_series_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
    )
    _require_area(data, ars)
    return build_series_answer(data, ars, product_areas=product_areas)


def get_comparisons(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    fiscal_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getComparisons`` (``GET /v1/budget/{ars}/comparisons/{fiscal_year}``)."""
    from haushalt.series import build_comparisons_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_result_checks=True,
    )
    _require_area(data, ars)
    return build_comparisons_answer(
        data,
        ars,
        fiscal_year,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_flow(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    fiscal_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getFlow`` (``GET /v1/budget/{ars}/flow/{fiscal_year}``)."""
    from haushalt.series import build_flow_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_flow_checks=True,
    )
    _require_area(data, ars)
    return build_flow_answer(
        data,
        ars,
        fiscal_year,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_investments(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    fiscal_year: int,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getInvestments`` (``GET /v1/budget/{ars}/investments/{fiscal_year}``)."""
    from haushalt.series import build_investments_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_investment_checks=True,
    )
    _require_area(data, ars)
    return build_investments_answer(
        data,
        ars,
        fiscal_year,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_supplements(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getSupplements`` (``GET /v1/budget/{ars}/supplements``)."""
    from haushalt.supplements_api import build_supplements_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_tax_overview=True,
        include_supplement_checks=True,
    )
    _require_area(data, ars)
    return build_supplements_answer(
        data,
        ars,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )


def get_caveats(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
    profile: StateProfile | None = None,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getCaveats`` (``GET /v1/budget/{ars}/caveats``)."""
    from haushalt.caveats import build_caveats_answer

    data = _resolve_release(
        source,
        release,
        profile=profile,
        include_units=True,
        include_amounts=True,
        include_caveat_checks=True,
    )
    _require_area(data, ars)
    return build_caveats_answer(
        data,
        ars,
        product_areas=product_areas,
        require_stored_checks=require_stored_checks,
    )
